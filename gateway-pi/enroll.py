"""Enroll a person from the command line with the guided steps in enrollment.py.

Stop gateway.py first (it holds the camera), or enroll from the dashboard instead while it runs.

    python3 gateway-pi/enroll.py <name>          # name: lowercase letters, digits, - or _
    python3 gateway-pi/enroll.py --remove <name>

The terminal tells the person what to do (look straight, turn one way, turn the other way), counts down
before each step, and only keeps sharp, single-face photos in the right pose. All samples are saved to
gateway-pi/faces/<name>.npy (git-ignored: face data never goes in the repo).
"""

from __future__ import annotations

import argparse
import time

from cloud_api import DEFAULT_ENV, load_env
from enrollment import Enroller, valid_name
from vision import Camera, FaceRecognizer, VisionConfig


def main() -> None:
    p = argparse.ArgumentParser(description="Enroll or remove a face")
    p.add_argument("name")
    p.add_argument("--remove", action="store_true")
    args = p.parse_args()
    if not valid_name(args.name):
        raise SystemExit("Name: 1-32 characters, lowercase letters, digits, - or _ (e.g. patr, thanamas)")

    cfg = VisionConfig.from_env(load_env(DEFAULT_ENV))
    recognizer = FaceRecognizer(cfg.threshold)
    if args.remove:
        print(f"{args.name}: {'removed' if recognizer.remove(args.name) else 'was not enrolled'}")
        return

    camera = Camera(cfg.camera).start()
    enroller = Enroller(args.name, lambda type_, message, info: print(f"[{type_}] {message}", flush=True))
    print(f"Enrolling '{args.name}'. Stand about 0.5-1 m from the camera, light in front of you. Ctrl+C to stop.")
    seq, result = 0, None
    try:
        while result is None:
            frame, seq = camera.latest(seq)
            if frame is None:
                time.sleep(0.01)
                continue
            result = enroller.feed(time.monotonic(), recognizer.analyze(frame))
    except KeyboardInterrupt:
        print("\nStopped, nothing saved.")
        return
    finally:
        camera.stop()
    if result == "failed":
        raise SystemExit(f"Enrollment failed: {enroller.error}. Try again with more light, closer to the camera.")
    samples = enroller.matrix()
    other, score = recognizer.match(samples.mean(axis=0) / ((samples.mean(axis=0) ** 2).sum() ** 0.5))
    recognizer.add(args.name, samples)
    print(f"Saved gateway-pi/faces/{args.name}.npy ({len(samples)} photos).")
    if other and other != args.name and score >= cfg.threshold:
        print(f"Note: this face also matches '{other}' (score {score:.2f}). Check it is a different person.")
    print("Restart gateway.py to use it (enrollments from the dashboard apply immediately).")


if __name__ == "__main__":
    main()
