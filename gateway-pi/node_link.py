"""Receives sensor-node frames over Wi-Fi UDP, ACKs them and tracks delivery (rubric M3, E4).

Run it on the Raspberry Pi (or on a laptop for testing) on the same hotspot as the node:

    python3 gateway-pi/node_link.py

What it does (same rules as the old ESP32-S3 receiver, git tag esp32s3-gateway):
- Broadcasts a beacon every 2 s so nodes can find this gateway's IP (no fixed IP needed).
- ACKs every valid frame, duplicates too (the first ACK may have been lost), back to the sender.
- Drops a repeated SEQ, counts SEQ gaps as lost frames, treats SEQ 0 after a higher SEQ as a reboot.
- Marks a node OFFLINE after OFFLINE_AFTER_S without a valid frame, ONLINE again on the next one.
- Prints delivery stats every 10 s: the packet delivery metric for the report.

The gateway app imports NodeLinkServer and gets each new (non-duplicate) message through `on_message`.
Receiving runs in its own thread so Face Recognition never delays an ACK.
"""

from __future__ import annotations

import argparse
import logging
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

import garage_protocol as gp

log = logging.getLogger("node_link")

OFFLINE_AFTER_S = 15.0  # above the node's slowest send period (READINGS every 5 s) with margin
BEACON_INTERVAL_S = 2.0

Address = Tuple[str, int]
MessageHandler = Callable[[int, int, object, Address], None]  # node_id, seq, decoded payload, sender


@dataclass
class NodeState:
    last_seq: Optional[int] = None
    last_frame_at: float = 0.0
    online: bool = False
    frames: int = 0
    dups: int = 0
    lost: int = 0
    address: Optional[Address] = None


@dataclass
class Result:
    """What the tracker decided about one valid frame."""

    duplicate: bool
    lost_before: int  # frames missing just before this one
    came_online: bool
    rebooted: bool


@dataclass
class NodeTracker:
    """Dedupe, loss counting and online state per node. Pure logic, no sockets, so it is unit-tested."""

    offline_after_s: float = OFFLINE_AFTER_S
    nodes: Dict[int, NodeState] = field(default_factory=dict)
    bad: int = 0  # datagrams that were not a valid frame (CRC, length, version)

    def handle(self, frame: gp.Frame, now: float, address: Optional[Address] = None) -> Result:
        node = self.nodes.setdefault(frame.node_id, NodeState())
        came_online = not node.online
        node.online = True
        node.last_frame_at = now
        node.address = address

        if node.last_seq == frame.seq:
            node.dups += 1
            return Result(True, 0, came_online, False)

        lost = 0
        rebooted = False
        if node.last_seq is not None:
            if frame.seq == 0:
                rebooted = True  # node restarted its counter: not loss
            else:
                lost = (frame.seq - node.last_seq - 1) & 0xFFFF
                node.lost += lost
        node.last_seq = frame.seq
        node.frames += 1
        return Result(False, lost, came_online, rebooted)

    def check_offline(self, now: float) -> List[int]:
        """Returns nodes that just went quiet (edge-triggered: each one is reported once)."""
        gone = []
        for node_id, node in self.nodes.items():
            if node.online and now - node.last_frame_at > self.offline_after_s:
                node.online = False
                gone.append(node_id)
        return gone

    def totals(self) -> Dict[str, float]:
        frames = sum(n.frames for n in self.nodes.values())
        lost = sum(n.lost for n in self.nodes.values())
        dups = sum(n.dups for n in self.nodes.values())
        expected = frames + lost
        return {
            "frames": frames,
            "lost": lost,
            "dups": dups,
            "bad": self.bad,
            "delivery_pct": 100.0 * frames / expected if expected else 0.0,
        }


def describe(decoded: object) -> str:
    if isinstance(decoded, gp.Ultrasonic):
        return "dist=NO_ECHO" if decoded.distance_mm is None else f"dist={decoded.distance_mm} mm"
    if isinstance(decoded, gp.Readings):
        r = decoded
        return (
            f"T={r.temperature_c:.2f} H={r.humidity_pct:.2f} ldr={r.ldr_raw} "
            f"eco2={r.eco2_ppm} tvoc={r.tvoc_ppb} aqi={r.aqi} led={int(r.led_on)}"
        )
    return "unknown payload"


