# Architecture decisions

Status: **Proposed** (recommended, not agreed) → **Approved** (Anjali agreed) → **Validated** (tested after approval).

| ID | Decision | Status |
|---|---|---|
| D1 | Input source | Approved |
| D2 | Frame sampling rate | Approved as a starting value, not proven optimal |
| D3 | Joining telemetry to frames | Approved as a starting value, not proven optimal |
| D4 | Which clock to use | Approved |
| B1-B6 | Memory and behaviour recognition | Approved; validated on simulated data only |
| C1-C5 | Alerts, storage and index | Approved; validated on simulated data only |
| R1 | Changes after robustness tests | Built at Anjali's request to cover worst cases; rules 6 to 8 are new |
| AG1-AG5 | Analyst agent | Approved; code tested with a scripted LLM, **not yet run with Gemini** |
| AG6-AG7 | Automatic investigation and drone second look | Approved; code tested with a scripted LLM, **not yet run with Gemini** |

---

## D1. Input source
- **Status:** Approved (29 Dec)
- **Problem:** Production would receive live drone video. No drone is available, and tests must be repeatable.
- **Alternatives:**
  - Text frames only: fast and fully controlled, but the "vision" answer is typed in, so vision is not tested.
  - Recorded video only: tests real vision, but rare cases such as lost telemetry are hard to stage.
  - Webcam or live stream: truly live, but not aerial and not repeatable.
  - Text frames plus recorded video, both replayed through one interface.
- **Recommendation:** the last option. Text tests the logic, video tests the vision.
- **Trade-off:** two sources to maintain.
- **Validation:** the same `Frame` type is produced by both sources. Four stream tests pass on text input. The video reader was checked on a generated 10 s clip only (10 frames, correct times). **No real drone footage tested yet.**
- **Limitations:** replay is not a live drone link. Packet loss, network delay and stream drops are not reproduced.
- **Production:** add a live source that yields the same `Frame` type.
- **Anjali's decision and reason:** Synthetic frames and telemetry are the mandatory baseline; recorded video is an extension through a separate adapter, with one common observation format.

## D2. Frame sampling rate
- **Status:** Approved as a starting value, not proven optimal (29 Dec)
- **Problem:** at 30 FPS one drone produces 2,592,000 frames a day.
- **Alternatives:** every frame; fixed 1 per second; one per 5 to 10 seconds; adaptive (sample more when something moves).
- **Recommendation:** fixed 1 per second.
- **Trade-off:** very brief appearances can be missed, and tracking is harder with larger gaps between frames.
- **Validation (simulated, 20,000 random visits per cell):**

| One frame every | Frames/day | 2 s visit seen | 5 s visit seen | 20 s visit seen |
|---|---|---|---|---|
| 1/30 s | 2,592,000 | 100% | 100% | 100% |
| 1 s | 86,400 | 100% | 100% | 100% |
| 5 s | 17,280 | 40% | 100% | 100% |
| 10 s | 8,640 | 20% | 50% | 100% |

- **Limitations:** assumes the model detects the object in every sampled frame. Real detectors miss some. Tracking quality at 1 FPS is not tested yet.
- **Production:** adaptive sampling.
- **Anjali's decision and reason:** Start at 1 FPS for recorded video and keep it configurable. Index every processed frame, not every source frame.

## D3. Joining telemetry to frames
- **Status:** Approved as a starting value, not proven optimal (29 Dec)
- **Problem:** video and telemetry arrive at different rates, and telemetry can stop while the drone keeps moving.
- **Alternatives:** always use the last reading; use the last reading only if recent, otherwise "unknown"; interpolate between readings (needs the next reading, so it adds delay).
- **Recommendation:** last reading, at most 2 s old, otherwise "unknown".
- **Trade-off:** more frames marked "unknown", in exchange for fewer wrong locations.
- **Validation (simulated, 60 frames, 20 s telemetry loss, drone turns at a random moment, average of 500 runs):**

| Accept readings up to | Correct | Wrong zone | Unknown | Runs with any wrong zone |
|---|---|---|---|---|
| no limit | 50.5 | 9.5 | 0.0 | 94% |
| 10 s | 47.7 | 2.3 | 10.0 | 46% |
| 5 s | 44.5 | 0.5 | 15.0 | 19% |
| 2 s | 41.9 | 0.1 | 18.0 | 6% |
| 1 s | 41.0 | 0.0 | 19.0 | 0% |

