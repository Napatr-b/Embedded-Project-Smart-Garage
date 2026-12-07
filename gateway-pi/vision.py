"""Webcam Face Recognition for the entrance (rubric M4): YuNet detection + SFace embedding, on the Pi CPU.

Two threads, so a slow recognition pass never blocks the node link or the door:
- camera thread: keeps only the newest frame (no backlog when processing is slower than the camera)
- vision thread: detects faces on a small copy, recognises the largest face, and feeds VisitDecider

VisitDecider turns per-frame results into one decision per visit: RECOGNIZED when 3 of the last 5 frames
with a face match the same enrolled person, UNKNOWN when 5 face frames over at least 2 s give no such match
(and a later match in the same visit corrects it). Single frames are noisy (docs/test-plan.md: ~80 % of
the enrolled member's frames pass the 0.37 threshold), voting is not.
"""

from __future__ import annotations

import glob
import logging
import os
import threading
import time
from collections import Counter, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Deque, Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

log = logging.getLogger("vision")

HERE = Path(__file__).resolve().parent
DET_MODEL = HERE / "models" / "face_detection_yunet_2023mar.onnx"
REC_MODEL = HERE / "models" / "face_recognition_sface_2021dec.onnx"
FACES_DIR = HERE / "faces"

FRAME_W, FRAME_H = 1280, 720
DETECT_W, DETECT_H = 320, 180  # detection on a small copy: same settings as the bench tests
SCALE = FRAME_W / DETECT_W

FrameResult = Optional[Tuple[Optional[str], float]]  # None = no face; else (enrolled name or None, best score)
Decision = Tuple[str, Optional[str], float]  # ("RECOGNIZED" | "UNKNOWN", name, best score)


@dataclass(frozen=True)
class VisionConfig:
    threshold: float = 0.37  # chosen in docs/test-plan.md (29 Nov bench results)
    motion_threshold: float = 6.0  # mean pixel change (0-255) on a small grey frame that counts as movement
    blocked_hold_s: float = 2.0  # the doorway stays "blocked" this long after the last face or movement
    window: int = 5
    need: int = 3
    absent_s: float = 3.0  # no face for this long = the visit is over
    unknown_after_s: float = 3.0  # a face must be unmatched this long before it is reported as a stranger
    camera: int = 0

    @staticmethod
    def from_env(env: Dict[str, str]) -> "VisionConfig":
        cfg = VisionConfig(
            threshold=float(env.get("VISION_THRESHOLD", "0.37")),
            motion_threshold=float(env.get("VISION_MOTION_THRESHOLD", "6")),
            # Timing knobs (lower = snappier for bench tests; keep the defaults for the demo)
            absent_s=float(env.get("VISION_ABSENT_S", "3")),
            unknown_after_s=float(env.get("VISION_UNKNOWN_AFTER_S", "3")),
            blocked_hold_s=float(env.get("VISION_BLOCKED_HOLD_S", "2")),
            window=int(env.get("VISION_WINDOW", "5")),
            need=int(env.get("VISION_NEED", "3")),
            camera=int(env.get("VISION_CAMERA", "0")),
        )
        if not 1 <= cfg.need <= cfg.window:
            raise SystemExit("VISION_NEED must be between 1 and VISION_WINDOW")
        return cfg


