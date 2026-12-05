import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

from cloud_api import ApiConfig  # noqa: E402
from outbox import SENT  # noqa: E402
from snapshots import RECOGNIZED, encode_snapshot, make_meta, send_snapshot  # noqa: E402
from vision import VisitDecider  # noqa: E402


def run(decider, results, start=0.0, step=0.05):
    out = []
    for i, r in enumerate(results):
        d = decider.update(start + i * step, r)
        if d:
            out.append(d)
    return out


def test_three_of_five_matching_frames_recognise_once():
    d = VisitDecider(5, 3, absent_s=3.0)
    frames = [("patr", 0.5), (None, 0.3), ("patr", 0.6), ("patr", 0.45)] + [("patr", 0.7)] * 20
    assert run(d, frames) == [("RECOGNIZED", "patr", 0.6)]  # one decision per visit


def test_five_face_frames_without_a_match_is_unknown():
    d = VisitDecider(5, 3)
    frames = [(None, 0.2), ("patr", 0.4), (None, 0.25), (None, 0.1), ("bom", 0.38)]
    assert run(d, frames) == [("UNKNOWN", None, 0.4)]


def test_new_visit_after_the_face_is_gone():
    d = VisitDecider(5, 3, absent_s=3.0)
    assert run(d, [("patr", 0.5)] * 3, start=0) == [("RECOGNIZED", "patr", 0.5)]
    assert d.update(1.0, None) is None  # brief miss: still the same visit
    assert run(d, [("patr", 0.5)] * 3, start=1.1) == []
    assert d.update(10.0, None) is None  # gone for > 3 s: visit over
    assert run(d, [("patr", 0.5)] * 3, start=10.1) == [("RECOGNIZED", "patr", 0.5)]


def test_unknown_waits_for_the_minimum_time():
    d = VisitDecider(5, 3, unknown_after_s=2.0)
    assert run(d, [(None, 0.2)] * 20, step=0.05) == []  # 1 s of unmatched frames: too early to call a stranger
    assert run(d, [(None, 0.2)] * 30, start=1.0, step=0.05) == [("UNKNOWN", None, 0.2)]


def test_recognised_later_in_the_same_visit_corrects_the_unknown():
    d = VisitDecider(5, 3, absent_s=3.0, unknown_after_s=0.0)
    assert run(d, [(None, 0.2)] * 5) == [("UNKNOWN", None, 0.2)] and not d.late
    assert run(d, [("patr", 0.5)] * 6, start=0.5) == [("RECOGNIZED", "patr", 0.5)]  # once
    assert d.late


def test_snapshot_is_small_jpeg():
    frame = np.random.default_rng(1).integers(0, 255, (720, 1280, 3), dtype=np.uint8)
    jpeg = encode_snapshot(frame, [(100, 100, 200, 200)], "UNKNOWN")
    assert jpeg[:3] == b"\xff\xd8\xff" and len(jpeg) < 1_000_000
    assert cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR).shape == (360, 640, 3)


class _Api(BaseHTTPRequestHandler):
    seen = []

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.seen.append((self.path, dict(self.headers), body))
        self.send_response(201)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok":true,"imageUrl":"https://x.supabase.co/storage/v1/object/sign/snapshots/a.jpg?token=t"}')

    def log_message(self, *args):
        pass


def test_send_snapshot_puts_metadata_in_headers_and_jpeg_in_body():
    server = HTTPServer(("127.0.0.1", 0), _Api)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        api = ApiConfig(f"http://127.0.0.1:{server.server_port}", "t0ken")
        meta = make_meta("garage-01", RECOGNIZED, "patr", 0.512345)
        result, detail = send_snapshot(api, meta, b"\xff\xd8\xffjpeg")
        assert result == SENT and "imageUrl=https://" in detail
        path, headers, body = _Api.seen[0]
        assert path == "/api/snapshot" and body == b"\xff\xd8\xffjpeg"
        assert headers["Authorization"] == "Bearer t0ken" and headers["Content-Type"] == "image/jpeg"
        assert headers["X-Event-Type"] == "FACE_RECOGNIZED" and headers["X-Face-Name"] == "patr"
        assert headers["X-Face-Score"] == "0.512" and headers["X-Event-Id"] == meta["event_id"]
    finally:
        server.shutdown()


def test_doorway_watch_motion_faces_and_stalled_camera():
    from vision import DoorwayWatch

    w = DoorwayWatch(motion_threshold=6.0, hold_s=2.0)
    still = np.full((720, 1280, 3), 100, np.uint8)
    moved = still.copy()
    moved[200:600, 400:900] = 220  # someone walks in
    w.update(0.0, still, face=False)
    w.update(3.0, still, face=False)
    assert not w.blocked(3.1)
    w.update(3.2, moved, face=False)
    assert w.blocked(3.3) and not w.blocked(3.3, faces_only=True)
    w.update(6.0, moved, face=True)
    assert w.blocked(6.1, faces_only=True)
    w.update(9.0, moved, face=False)
    assert not w.blocked(9.1)
    assert w.blocked(12.0)  # no frame for 3 s: camera stalled, do not close
