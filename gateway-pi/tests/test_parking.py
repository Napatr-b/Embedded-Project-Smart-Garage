import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from cloud_api import ApiConfig
from outbox import DROP, RETRY, SENT, Outbox, Uploader
from parking import OccupancyDetector, ParkingConfig, ParkingService, make_event, send_event


def feed(det, readings):
    return [det.update(r) for r in readings]


def test_needs_three_in_a_row():
    det = OccupancyDetector(600, 800, 3)
    assert feed(det, [500, 500]) == [None, None]
    assert det.update(500) is True
    assert det.state is True


def test_hysteresis_band_and_no_echo_reset_the_streak():
    det = OccupancyDetector(600, 800, 3)
    feed(det, [500, 500, 500])
    # 700 mm is between the thresholds, None is NO_ECHO: neither counts toward VACANT
    assert feed(det, [900, 900, 700, 900, 900, None, 900, 900]) == [None] * 8
    assert det.update(900) is False


def test_repeated_state_is_not_reported_again():
    det = OccupancyDetector(600, 800, 3)
    feed(det, [500, 500, 500])
    assert feed(det, [500] * 10) == [None] * 10


API = ApiConfig("https://example.test", "t0ken")
PCFG = ParkingConfig(node_id=1, occupied_mm=600, vacant_mm=800, confirm=3)


def test_outbox_keeps_events_until_sent_then_replays_in_order():
    outbox = Outbox("t", ":memory:")
    results = [(RETRY, "network: down")]
    sent = []

    def fake_send(meta, blob):
        if results:
            return results.pop(0)
        sent.append(meta)
        return SENT, "HTTP 201"

    up = Uploader("test", outbox, fake_send)
    first, second = make_event("garage-01", True), make_event("garage-01", False)
    up.queue(first["event_id"], first)
    up.queue(second["event_id"], second)
    assert up.flush_once() is False  # offline: nothing lost
    assert outbox.count() == 2
    assert up.flush_once() and up.flush_once()  # back online: replayed oldest first
    assert [e["event_id"] for e in sent] == [first["event_id"], second["event_id"]]
    assert outbox.count() == 0


def test_outbox_survives_a_restart(tmp_path):
    db = tmp_path / "outbox.db"
    Outbox("t", db).add("a", {"x": 1}, b"\xff\xd8jpeg")
    item = Outbox("t", db).oldest()  # a new process after a power cut
    assert item == ("a", {"x": 1}, b"\xff\xd8jpeg")


def test_rejected_event_is_dropped_not_retried_forever():
    outbox = Outbox("t", ":memory:")
    up = Uploader("test", outbox, lambda m, b: (DROP, "HTTP 400"))
    up.queue("a", {"x": 1})
    assert up.flush_once() and outbox.count() == 0


def test_service_ignores_other_nodes():
    outbox = Outbox("t", ":memory:")
    svc = ParkingService(API, PCFG, outbox=outbox, send=lambda m, b: (SENT, ""))
    for _ in range(5):
        svc.on_distance(2, 100)  # a fake node, not the bay
    assert outbox.count() == 0
    for _ in range(3):
        svc.on_distance(1, 100)
    assert outbox.count() == 1


class _Api(BaseHTTPRequestHandler):
    """Minimal stand-in for /api/parking: checks the token and content type like dashboard/server/parking.js."""

    seen = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.headers.get("Authorization") != "Bearer t0ken":
            self.send_response(401)
        elif self.path != "/api/parking" or self.headers.get("Content-Type") != "application/json":
            self.send_response(415)
        else:
            dup = body["event_id"] in {b["event_id"] for b in self.seen}
            self.seen.append(body)
            self.send_response(200 if dup else 201)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *args):
        pass


@pytest.fixture
def api():
    server = HTTPServer(("127.0.0.1", 0), _Api)
    _Api.seen = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def test_send_event_over_http(api):
    cfg = ApiConfig(api, "t0ken")
    event = make_event("garage-01", True)
    assert send_event(cfg, event)[0] == SENT
    assert send_event(cfg, event)[0] == SENT  # a retry of the same event is a duplicate, still fine
    body = _Api.seen[0]
    assert body["gateway_id"] == "garage-01" and body["occupied"] is True
    assert body["occurred_at"].endswith("Z")


def test_wrong_token_is_retried_not_dropped(api):
    assert send_event(ApiConfig(api, "wrong"), make_event("garage-01", True))[0] == RETRY


def test_network_down_is_retried():
    assert send_event(ApiConfig("http://127.0.0.1:9", "t0ken"), make_event("garage-01", True))[0] == RETRY


def test_config_rejects_plain_http_and_accepts_old_style_url():
    with pytest.raises(SystemExit):
        ApiConfig.from_env({"API_BASE_URL": "http://example.com", "API_DEVICE_TOKEN": "x"})
    cfg = ApiConfig.from_env({"API_BASE_URL": "https://a.vercel.app/api/parking/", "API_DEVICE_TOKEN": "x"})
    assert cfg.url("/api/snapshot") == "https://a.vercel.app/api/snapshot"