class VisitDecider:
    """One decision per visit from noisy per-frame results. Pure logic (no camera), so it is unit-tested.

    A person walking up is often not recognised in the first frames (far away, turned, blurred). So:
    - UNKNOWN needs `window` face frames without a match AND at least `unknown_after_s` seconds of continuous
      unmatched presence. Any known match in the visit suppresses UNKNOWN, preventing a temporarily missed
      recognition from notifying as a stranger.
    - After UNKNOWN the decider keeps watching. If the same visit then reaches `need` matches, it returns
      RECOGNIZED once more with `late = True`: the gateway opens the door and replaces the UNKNOWN event, so
      the dashboard never shows "unknown visitor" for someone the door let in.
    """

    def __init__(self, window: int = 5, need: int = 3, absent_s: float = 3.0, unknown_after_s: float = 0.0) -> None:
        self.window, self.need, self.absent_s, self.unknown_after_s = window, need, absent_s, unknown_after_s
        self._frames: Deque[Tuple[Optional[str], float]] = deque(maxlen=window)
        self._last_face = -1e9
        self._visit_start = 0.0
        self._unknown_since: Optional[float] = None
        self._known_seen = False
        self.decided: Optional[str] = None  # None | "UNKNOWN" | "RECOGNIZED" for the current visit
        self.late = False  # the last decision corrects an UNKNOWN of the same visit

    def update(self, now: float, result: FrameResult) -> Optional[Decision]:
        if result is None:
            if now - self._last_face > self.absent_s:
                self._frames.clear()
                self.decided = None  # visit over: the next face starts a new one
                self._unknown_since = None
                self._known_seen = False
            else:
                # UNKNOWN requires continuous face presence, not stale frames
                # separated by a period where no face was visible.
                self._unknown_since = None
            return None
        if not self._frames and self.decided is None:
            self._visit_start = now
        self._last_face = now
        if self.decided == "RECOGNIZED":
            return None
        self._frames.append(result)
        names = Counter(name for name, _ in self._frames if name is not None)
        if result[0] is not None:
            self._known_seen = True
        elif self._unknown_since is None:
            self._unknown_since = now
        if names:
            name, count = names.most_common(1)[0]
            if count >= self.need:
                self.late = self.decided == "UNKNOWN"
                self.decided = "RECOGNIZED"
                return "RECOGNIZED", name, max(s for n, s in self._frames if n == name)
        if (self.decided is None and not self._known_seen
                and len(self._frames) == self.window
                and self._unknown_since is not None
                and now - self._unknown_since >= self.unknown_after_s):
            self.late = False
            self.decided = "UNKNOWN"
            return "UNKNOWN", None, max(s for _, s in self._frames)
        return None


def load_faces(faces_dir: Path) -> Dict[str, np.ndarray]:
    """name -> (k, 128) matrix of normalised embeddings. Old files hold one averaged row; new ones every sample."""
    known = {}
    for p in glob.glob(str(faces_dir / "*.npy")):
        m = np.load(p).astype(np.float32).reshape(-1, 128)
        known[os.path.basename(p)[:-4]] = m / np.linalg.norm(m, axis=1, keepdims=True)
    return known


