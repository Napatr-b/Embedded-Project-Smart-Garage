import socket
import threading
import time

import garage_protocol as gp
from node_link import NodeLinkServer, NodeTracker


def frame(node, seq):
    return gp.parse_frame(gp.build_frame(gp.MSG_ULTRASONIC, node, seq, gp.encode_ultrasonic(gp.Ultrasonic(500))))


def test_duplicate_is_dropped_but_counted():
    t = NodeTracker()
    assert not t.handle(frame(1, 5), 0).duplicate
    assert t.handle(frame(1, 5), 0.1).duplicate
    assert t.totals()["frames"] == 1 and t.totals()["dups"] == 1


def test_gap_counts_as_loss_and_wraps():
    t = NodeTracker()
    t.handle(frame(1, 65534), 0)
    assert t.handle(frame(1, 1), 1).lost_before == 2  # 65535 and 0 missing, across the wrap
    assert t.totals()["delivery_pct"] == 50.0


def test_seq_zero_after_higher_is_reboot_not_loss():
    t = NodeTracker()
    t.handle(frame(1, 40), 0)
    r = t.handle(frame(1, 0), 1)
    assert r.rebooted and r.lost_before == 0


def test_nodes_are_tracked_separately():
    t = NodeTracker()
    t.handle(frame(1, 3), 0)
    t.handle(frame(2, 3), 0)
    assert not t.handle(frame(2, 4), 0).lost_before
    assert set(t.nodes) == {1, 2}


def test_offline_is_reported_once_then_online_again():
    t = NodeTracker(offline_after_s=15)
    assert t.handle(frame(1, 1), 0).came_online
    assert t.check_offline(10) == []
    assert t.check_offline(16) == [1]
    assert t.check_offline(20) == []
    assert t.handle(frame(1, 2), 21).came_online


def test_end_to_end_over_udp_with_retries():
    """Real sockets on localhost: fake nodes 2 and 3, 30 % simulated loss, every frame still arrives."""
    import fake_node

    got = []
    lock = threading.Lock()

    def on_message(node_id, seq, decoded, addr):
        with lock:
            got.append((node_id, seq))

    server = NodeLinkServer(on_message, host="127.0.0.1", port=0, beacon_to=None).start()
    try:
        fake_node.random.seed(1)
        nodes = [fake_node.FakeNode(i, ("127.0.0.1", server.port), drop=0.3) for i in (2, 3)]
        for _ in range(20):
            for n in nodes:
                n.send(gp.MSG_ULTRASONIC, gp.encode_ultrasonic(gp.Ultrasonic(1234)))
        time.sleep(0.2)
    finally:
        server.stop()
    delivered = sum(n.acked for n in nodes)
    # With 4 tries per frame, a frame is only lost if all 4 sends vanish (0.3^4 < 1 %).
    assert delivered >= 38
    assert len(got) == len(set(got)), "duplicates must not reach the gateway app"
    assert {node for node, _ in got} == {2, 3}
    assert server.tracker.totals()["bad"] == 0


def test_beacon_is_broadcast_and_found():
    """The beacon thread sends to the node port; a node-side socket learns the gateway port from it."""
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind(("127.0.0.1", 0))
    rx.settimeout(3)
    server = NodeLinkServer(host="127.0.0.1", port=0, beacon_to=rx.getsockname()).start()
    try:
        data, _ = rx.recvfrom(64)
    finally:
        server.stop()
        rx.close()
    assert gp.parse_beacon(data) == server.port


def test_garbage_and_acks_are_counted_as_bad():
    server = NodeLinkServer(host="127.0.0.1", port=0, beacon_to=None)
    server.handle_datagram(b"hello", ("127.0.0.1", 9))
    server.handle_datagram(gp.build_frame(gp.MSG_ACK, 1, 1), ("127.0.0.1", 9))
    server.sock.close()
    assert server.tracker.bad == 2
