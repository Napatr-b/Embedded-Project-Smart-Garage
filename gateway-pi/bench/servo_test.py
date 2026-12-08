"""Manual servo test, without the gateway, Face Recognition or any safety rule in between.

Stop gateway.py first (only one program can drive the servo). Uses DOOR_* settings from gateway-pi/.env.

    python3 gateway-pi/bench/servo_test.py            # interactive
    python3 gateway-pi/bench/servo_test.py sweep      # 0 -> 180 -> 0 once and exit

Commands: a number 0-180 (go to that angle), open, close, sweep, status, off, quit.
After each command it prints what the Pi is really doing: pin mode, PWM on/off and pulse width,
so you can tell a software problem (signal not sent) from a wiring/power problem (signal sent, no movement).
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))  # gateway modules

from cloud_api import DEFAULT_ENV, load_env
from door import DoorConfig, HardwarePwmServo, make_servo


def status(servo, cfg: DoorConfig) -> None:
    try:
        pin = subprocess.run(["pinctrl", "get", str(cfg.servo_pin)], capture_output=True, text=True,
                             timeout=5).stdout.strip()
    except OSError:
        pin = "(pinctrl not available)"
    print(f"  pin:  {pin}")
    if isinstance(servo, HardwarePwmServo):
        read = lambda name: open(os.path.join(servo.path, name)).read().strip()
        enabled, duty = read("enable"), int(read("duty_cycle"))
        print(f"  pwm:  {'ON' if enabled == '1' else 'OFF'}, pulse {duty / 1000:.0f} us, period {int(read('period')) / 1e6:.0f} ms")
        if "PWM" not in pin:
            print("  !! the pin is not in PWM mode: run  sudo pinctrl set 18 a3")
        elif enabled == "1":
            print("  -> the Pi IS sending a servo signal. If the servo does not move: check its power and the shared GND.")


def main() -> None:
    env = load_env(DEFAULT_ENV)
    driver = env.get("DOOR_SERVO_DRIVER", "none").strip().lower()
    cfg = DoorConfig.from_env({**env, "DOOR_SERVO_DRIVER": "hardware" if driver == "none" else driver})
    if cfg.driver == "sim":
        raise SystemExit("DOOR_SERVO_DRIVER=sim has no real servo: set hardware or gpiozero in .env")
    logging.basicConfig(level=logging.INFO, format="%(levelname).1s %(name)s: %(message)s")
    servo = make_servo(cfg)
    kind = "hardware PWM" if isinstance(servo, HardwarePwmServo) else "software PWM (gpiozero)"
    print(f"Servo on GPIO{cfg.servo_pin} ({kind}), closed={cfg.closed_angle:.0f} open={cfg.open_angle:.0f}. "
          "Make sure gateway.py is NOT running.")

    def go(angle: float) -> None:
        servo.set_angle(angle)
        print(f"-> {angle:.0f} deg")
        status(servo, cfg)

    def sweep() -> None:
        for a in list(range(0, 181, 10)) + list(range(170, -1, -10)):
            servo.set_angle(a)
            time.sleep(0.08)
        print("-> swept 0 -> 180 -> 0")
        status(servo, cfg)

    try:
        if sys.argv[1:] == ["sweep"]:
            sweep()
            return
        while True:
            cmd = input("servo> ").strip().lower()
            if cmd in ("q", "quit", "exit"):
                break
            if cmd == "open":
                go(cfg.open_angle)
            elif cmd == "close":
                go(cfg.closed_angle)
            elif cmd == "sweep":
                sweep()
            elif cmd == "status":
                status(servo, cfg)
            elif cmd == "off":
                servo.close()
                print("-> PWM off (servo limp)")
                status(servo, cfg)
            elif cmd.replace(".", "", 1).isdigit() and 0 <= float(cmd) <= 180:
                go(float(cmd))
            elif cmd:
                print("commands: 0-180, open, close, sweep, status, off, quit")
    except (KeyboardInterrupt, EOFError):
        print()
    finally:
        servo.close()


if __name__ == "__main__":
    main()