- **Limitations:** simulated telemetry. The zone is where the drone is looking, not the object's exact position, which would need camera angle and geometry.
- **Production:** use camera orientation and GPS to place objects on a map.
- **Anjali's decision and reason:** Configurable 2 s tolerance. Prefers showing uncertainty to assigning an unreliable location.

## D4. Which clock to use
- **Status:** Approved (29 Dec)
- **Problem:** loitering depends on duration, and a slow model finishes frames late.
- **Alternatives:** time the frame was processed; time the camera captured it.
- **Recommendation:** capture time, stored as a full date and time so midnight sorts correctly.
- **Trade-off:** depends on the camera clock being right.
- **Validation (simulated, person really stays 200 s, model takes 2 s per frame at 1 FPS):** capture time gives 200 s and no alert; processing time gives 400 s and a false alert at a 300 s limit.
- **Limitations:** clock drift between drone and server is not handled.
- **Production:** synchronise clocks.
- **Anjali's decision and reason:** Capture time for reasoning; keep processing time as well, to measure latency.

---

## B1 to B6. Memory and behaviour recognition
- **Status:** all Approved (29 Dec), B5 with changes. Tested on simulated data only; ByteTrack and video are not built yet
- **Direction chosen by Anjali:** structured, object-centric, trajectory-based pipeline, instead of captions or LLM interpretation. 3 to 4 event types first.

| ID | Recommendation | Main alternative | Limitation | Validation planned |
|---|---|---|---|---|
| B1 Observation schema | One record for both inputs: frame, capture time, object ID, type, colour, zone, optional position, confidence | Separate formats per input | Position is empty for text frames | Both adapters pass the same schema test |
| B2 Identity | IDs supplied in simulated data; ByteTrack for video | BoT-SORT | Simulated IDs are perfect, so they do not test tracking. IDs do not survive separate visits in real video | Count ID changes on the video clip |
| B3 Memory | One block per object: active, lost, closed; all observations also saved | Rebuild from the database each frame | Open blocks are lost if the program stops | Lifecycle tests |
| B4 Behaviour | Zone changes plus time in zone | Line crossing in pixels | Only finds behaviours we define | Compare with expected events, stateless versus stateful |
| B5 Gaps | Under 30 s same visit; longer closes it; drone away pauses the timer; hovering clip only | Treat any gap as leaving | 30 s is a guess | Test several gap limits |
| B6 Events | One row per change, with evidence frame IDs | Text log only | More tables | Every event must link to real frames |

**References listed by Anjali (to be read before citing):** ByteTrack (ECCV 2022), BoT-SORT (2022), Identifying Loitering Behavior with Trajectory Analysis (WACV Workshop 2024), NVIDIA DeepStream analytics, SlowFast Networks, Video-LLaVA.

### Conditions Anjali set
- Unseen time never counts as confirmed presence. 30 s is a track-expiry setting, not proof of presence.
- Losing a track is never an exit. An unknown zone never causes a transition.
- "Same vehicle returned" only when identity is reliable. In video, say "visually similar".
- ByteTrack is a practical first choice, not a proven best tracker for aerial footage.

### How it works
- `outside` and the inside zones are definite sides; `main_gate` is the boundary. Entry = outside, then inside, by the same tracked object. Exit is the reverse.
- If the gate itself was not seen, the event is still recorded but does not claim "through the main gate".
- Prototype assumption: a table says which zones the camera sees from each drone post. It separates "missed" from "drone was elsewhere".

### Results (simulated, seed 1; `python test_memory.py`)
All tests passed when this was approved (4 stream, 13 memory).

**Counting truck entries, truth 3, 90% of sightings detected, 200 runs**

| Method | Average count | Exactly right |
|---|---|---|
| Every sighting inside | 53.9 | 0% |
| Compare with previous frame only | 7.9 | 0% |
| Object memory | 3.0 | 100% |

**When 5 minutes of presence is reported, 100 runs** (the strict rule was later relaxed, see C1)

| Sightings detected | Strict | Bridge up to 2 missed frames |
|---|---|---|
| 100% | 5 min 00 s | 5 min 00 s |
| 95% | 5 min 33 s | 5 min 00 s |
| 90% | 6 min 11 s | 5 min 01 s |
| 80% | 7 min 51 s | 5 min 08 s |

**Tracks created for one person (truth 1)**

| Expiry | 5 s gap | 20 s gap | 45 s gap | 90 s gap |
|---|---|---|---|---|
| 10 s | 1 | 2 | 2 | 2 |
| 30 s | 1 | 1 | 2 | 2 |
| 60 s | 1 | 1 | 1 | 2 |

