"""Door controller: top-hinged flap moved by a servo at the top; a hall sensor reports whether it is shut tight (M2, M7).

States: Unknown, Closed, Opening, Open, Closing, Stopped, Fault (docs/integration-contract.md).

Safety rules (rubric 4.3, design review issue 1):
- The servo moves slowly: the angle is ramped over DOOR_TRAVEL_S, never jumped.
- Automatic closing (timer, car parked) never starts while the doorway is blocked (movement or a face in the
  camera view), and an automatic close that sees a face appear opens again, like a real garage door. (While
  the door moves, its own movement may be in the picture, so then only faces count.) A stalled camera counts
  as blocked. A close pressed on the dashboard is the operator's decision and is not held back by the camera
  (the camera watches the approach, not the swing of the flap); DOOR_REMOTE_CAMERA_CHECK=1 applies the camera
  check to it too. Stop is always available.
- Opening is never held back by the camera: a stranger in view does not stop the owner opening remotely.
- The hall sensor only REPORTS: Closed means the servo reached the closed angle; the hall sensor then says
  whether the flap is really shut tight (magnet at the sensor). It never moves, stops or faults the door.
  If the door is Closed but the hall sensor sees no magnet, a DOOR_NOT_SHUT event warns (dashboard + log),
  so a flap that is stuck half open is still noticed. Opening too slowly -> Fault (movement timeout).
  Fault needs a local check: motion commands are refused until the gateway restarts.
- Stop freezes the door where it is. Remote commands still pass these local rules.
- If the Pi crashes or loses power the servo goes limp and gravity closes the flap (fail-safe).

DoorController is pure logic with an injected clock and hardware, so every rule is unit-tested
(tests/test_door.py). The real drivers are at the bottom.
"""

from __future__ import annotations

import glob
import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

import contract_generated as contract

log = logging.getLogger("door")

UNKNOWN, CLOSED, OPENING, OPEN, CLOSING, STOPPED, FAULT = (
    "Unknown", "Closed", "Opening", "Open", "Closing", "Stopped", "Fault")


