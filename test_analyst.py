"""The full loop: observe, reason, act with approval, observe again. Scripted LLM, not Gemini."""
import json
import time

from agent import investigate_alert, resume, summarise
from analyst import Analyst, fly
from pipeline import Pipeline
from scenarios import demo_day
from storage import Store
from test_agent import Script, report

LOOK = ("request_drone_look", {"zone": "back_fence", "reason": "Is the person still there?"})
ALERT = ("get_alert", {"alert_id": "A004"})


def demo(**kw):
    return Pipeline(Store(), **kw).run(demo_day().packets())


def test_look_waits_for_a_human():
    p = demo()
    frames = p.store.count("frames")
    inv = investigate_alert(p.store, Script(ALERT, LOOK, report()), "A004", allow_look=True)
    assert inv.status == "awaiting_approval" and inv.pending["zone"] == "back_fence"
    assert p.store.count("frames") == frames              # nothing flew yet


def test_approved_look_brings_new_evidence():
    p = demo()
    llm = Script(ALERT, LOOK, report("P4 was at the back fence at 02:06", ["F15461"]))
    inv = resume(investigate_alert(p.store, llm, "A004", allow_look=True), True, lambda z: fly(p, z))
    assert inv.status == "completed", inv.rejected
    assert "P4" in llm.sent[-1] and "P4" not in llm.sent[-2]     # learned only after the flight
    assert "SECOND_LOOK" not in llm.sent[-1]
    assert [r["track_id"] for r in p.store.find("alerts", rule="person_at_back_fence")] == ["P2", "P4"]


def test_declined_look_changes_nothing():
    p = demo()
    frames, llm = p.store.count("frames"), Script(ALERT, LOOK, report(ids=["A004"], statement="A person was seen"))
    inv = resume(investigate_alert(p.store, llm, "A004", allow_look=True), False, lambda z: 1 / 0)
    assert inv.status == "completed" and p.store.count("frames") == frames
    assert "declined by the operator" in llm.sent[-1]


def test_only_one_look_and_it_still_ends():
    p = demo()
    inv = investigate_alert(p.store, Script(LOOK), "A004", allow_look=True)
    inv = resume(inv, True, lambda z: fly(p, z))
    assert (inv.status, inv.source) == ("step_limit", "fallback_template")
    assert sum(s["result"] == "waiting for a human" for s in inv.trace) == 1


def test_look_on_the_last_turn_leaves_room_to_answer():
    p = demo()
    llm = Script(*[ALERT] * 5, LOOK, ALERT, report(ids=["A004"], statement="A person was seen"))
    inv = resume(investigate_alert(p.store, llm, "A004", allow_look=True), True, lambda z: fly(p, z))
    assert inv.status == "completed"


def test_look_is_not_offered_unless_allowed():
    p = demo()
    inv = investigate_alert(p.store, Script(LOOK, report(ids=["A004"])), "A004", max_steps=1)
    assert "Unknown tool" in inv.trace[0]["result"]


def test_high_alerts_start_investigations_without_waiting():
    class Slow(Script):
        def __call__(self, *a):
            time.sleep(0.3)
            return super().__call__(*a)
    analyst = Analyst(Slow(RuntimeError("503")))
    started = time.perf_counter()
    p = demo(on_alert=analyst.on_alert)
    analyst.start(p)
    assert time.perf_counter() - started < 5 and set(analyst.results) == {"A003", "A004"}
    analyst.jobs.join()
    assert {i.source for i in analyst.results.values()} == {"fallback_template"}


def test_alerts_from_a_look_do_not_start_a_chain():
    analyst = Analyst(Script(ALERT, LOOK, report(ids=["A004"], statement="A person was seen")), max_auto=9, with_summary=False)
    p = demo(on_alert=analyst.on_alert)
    analyst.jobs, analyst.results = type(analyst.jobs)(), {}     # only follow A004 here
    analyst.start(p).request("A004")
    analyst.jobs.join()
    analyst.decide("A004", True)
    analyst.decide("A004", True)                                 # a second click does nothing
    analyst.jobs.join()
    assert analyst.results["A004"].status == "completed" and list(analyst.results) == ["A004"]
    assert json.loads(p.store.find("alerts", track_id="P4")[0]["evidence"])


def test_dashboard_and_agent_can_read_together():
    import threading
    store, wrong = demo().store, []

    def read():
        for _ in range(300):
            try:
                if len(store.find("alerts", alert_id="A003")) != 1:
                    wrong.append("missing row")
            except Exception as e:
                wrong.append(repr(e))
    threads = [threading.Thread(target=read) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert wrong == []


def test_summary_is_checked_and_falls_back():
    store = demo().store
    good = ("submit_summary", {"sentence": "A person stayed at the gate at 00:03.", "evidence_ids": ["A003"]})
    bad = ("submit_summary", {"sentence": "An intruder came at 04:44.", "evidence_ids": ["A003"]})
    assert summarise(store, Script(good))["source"] == "agent"
    assert summarise(store, Script(bad, good))["source"] == "agent"
    assert summarise(store, Script(bad))["source"] == "template"
    assert summarise(store, Script(RuntimeError("503")))["source"] == "template"
