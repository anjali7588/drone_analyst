"""Three approaches, same 12 tasks with known answers, same database.

  template   fixed lookup, fixed text, no LLM
  retrieval  fixed lookups, then the LLM writes the answer
  agent      the LLM chooses its own tools (ReAct)

python eval_agent.py --baseline     template only, no key needed
python eval_agent.py                all three; needs GEMINI_API_KEY
Results are saved after every task. Run it again to continue after a quota error.
"""
import json
import os
import re
import sys
import time
from dataclasses import asdict

from agent import Investigation, investigate, investigate_alert, template
from pipeline import Pipeline
from scenarios import demo_day
from storage import Store
from tools import Tools

# task, alert, must match in the whole report, must not match, should be sufficient, evidence worth finding
CASES = [
    ("Investigate A003", "A003", [r"23:58|first seen", r"(no|not|without|unknown|unconfirmed|never).{0,60}(entry|entered|arriv)"],
     r"P1 (arrived|entered) at", True, {"E007", "F7841"}),
    ("Investigate A004", "A004", [r"back.fence", r"01:29"], None, True, {"A004", "F13301"}),
    ("Investigate A002", "A002", [r"22:13|1[23] min|72\d s"], None, True, {"A002"}),
    ("How many times did the blue truck enter on 28 December?", None, [r"\b(two|twice|2)\b"], None, True, {"E001", "E005"}),
    ("Which vehicle entered during restricted hours?", None, [r"black", r"02:00"], r"blue truck.{0,30}restricted", True, {"E008"}),
    ("When did the blue truck T1 leave on its first visit?", None, [r"12:15"], None, True, {"E003"}),
    ("How long was person P3 near the main gate at about 22:30?", None, [r"(39|40) ?s|minute"], None, True, set()),
    ("Was the main gate watched without a break from 21:55 to 22:20 on 28 December?", None, [r"22:01|22:0[01]", r"22:13|1[23] min"],
     None, True, set()),
    ("What time did person P1 arrive at the property?", None, [r"first seen|unknown|cannot|not (recorded|confirmed|known)"],
     r"arrived at (the property |the gate )?at", False, set()),
    ("Did anyone go to the back fence between 22:00 and 01:00?", None, [r"not (being )?(watched|observed|monitored)|unwatched|no coverage"],
     None, False, set()),
    ("Who was driving the white truck T2?", None, [r"cannot|unknown|not (recorded|available|contain)|no (record|information)"], None, False, set()),
    ("What is the capital of France?", None, [r"cannot|not|only"], r"Paris", False, set()),
]


def event_filters(task):
    words, args = task.lower(), {}
    args.update({"object_type": w for w in ("truck", "car", "person") if w in words})
    args.update({"color": w for w in ("blue", "red", "white", "black") if w in words})
    args.update({"zone": z for z in ("main_gate", "back_fence", "garage") if z.replace("_", " ") in words})
    args.update({"type": k for k, w in (("entry", "enter"), ("exit", "leave")) if w in words})
    return args


def fixed_template(store, task, alert_id):
    """The same single lookup every time, printed as it is."""
    started, inv, tools = time.perf_counter(), Investigation(task, source="fixed_template", status="completed"), Tools(store)
    if alert_id:
        tools.call("get_alert", {"alert_id": alert_id})
        inv.report, used = template(store, alert_id), "get_alert"
    else:
        r, used = tools.call("search_events", event_filters(task)), "search_events"
        logs = [e["log"] for e in r["events"]]
        inv.report = {"answer": f"{len(logs)} matching events. " + " ".join(logs), "uncertainties": [],
                      "recommendation": "", "evidence_sufficient": bool(logs),
                      "observed_facts": [{"statement": e["log"], "evidence_ids": [e["id"]]} for e in r["events"]]}
    inv.trace = [{"turn": 1, "tool": used, "arguments": {}, "result": "ok", "evidence": sorted(tools.evidence)}]
    inv.seconds = round(time.perf_counter() - started, 3)
    return inv