@dataclass(frozen=True)
class DoorConfig:
    driver: str = "none"  # none | hardware | gpiozero | sim
    servo_pin: int = 18
    hall_pin: Optional[int] = 17  # None = no hall sensor wired (shut-tight can then never be confirmed)
    hall_active_low: bool = True  # True: output LOW when the magnet is there (A3144, KY-003); False: HIGH
    closed_angle: float = 0.0
    open_angle: float = 90.0
    travel_s: float = 2.0  # time for a full open or close sweep (slow = safe)
    auto_close_s: float = 15.0  # 0 = never close by itself
    release_when_open: bool = False  # also switch the signal off while open (only if the flap stays up by itself)
    hold_until_car: str = "remote"  # remote | always | off: which opens close early once a car parks or leaves
    close_after_car_s: float = 5.0  # once the car has parked (or left), close after this long
    remote_hold_s: float = 300.0  # an open from the dashboard stays open this long (or until Close / a car)
    remote_camera_check: bool = False  # True: dashboard Close is also refused/reversed when someone is in view
    min_pulse_us: int = 500  # servo pulse at 0 degrees
    max_pulse_us: int = 2500  # servo pulse at 180 degrees

    @property
    def enabled(self) -> bool:
        return self.driver != "none"

    @staticmethod
    def from_env(env: Dict[str, str]) -> "DoorConfig":
        hall = env.get("DOOR_HALL_PIN", "17").strip()
        cfg = DoorConfig(
            driver=env.get("DOOR_SERVO_DRIVER", "none").strip().lower(),
            servo_pin=int(env.get("DOOR_SERVO_PIN", "18")),
            hall_pin=None if hall.lower() in ("", "none") else int(hall),
            hall_active_low=env.get("DOOR_HALL_ACTIVE", "low").strip().lower() != "high",
            closed_angle=float(env.get("DOOR_CLOSED_ANGLE", "0")),
            open_angle=float(env.get("DOOR_OPEN_ANGLE", "90")),
            travel_s=float(env.get("DOOR_TRAVEL_S", "2")),
            auto_close_s=float(env.get("DOOR_AUTO_CLOSE_S", "15")),
            release_when_open=env.get("DOOR_RELEASE_WHEN_OPEN", "0").strip().lower() in ("1", "true", "yes"),
            hold_until_car=env.get("DOOR_HOLD_UNTIL_CAR", "remote").strip().lower(),
            close_after_car_s=float(env.get("DOOR_CLOSE_AFTER_CAR_S", "5")),
            remote_hold_s=float(env.get("DOOR_REMOTE_HOLD_S", "300")),
            remote_camera_check=env.get("DOOR_REMOTE_CAMERA_CHECK", "0").strip().lower() in ("1", "true", "yes"),
            min_pulse_us=int(env.get("DOOR_MIN_PULSE_US", "500")),
            max_pulse_us=int(env.get("DOOR_MAX_PULSE_US", "2500")),
        )
        if cfg.hold_until_car not in ("remote", "always", "off"):
            raise SystemExit("DOOR_HOLD_UNTIL_CAR must be remote, always or off")
        if cfg.driver not in ("none", "hardware", "gpiozero", "sim"):
            raise SystemExit("DOOR_SERVO_DRIVER must be none, hardware, gpiozero or sim")
        for a in (cfg.closed_angle, cfg.open_angle):
            if not 0 <= a <= 180:
                raise SystemExit("DOOR_*_ANGLE must be between 0 and 180")
        if cfg.remote_hold_s <= 0:
            raise SystemExit("DOOR_REMOTE_HOLD_S must be > 0")
        if cfg.travel_s <= 0 or cfg.travel_s * 1000 >= contract.MOVEMENT_TIMEOUT_MS:
            raise SystemExit("DOOR_TRAVEL_S must be > 0 and shorter than the movement timeout")
        return cfg


Event = Tuple[str, str]  # (event type, message) for the MQTT event topic
Ack = Tuple[str, str, Optional[str]]  # (commandId, status, reason) for the MQTT ack topic


