"""Face snapshots: one JPEG per visit -> POST /api/snapshot -> Supabase Storage + garage_events.

The API stores the photo in a private Storage bucket and returns a signed https link (imageUrl), which the
dashboard event log and the LINE alert can show. Photos are queued in the SQLite outbox first, like parking
events, so a visit at the door while the hotspot is offline is still uploaded later (E4).

Test the upload without the camera (uses gateway-pi/.env):

    python3 gateway-pi/snapshots.py --test path/to/photo.jpg
"""

from __future__ import annotations

import argparse
import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

import cv2
import numpy as np

from cloud_api import DEFAULT_ENV, ApiConfig, load_env, post
from outbox import DEFAULT_DB, SENT, Outbox, SendResult, Uploader

log = logging.getLogger("snapshots")

RECOGNIZED, UNKNOWN = "FACE_RECOGNIZED", "FACE_UNKNOWN"
MAX_BYTES = 1_000_000  # the API refuses larger photos; 640 px wide JPEGs are ~40-120 KB
SNAPSHOT_WIDTH = 640


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def encode_snapshot(frame: np.ndarray, boxes: Sequence[Sequence[float]], label: str, quality: int = 80) -> bytes:
    """Draws the face boxes and a label on a copy of the frame, scales it to 640 px wide, returns JPEG bytes.
    `boxes` are (x, y, w, h) in the frame's own pixels."""
    img = frame.copy()
    color = (0, 200, 0) if label != "UNKNOWN" else (0, 0, 230)  # BGR: green = enrolled, red = unknown
    for x, y, w, h in boxes:
        cv2.rectangle(img, (int(x), int(y)), (int(x + w), int(y + h)), color, 3)
    cv2.putText(img, label, (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.4, color, 3)
    scale = SNAPSHOT_WIDTH / img.shape[1]
    if scale < 1:
        img = cv2.resize(img, (SNAPSHOT_WIDTH, int(img.shape[0] * scale)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError("JPEG encoding failed")
    data = buf.tobytes()
    if len(data) > MAX_BYTES:  # very detailed scene: try once more at lower quality
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 50])
        data = buf.tobytes()
    return data


def make_meta(gateway_id: str, kind: str, name: Optional[str], score: float) -> Dict[str, object]:
    return {
        "event_id": str(uuid.uuid4()),
        "gateway_id": gateway_id,
        "event_type": kind,
        "face_name": name if kind == RECOGNIZED else None,
        "face_score": round(float(score), 3),
        "occurred_at": utc_now_iso(),
    }


def send_snapshot(api: ApiConfig, meta: Dict[str, object], jpeg: Optional[bytes]) -> SendResult:
    """Metadata travels in headers so the body is the raw JPEG (no multipart parsing on the server)."""
    headers = {
        "X-Event-Id": str(meta["event_id"]),
        "X-Event-Type": str(meta["event_type"]),
        "X-Occurred-At": str(meta["occurred_at"]),
        "X-Face-Score": str(meta["face_score"]),
    }
    if meta.get("face_name"):
        headers["X-Face-Name"] = str(meta["face_name"])
    result, detail, reply = post(api, "/api/snapshot", jpeg or b"", "image/jpeg", headers)
    if result == SENT and reply and reply.get("imageUrl"):
        detail += f", imageUrl={reply['imageUrl']}"
        for callback in _listeners:
            callback(meta, str(reply["imageUrl"]))
    return result, detail


# Called with (meta, imageUrl) after each successful upload, e.g. to publish an MQTT event or a LINE alert.
_listeners: List[Callable[[Dict[str, object], str], None]] = []


def describe(meta: Dict[str, object]) -> str:
    who = meta.get("face_name") or "unknown visitor"
    return f"{meta['event_type']} snapshot ({who}, score {meta['face_score']})"


class SnapshotService:
    def __init__(self, api: ApiConfig, outbox: Optional[Outbox] = None, send=None) -> None:
        self.api = api
        self.outbox = outbox or Outbox("snapshot_outbox", DEFAULT_DB)
        self.uploader = Uploader("snapshots", self.outbox, send or (lambda m, b: send_snapshot(api, m, b)), describe)

    def start(self) -> "SnapshotService":
        self.uploader.start()
        return self

    def stop(self) -> None:
        self.uploader.stop()

    def on_uploaded(self, callback: Callable[[Dict[str, object], str], None]) -> None:
        _listeners.append(callback)

    def submit(self, kind: str, name: Optional[str], score: float, jpeg: bytes) -> Dict[str, object]:
        meta = make_meta(self.api.gateway_id, kind, name, score)
        self.uploader.queue(str(meta["event_id"]), meta, jpeg)
        return meta


def main() -> None:
    p = argparse.ArgumentParser(description="Upload one test snapshot through the API")
    p.add_argument("--test", type=Path, required=True, help="a JPEG file, e.g. gateway-pi/test_face.jpg")
    p.add_argument("--unknown", action="store_true", help="send it as FACE_UNKNOWN instead of FACE_RECOGNIZED")
    p.add_argument("--env", type=Path, default=DEFAULT_ENV)
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname).1s %(name)s: %(message)s",
                        datefmt="%H:%M:%S")
    api = ApiConfig.from_env(load_env(args.env))
    frame = cv2.imread(str(args.test))
    if frame is None:
        raise SystemExit(f"Could not read {args.test}")
    kind = UNKNOWN if args.unknown else RECOGNIZED
    jpeg = encode_snapshot(frame, [], "TEST " + ("UNKNOWN" if args.unknown else "test-user"))
    meta = make_meta(api.gateway_id, kind, None if args.unknown else "test-user", 0.5)
    log.info("POST %s/api/snapshot %s (%d bytes)", api.base_url, json.dumps(meta), len(jpeg))
    result, detail = send_snapshot(api, meta, jpeg)
    log.info("result: %s, %s", result, detail)
    raise SystemExit(0 if result == SENT else 1)


if __name__ == "__main__":
    main()
