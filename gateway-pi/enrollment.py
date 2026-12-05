"""Guided face enrollment: the person is told what to do, gets time to do it, and only good photos count.

Steps (with a countdown before each, so there is time to move):
  0. stand in front of the camera     (waits until one face is close enough)
  1. look straight at the camera      (5 samples)
  2. turn your head to the left       (4 samples)
  3. turn your head to the right      (4 samples)
Step 2 accepts either side (a mirrored camera or a confused left/right must not block it); step 3 must be
the opposite side. Every message also carries a small `info` dict (step, hint code, counts) so the
dashboard can speak the prompts and show big arrows: the person is looking at the camera, not the screen.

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
from typing import Callable, Dict, List, Optional, Tuple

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


READY = Step("ready", "Stand in front of the camera, about half a metre away",
             "ยืนหน้ากล้อง ห่างประมาณครึ่งเมตร", 0)
STEPS: Tuple[Step, ...] = (
    Step("straight", "Look straight at the camera", "มองตรงที่กล้อง", 5),
    Step("left", "Slowly turn your head to the left", "หันหน้าไปทางซ้ายช้า ๆ", 4),
    Step("right", "Now slowly turn your head to the right", "หันหน้าไปทางขวาช้า ๆ", 4),
)

# Hint code -> message (Thai, English). The code goes to the dashboard, which speaks its own phrase.
HINTS: Dict[str, Tuple[str, str]] = {
    "no_face": ("ไม่เห็นใบหน้า หันหน้าเข้ากล้อง", "no face in view"),
    "many_faces": ("มีหลายคนในภาพ ให้เหลือคนเดียว", "only one person, please"),
    "too_far": ("เข้ามาใกล้กล้องอีกนิด", "come a little closer"),
    "low_light": ("ใบหน้าไม่ชัด ให้แสงด้านหน้าพอ", "face not clear: add light in front"),
    "unclear": ("ใบหน้าไม่ชัด", "face not clear"),
    "blurry": ("อยู่นิ่ง ๆ ภาพเบลอ", "hold still, the photo is blurry"),
    "look_straight": ("มองตรงที่กล้อง", "look straight at the camera"),
    "turn_more": ("หันหน้าไปด้านข้างอีกนิด", "turn your head a bit more"),
    "other_side": ("หันไปอีกด้าน", "turn to the other side"),
}


@dataclass
class EnrollConfig:
    pause_s: float = 3.0  # countdown before each step: time to hear the prompt and get into position
    step_timeout_s: float = 25.0  # give up if a step gets no good samples for this long
    min_gap_s: float = 0.3  # spacing between samples, so they are not near-identical frames
    min_width: float = 100.0  # face width in pixels (720p): closer than about 1.5 m
    min_score: float = 0.9
    min_sharpness: float = 30.0
    straight_max_yaw: float = 0.15
    side_min_yaw: float = 0.10
    hint_every_s: float = 1.5


Progress = Callable[[str, str, Dict[str, object]], None]  # (event type, message, info for the dashboard)


@dataclass
class Enroller:
    name: str
    on_progress: Progress = lambda type_, message, info: None
    cfg: EnrollConfig = field(default_factory=EnrollConfig)
    state: str = "starting"  # starting | ready | countdown | collecting | done | failed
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

    @property
    def step_key(self) -> str:
        if self.state in ("starting", "ready"):
            return READY.key
        return STEPS[min(self.step_index, len(STEPS) - 1)].key

    def _say(self, type_: str, message: str, **info: object) -> None:
        self.on_progress(type_, message, {"step": self.step_key, **info})

    def _start_step(self, now: float) -> None:
        step = STEPS[self.step_index]
        self.state, self._phase_started, self._step_samples = "countdown", now, 0
        self._say("ENROLL_STEP", f"{self.step_index + 1}/{len(STEPS)} {step.prompt_th} ({step.prompt_en}) "
                                 f"- starts in {self.cfg.pause_s:.0f} s",
                  index=self.step_index + 1, of=len(STEPS), countdownS=self.cfg.pause_s,
                  count=len(self.samples), total=self.total)

    def _hint(self, now: float, code: str) -> None:
        if now - self._last_hint >= self.cfg.hint_every_s:
            self._last_hint = now
            th, en = HINTS[code]
            self._say("ENROLL_HINT", f"{th} ({en})", hint=code)

    def feed(self, now: float, faces: List[FaceInfo]) -> Optional[str]:
        """Feed one frame's faces. Returns 'done' or 'failed' once, else None."""
        if self.state in ("done", "failed"):
            return None
        if self.state == "starting":
            self.state, self._phase_started = "ready", now
            self._say("ENROLL_STEP", f"{READY.prompt_th} ({READY.prompt_en})", index=0, of=len(STEPS),
                      count=0, total=self.total)
        if self.state == "ready":  # wait until exactly one face is close enough, then count down step 1
            if now - self._phase_started > self.cfg.step_timeout_s:
                return self._fail("nobody came in front of the camera")
            code = self._presence(faces)
            if code:
                self._hint(now, code)
                return None
            self._start_step(now)
            return None
        if self.state == "countdown":
            if now - self._phase_started >= self.cfg.pause_s:
                self.state, self._phase_started = "collecting", now
            return None
        # collecting
        if now - self._phase_started > self.cfg.step_timeout_s:
            return self._fail(f"no usable photo for step {self.step_index + 1} ({STEPS[self.step_index].prompt_en})")
        if now - self._last_sample < self.cfg.min_gap_s:
            return None
        code = self._check(faces)
        if code:
            self._hint(now, code)
            return None
        face = faces[0]
        if STEPS[self.step_index].key == "left":
            self._side_sign = 1 if face.yaw > 0 else -1
        self.samples.append(face.feature)
        self._step_samples += 1
        self._last_sample = now
        self._phase_started = now  # the timeout counts from the last good sample
        self._say("ENROLL_PROGRESS", f"{len(self.samples)}/{self.total} photos", count=len(self.samples),
                  total=self.total, stepCount=self._step_samples, stepTotal=STEPS[self.step_index].samples)
        if self._step_samples >= STEPS[self.step_index].samples:
            self.step_index += 1
            if self.step_index == len(STEPS):
                self.state = "done"
                self._say("ENROLL_CAPTURED", f"{self.name}: {len(self.samples)} photos captured",
                          count=len(self.samples), total=self.total)
                return "done"
            self._start_step(now)
        return None

    def _fail(self, error: str) -> str:
        self.state, self.error = "failed", error
        self._say("ENROLL_FAILED", error)
        return "failed"

    def _presence(self, faces: List[FaceInfo]) -> str:
        """Hint code if nobody (or more than one person) is close enough, else ""."""
        if not faces:
            return "no_face"
        if len(faces) > 1:
            return "many_faces"
        if faces[0].width < self.cfg.min_width:
            return "too_far"
        return ""

    def _check(self, faces: List[FaceInfo]) -> str:
        """Empty string if the frame is a good sample for the current step, else a hint code for the person."""
        c = self.cfg
        code = self._presence(faces)
        if code:
            return code
        f = faces[0]
        if f.score < c.min_score:
            return "low_light"
        if f.feature is None:
            return "unclear"
        if f.sharpness < c.min_sharpness:
            return "blurry"
        key = STEPS[self.step_index].key
        if key == "straight" and abs(f.yaw) > c.straight_max_yaw:
            return "look_straight"
        if key in ("left", "right") and abs(f.yaw) < c.side_min_yaw:
            return "turn_more"
        if key == "right" and (1 if f.yaw > 0 else -1) == self._side_sign:
            return "other_side"
        return ""

    def matrix(self) -> np.ndarray:
        return np.vstack([s.reshape(1, -1) for s in self.samples]).astype(np.float32)
