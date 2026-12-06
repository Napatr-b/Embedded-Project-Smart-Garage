from cloud_api import ApiConfig
from outbox import SENT, Outbox
from readings import ReadingsRecorder


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def recorder(tmp_path, every_s=120.0):
    clock, sent = Clock(), []
    rec = ReadingsRecorder(ApiConfig("http://localhost", "t", "garage-01"), 1, every_s,
                           outbox=Outbox("readings_outbox", tmp_path / "o.db"),
                           send=lambda m, b: (sent.append(m) or (SENT, "ok")), clock=clock)
    return rec, clock, sent


def test_averages_one_window_into_one_row(tmp_path):
    rec, clock, _ = recorder(tmp_path)
    for i, (t, h, l) in enumerate([(24.0, 60.0, 1000), (26.0, 62.0, 3000)]):
        assert rec.add(1, t, h, l) is None
        clock.t += 50
    clock.t = 121
    row = rec.add(1, 25.0, 61.0, 2000)
    assert row["temperature_c"] == 25.0 and row["humidity_pct"] == 61.0 and row["light_raw"] == 2000
    assert row["node_id"] == "node-1" and row["seq_no"] == 1 and row["sampled_at"].endswith("Z")
    assert rec.outbox.count() == 1  # stored before any upload (store-and-forward)


def test_failed_dht_zeros_are_skipped_but_light_is_kept(tmp_path):
    rec, clock, _ = recorder(tmp_path, every_s=0)
    row = rec.add(1, 0.0, 0.0, 1500)
    assert row["temperature_c"] is None and row["humidity_pct"] is None and row["light_raw"] == 1500


def test_other_nodes_are_ignored_and_windows_are_numbered(tmp_path):
    rec, clock, _ = recorder(tmp_path, every_s=0)
    assert rec.add(2, 25.0, 60.0, 100) is None
    assert rec.add(1, 25.0, 60.0, 100)["seq_no"] == 1
    assert rec.add(1, 25.0, 60.0, 100)["seq_no"] == 2


def test_rows_upload_in_order(tmp_path):
    rec, clock, sent = recorder(tmp_path, every_s=0)
    rec.add(1, 25.0, 60.0, 100)
    rec.add(1, 26.0, 60.0, 100)
    while rec.uploader.flush_once():
        pass
    assert [r["temperature_c"] for r in sent] == [25.0, 26.0] and rec.outbox.count() == 0


def test_stop_keeps_the_partial_window(tmp_path):
    rec, clock, _ = recorder(tmp_path)
    rec.add(1, 25.0, 60.0, 100)
    assert rec.flush()["temperature_c"] == 25.0
    assert rec.flush() is None  # nothing new