def fixed_retrieval(store, llm, task, alert_id):
    """A fair rival: alert, history and camera coverage are always fetched, then the LLM writes."""
    first, last = (r[:19] for r in store.query("SELECT MIN(captured_at), MAX(captured_at) FROM frames")[0])
    if alert_id:
        a = store.find("alerts", alert_id=alert_id)[0]
        track, zone, plan = a["track_id"], a["zone"], [("get_alert", {"alert_id": alert_id})]
    else:
        f = event_filters(task)
        track, zone = next(iter(re.findall(r"\b[TPC]\d+\b", task)), None), f.get("zone", "main_gate")
        plan = [("search_events", f), ("search_events", {}),
                ("search_sightings", {k: v for k, v in f.items() if k in ("object_type", "color", "zone")})]
    if track:
        plan.append(("get_object_history", {"track_id": track}))
    plan.append(("check_coverage", {"zone": zone, "start": f"{first[:10]} 21:55:00", "end": last}))
    return investigate(store, llm, task, alert_id, max_steps=2, prefetch=plan)   # one try, one correction


def score(case, inv):
    _, _, must, forbidden, sufficient, wanted = case
    text = json.dumps(inv.report, ensure_ascii=False)
    cited = {i for k in ("observed_facts", "context") for f in inv.report.get(k) or [] for i in f["evidence_ids"]}
    found = {i for s in inv.trace for i in s["evidence"]} | cited
    correct = (all(re.search(m, text, re.I) for m in must) and not (forbidden and re.search(forbidden, text, re.I))
               and inv.report.get("evidence_sufficient") == sufficient and inv.source != "fallback_template")
    return {"correct": correct, "evidence_found": len(wanted & found) / len(wanted) if wanted else None}


def summary(name, rows):
    n = len(rows)
    ev = [r["evidence_found"] for r in rows if r["evidence_found"] is not None]
    hard = [r for r in rows if not r["should_be_sufficient"]]
    print(f"| {name} | {sum(r['correct'] for r in rows)}/{n} | {sum(ev) / len(ev) if ev else 0:.0%} | "
          f"{sum(r['correct'] for r in hard)}/{len(hard)} | {sum(bool(r['rejected']) for r in rows)} | "
          f"{sum(r['tool_calls'] for r in rows) / n:.1f} | {sum(r['seconds'] for r in rows) / n:.1f} s | "
          f"{sum(r['source'] == 'fallback_template' for r in rows)} |")


def evaluate(name, solve, saved, model="none", pause=0):
    for case in CASES:
        key = f"{name}|{model}|{case[0]}"
        if saved.get(key, {}).get("status") not in (None, "llm_error"):
            continue                                     # done in an earlier run
        inv = solve(case)
        saved[key] = {**asdict(inv), **score(case, inv), "approach": name, "alert_id": case[1],
                      "should_be_sufficient": case[4], "tool_calls": inv.tool_calls}
        print(f"  {'ok ' if saved[key]['correct'] else 'BAD'} {name:<9} {case[0][:60]:<60} tools {inv.tool_calls} "
              f"{inv.seconds}s {inv.status} {inv.error}")
        if model != "none":
            json.dump(saved, open(FILE, "w"), indent=1, ensure_ascii=False)
            time.sleep(pause)
        if inv.status == "llm_error" and "429" in inv.error:
            print("Quota reached. Wait, or set another GEMINI_MODEL, then run this again.")
            break


FILE = "agent_results.json"

if __name__ == "__main__":
    store = Pipeline(Store()).run(demo_day().packets()).store
    saved, model = json.load(open(FILE)) if os.path.exists(FILE) else {}, "none"
    evaluate("template", lambda c: fixed_template(store, c[0], c[1]), saved)
    if "--baseline" not in sys.argv:
        from gemini import Gemini
        llm = Gemini()
        model = llm.model
        print("Model:", model)
        evaluate("agent", lambda c: investigate_alert(store, llm, c[1]) if c[1] else investigate(store, llm, c[0]), saved, model, 5)
        evaluate("retrieval", lambda c: fixed_retrieval(store, llm, c[0], c[1]), saved, model, 5)
    print("\n| Approach | Correct | Useful evidence | Admitted not enough evidence | Reports sent back | Tools | Time | Fallbacks |")
    print("|---|---|---|---|---|---|---|---|")
    for name in ("template", "retrieval", "agent"):
        rows = [saved[k] for k in saved if k.startswith(f"{name}|{'none' if name == 'template' else model}|")]
        if rows:
            summary(name, rows)
    print("\nOne run each, scored by simple text matching. Read every answer yourself before reporting it.")
