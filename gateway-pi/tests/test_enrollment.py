import json

import numpy as np
import pytest

import contract_generated as contract
from enrollment import STEPS, Enroller, EnrollConfig, FaceInfo, valid_name, yaw_from_landmarks
from mqtt_link import CommandGuard, utc_iso


def face(yaw=0.0, width=180, score=0.95, sharp=120.0, seed=0):
    v = np.random.default_rng(seed).normal(size=128).astype(np.float32)
    return FaceInfo(width=width, score=score, yaw=yaw, sharpness=sharp, feature=v / np.linalg.norm(v))


class Run:
    def __init__(self, **cfg):
        self.t = 0.0
        self.said = []
        self.e = Enroller("patr", lambda k, m, info: self.said.append((k, m, info)), EnrollConfig(**cfg))

    def frames(self, seconds, faces_fn, fps=20):
        result = None
        for _ in range(int(seconds * fps)):
            self.t += 1 / fps
            r = self.e.feed(self.t, faces_fn())
            result = result or r
        return result


def test_guided_steps_with_countdown_and_poses():
    r = Run(pause_s=2.0)
    r.frames(1.9, lambda: [face(0.0)])
    assert r.e.samples == []  # countdown: time to get ready, nothing captured yet
    r.frames(3, lambda: [face(0.0)])
    assert len(r.e.samples) == STEPS[0].samples  # straight done, now the first side
    r.frames(5, lambda: [face(0.0)])
    assert len(r.e.samples) == STEPS[0].samples  # still looking straight: side step waits
    assert any("turn your head a bit more" in m for _, m, _ in r.said)
    r.frames(5, lambda: [face(0.3)])
    n = len(r.e.samples)
    r.frames(5, lambda: [face(0.3)])  # same side again does not count for the second side
    assert len(r.e.samples) == n and any("other side" in m for _, m, _ in r.said)
    assert r.frames(5, lambda: [face(-0.3)]) == "done"
    assert r.e.matrix().shape == (sum(s.samples for s in STEPS), 128)
    assert r.said[-1][0] == "ENROLL_CAPTURED"


def test_samples_are_spaced_out():
    r = Run(pause_s=0.0, min_gap_s=0.5)
    r.frames(1.0, lambda: [face(0.0)])
    assert len(r.e.samples) <= 3  # 20 fps but at most one sample per 0.5 s


@pytest.mark.parametrize("faces, hint", [
    ([], "no face"),
    ([face(), face()], "only one person"),
    ([face(width=60)], "closer"),
    ([face(sharp=5.0)], "blurry"),
    ([face(yaw=0.4)], "look straight"),
])
def test_bad_frames_are_skipped_with_a_hint(faces, hint):
    r = Run(pause_s=0.0, hint_every_s=0.0)
    r.frames(1.0, lambda: faces)
    assert r.e.samples == []
    assert any(hint in m for _, m, _ in r.said)


def test_gives_up_when_nothing_usable_arrives():
    r = Run(pause_s=0.0, step_timeout_s=3.0)
    assert r.frames(4.0, lambda: []) == "failed"
    assert r.said[-1][0] == "ENROLL_FAILED"


def test_names_and_yaw():
    assert valid_name("patr") and valid_name("friend_2") and valid_name("bom-x")
    assert not valid_name("Patr") and not valid_name("../x") and not valid_name("") and not valid_name("a" * 40)
    row = np.zeros(15, np.float32)
    row[4], row[6], row[8] = 100, 140, 120  # nose midway between the eyes
    assert yaw_from_landmarks(row) == pytest.approx(0.0)
    row[8] = 130
    assert yaw_from_landmarks(row) == pytest.approx(0.25)


def test_recognizer_matches_the_best_sample(tmp_path, monkeypatch):
    vision = pytest.importorskip("vision")
    rec = vision.FaceRecognizer.__new__(vision.FaceRecognizer)  # no models needed for matching
    rec.faces_dir, rec.known, rec.threshold = tmp_path, {}, 0.37
    a, b = face(seed=1).feature, face(seed=2).feature
    rec.add("patr", np.vstack([a, b]))
    assert rec.match(b)[0] == "patr" and rec.match(b)[1] == pytest.approx(1.0, abs=1e-5)
    assert (tmp_path / "patr.npy").exists()
    assert vision.load_faces(tmp_path)["patr"].shape == (2, 128)
    assert rec.remove("patr") and rec.match(b) == (None, 0.0) and not (tmp_path / "patr.npy").exists()


