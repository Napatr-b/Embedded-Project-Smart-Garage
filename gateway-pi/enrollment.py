"""Guided face enrollment: the person is told what to do, gets time to do it, and only good photos count.

Steps (with a short countdown before each, so there is time to move):
  1. look straight at the camera      (5 samples)
  2. turn your head a little one way  (4 samples)
  3. turn it a little the other way   (4 samples)

A sample only counts when: exactly one face is in view, it is big enough (close enough), the detector is
confident, the photo is sharp (not blurred by movement), and the head pose matches the step. Samples are
taken at least 0.3 s apart. Every sample is kept (not averaged), and recognition matches against the best
one, so a turned head later still matches a turned head now.

Used by the gateway (enrollment from the dashboard, camera shared with Face Recognition) and by enroll.py
(command line). Enroller is pure logic fed with FaceInfo, so it is unit-tested without a camera.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

import numpy as np

NAME_RE = re.compile(r"^[a-z0-9_-]{1,32}$")


def valid_name(name: object) -> bool:
    return isinstance(name, str) and bool(NAME_RE.match(name))


@dataclass
class FaceInfo:
    width: float  # face box width in the 1280x720 frame
    score: float  # detector confidence
    yaw: float  # (nose x - eye midpoint x) / eye distance: ~0 facing the camera, +/- turned
    sharpness: float = 0.0  # variance of the Laplacian of the aligned face (higher = sharper)
    feature: Optional[np.ndarray] = None  # normalised SFace embedding (only for a single face)


def yaw_from_landmarks(face: np.ndarray) -> float:
    """YuNet row: x, y, w, h, right eye (4,5), left eye (6,7), nose (8,9), mouth corners, score."""
    rx, lx, nose = face[4], face[6], face[8]
    eye_dist = abs(lx - rx) or 1.0
    return float((nose - (rx + lx) / 2) / eye_dist)


@dataclass(frozen=True)
class Step:
    key: str
    prompt_en: str
    prompt_th: str
    samples: int


STEPS: Tuple[Step, ...] = (
    Step("straight", "Look straight at the camera", "มองตรงที่กล้อง", 5),
    Step("side1", "Turn your head a little to one side", "หันหน้าไปด้านหนึ่งเล็กน้อย", 4),
    Step("side2", "Now turn a little to the other side", "หันหน้าไปอีกด้านเล็กน้อย", 4),
)


@dataclass
class EnrollConfig:
    pause_s: float = 2.5  # countdown before each step: time to get into position
    step_timeout_s: float = 25.0  # give up if a step gets no good samples for this long
    min_gap_s: float = 0.3  # spacing between samples, so they are not near-identical frames
    min_width: float = 100.0  # face width in pixels (720p): closer than about 1.5 m
    min_score: float = 0.9
    min_sharpness: float = 30.0
    straight_max_yaw: float = 0.15
    side_min_yaw: float = 0.10
    hint_every_s: float = 1.5


Progress = Callable[[str, str], None]  # (event type, message)


@dataclass
class Enroller:
    name: str
    on_progress: Progress = lambda type_, message: None
    cfg: EnrollConfig = field(default_factory=EnrollConfig)
    state: str = "starting"  # starting | countdown | collecting | done | failed
    samples: List[np.ndarray] = field(default_factory=list)
    step_index: int = 0
    _step_samples: int = 0
    _phase_started: float = 0.0
    _last_sample: float = -1e9
    _last_hint: float = -1e9
    _side_sign: int = 0  # sign of the yaw used for the first side step; the second must be opposite
    error: str = ""

    @property
    def total(self) -> int:
        return sum(s.samples for s in STEPS)

    def _say(self, type_: str, message: str) -> None:
        self.on_progress(type_, message)

    def _start_step(self, now: float) -> None:
        step = STEPS[self.step_index]
        self.state, self._phase_started, self._step_samples = "countdown", now, 0
        self._say("ENROLL_STEP", f"{self.step_index + 1}/{len(STEPS)} {step.prompt_th} ({step.prompt_en}) "
                                 f"- starts in {self.cfg.pause_s:.0f} s")

    def feed(self, now: float, faces: List[FaceInfo]) -> Optional[str]:
        """Feed one frame's faces. Returns 'done' or 'failed' once, else None."""
        if self.state in ("done", "failed"):
            return None
        if self.state == "starting":
            self._start_step(now)
            return None
        if self.state == "countdown":
            if now - self._phase_started >= self.cfg.pause_s:
                self.state, self._phase_started = "collecting", now
            return None
        # collecting
        if now - self._phase_started > self.cfg.step_timeout_s:
            self.state = "failed"
            self.error = f"no usable photo for step {self.step_index + 1} ({STEPS[self.step_index].prompt_en})"
            self._say("ENROLL_FAILED", self.error)
            return "failed"
        if now - self._last_sample < self.cfg.min_gap_s:
            return None
        problem = self._check(faces)
        if problem:
            if now - self._last_hint >= self.cfg.hint_every_s:
                self._last_hint = now
                self._say("ENROLL_HINT", problem)
            return None
        face = faces[0]
        if STEPS[self.step_index].key == "side1":
            self._side_sign = 1 if face.yaw > 0 else -1
        self.samples.append(face.feature)
        self._step_samples += 1
        self._last_sample = now
        self._phase_started = now  # the timeout counts from the last good sample
        self._say("ENROLL_PROGRESS", f"{len(self.samples)}/{self.total} photos")
        if self._step_samples >= STEPS[self.step_index].samples:
            self.step_index += 1
            if self.step_index == len(STEPS):
                self.state = "done"
                self._say("ENROLL_CAPTURED", f"{self.name}: {len(self.samples)} photos captured")
                return "done"
            self._start_step(now)
        return None

    def _check(self, faces: List[FaceInfo]) -> str:
        """Empty string if the frame is a good sample for the current step, else a hint for the person."""
        c = self.cfg
        if not faces:
            return "ไม่เห็นใบหน้า หันหน้าเข้ากล้อง (no face in view)"
        if len(faces) > 1:
            return "มีหลายคนในภาพ ให้เหลือคนเดียว (only one person, please)"
        f = faces[0]
        if f.width < c.min_width:
            return "เข้ามาใกล้กล้องอีกนิด (come a little closer)"
        if f.score < c.min_score:
            return "ใบหน้าไม่ชัด ให้แสงด้านหน้าพอ (face not clear: add light in front)"
        if f.feature is None:
            return "ใบหน้าไม่ชัด (face not clear)"
        if f.sharpness < c.min_sharpness:
            return "อยู่นิ่ง ๆ ภาพเบลอ (hold still, the photo is blurry)"
        key = STEPS[self.step_index].key
        if key == "straight" and abs(f.yaw) > c.straight_max_yaw:
            return "มองตรงที่กล้อง (look straight at the camera)"
        if key == "side1" and abs(f.yaw) < c.side_min_yaw:
            return "หันหน้าไปด้านข้างอีกนิด (turn your head a bit more)"
        if key == "side2":
            if abs(f.yaw) < c.side_min_yaw:
                return "หันหน้าไปด้านข้างอีกนิด (turn your head a bit more)"
            if (1 if f.yaw > 0 else -1) == self._side_sign:
                return "หันไปอีกด้าน (turn to the other side)"
        return ""

    def matrix(self) -> np.ndarray:
        return np.vstack([s.reshape(1, -1) for s in self.samples]).astype(np.float32)