class DoorController:
    """All door rules. Call request()/face_recognized() from any thread, tick() every ~20 ms."""

    def __init__(self, cfg: DoorConfig, set_angle: Callable[[float], None],
                 hall_closed: Callable[[], Optional[bool]], doorway_blocked: Callable[[bool], bool],
                 clock: Callable[[], float] = time.monotonic,
                 release: Callable[[], None] = lambda: None,
                 welcome: Callable[[], Optional[str]] = lambda: None) -> None:
        """release(): stop the servo signal (no jitter, no power) while the door rests closed.
        welcome(): name of an enrolled person in front of the camera right now, or None."""
        self.cfg = cfg
        self._set_angle, self._hall_closed, self._blocked, self._clock = set_angle, hall_closed, doorway_blocked, clock
        self._release, self._welcome = release, welcome
        self._closed_at = 0.0
        self.released = False  # servo signal off (door resting closed)
        # Opened for a car: the bay changing (car parked or left) closes it early. See parking_changed().
        self.waiting_for_car = False
        # When the open door closes by itself (None = it stays open). Published as a countdown for the dashboard.
        self.close_at: Optional[float] = None
        self.hold_reason: Optional[str] = None  # why it is open: "remote" | "face" | "car"
        self._open_reason: Optional[str] = None  # what the current opening is for (applied when it is open)
        self._lock = threading.RLock()
        self.state = UNKNOWN
        self.angle: Optional[float] = None  # last commanded servo angle
        self.command_id: Optional[str] = None  # the command the current/last motion belongs to
        self._target: Optional[float] = None
        self._started = 0.0
        self._last_step = 0.0
        self._opened_at = 0.0
        self._homing = False  # start-up close: the flap already hangs closed, we only confirm it
        self._auto = False  # the current close was started by the gateway (timer / car), not the dashboard
        self._resume_reason: Optional[str] = None
        self._acks: List[Ack] = []
        self._events: List[Event] = []

    # ---- inputs

    def home(self) -> None:
        """At start the real position is unknown: drive (slowly) to closed and let the hall sensor confirm."""
        with self._lock:
            self.angle = self.cfg.open_angle if self.cfg.driver == "sim" else self.cfg.closed_angle
            if self.cfg.driver != "sim":
                self._set_angle(self.angle)  # gravity already holds the flap closed; this just takes the servo
            self._begin(CLOSING, None, homing=True)

    def request(self, command_id: str, action: str) -> Tuple[str, Optional[str]]:
        """Remote command after CommandGuard. Returns the first ack (status, reason)."""
        with self._lock:
            if not self.cfg.enabled:
                return "rejected", "actuator_disabled_no_wiring_or_feedback"
            if action == "stop":
                self._supersede(command_id)
                self.command_id = command_id
                self._stop("stopped from the dashboard")
                return "completed", None
            if self.state in (FAULT, UNKNOWN):
                return "rejected", "fault_or_unknown_requires_local_inspection"
            if action == "close" and self.cfg.remote_camera_check and self._blocked(self.state in (OPENING, CLOSING)):
                return "rejected", "doorway_blocked"
            if action == "open" and self.state == OPEN:
                self.command_id = command_id
                self._hold_open("remote")  # pressing Open again restarts the hold time
                self._acks.append((command_id, "completed", None))  # already there
                return "accepted", None
            if action == "close" and self.state == CLOSED:
                self.command_id = command_id
                self._acks.append((command_id, "completed", None))
                return "accepted", None
            self._supersede(command_id)
            self._begin(OPENING if action == "open" else CLOSING, command_id, reason="remote")
            return "accepted", None

    def face_recognized(self, name: str) -> bool:
        """Enrolled face at the entrance: open (M4 closed loop). Returns True if the door will open."""
        with self._lock:
            if not self.cfg.enabled or self.state in (FAULT, UNKNOWN, OPENING):
                return False
            if self.state == OPEN:
                # Keep it open at least auto_close_s longer (never shortens a longer remote hold).
                if self.close_at is not None and self.cfg.auto_close_s > 0:
                    self.close_at = max(self.close_at, self._clock() + self.cfg.auto_close_s)
                return False
            self._supersede(None)
            self._begin(OPENING, None, reason="face")
            self._events.append(("DOOR_OPENING", f"opening for {name}"))
            return True

    def parking_changed(self, occupied: bool) -> None:
        """Bay sensor: a car has parked (True) or left (False). Ends the wait and starts a short close timer."""
        with self._lock:
            if not self.waiting_for_car:
                return
            self.waiting_for_car = False
            self._events.append(("DOOR_CAR_DETECTED",
                                 f"car {'parked' if occupied else 'left'}: closing in {self.cfg.close_after_car_s:.0f} s"))
            if self.state == OPEN:
                self.close_at, self.hold_reason = self._clock() + self.cfg.close_after_car_s, "car"

    def seconds_to_close(self) -> Optional[float]:
        """Countdown to the automatic close while the door is open (0 = waiting for the doorway to clear)."""
        with self._lock:
            if self.state != OPEN or self.close_at is None:
                return None
            return max(0.0, self.close_at - self._clock())

    def _hold_open(self, reason: str) -> None:
        """The door has just opened (or Open was pressed again): set when it closes by itself."""
        now = self._clock()
        self.hold_reason = reason
        if reason == "remote":
            self.close_at = now + self.cfg.remote_hold_s
        else:  # face (or the start-up welcome)
            self.close_at = now + self.cfg.auto_close_s if self.cfg.auto_close_s > 0 else None
        wait = self.cfg.hold_until_car == "always" or (self.cfg.hold_until_car == "remote" and reason == "remote")
        if wait:
            if reason != "remote":  # waiting for a car: keep it open as long as a remote open would
                self.close_at = now + self.cfg.remote_hold_s
            if not self.waiting_for_car:
                self.waiting_for_car = True
                self._events.append(("DOOR_WAITING_FOR_CAR",
                                     f"stays open until a car parks or leaves (at most {self.cfg.remote_hold_s:.0f} s)"))

    # ---- the control loop

    def tick(self) -> None:
        with self._lock:
            now = self._clock()
            if self.state == OPEN and self.close_at is not None and now >= self.close_at:
                if self._blocked(False):
                    self.close_at = now + 2.0  # someone is there: check again in 2 s
                else:
                    reason = self.hold_reason
                    self._begin(CLOSING, None, auto=True)
                    self._events.append(("DOOR_AUTO_CLOSE", "closing after the car" if reason == "car"
                                         else "closing after the hold time" if reason == "remote"
                                         else "closing after the open time"))
            if self.state == CLOSED:
                # Resting closed: gravity holds the flap, so switch the servo signal off (no jitter, no hum).
                if not self.released and now - self._closed_at >= 0.5:
                    self._release()
                    self.released = True
                # An enrolled person is (still) in front of the door: open for them. Covers someone who
                # stays in view while the door closes, not only the first sighting of a visit.
                name = self._welcome() if now - self._closed_at >= 2.0 else None
                if name:
                    self._begin(OPENING, None, reason="face")
                    self._events.append(("DOOR_OPENING", f"opening for {name}"))
                    return
            if self.state == OPEN and self.cfg.release_when_open and not self.released and now - self._opened_at >= 0.5:
                self._release()  # flap rests open by itself (e.g. against a stop): no signal = no jitter
                self.released = True
            if self.state not in (OPENING, CLOSING):
                return
            # Reverse an automatic close (or, with DOOR_REMOTE_CAMERA_CHECK=1, any close) if a face appears.
            # True: ignore the door's own movement in the picture.
            if self.state == CLOSING and not self._homing and (self._auto or self.cfg.remote_camera_check) \
                    and self._blocked(True):
                cid = self.command_id
                self._fail_pending("doorway_blocked")
                self._begin(OPENING, None, reason=self._resume_reason or "face")  # reverse, like a garage door
                self.command_id = cid
                self._events.append(("DOOR_REVERSED", "doorway blocked while closing: opening again"))
                return
            if now - self._started > contract.MOVEMENT_TIMEOUT_MS / 1000:
                self._fault("movement_timeout")
                return
            self._step(now)
            if self.angle == self._target:
                if self.state == OPENING:
                    self.state, self._opened_at, self.released = OPEN, now, False
                    self._hold_open(self._open_reason or "face")
                    self._finish("DOOR_OPEN", "open (servo at open angle)")
                else:
                    # Closed = servo at the closed angle. The hall sensor only says how well it is shut.
                    hall = self._hall_closed()
                    self.state, self._closed_at, self.released = CLOSED, now, False
                    self._finish("DOOR_CLOSED", "closed, shut tight (hall sensor sees the magnet)" if hall is True
                                 else "closed (servo angle; no hall sensor)" if hall is None
                                 else "closed (servo angle)")
                    if hall is False:
                        self._events.append(("DOOR_NOT_SHUT", "closed by the servo but the hall sensor sees no "
                                             "magnet: check that nothing blocks the flap"))

    # ---- outputs

    def door_closed(self) -> Optional[bool]:
        return self._hall_closed()

    def take_acks(self) -> List[Ack]:
        with self._lock:
            out, self._acks = self._acks, []
            return out

    def take_events(self) -> List[Event]:
        with self._lock:
            out, self._events = self._events, []
            return out

    # ---- internals

    def _begin(self, state: str, command_id: Optional[str], homing: bool = False, auto: bool = False,
               reason: Optional[str] = None) -> None:
        """auto: a close started by the gateway itself (timer, car), which the camera check applies to.
        reason: what an opening is for ("remote" | "face"), which sets how long it then stays open."""
        if state == CLOSING:
            self._resume_reason = self.hold_reason  # if this close reverses, reopen with the same hold
            self.waiting_for_car = False  # closing (by command or timer) ends any wait
        else:
            self._open_reason = reason
        self.close_at = self.hold_reason = None
        self.state = state
        self.command_id = command_id
        self._homing = homing
        self._auto = auto
        self._target = self.cfg.open_angle if state == OPENING else self.cfg.closed_angle
        self._started = self._last_step = self._clock()
        if homing:
            self._events.append(("DOOR_HOMING", "closing to a known position at start"))

    def _step(self, now: float) -> None:
        """Move the servo toward the target at full-sweep-per-travel_s speed."""
        span = abs(self.cfg.open_angle - self.cfg.closed_angle) or 1.0
        max_move = span * (now - self._last_step) / self.cfg.travel_s
        self._last_step = now
        cur = self.angle if self.angle is not None else self._target
        delta = self._target - cur
        new = self._target if abs(delta) <= max_move else cur + max_move * (1 if delta > 0 else -1)
        if new != self.angle or self.released:
            self.angle = new
            self._set_angle(new)  # also switches the signal back on after a release
            self.released = False

    def _finish(self, event: str, message: str) -> None:
        if self.command_id:
            self._acks.append((self.command_id, "completed", None))
        self._events.append((event, message))

    def _fail_pending(self, reason: str) -> None:
        if self.command_id:
            self._acks.append((self.command_id, "rejected", reason))
            self.command_id = None

    def _supersede(self, new_id: Optional[str]) -> None:
        if self.state in (OPENING, CLOSING) and self.command_id and self.command_id != new_id:
            self._acks.append((self.command_id, "rejected", "superseded_by_command"))

    def _stop(self, why: str) -> None:
        self.close_at = self.hold_reason = None  # a stopped door never moves again by itself
        self.waiting_for_car = False
        if self.state in (OPENING, CLOSING):
            self.state = STOPPED
            self._events.append(("DOOR_STOPPED", why))
        if self.state == STOPPED and self.angle == self.cfg.closed_angle:
            self.state = CLOSED

    def _fault(self, reason: str) -> None:
        log.error("door FAULT: %s", reason)
        self._fail_pending(reason)
        self.state = FAULT
        self._events.append(("DOOR_FAULT", reason))