class NodeLinkServer:
    """UDP receive thread + beacon thread around a NodeTracker."""

    def __init__(
        self,
        on_message: Optional[MessageHandler] = None,
        host: str = "0.0.0.0",
        port: int = gp.UDP_GATEWAY_PORT,
        beacon_to: Optional[Address] = ("255.255.255.255", gp.UDP_NODE_PORT),
        tracker: Optional[NodeTracker] = None,
    ) -> None:
        self.on_message = on_message
        self.tracker = tracker or NodeTracker()
        self.beacon_to = beacon_to
        self._stop = threading.Event()
        self._threads: List[threading.Thread] = []
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((host, port))
        self.sock.settimeout(0.5)  # lets the thread notice stop() and check for offline nodes
        self.port = self.sock.getsockname()[1]

    def start(self) -> "NodeLinkServer":
        self._threads.append(threading.Thread(target=self._rx_loop, name="node-rx", daemon=True))
        if self.beacon_to:
            self._threads.append(threading.Thread(target=self._beacon_loop, name="beacon", daemon=True))
        for t in self._threads:
            t.start()
        log.info("listening on UDP %d, beacon to %s", self.port, self.beacon_to or "off")
        return self

    def stop(self) -> None:
        self._stop.set()
        for t in self._threads:
            t.join(timeout=2)
        self.sock.close()

    def _beacon_loop(self) -> None:
        beacon = gp.build_beacon(self.port)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as b:
            b.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            while not self._stop.is_set():
                try:
                    b.sendto(beacon, self.beacon_to)
                except OSError as e:  # e.g. network down while the hotspot reconnects
                    log.debug("beacon not sent: %s", e)
                self._stop.wait(BEACON_INTERVAL_S)

    def _rx_loop(self) -> None:
        while not self._stop.is_set():
            try:
                data, addr = self.sock.recvfrom(256)
            except socket.timeout:
                data = None
            except OSError:
                if self._stop.is_set():
                    break
                raise
            if data is not None:
                self.handle_datagram(data, addr)
            for node_id in self.tracker.check_offline(time.monotonic()):
                log.warning("node=%d OFFLINE (no valid frame for %.0f s)", node_id, self.tracker.offline_after_s)

    def handle_datagram(self, data: bytes, addr: Address) -> None:
        if gp.parse_beacon(data) is not None:
            return  # our own beacon echoed back on some networks
        frame = gp.parse_frame(data)
        if frame is None or frame.msg_type in (gp.MSG_ACK, gp.MSG_NACK):
            self.tracker.bad += 1
            log.debug("bad datagram from %s: %s", addr, data.hex())
            return
        # ACK first, duplicates too: the node is waiting, and the first ACK may have been lost.
        self.sock.sendto(gp.build_frame(gp.MSG_ACK, frame.node_id, frame.seq), addr)
        result = self.tracker.handle(frame, time.monotonic(), addr)
        if result.came_online:
            log.info("node=%d ONLINE from %s:%d (seq=%d)", frame.node_id, addr[0], addr[1], frame.seq)
        if result.duplicate:
            log.info("dup node=%d seq=%d", frame.node_id, frame.seq)
            return
        if result.rebooted:
            log.info("node=%d restarted (seq back to 0)", frame.node_id)
        if result.lost_before:
            log.warning("lost %d frame(s) before node=%d seq=%d", result.lost_before, frame.node_id, frame.seq)
        decoded = gp.decode_payload(frame)
        log.info("node=%d seq=%d %s", frame.node_id, frame.seq, describe(decoded))
        if self.on_message and decoded is not None:
            self.on_message(frame.node_id, frame.seq, decoded, addr)

    def log_stats(self) -> None:
        t = self.tracker.totals()
        log.info(
            "stats: frames=%d dup=%d lost=%d bad=%d delivery=%.1f%%",
            t["frames"], t["dups"], t["lost"], t["bad"], t["delivery_pct"],
        )
        now = time.monotonic()
        for node_id, n in sorted(self.tracker.nodes.items()):
            log.info(
                "  node=%d %s, last frame %.1f s ago, last seq=%s, frames=%d lost=%d",
                node_id, "online" if n.online else "OFFLINE", now - n.last_frame_at, n.last_seq, n.frames, n.lost,
            )


def main() -> None:
    parser = argparse.ArgumentParser(description="Smart Garage node link (gateway side)")
    parser.add_argument("--port", type=int, default=gp.UDP_GATEWAY_PORT, help="UDP port to listen on")
    parser.add_argument(
        "--beacon-to",
        default="255.255.255.255",
        help="where to send the discovery beacon (use the subnet broadcast, e.g. 172.20.10.15, "
        "if 255.255.255.255 does not reach the node); 'off' disables it",
    )
    parser.add_argument("--stats-every", type=float, default=10.0, help="seconds between stats lines")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname).1s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    beacon_to = None if args.beacon_to == "off" else (args.beacon_to, gp.UDP_NODE_PORT)
    server = NodeLinkServer(port=args.port, beacon_to=beacon_to).start()
    try:
        while True:
            time.sleep(args.stats_every)
            server.log_stats()
    except KeyboardInterrupt:
        pass
    finally:
        server.log_stats()
        server.stop()


if __name__ == "__main__":
    main()
