# AI usage log

| When | What Anjali did | What AI did | Decided, changed or rejected by Anjali | How it was checked |
|---|---|---|---|---|
| 29 Dec | Discussed the assignment with ChatGPT | Explained concepts and suggested a hybrid architecture | Raised the core design ideas herself: recorded vs live input, choosing a vision model, one memory block per object, then log or alert. Linked them to her traffic detection and ESP32 projects | Not code, nothing to test |
| 29 Dec | Asked Claude to explain the assignment, then asked for reasoning on each decision instead of instructions | Explained concepts, proposed options for five decisions | Rejected the step-by-step quiz style. Asked why Agentic AI is needed at all | Discussion |
| 29 Dec | Asked for critical thinking on input and stream | **Claude wrote** `stream.py` and `test_stream.py`, and ran three experiments | Decisions D1 to D4 pending | 4 tests passed; experiments run by Claude, not yet by Anjali |
| 29 Dec, 5 PM | Set working rules (approval before each critical decision, decision records, journal, AI log) | Claude set up these three files and corrected its own telemetry experiment | Rules set by Anjali | Tests and experiments rerun |
| 29 Dec, 5:42 PM | Reviewed Claude's proposal with ChatGPT, then sent written approval of input decisions | Claude pointed out problems in ChatGPT's review; ChatGPT pointed out Claude's agent fallback was too weak | Approved D1, D2, D4. Questioned the 2 s limit. Chose structured events over captions. Required low-level simulated inputs | Not yet built |
| 29 Dec, 6 PM | Approved D3 and B1 to B6 with conditions | **Claude wrote** `observations.py`, `memory.py`, `scenarios.py`, `test_memory.py` and ran three experiments | Changed B5: unseen time is not presence, and a lost track is not an exit. Limited repeat-visit claims to reliable identity | 17 tests and 3 experiments run by Claude, not yet by Anjali |
| 29 Dec, 6:07 PM | Read an explanation of memory and storage from ChatGPT, then approved C1 to C5 | Claude found three gaps in that explanation. **Claude wrote** `alerts.py`, `storage.py`, `pipeline.py`, `test_alerts.py`, `app.py`, and ran three experiments | Approved relaxing the strict B5 rule after seeing the measured delay | 34 tests and 6 experiments run by Claude, not yet by Anjali |
| 29 Dec, 6:19 PM | Challenged the tests as too ideal and asked for worst cases. Approved AG1 to AG5 with conditions | **Claude wrote** the failure tests, the fixes, `tools.py`, `agent.py`, `gemini.py`, `test_agent.py`, `eval_agent.py` and the analyst part of `app.py`. ChatGPT suggested the failure categories | Required programmatic evidence checks, a labelled fallback, a trace, and a baseline comparison | 73 tests run by Claude. Gemini not run yet |
| 29 Dec, 6:32 PM | Approved the fixes with conditions and asked for a three-way comparison | **Claude wrote** the health alerts, rule switches, sighting trade-off experiment and three-way evaluation | Required explicit failure reporting, policy wording, and no Gemini claims from scripted tests | 77 tests run by Claude. Gemini not run yet |
| 29 Dec, 9:25 PM | Asked whether using the Gemini API alone is really agentic, then approved two additions | Claude proposed closing the loop. **Claude wrote** `analyst.py`, `test_analyst.py` and changes to `agent.py` and `app.py` | Approved automatic investigation and a drone look with human approval, ahead of real video | 86 tests run by Claude. Gemini not run yet |
| 29 Dec, 11:51 PM | Pointed to the bonus items and evaluation criteria | **Claude wrote** the dashboard, the checked one-sentence summary, the architecture picture and a report outline | To review | 87 tests and a visual check with a stand-in LLM, run by Claude. Gemini not confirmed |

## To fill in as we go
- Prompts worth showing in the video (keep screenshots):
- AI suggestions I rejected, and why:
- Code I changed myself:
