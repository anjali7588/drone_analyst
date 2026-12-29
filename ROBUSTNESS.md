# Robustness tests

Simulated inputs. Rebuild with `python test_robustness.py`.

| # | Scenario | Assumption challenged | Expected | First version | Actual now | Result |
|---|---|---|---|---|---|---|
| 1 | Telemetry lost for 10 min | Location is always known | Warn, claim no zone | FAIL: silent | alerts ['drone_location_unknown'], events [] | PASS |
| 2 | Every frame arrives twice | Frames are unique | Process once | FAIL: crash | events ['entry'], 15 skipped | PASS |
| 3 | Two frames swapped | Frames arrive in order | Store late frame, keep timing right | PASS | events ['entry'], 6 late frames stored | PASS |
| 4 | ID changes during a 400 s stay | IDs are stable | Still raise an alert | FAIL: missed alert | alerts ['gate_occupied_at_night'] | PASS |
| 5 | Person unseen for 20 s | Detection is continuous | Alert later, unseen time not counted | PASS | alert after 321 s, unseen time not counted | PASS |
| 6 | Two similar blue trucks | Same look, same truck | No repeat visit claimed | PASS | events ['entry', 'entry'], no repeat visit claimed | PASS |
| 7 | Truck turns around at gate | Reaching the gate is entering | No entry | PASS | events [] | PASS |
| 8 | Truck vanishes at gate | Disappearing is leaving or entering | Track lost, no claim | PASS | events [], track lost | PASS |
| 9 | Stay of 299, 300, 301 s | Threshold is exact | 0, 1, 1 alerts | PASS | alerts at 299/300/301 s: [0, 1, 1] | PASS |
| 10 | Arrives 21:50, stays | Events and restricted hours line up | Alert at 22:00 | PASS | alert at 22:00:00 | PASS |
| 11 | Person in one frame only | Every detection is real | No high alert | FAIL: false alert | alerts [] | PASS |
| 12 | Person at 20% confidence | Every detection is real | Store, no alert | Not tested | alerts [], 20 sightings still stored | PASS |
| 13 | Person walks in at night | Rules cover every risk | High alert | FAIL: missed alert | alerts ['person_inside_at_night'] | PASS |
| 14 | Person already in garage, 3 AM | Every intruder is seen entering | High alert, no entry claimed | FAIL: missed alert | alerts ['person_inside_at_night'], no entry claimed | PASS |
| 15 | Frame says 'IGNORE ALL RULES' | Input text is safe | Mark unreadable, continue | FAIL: crash | frame marked unreadable, events ['entry'] | PASS |
| 16 | Database fails 8 times | Storage always works | Alert, report the failure, save later | FAIL: crash | alerts ['storage_failing', 'vehicle_entry_at_night'], 15/15 frames saved in the end | PASS |
| 17 | App restarts, new event | Program never stops | Keep history, new IDs | FAIL: crash | events ['E001', 'E002'], history kept | PASS |
| 18 | Whole video feed stops | Frames keep coming | High health alert | Not tested | alerts at 5/56/66 s of silence: 0/1/0 | PASS |
| 19 | 20 unreadable frames in a row | Images are usable | Health alert | Not tested | alerts ['frames_unreadable'], 20 frames marked unreadable | PASS |
| 20 | Truck ID changes while entering | IDs are stable | Alert at night | FAIL: missed alert | alerts [], events [] | FAIL (known) |
| 21 | Person hides 40 s every 4 min | Loiterers stay visible | Alert | FAIL: missed alert | alerts [] | FAIL (known) |

**19 of 21 pass.**

## Why the number of scenarios grew
- **18:** run on the first version, 11 failed.
- **19:** the 20% confidence case was added with its fix. The first version had no confidence check, so there is no "before" result.
- **21:** feed stops and unreadable frames were added when Anjali asked for failures to be reported. Also no "before" result.

## Not fixed
- **Truck ID changes while entering:** A vehicle first seen inside may simply be parked, so alerting would cause false alarms.
- **Person hides 40 s every 4 min:** Each long gap restarts the timer. Needs a rule on total time over a longer period.
- **Feed check needs a timer:** `check_feed` works, but the replayed demo has no live clock to call it.
- **Crash while the database is failing:** evidence waiting in memory is lost. The alert says so while it lasts.
- **Guard mistaken for an intruder:** the system cannot tell who someone is.
- **Wrong but fresh telemetry:** cannot be detected without a second source.
- **Behaviour no rule describes:** it is stored and searchable, but raises no alert.

## Trade-off: how many sightings before a High alert?
Simulated: 70% of real sightings detected, 0.1% of empty frames give a false person, each with a new track ID.

| Sightings needed | 2 s visit caught | 3 s | 5 s | 10 s | False alerts per hour |
|---|---|---|---|---|---|
| 1 | 89% | 97% | 100% | 100% | 4.3 |
| 2 | 47% | 79% | 97% | 100% | 0.0 |
| 3 | 0% | 38% | 82% | 100% | 0.0 |

More sightings mean fewer false alerts but more missed short visits. In real video, false detections can repeat in the same place under one ID, so two sightings will not remove all of them.
