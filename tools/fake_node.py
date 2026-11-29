"""Simulated sensor nodes: send real frames to the gateway over Wi-Fi UDP.

Uses:
- Test gateway-pi/node_link.py without the ESP32 node board.
- Scalability demo (rubric II): 1 physical node + simulated nodes 2 and 3 at the same time.
- Reliability demo (E4): --drop makes frames "get lost" so retries, dedupe and the loss count show up.

    python tools/fake_node.py                    # nodes 2 and 3, finds the gateway by its beacon
    python tools/fake_node.py --gateway 127.0.0.1 --ids 1 --count 20
    python tools/fake_node.py --drop 0.2         # 20 % of sends vanish before reaching the gateway

Same rules as sensor-node/src/link.cpp: one SEQ counter per node, wait ACK_TIMEOUT for the ACK,
resend the same frame (same SEQ) up to MAX_RETRIES more times.
"""

from __future__ import annotations

import argparse
import math
import random
import socket
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gateway-pi"))
import garage_protocol as gp  # noqa: E402

ACK_TIMEOUT_S = 0.15  # sensor-node/include/config.h ACK_TIMEOUT_MS
MAX_RETRIES = 3


def find_gateway(timeout_s: float) -> tuple:
    """Waits for the gateway beacon and returns (ip, port)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if hasattr(socket, "SO_REUSEPORT"):
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    s.bind(("", gp.UDP_NODE_PORT))
    s.settimeout(timeout_s)
    try:
        while True:
            data, (ip, _) = s.recvfrom(64)
            port = gp.parse_beacon(data)
            if port is not None:
                return ip, port
    except socket.timeout:
        sys.exit(
            f"No gateway beacon within {timeout_s:.0f} s. Is node_link.py running on this network? "
            "Or pass --gateway <ip>."
        )
    finally:
        s.close()


class FakeNode:
    def __init__(self, node_id: int, gateway: tuple, drop: float) -> None:
        self.node_id = node_id
        self.gateway = gateway
        self.drop = drop
        self.seq = 0
        self.sent = 0
        self.acked = 0
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("", 0))  # own port per node, like a separate board

    def send(self, msg_type: int, payload: bytes) -> tuple:
        frame = gp.build_frame(msg_type, self.node_id, self.seq, payload)
        acked = False
        tries = 0
        while tries <= MAX_RETRIES and not acked:
            tries += 1
            if random.random() >= self.drop:  # simulated loss: the datagram never leaves
                self.sock.sendto(frame, self.gateway)
            acked = self._wait_ack(self.seq)
        self.sent += 1
        self.acked += acked
        seq = self.seq
        self.seq = (self.seq + 1) & 0xFFFF
        return seq, acked, tries

    def _wait_ack(self, seq: int) -> bool:
        deadline = time.monotonic() + ACK_TIMEOUT_S
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            self.sock.settimeout(remaining)
            try:
                data, _ = self.sock.recvfrom(64)
            except socket.timeout:
                return False
            f = gp.parse_frame(data)
            if f and f.msg_type == gp.MSG_ACK and f.node_id == self.node_id and f.seq == seq:
                return True
            # anything else (late ACK for an older SEQ) is ignored, like the real node


def fake_ultrasonic(node_id: int, t: float) -> gp.Ultrasonic:
    # A car slowly arriving and leaving: distance swings between ~15 and ~120 cm.
    cm = 67 + 52 * math.sin(t / 20 + node_id)
    return gp.Ultrasonic(int(cm * 10))


def fake_readings(node_id: int, t: float) -> gp.Readings:
    ldr = int(2000 + 1500 * math.sin(t / 30 + node_id))
    return gp.Readings(
        temperature_c=29 + node_id * 0.5 + math.sin(t / 60),
        humidity_pct=62 + 3 * math.sin(t / 45),
        ldr_raw=ldr,
        eco2_ppm=520 + node_id * 10,
        tvoc_ppb=120,
        aqi=2,
        led_on=ldr < 1500,
    )


def main() -> None:
    p = argparse.ArgumentParser(description="Simulated Smart Garage sensor nodes")
    p.add_argument("--ids", default="2,3", help="node IDs to simulate, e.g. 2,3 (node 1 = the real board)")
    p.add_argument("--gateway", help="gateway IP; default: find it from the beacon")
    p.add_argument("--port", type=int, default=gp.UDP_GATEWAY_PORT, help="gateway port when --gateway is set")
    p.add_argument("--period", type=float, default=1.0, help="seconds between ULTRASONIC frames per node")
    p.add_argument("--count", type=int, default=0, help="stop after this many rounds (0 = run until Ctrl+C)")
    p.add_argument("--drop", type=float, default=0.0, help="probability that one send is lost (0..1)")
    p.add_argument("--seed", type=int, help="random seed, for repeatable --drop runs")
    args = p.parse_args()
    if args.seed is not None:
        random.seed(args.seed)

    gateway = (args.gateway, args.port) if args.gateway else find_gateway(10)
    print(f"gateway {gateway[0]}:{gateway[1]}")
    nodes = [FakeNode(int(i), gateway, args.drop) for i in args.ids.split(",")]
    start = time.monotonic()
    rounds = 0
    try:
        while args.count == 0 or rounds < args.count:
            t = time.monotonic() - start
            for n in nodes:
                seq, ok, tries = n.send(gp.MSG_ULTRASONIC, gp.encode_ultrasonic(fake_ultrasonic(n.node_id, t)))
                print(f"[node {n.node_id}] seq={seq} ULTRASONIC {'ACK' if ok else 'NO ACK'} (tries={tries})")
                if rounds % 5 == 0:  # READINGS every 5 s, like the real node
                    seq, ok, tries = n.send(gp.MSG_READINGS, gp.encode_readings(fake_readings(n.node_id, t)))
                    print(f"[node {n.node_id}] seq={seq} READINGS {'ACK' if ok else 'NO ACK'} (tries={tries})")
            rounds += 1
            time.sleep(max(0.0, start + rounds * args.period - time.monotonic()))
    except KeyboardInterrupt:
        pass
    for n in nodes:
        pct = 100.0 * n.acked / n.sent if n.sent else 0.0
        print(f"node {n.node_id}: delivered {n.acked}/{n.sent} ({pct:.1f}%)")


if __name__ == "__main__":
    main()