This test cannot show the danger of a long expiry (merging two different people), because simulated IDs are never wrong. So it does not prove that longer is better.

### Known limitations
- Memory blocks are lost on restart. Saved history is not (see C4).
- An object flickering between two zones restarts its stay timer.
- At 1 frame per second ByteTrack may lose fast objects. Not measured yet.
- Missed detections are simulated as independent; real ones often come in runs.

---

## C1 to C5. Alerts, storage and index
- **Status:** Approved (29 Dec, 6:07 PM), including three fixes listed below. Tested on simulated data only.

| ID | Decision | Main alternative | Limitation |
|---|---|---|---|
| C1 Short misses | Gaps of up to 2 missed frames count as present (3.5 s limit at 1 FPS). Both seen time and total time are shown. Changes B5 | Strict rule: 5 min reported at 7 min 51 s with 80% detection | Assumes the person stayed for those 2 to 3 seconds |
| C2 Rules | Five rules in plain Python | LLM decides: can vary, hard to test | Finds only what we define. A guard on patrol can trigger rules 1 and 2 |
| C3 Repeats | Same object and rule: quiet for 10 min, then a reminder if it continues | Alert on every event | In video a new track ID restarts the quiet time |
| C4 Storage | SQLite: frames, observations, events, alerts. Each frame saved as one unit | One table | One writer at a time; many drones would need a server database |
| C5 Index | Every processed frame, including empty ones | Only frames with objects | Table grows by 86,400 rows per drone per day at 1 FPS |

**Rules:** (1) High: person at gate 5+ min, 10 PM to 6 AM. (2) High: person at back fence, any time. (3) Medium: vehicle enters, 10 PM to 6 AM. (4) Medium, safety: vehicle blocks gate 5+ min. (5) Low: gate not watched 10+ min at night, once per gap.

**Three fixes approved with C:** rule 5 is checked on every frame, because no event triggers it; an alert may link to frames without an event; full dates everywhere, with the database rebuilt at startup.

**Found while building:** someone who arrives at 21:50 creates the 5 minute event at 21:55, before restricted hours. A rule that reads only new events would never alert. Rules 1 and 4 therefore read the live memory block on every frame. Tested.

### Results (simulated, seed 1; `python test_alerts.py`)
34 automated tests pass in total.

**200 people at the gate at night, half staying over 5 min, 90% detected**

| Logic | Precision | Recall | False alarms | Messages sent |
|---|---|---|---|---|
| Alert whenever a person is seen | 50% | 100% | 100 | 66,963 |
| Approved rules | 100% | 100% | 0 | 100 |

Read with care: the 50% follows from the half-and-half mix, "loitering" is defined by our own 5 min rule, the simple method has no repeat limit, and stays between 270 and 330 s were left out.

**Search among 500,000 observations (one run on the build machine):** 38.02 ms without index, 0.86 ms with index, same 298 rows.

### Limitation of rule 5
Rules run when a frame arrives. If the whole feed stops, the gap is reported only when the next frame comes. Production needs a separate timer.

---

## R1. Changes after robustness tests (29 Dec, evening)
Anjali questioned whether tests on our own ideal scenarios prove enough. 18 failure scenarios were run on the first version: **11 failed** (4 crashes, 5 missed alerts, 1 false alert, 1 silent loss of location). The list then grew to 19 (a confidence test added with its fix) and 21 (feed and unreadable-frame failures, added when Anjali asked for them). 19 of 21 pass. Only the first 18 have a before-and-after comparison. Full table: `ROBUSTNESS.md`.

| Change | Reason | Cost |
|---|---|---|
| Rule 6, High: person inside at night | A person walking in at night raised nothing | Residents and guards trigger it |
| Rule 7, Medium: gate occupied 5+ min while IDs change | One ID change hid a 400 s stay | Several passers-by in a row can trigger it, and the message says so |
| Rule 8, Medium: drone location unknown 1+ min | Zone alerts stopped silently | None found |
| Rules 2 and 6 need 2 sightings | One false detection raised a High alert | Alert is 1 s later |
| Sightings under 40% confidence are stored but not used | False detections | Real but faint people may be missed. 40% is untested on real video |
| Duplicate, late and unreadable frames handled; failed writes retried | Crashes | Late frames do not count for timing |
| IDs continue after restart | Crash on restart | Object memory is still lost |