def test_old_averaged_files_still_load(tmp_path):
    vision = pytest.importorskip("vision")
    np.save(tmp_path / "old.npy", face(seed=3).feature.reshape(1, 128))
    assert vision.load_faces(tmp_path)["old"].shape == (1, 128)


def _cmd(**fields):
    msg = {"schemaVersion": contract.SCHEMA_VERSION, "deviceId": "garage-01", "timestamp": utc_iso(),
           "timeSynced": True, "commandId": "e1"}
    msg.update(fields)
    return json.dumps(msg).encode()


def test_enroll_commands_need_a_valid_name():
    g = CommandGuard("garage-01")
    cid, action, reason, msg = g.check_full(_cmd(action="enroll", name="friend_1"), False)
    assert (action, reason, msg["name"]) == ("enroll", None, "friend_1")
    g = CommandGuard("garage-01")
    assert g.check(_cmd(action="enroll", name="Bad Name"), False)[2] == "invalid_name"
    g = CommandGuard("garage-01")
    assert g.check(_cmd(action="delete_face"), False)[2] == "invalid_name"


def test_vision_enrollment_pauses_recognition_and_saves(tmp_path):
    vision = pytest.importorskip("vision")
    v = vision.Vision.__new__(vision.Vision)  # no camera: drive _enroll_step directly
    rec = vision.FaceRecognizer.__new__(vision.FaceRecognizer)
    rec.faces_dir, rec.known, rec.threshold = tmp_path, {}, 0.37
    poses = iter([0.0] * 200 + [0.3] * 200 + [-0.3] * 200)
    rec.analyze = lambda frame: [face(next(poses), seed=7)]
    v.recognizer, v.cfg, v._enroller = rec, vision.VisionConfig(), None
    events, results = [], []
    assert v.start_enrollment("bad name", None, None) == "invalid_name"
    assert v.start_enrollment("friend_1", lambda k, m, info: events.append(k), lambda ok, m: results.append((ok, m))) is None
    assert v.start_enrollment("other", None, None) == "enrollment_already_running"
    v._enroller.cfg = EnrollConfig(pause_s=0.1, min_gap_s=0.0)
    t = 0.0
    while v._enroller is not None and t < 60:
        t += 0.05
        v._enroll_step(t, None)
    assert results and results[0][0] is True and "friend_1 enrolled" in results[0][1]
    assert v.enrolled() == ["friend_1"] and (tmp_path / "friend_1.npy").exists()
    assert "ENROLL_STEP" in events and "ENROLL_PROGRESS" in events


def test_waits_for_someone_before_counting_down():
    r = Run(pause_s=1.0, hint_every_s=0.0)
    r.frames(3, lambda: [])
    assert r.e.state == "ready" and r.said[0][2]["step"] == "ready"
    assert any(info.get("hint") == "no_face" for _, _, info in r.said)
    r.frames(0.5, lambda: [face(width=60)])
    assert r.e.state == "ready" and r.said[-1][2]["hint"] == "too_far"
    r.frames(0.2, lambda: [face(0.0)])
    assert r.e.state == "countdown"
    step = [info for k, _, info in r.said if k == "ENROLL_STEP"][-1]
    assert step["step"] == "straight" and step["index"] == 1 and step["countdownS"] == 1.0


def test_messages_carry_step_and_counts_for_the_dashboard():
    r = Run(pause_s=0.0, min_gap_s=0.0)
    r.frames(1, lambda: [face(0.0)])
    progress = [info for k, _, info in r.said if k == "ENROLL_PROGRESS"]
    assert progress[0] == {"step": "straight", "count": 1, "total": 13, "stepCount": 1, "stepTotal": 5}
    steps = [info["step"] for k, _, info in r.said if k == "ENROLL_STEP"]
    assert steps[:3] == ["ready", "straight", "left"]
