"""HC-SR04 on the Pi gateway's own GPIO (car in the bay or not).

Why on the Pi: the HC-SR04 needs a real 5 V supply. The ESP32-S3 node board's "5V" pin gives only ~1.8 V
unless a solder jumper (IN-OUT) is closed, so the sensor never answered there. The Pi's 5 V pin is real.

Wiring (docs/pin-map.md): VCC -> Pi pin 2 (5V), GND -> pin 6, TRIG -> GPIO23 (pin 16),
ECHO -> 10k -> GPIO24 (pin 18), and 20k (two 10k in series) from GPIO24 to GND. ECHO is 5 V and the Pi's
GPIO is 3.3 V only, so the divider is required here.

How it measures: a 10 us pulse on TRIG, then the width of the HIGH pulse on ECHO. Both ECHO edges are
timestamped by the kernel (lgpio alerts: edge events with nanosecond ticks), so Python's timing jitter
does not matter, and nothing busy-polls the pin: the edge callback stores the times and wakes the
measuring thread (deferred processing). distance = width x 343 m/s / 2.

Run alone (stop gateway.py first, the pins can only have one owner):
    python3 gateway-pi/ultrasonic.py            # prints the distance every 0.5 s
"""

from __future__ import annotations

import argparse
import logging
import threading
import time
from typing import Callable, Optional

log = logging.getLogger("ultrasonic")

SOUND_MM_PER_NS = 343e-6  # 343 m/s
MAX_ECHO_NS = 30_000_000  # 30 ms ~ 5 m round trip; longer = nothing in range
WAIT_S = 0.06  # give up on one measurement after 60 ms


class EchoTimer:
    """Pure logic, fed with ECHO edges (level, tick in ns). Unit-tested without hardware."""

    def __init__(self) -> None:
        self._rise: Optional[int] = None
        self._width: Optional[int] = None
        self.done = threading.Event()
        self.saw_rise = False

    def arm(self) -> None:
        self._rise, self._width, self.saw_rise = None, None, False
        self.done.clear()

    def on_edge(self, level: int, tick_ns: int) -> None:  # called from the lgpio callback thread
        if level == 1:
            self._rise, self.saw_rise = tick_ns, True
        elif level == 0 and self._rise is not None:
            self._width = tick_ns - self._rise
            self._rise = None
            self.done.set()

    def distance_mm(self) -> Optional[int]:
        """Distance of the last completed echo, None if there was none or it was out of range."""
        w = self._width
        if w is None or w <= 0 or w > MAX_ECHO_NS:
            return None
        return round(w * SOUND_MM_PER_NS / 2)


def _rp1_chip(lgpio) -> int:
    """The Pi 5's GPIO header is on the RP1 chip: gpiochip0 on current kernels, gpiochip4 on older ones."""
    for n in (0, 4, 1, 2, 3):
        try:
            h = lgpio.gpiochip_open(n)
        except Exception:
            continue
        try:
            _, lines, _, label = lgpio.gpio_get_chip_info(h)
            if "rp1" in str(label).lower() or lines >= 54:
                return n
        finally:
            lgpio.gpiochip_close(h)
    raise RuntimeError("could not find the Pi 5 GPIO chip (pinctrl-rp1)")


class PiUltrasonic:
    """Measures every `period_s` on its own thread and calls on_distance(distance_mm or None)."""

    def __init__(self, trig: int, echo: int, on_distance: Callable[[Optional[int]], None],
                 period_s: float = 1.0) -> None:
        import lgpio  # only on the Pi

        self.lgpio, self.trig, self.echo = lgpio, trig, echo
        self.on_distance, self.period_s = on_distance, period_s
        self.timer = EchoTimer()
        self.misses = 0
        self.h = lgpio.gpiochip_open(_rp1_chip(lgpio))
        lgpio.gpio_claim_output(self.h, trig, 0)
        lgpio.gpio_claim_alert(self.h, echo, lgpio.BOTH_EDGES)
        self._cb = lgpio.callback(self.h, echo, lgpio.BOTH_EDGES,
                                  lambda chip, gpio, level, tick: self.timer.on_edge(level, tick))
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="ultrasonic", daemon=True)

    def start(self) -> "PiUltrasonic":
        log.info("HC-SR04 on the Pi: TRIG GPIO%d, ECHO GPIO%d, every %.1f s", self.trig, self.echo, self.period_s)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2)
        self._cb.cancel()
        self.lgpio.gpiochip_close(self.h)

    def measure(self) -> Optional[int]:
        self.timer.arm()
        self.lgpio.gpio_write(self.h, self.trig, 1)
        time.sleep(0.00001)  # >= 10 us (Python sleeps a bit longer, which the sensor accepts)
        self.lgpio.gpio_write(self.h, self.trig, 0)
        self.timer.done.wait(WAIT_S)
        return self.timer.distance_mm()

    def _loop(self) -> None:
        while not self._stop.is_set():
            mm = self.measure()
            if mm is None:
                self.misses += 1
                if self.misses in (3, 30) or self.misses % 300 == 0:
                    log.warning("no echo %d times in a row: %s", self.misses, self.diagnose())
            else:
                if self.misses >= 3:
                    log.info("echo back: %d mm", mm)
                self.misses = 0
            try:
                self.on_distance(mm)
            except Exception:
                log.exception("on_distance failed")
            self._stop.wait(self.period_s)

    def diagnose(self) -> str:
        if self.lgpio.gpio_read(self.h, self.echo) == 1:
            return "ECHO is HIGH while idle: check the 20k from GPIO%d to GND" % self.echo
        if not self.timer.saw_rise:
            return ("ECHO never went HIGH: check VCC on Pi 5V (pin 2), GND, TRIG on GPIO%d, "
                    "ECHO through 10k to GPIO%d" % (self.trig, self.echo))
        return "the echo took too long: nothing within ~4 m, point it at the car / a wall"


def main() -> None:
    p = argparse.ArgumentParser(description="HC-SR04 on the Pi: print the distance (stop gateway.py first)")
    p.add_argument("--trig", type=int, default=23)
    p.add_argument("--echo", type=int, default=24)
    p.add_argument("--every", type=float, default=0.5)
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname).1s %(name)s: %(message)s",
                        datefmt="%H:%M:%S")
    sensor = PiUltrasonic(args.trig, args.echo, lambda mm: print(f"distance: {mm} mm" if mm else "distance: no echo"),
                          args.every)
    sensor.start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        sensor.stop()


if __name__ == "__main__":
    main()
