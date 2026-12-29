# Engineering journal

Only problems that really happened. Format: attempt, expected, observed, cause, options, fix, retest, lesson.

## Entry 1 (29 Dec, 5 PM): a test that agreed with the wrong answer by luck
- **Found by:** Claude, while reviewing its own experiment.
- **Attempting:** choose how old telemetry may be before we stop trusting it (decision D3).
- **Expected:** a longer limit should give more wrong locations.
- **Observed:** a 5 s limit gave 0 wrong frames and looked better than 2 s.
- **Cause:** the simulated drone always turned exactly 5 s after the signal dropped, so a 5 s limit could never be wrong.
- **Options:** pick a different fixed turn time (same problem, moved), or make the turn time random and average many runs.
- **Fix:** random turn time, 500 runs.
- **Retest:** the 5 s limit gives at least one wrong location in 19% of runs, the 2 s limit in 6%.
- **Lesson:** one hand-made scenario can favour a setting by accident. Vary the scenario before trusting the result.

## Entry 2 (29 Dec, 6 PM): the strict presence rule makes alerts late
- **Found by:** an experiment Claude ran on the approved design. All tests passed, so tests alone did not show it.
- **Attempting:** check that never counting unseen time still gives useful loitering alerts.
- **Expected:** a small delay when some detections are missed.
- **Observed:** at 80% detection, 5 minutes of presence was reported after 7 min 51 s on average.
- **Cause:** one missed frame creates a 2 s gap, and the whole gap is thrown away. At 80% detection only 64% of neighbouring frame pairs are both seen (0.8 x 0.8).
- **Options:** keep the strict rule; bridge gaps of up to 2 missed frames; lower the 5 minute limit.
- **Fix:** Anjali approved bridging gaps of up to 2 missed frames (Approval C1). It assumes the person stayed during those 2 to 3 seconds.
- **Retest:** 5 min 08 s at 80% detection.
- **Lesson:** a rule can be correct and still cost too much. Measure the cost.

## Entry 3 (29 Dec, evening): the system passed our tests but failed under imperfect input
- **Raised by:** Anjali, who asked why only ideal cases were being considered.
- **Attempting:** run 18 failure scenarios on the version that had passed all 34 tests.
- **Expected:** some weak results.
- **Observed:** 11 failed. A repeated frame, an unreadable frame, a failed database write and a restart each crashed it. A person walking in at night raised no alert.
- **Error examples:** `UNIQUE constraint failed: frames.frame_id`, `UNIQUE constraint failed: events.event_id`.
- **Cause:** the tests used clean input made to match our own rules. The rules covered vehicles entering at night but forgot people.
- **Fix:** see R1 in the decision record.
- **Retest:** 17 of 19 passed at first, 19 of 21 after two failure-reporting cases were added. Two are left open on purpose: a truck whose ID changes while entering, and a person who hides for 40 s every 4 min.
- **Lesson:** passing your own tests shows the code does what you thought of, not that you thought of enough.

## Entry 4 (29 Dec, 9:30 PM): the dashboard and the agent corrupted each other's reads
- **Found by:** Claude, running the app with a stand-in LLM. All earlier tests used one thread.
- **Attempting:** let the agent investigate in the background while the dashboard refreshes.
- **Expected:** both read the database normally.
- **Observed:** `ValueError: alerts has no column alert_id`, although the column exists.
- **Cause:** both threads shared one SQLite connection. Running a query and reading its rows are two steps, and the other thread could step in between.
- **Evidence:** 4 threads, 6,000 reads: 415 errors and 146 wrong answers. The wrong answers are worse, because nothing crashes.
- **Options:** one connection per thread (does not work simply with an in-memory database), or one lock around every read and write.
- **Fix:** one lock, and all reads go through `Store.query`.
- **Retest:** the same 6,000 reads gave 0 errors and 0 wrong answers. Added as an automated test.
- **Cost:** reads wait for each other. Many users would need a server database.
- **Lesson:** adding a background worker changes the rules for code that was already tested.

## Entry 5 (30 Dec, 12:11 AM): the first real Gemini investigation failed halfway
- **Found by:** Anjali, running the app with her own key.
- **Attempting:** automatic investigation of alert A003 with gemini-3.5-flash.
- **Expected:** a finished investigation.
- **Observed:** 2 tool calls worked, then `llm_error` after 131.75 s. The labelled template appeared and monitoring kept working.
- **Cause:** not confirmed. The app did not show the error text, which was a design mistake. The long time suggests slow or overloaded replies.
- **Fix:** show the error, retry slow replies, ask for lower thinking, and in the app switch to a lighter model if needed. The evaluation never switches model, so its results stay comparable.
- **Retest with Gemini:** _pending_
- **Lesson:** a fallback that hides the reason keeps the system safe but makes it hard to repair.

## Entry 6 (30 Dec, 12:12 AM): the agent ran out of turns, partly because our checker was too strict
- **Found by:** Anjali, on alert A004 with real Gemini.
- **Attempting:** automatic investigation of alert A004.
- **Expected:** a finished report within 6 turns.
- **Observed:** 5 tool calls, then `step_limit` after 60.8 s and the labelled template.
- **Investigation:** Claude ran correct statements through the evidence checker. It wrongly rejected frames that were listed inside an alert the agent had read, and mentions of the restricted hours. Whether this caused this exact failure is not confirmed, because the trace was not saved.
- **Cause found in the design:** nothing reserved turns for writing or correcting the report.
- **Fix:** accept frames shown in a retrieved alert or event, accept restricted hours and AM/PM times, and keep the last two turns for the report only.
- **Retest:** correct statements accepted, invented frames and times still rejected. With Gemini: _pending_
- **Lesson:** a safety check can fail in both directions. Test that it accepts true statements, not only that it rejects false ones.
