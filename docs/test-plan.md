# Test plan

## Test cases
| # | Case | Type | Steps | Expected | Result |
|---|---|---|---|---|---|
| T1 | Parking events reach Supabase | normal | | | |
| T2 | Enrolled face opens door | normal | | | |
| T3 | Unknown face, door stays closed + LINE alert | edge | | | |
| T4 | Person in the doorway when auto-close is due: door stays open | edge | | | |
| T5 | Node link lost and restored (node powered off / out of range) | failure | | | |
| T6 | Wi-Fi down 5 min, then back: buffered data replayed | failure | | | |
| T7 | Gateway (Pi) power loss, service auto-recovers | failure |
| T8 | Node reboot (SEQ resets to 0), no false loss count | edge |
| T9 | Door does not reach the hall sensor within the timeout: Fault + alert | failure | | | |

## Metrics (at least 3, repeated, mean + min/max)
| Metric | Method | Runs | Mean | Min | Max |
|---|---|---|---|---|---|
| End-to-end latency (sensor -> dashboard) | | | | | |
| Packet delivery rate (node -> gateway) | | | | | |
| Face recognition accuracy | Per-frame match rate at threshold 0.37 (see Face Recognition bench results) | 1 enrolled + 3 unknown, 50 frames each | Enrolled 80 % matched; unknown 0 % matched | | |
| Uptime (24 h run) | | | | | |

## Face Recognition bench results (29 Nov 2026, preliminary)

Setup: Raspberry Pi 5, USB webcam at 1280x720 MJPG (24.9 FPS measured). YuNet `face_detection_yunet_2023mar` detects on a 320x180 copy (score threshold 0.8); SFace `face_recognition_sface_2021dec` embeds the aligned face; cosine similarity against one enrolled embedding (mean of 20 samples). Scripts: `gateway-pi/face_detect_check.py`, `gateway-pi/enroll.py`, `gateway-pi/recognize_check.py`. Night, indoor room lighting.

| Check | Frames | Result |
|---|---|---|
| Webcam capture | 60 | 1280x720, 24.9 FPS |
| Face detection (YuNet), one person facing the camera | 100 | Face found in 100/100 frames, 23.6 FPS |

Recognition, 50 frames per person, best-match cosine score per frame with a face:

| Person | Frames with a face | Score min | Score mean | Score max | Frames matched at 0.37 |
|---|---|---|---|---|---|
| Enrolled member | 50 | 0.232 | 0.449 | 0.649 | 40/50 (80 %) |
| Unknown person A | 50 | 0.074 | 0.163 | 0.256 | 0/50 |
| Unknown person B | 17 | 0.164 | 0.238 | 0.360 | 0/17 |
| Unknown person C | 37 | 0.089 | 0.142 | 0.213 | 0/37 |

Recognition throughput: 21.5 to 21.9 FPS (detection + recognition on every frame).

Notes:
- Threshold chosen: **0.37**. OpenCV's default of 0.363 and a trial value of 0.30 were too close to unknown person B (max 0.360); at 0.30 person B was matched in 2 frames.
- Per-frame matching is not the door decision. The gateway opens only when several consecutive frames match (planned: 3 of the last 5), so occasional low frames from the enrolled member and occasional high frames from others do not change the outcome.
- Frames with no face (persons B and C) came from people not facing the camera directly. Mount the webcam at face height, pointed at where people stand, with light in front of them.
- To repeat before the report: re-enroll in good lighting, keep all 20 samples and match against the best one, test 3 to 5 more people including the demo room lighting, then re-check the threshold.