class FaceRecognizer:
    """YuNet + SFace with the enrolled embeddings from gateway-pi/faces/*.npy (made by enroll.py or the dashboard)."""

    def __init__(self, threshold: float, faces_dir: Path = FACES_DIR) -> None:
        for model in (DET_MODEL, REC_MODEL):
            if not model.exists():
                raise SystemExit(f"Missing {model}: see gateway-pi/README.md for the download commands")
        self.threshold = threshold
        self.detector = cv2.FaceDetectorYN.create(str(DET_MODEL), "", (DETECT_W, DETECT_H), score_threshold=0.8)
        self.recognizer = cv2.FaceRecognizerSF.create(str(REC_MODEL), "")
        self.faces_dir = faces_dir
        self.known: Dict[str, np.ndarray] = load_faces(faces_dir)
        if not self.known:
            log.warning("nobody enrolled in %s: every face will be UNKNOWN (run enroll.py)", faces_dir)
        else:
            log.info("enrolled: %s", ", ".join(sorted(self.known)))

    def process(self, frame: np.ndarray) -> Tuple[FrameResult, List[Tuple[float, float, float, float]]]:
        """Returns (result for the largest face, all face boxes in full-frame pixels)."""
        _, faces = self.detector.detect(cv2.resize(frame, (DETECT_W, DETECT_H)))
        if faces is None or len(faces) == 0:
            return None, []
        faces = faces.copy()
        faces[:, :14] *= SCALE  # box + 5 landmarks back to full-frame coordinates
        boxes = [tuple(map(float, f[:4])) for f in faces]
        largest = max(faces, key=lambda f: f[2] * f[3])  # the person closest to the door
        feat = self.recognizer.feature(self.recognizer.alignCrop(frame, largest)).flatten()
        feat /= np.linalg.norm(feat)
        name, score = self.match(feat)
        return ((name if name and score >= self.threshold else None), score), boxes

    def match(self, feat: np.ndarray) -> Tuple[Optional[str], float]:
        """Best enrolled person for a normalised embedding: the highest similarity to any of their samples."""
        known = self.known  # one read: enroll/remove replace the dict, never edit it in place
        if not known:
            return None, 0.0
        return max(((n, float(np.max(m @ feat))) for n, m in known.items()), key=lambda x: x[1])

    def analyze(self, frame: np.ndarray) -> List["FaceInfo"]:
        """Every face with size, confidence and head pose; embedding + sharpness only when exactly one face
        is in view (enrollment needs one person, and this keeps it fast)."""
        from enrollment import FaceInfo, yaw_from_landmarks

        _, faces = self.detector.detect(cv2.resize(frame, (DETECT_W, DETECT_H)))
        if faces is None or len(faces) == 0:
            return []
        faces = faces.copy()
        faces[:, :14] *= SCALE
        infos = [FaceInfo(width=float(f[2]), score=float(f[14]), yaw=yaw_from_landmarks(f)) for f in faces]
        if len(infos) == 1:
            crop = self.recognizer.alignCrop(frame, faces[0])
            infos[0].sharpness = float(cv2.Laplacian(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())
            feat = self.recognizer.feature(crop).flatten()
            infos[0].feature = feat / np.linalg.norm(feat)
        return infos

    def add(self, name: str, samples: np.ndarray) -> None:
        self.faces_dir.mkdir(parents=True, exist_ok=True)
        np.save(self.faces_dir / f"{name}.npy", samples.astype(np.float32))
        known = dict(self.known)
        known[name] = samples / np.linalg.norm(samples, axis=1, keepdims=True)
        self.known = known

    def remove(self, name: str) -> bool:
        path = self.faces_dir / f"{name}.npy"
        existed = path.exists() or name in self.known
        if path.exists():
            path.unlink()
        self.known = {k: v for k, v in self.known.items() if k != name}
        return existed


class Camera:
    """Reads the webcam on its own thread and keeps only the newest frame."""

    def __init__(self, index: int = 0) -> None:
        self.index = index
        self._open()
        if not self.cap.isOpened():
            raise SystemExit(f"Could not open /dev/video{index}")
        self._lock = threading.Lock()
        self._frame: Optional[np.ndarray] = None
        self._seq = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="camera", daemon=True)

    def start(self) -> "Camera":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2)
        self.cap.release()

    def _open(self) -> None:
        self.cap = cv2.VideoCapture(self.index, cv2.CAP_V4L2)
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, FRAME_W)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, FRAME_H)

    def _loop(self) -> None:
        failures = 0
        while not self._stop.is_set():
            try:
                ok, frame = self.cap.read()
            except cv2.error:  # a corrupt MJPG frame can make OpenCV raise instead of returning False
                ok, frame = False, None
            if not ok or frame is None:  # corrupt frame, or the webcam was unplugged
                failures += 1
                if failures % 50 == 1:
                    log.warning("camera read failed (%d in a row)", failures)
                if failures % 100 == 0:  # ~2 s of failures: reopen the camera (e.g. after a USB hiccup)
                    log.warning("reopening the camera")
                    self.cap.release()
                    time.sleep(0.5)
                    self._open()
                time.sleep(0.02)
                continue
            failures = 0
            with self._lock:
                self._frame, self._seq = frame, self._seq + 1

    def latest(self, after_seq: int) -> Tuple[Optional[np.ndarray], int]:
        """Returns a frame newer than after_seq, or (None, after_seq) if there is none yet."""
        with self._lock:
            if self._seq == after_seq:
                return None, after_seq
            return self._frame, self._seq


DecisionHandler = Callable[[Decision, np.ndarray, Sequence[Tuple[float, float, float, float]]], None]


class DoorwayWatch:
    """Is anyone in the doorway? Any face, or movement between frames, keeps it "blocked" for a short hold
    time. This is the closing interlock (design review issue 1): a person with their back turned, a hand or
    the car have no face but still move. Pure logic on small grey frames, unit-tested."""

    def __init__(self, motion_threshold: float, hold_s: float) -> None:
        self.motion_threshold, self.hold_s = motion_threshold, hold_s
        self._prev: Optional[np.ndarray] = None
        self.last_seen = -1e9  # last face or movement
        self.last_face = -1e9
        self.last_frame = -1e9

    def update(self, now: float, frame: np.ndarray, face: bool) -> float:
        small = cv2.GaussianBlur(cv2.cvtColor(cv2.resize(frame, (80, 45)), cv2.COLOR_BGR2GRAY), (5, 5), 0)
        motion = 0.0 if self._prev is None else float(cv2.absdiff(small, self._prev).mean())
        self._prev = small
        self.last_frame = now
        if face:
            self.last_face = now
        if face or motion >= self.motion_threshold:
            self.last_seen = now
        return motion

    def blocked(self, now: float, faces_only: bool = False) -> bool:
        """faces_only: while the door itself is moving it may be in the picture, so its own movement must
        not count; only faces do. No recent frame (camera stalled) is always blocked: if we cannot see,
        we do not close."""
        seen = self.last_face if faces_only else self.last_seen
        return now - seen < self.hold_s or now - self.last_frame > self.hold_s