# ---------------------------------------------------------------- hardware


class PwmNotRouted(RuntimeError):
    """Hardware PWM is running but the pin is not connected to it."""


class HardwarePwmServo:
    """Pi 5 hardware PWM through sysfs (no jitter). Needs in /boot/firmware/config.txt:
        dtoverlay=pwm,pin=18,func=2
    and a reboot. GPIO18 is channel 2 of the RP1 PWM chip (the pwmchip with 4 channels)."""

    CHANNEL_FOR_PIN = {12: 0, 13: 1, 18: 2, 19: 3}

    def __init__(self, pin: int, min_us: int, max_us: int) -> None:
        if pin not in self.CHANNEL_FOR_PIN:
            raise PwmNotRouted(f"GPIO{pin} has no hardware PWM on the Pi 5 (use 12, 13, 18 or 19)")
        chips = [c for c in sorted(glob.glob("/sys/class/pwm/pwmchip*"))
                 if open(os.path.join(c, "npwm")).read().strip() == "4"]
        # The Pi 5 has two 4-channel RP1 PWM blocks; GPIO12/13/18/19 are on PWM0 at 0x1f00098000
        # (the other one drives the fan). Prefer it by its device path.
        chips.sort(key=lambda c: "98000.pwm" not in os.path.realpath(c))
        if not chips:
            raise PwmNotRouted("no hardware PWM chip found (add 'dtoverlay=pwm,pin=18,func=2' to "
                               "/boot/firmware/config.txt and reboot)")
        self.path = os.path.join(chips[0], f"pwm{self.CHANNEL_FOR_PIN[pin]}")
        if not os.path.exists(self.path):
            self._write(os.path.join(chips[0], "export"), self.CHANNEL_FOR_PIN[pin])
            for _ in range(50):  # udev needs a moment to set permissions on the new files
                if os.access(os.path.join(self.path, "enable"), os.W_OK):
                    break
                time.sleep(0.02)
        self.min_us, self.max_us = min_us, max_us
        self._write(os.path.join(self.path, "period"), 20_000_000)  # 50 Hz
        self._route_pin(pin)
        log.info("servo: hardware PWM %s", self.path)

    @staticmethod
    def _route_pin(pin: int) -> None:
        """Make sure the pin is switched to its PWM function (Pi 5: GPIO18/19 = a3, GPIO12/13 = a0).
        Without this the PWM runs but the pin stays a plain input and the servo never moves, so this
        raises PwmNotRouted and the caller falls back to software PWM."""
        import subprocess

        func = "a3" if pin in (18, 19) else "a0"
        try:
            subprocess.run(["pinctrl", "set", str(pin), func], capture_output=True, timeout=5)
            state = subprocess.run(["pinctrl", "get", str(pin)], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError) as e:
            raise PwmNotRouted(f"could not check GPIO{pin}: {e}")
        if "PWM" not in state:
            raise PwmNotRouted(f"GPIO{pin} is not in PWM mode ({state.strip()}); the overlay "
                               f"'dtoverlay=pwm,pin=18,func=2' in /boot/firmware/config.txt fixes this after a reboot")

    @staticmethod
    def _write(path: str, value: int) -> None:
        with open(path, "w") as f:
            f.write(str(value))

    def set_angle(self, angle: float) -> None:
        pulse_us = self.min_us + (self.max_us - self.min_us) * angle / 180.0
        self._write(os.path.join(self.path, "duty_cycle"), int(pulse_us * 1000))
        self._write(os.path.join(self.path, "enable"), 1)

    def close(self) -> None:
        try:
            self._write(os.path.join(self.path, "enable"), 0)  # servo goes limp: gravity closes the flap
        except OSError:
            pass


