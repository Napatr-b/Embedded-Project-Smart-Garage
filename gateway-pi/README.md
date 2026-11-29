# Raspberry Pi 5 gateway

Python, standard library only so far. Runs on the Pi (Raspberry Pi OS 64-bit) and, for testing, on any laptop.

| File | What it does |
|---|---|
| `garage_protocol.py` | Node frame format (same bytes as `shared/protocol/garage_protocol.h`), payload decoding, discovery beacon |
| `node_link.py` | Receives node frames over Wi-Fi UDP, ACKs, drops duplicates, counts loss, tracks online/offline, broadcasts the discovery beacon |
| `tests/` | pytest: frames checked against `shared/protocol/test-vectors.json` (made by the C code), tracker logic, end-to-end UDP with simulated loss |

## Test without the sensor node board

Two terminals from the repo root, on the same machine or the same Wi-Fi:

```
python gateway-pi/node_link.py
python tools/fake_node.py                 # simulated nodes 2 and 3, finds the gateway from its beacon
python tools/fake_node.py --drop 0.2      # 20 % of sends lost: watch the retries recover them (E4)
```

The gateway prints each frame, `ONLINE` / `OFFLINE` per node and a `delivery=` line every 10 s (the packet delivery metric for the report).

On Windows, allow Python through the firewall when asked (private networks), or incoming UDP is blocked. On Windows use `python`; on the Pi use `python3`.

## With the real node

1. Node: copy `sensor-node/include/secrets.example.h` to `secrets.h` and set the hotspot name and password (2.4 GHz; on iPhone turn on "Maximize Compatibility"). Build and upload.
2. Pi (or laptop) on the same hotspot: `python3 gateway-pi/node_link.py`.
3. The node prints `[link] gateway found at ...` and its LED blinks once per ACKed frame.
4. Scalability demo: real node 1 plus `python3 tools/fake_node.py` (nodes 2 and 3) at the same time.

If the node never finds the gateway, the hotspot may block broadcasts. Use `--beacon-to <subnet broadcast>` (e.g. `172.20.10.15` on an iPhone hotspot), or set `GATEWAY_IP` in the node's `secrets.h`.

## Tests

```
pip install pytest
python -m pytest gateway-pi/tests
```

After changing `shared/protocol/garage_protocol.h`, regenerate the vectors (command at the top of `shared/protocol/make_test_vectors.c`).