class Vision:
    """Vision thread: camera frames -> FaceRecognizer -> VisitDecider -> on_decision(decision, frame, boxes)."""

    def __init__(self, cfg: VisionConfig, on_decision: DecisionHandler) -> None:
        self.cfg = cfg
        self.on_decision = on_decision
        self.recognizer = FaceRecognizer(cfg.threshold)
        self.decider = VisitDecider(cfg.window, cfg.need, cfg.absent_s, cfg.unknown_after_s)
        self.doorway = DoorwayWatch(cfg.motion_threshold, cfg.blocked_hold_s)
        self.camera = Camera(cfg.camera)
        self.frames = 0
        self._last_match: Tuple[Optional[str], float] = (None, -1e9)  # latest enrolled face seen, and when
        self._enroller = None  # set while someone is being enrolled: recognition (and door opening) pauses
        self._enroll_done: Optional[Callable[[bool, str], None]] = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="vision", daemon=True)

    def start(self) -> "Vision":
        self.camera.start()
        self._thread.start()
        log.info("watching the entrance (threshold %.2f, %d of %d frames to decide)",
                 self.cfg.threshold, self.cfg.need, self.cfg.window)
        return self

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2)
        self.camera.stop()

    def enrolled(self) -> List[str]:
        return sorted(self.recognizer.known)

    def start_enrollment(self, name: str, on_progress, on_done: Callable[[bool, str], None]) -> Optional[str]:
        """Start a guided enrollment with the running camera. Returns an error reason, or None if started."""
        from enrollment import Enroller, valid_name

        if not valid_name(name):
            return "invalid_name"
        if self._enroller is not None:
            return "enrollment_already_running"
        self._enroll_done = on_done
        self._enroller = Enroller(name, on_progress)
        log.info("enrollment of %s started", name)
        return None

    def cancel_enrollment(self) -> None:
        self._enroller = None

    def remove_person(self, name: str) -> bool:
        return self.recognizer.remove(name)

    def _enroll_step(self, now: float, frame: np.ndarray) -> None:
        enroller = self._enroller
        result = enroller.feed(now, self.recognizer.analyze(frame))
        if result is None:
            return
        self._enroller, done = None, self._enroll_done
        if result == "failed":
            log.warning("enrollment of %s failed: %s", enroller.name, enroller.error)
            done(False, enroller.error)
            return
        samples = enroller.matrix()
        # Warn (do not refuse) if this face already matches someone else: a mix-up is likely.
        other, score = self.recognizer.match(samples.mean(axis=0) / np.linalg.norm(samples.mean(axis=0)))
        self.recognizer.add(enroller.name, samples)
        note = f" (looks like {other}, score {score:.2f}: check it is a different person)" \
            if other and other != enroller.name and score >= self.cfg.threshold else ""
        log.info("enrolled %s with %d photos%s", enroller.name, len(samples), note)
        done(True, f"{enroller.name} enrolled with {len(samples)} photos{note}")

    def recognized_in_view(self, within_s: float = 1.0) -> Optional[str]:
        """Name of an enrolled person seen in the last `within_s` seconds, else None."""
        name, when = self._last_match
        return name if time.monotonic() - when <= within_s else None

    def doorway_blocked(self, door_moving: bool = False) -> bool:
        return self.doorway.blocked(time.monotonic(), faces_only=door_moving)

    def _loop(self) -> None:
        seq = 0
        while not self._stop.is_set():
            frame, seq = self.camera.latest(seq)
            if frame is None:
                time.sleep(0.005)
                continue
            self.frames += 1
            now = time.monotonic()
            if self._enroller is not None:
                try:
                    self._enroll_step(now, frame)
                    self.doorway.update(now, frame, True)  # someone is standing at the camera
                except cv2.error:
                    log.exception("enrollment failed on one frame, skipping it")
                continue
            try:
                result, boxes = self.recognizer.process(frame)
                self.doorway.update(now, frame, result is not None)
            except cv2.error:  # one bad frame must not stop Face Recognition for the rest of the run
                log.exception("vision failed on one frame, skipping it")
                continue
            if result is not None and result[0] is not None:
                self._last_match = (result[0], now)
            decision = self.decider.update(now, result)
            if decision:
                try:
                    self.on_decision(decision, frame, boxes)
                except Exception:  # a failing handler must not stop face recognition
                    log.exception("decision handler failed")