### Conditions Anjali set on these changes
- **Policy, not proof:** night alerts say what was seen and that it meets this property's policy. They never say a person is an intruder. Hours, limits and individual rules can be changed or switched off in `Policy`.
- **Two different claims:** `person_waiting_at_gate` (rule 1) means one tracked person was confirmed there for 5+ min. `gate_occupied_at_night` (rule 7) means only that the gate was not empty while track IDs changed. It is Medium, names no person, and says it may be one person or several.
- **Two sightings, measured (simulated, 70% detection, 0.1% false detections):** false alerts fall from 4.3 to 0.0 an hour, but a 2 s visit is caught 47% of the time instead of 89%, and a 5 s visit 97% instead of 100%. We accept missing very short visits to keep High alerts believable. A property that prefers the opposite can set `min_sightings` to 1.
- **No silent loss:** a failed write raises a High `storage_failing` alert and the evidence waits in memory for a retry. A silent feed raises `video_feed_silent`, and unreadable frames in a row raise `frames_unreadable`. The dashboard shows the counts. Remaining gap: a crash while the database is failing loses what is in memory.

## AG1 to AG5. Analyst agent
- **Status:** Approved (29 Dec). Built. Gemini is conditional on access and tool calling working.

| ID | Decision | Alternative | Limitation |
|---|---|---|---|
| AG1 | One ReAct loop in plain Python (`agent.py`) | Fixed steps, multi-agent, LangGraph | Quality depends on the model |
| AG2 | Runs on an alert or a question, never inside monitoring | Every frame | See AG6 |
| AG3 | 5 read-only tools with checked arguments, 20 results at most | LLM writes SQL | Cannot answer what no tool covers |
| AG4 | Structured report, checked by code | Free text | Checks IDs, times, object IDs, entry and exit words, and labels such as "intruder". It cannot check every meaning. Uncertainties are not checked |
| AG5 | 6 steps, trace saved, labelled template fallback | No limit | A long investigation is cut off |

- **Model and settings:** to be recorded after `python gemini.py` succeeds. Tool mode ANY, default temperature.
- **Tests:** 21 agent tests and 9 tests of AG6 and AG7, with a scripted stand-in for the LLM (invented evidence, wrong times, endless loop, API down, bad tool calls, hostile text). These test our code, not Gemini.
- **Evaluation: three approaches, same 12 tasks and database (`eval_agent.py`)**
  1. Template: one fixed lookup, fixed text. Result: 3 of 12 correct, 0 of 4 insufficient-evidence cases admitted.
  2. Fixed retrieval, then the LLM writes. _Pending: needs Gemini._
  3. ReAct agent that chooses its tools. _Pending: needs Gemini._
- Approach 2 is the important rival: it always gets history and camera coverage and passes the same report checks. If it matches the agent, dynamic tool choice has not shown added value on these tasks, and the report must say so.
- One run per task, 12 tasks written by us, scored by text matching. This is indicative only.

## AG6 and AG7. Closing the loop (approved 29 Dec, 9:25 PM)
**Why:** Anjali asked whether calling an LLM API is enough to be agentic. Until then the agent could only read old records. Now it can ask for an action and use the result: observe, reason, act, observe again.

| ID | Decision | Alternative | Limitation |
|---|---|---|---|
| AG6 Automatic start | High security alerts go to a queue; one background worker investigates them. 3 automatic runs at most, shared by all visitors | Operator clicks each time; or investigate inside monitoring, which would block it | In the replay the whole day is loaded first, so the agent can also see records from after the alert |
| AG7 Drone second look | The agent may ask once per investigation to look at a zone again. It stops until a human approves or declines. New frames go through the normal pipeline | Fly without asking: unsafe. Only recommend: loop stays open | **The flight is simulated.** What the drone finds is written in `scenarios.py`; the agent sees only the returned frames |

- AG5 changed: 6 turns, plus enough to leave 3 after a look (8 at most).
- Alerts raised during a look do not start another investigation, so there is no endless chain.
- The look tool is switched off in the three-way comparison, so all approaches see the same evidence.

## E1. Dashboard and summary
- **Status:** Built after Anjali pointed to the bonus items. Awaiting her review.
- Five tabs: alerts, AI analyst, activity log, frame search, system health. Alerts come first, because that is what an owner needs first.
- The one-sentence summary is written by the LLM from events and alerts, passes the same evidence checks, and falls back to a labelled template.
- **Real video and ByteTrack (approved in B2) were not built.** Time went to closing the agent loop. Vision is simulated.