class GpiozeroServo:
    """Software PWM fallback (works without the overlay, but may jitter)."""

    def __init__(self, pin: int, min_us: int, max_us: int) -> None:
        from gpiozero import AngularServo

        self.servo = AngularServo(pin, min_angle=0, max_angle=180,
                                  min_pulse_width=min_us / 1e6, max_pulse_width=max_us / 1e6)
        log.warning("servo: gpiozero software PWM on GPIO%d (may jitter; hardware PWM is better)", pin)

    def set_angle(self, angle: float) -> None:
        self.servo.angle = angle

    def close(self) -> None:
        self.servo.detach()


class HallSensor:
    """Hall sensor at the closed position: True = magnet there (flap shut tight). Read only, never commands.

    Most modules (A3144, KY-003) pull the output LOW when the magnet is there (open collector + the Pi's
    internal pull-up to 3.3 V): DOOR_HALL_ACTIVE=low. Modules that output HIGH: DOOR_HALL_ACTIVE=high.
    Each change is logged, so the right setting is easy to see: move the magnet and watch the terminal.
    """

    def __init__(self, pin: int, active_low: bool = True) -> None:
        from gpiozero import Button

        self.pin = pin
        # pull_up=True: pressed = LOW; pull_up=False: pull-down, pressed = HIGH (gpiozero picks active_state).
        self.input = Button(pin, pull_up=active_low, bounce_time=0.02)
        self.input.when_pressed = lambda: log.info("hall GPIO%d: magnet detected (door shut tight)", pin)
        self.input.when_released = lambda: log.info("hall GPIO%d: no magnet (door not shut)", pin)
        log.info("hall GPIO%d: %s right now", pin, "magnet detected" if self.input.is_pressed else "no magnet")

    def closed(self) -> Optional[bool]:
        return bool(self.input.is_pressed)


