# Raspberry Pi 5 gateway: design review

Review date: 28 Nov 2026. Reviewed against [Smart_Garage_Handoff.md](Smart_Garage_Handoff.md) and [PLAN.md](PLAN.md).

**Verdict:** the architecture is sound. Moving Face Recognition to Python/OpenCV on a Pi 5, keeping the existing frame protocol and porting the door state machine with its host tests are all good choices, and the plan fits the 8 Dec deadline. Six issues should be settled before the Pi gateway code is written.

## Summary

| Area | Rating |
|---|---|
| Overall architecture | Good |
| Node link (D1 = Wi-Fi UDP) | Good; needs Pi address discovery |
| Face pipeline (YuNet + SFace) | Good; must run in its own thread |
| Doorway safety interlock | Needs fixing (issue 1) |
| Servo drive | Hardware PWM or PCA9685, plus a torque test (issue 2) |
| Remote commands over MQTT | No retained commands; add command ID + expiry (issue 4) |

## Issues to fix before coding

### 1. The doorway interlock watches for the wrong signal (M7)

The rule "no closing while the camera sees a person" relies on face detection. A person facing away, a hand, or the car under the door has no face, so the door can close on them. The ultrasonic is in the bay, not the doorway, so it does not cover this.

**Fix:** block closing on any motion in a doorway region of the frame (frame differencing on a cropped ROI, about 20 lines of OpenCV). Add "car entering or leaving" from the bay ultrasonic as a second interlock.

### 2. Servo: jitter and holding torque

- `gpiozero` on the Pi 5 uses software PWM, which jitters. Use hardware PWM (`dtoverlay=pwm,pin=18,func=2` in `/boot/firmware/config.txt`, driven with the `rpi-hardware-pwm` library) or a PCA9685 over I2C (safest).
- With a top-hinged flap the servo holds the door's weight for the whole time it is open. An SG90 is likely to buzz and overheat; test it early (D3) and plan for an MG996R.
- Fail-safe: if the Pi crashes or loses power, gravity closes the door. State this in the report. Close slowly under software control, and drive the servo to the closed angle first at boot so it does not jerk.

### 3. Face Recognition must not block the rest of the gateway

A single loop (grab frame → recognise → handle node packets → MQTT) delays ACKs while recognition runs. The node then retries and the delivery-rate metric drops.

Proposed structure:

```
camera thread ─▶ latest frame ─▶ vision thread
                                    │ events
node UDP thread ──────────────────▶ │
MQTT thread (commands) ───────────▶ ▼
                          event queue
                              │
                     door controller
                (sole owner of servo + hall)
                              │
         MQTT / SQLite / Supabase / LINE (outbound)
```

- Only the door controller touches the servo, so a face event and a remote command can never race.
- Detection at 320×240; run SFace only after a face has stayed in view for a few frames (as already planned).

### 4. MQTT commands must never be retained

A retained `open` command would replay when the Pi reconnects or reboots and open the door. Every command carries a command ID and an expiry time; the gateway drops stale or already-seen commands and always applies the local interlocks first. Pair this with D6 (per-user broker login, topic ACL allowing only authorised users to publish commands).

### 5. The local loop must work without internet

Face → recognition → servo → hall confirmation must never wait on MQTT, Supabase or LINE. Outbound cloud calls go through the SQLite buffer (E4). A dropped hotspot at the demo must not stop the door.

For D1 (Wi-Fi UDP), the node needs the Pi's address. Either reserve a fixed IP for the Pi on the hotspot/router, or have the Pi broadcast a discovery packet every few seconds and the node learns the Pi's IP from it. Do not rely on `.local` resolution from the ESP32.

### 6. Timestamps after an offline boot

The Pi has no RTC battery by default. If it boots without internet, buffered events get wrong timestamps. Either make the service wait for time sync (`systemd-time-wait-sync`) or fit the Pi 5 RTC battery.

## Recommended upgrade

Add a second hall sensor and magnet at the open position. This gives real "open" confirmation, removes the "unconfirmed open" special case from the contract and dashboard, and strengthens M7. Cost is about ฿30.

## Smaller points

- Run the systemd service as the normal user, not root; add the user to the `gpio`, `video` and `i2c` groups.
- SQLite in WAL mode to reduce corruption on power loss.
- `python3-opencv` from apt on Raspberry Pi OS (Trixie) is new enough for YuNet/SFace. Keep the model files pinned in the repo.
- List photo spoofing as a known limitation in the report (liveness detection is out of scope).
