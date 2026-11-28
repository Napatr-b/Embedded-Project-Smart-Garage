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
| Face recognition accuracy | | | | | |
| Uptime (24 h run) | | | | | |