class SimDoor:
    """No hardware: a pretend servo and a hall sensor that reads closed at the closed angle (dashboard tests)."""

    def __init__(self, cfg: DoorConfig) -> None:
        self.cfg, self.angle = cfg, cfg.open_angle

    def set_angle(self, angle: float) -> None:
        self.angle = angle

    def closed(self) -> Optional[bool]:
        return self.angle == self.cfg.closed_angle

    def close(self) -> None:
        pass


def make_servo(cfg: DoorConfig):
    """The servo driver for cfg.driver. 'hardware' falls back to software PWM (gpiozero) when the pin
    is not routed to the PWM block, the case where the signal is generated but never reaches the servo."""
    if cfg.driver == "hardware":
        try:
            return HardwarePwmServo(cfg.servo_pin, cfg.min_pulse_us, cfg.max_pulse_us)
        except PwmNotRouted as e:
            log.warning("hardware PWM not usable: %s. Using software PWM (gpiozero) instead.", e)
    return GpiozeroServo(cfg.servo_pin, cfg.min_pulse_us, cfg.max_pulse_us)


class DoorService:
    """Builds the driver, runs tick() every 20 ms on its own thread, and forwards acks/events."""

    def __init__(self, cfg: DoorConfig, doorway_blocked: Callable[[bool], bool],
                 on_ack: Callable[[str, str, Optional[str]], None] = lambda *a: None,
                 on_event: Callable[[str, str], None] = lambda *a: None,
                 welcome: Callable[[], Optional[str]] = lambda: None) -> None:
        self.cfg, self.on_ack, self.on_event = cfg, on_ack, on_event
        self.servo = None
        hall: Callable[[], Optional[bool]] = lambda: None
        if cfg.driver == "sim":
            sim = SimDoor(cfg)
            self.servo, hall = sim, sim.closed
        elif cfg.enabled:
            self.servo = make_servo(cfg)
            if cfg.hall_pin is not None:
                hall = HallSensor(cfg.hall_pin, cfg.hall_active_low).closed
            else:
                log.warning("no hall sensor (DOOR_HALL_PIN=none): can't tell whether the door is shut tight")
        self.door = DoorController(cfg, self.servo.set_angle if self.servo else (lambda a: None), hall,
                                   doorway_blocked, release=self.servo.close if self.servo else (lambda: None),
                                   welcome=welcome)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="door", daemon=True)

    def start(self) -> "DoorService":
        if self.cfg.enabled:
            log.info("door: %s servo on GPIO%d, hall on %s, %.0f..%.0f deg, %.1f s travel, auto-close %.0f s",
                     self.cfg.driver, self.cfg.servo_pin,
                     f"GPIO{self.cfg.hall_pin}" if self.cfg.hall_pin is not None else "none",
                     self.cfg.closed_angle, self.cfg.open_angle, self.cfg.travel_s, self.cfg.auto_close_s)
            self.door.home()
            self._thread.start()
        else:
            log.info("door: disabled (DOOR_SERVO_DRIVER=none): remote motion commands are rejected")
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=2)
        if self.servo:
            self.servo.close()

    def _loop(self) -> None:
        while not self._stop.wait(0.02):
            try:
                self.door.tick()
            except Exception:  # a bad sensor read must not kill the safety loop
                log.exception("door tick failed")
            for cid, status, reason in self.door.take_acks():
                self.on_ack(cid, status, reason)
            for type_, message in self.door.take_events():
                log.info("door event %s: %s", type_, message)
                self.on_event(type_, message)
