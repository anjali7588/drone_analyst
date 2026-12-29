"""AG3: read-only tools. Every result gets an evidence ID the agent must cite.

F = frame, E = event, A = alert, S = search result (even "nothing found"), C = coverage check.
"""
import json
import re
from datetime import datetime

from observations import VIEWS

LIMIT = 20
ZONES = ["outside", "main_gate", "driveway", "garage", "back_fence"]
TYPES = ["entry", "exit", "prolonged_presence", "repeat_visit"]
S = {"type": "string"}


def _tool(name, description, required=(), **props):
    return {"name": name, "description": description,
            "parameters": {"type": "object", "properties": props, "required": list(required)}}


WHEN = {"start": {**S, "description": "YYYY-MM-DD HH:MM:SS"}, "end": {**S, "description": "YYYY-MM-DD HH:MM:SS"}}
OBJECT = {**S, "enum": ["truck", "car", "person"]}
ZONE = {**S, "enum": ZONES}
FACTS = {"type": "array", "items": {"type": "object", "required": ["statement", "evidence_ids"], "properties": {
    "statement": S, "evidence_ids": {"type": "array", "items": S}}}}

SCHEMAS = [
    _tool("get_alert", "One alert and the event behind it, if any.", ["alert_id"], alert_id=S),
    _tool("get_object_history", "Where and when one track ID was seen, as continuous stretches, plus its events.",
          ["track_id"], track_id=S),
    _tool("search_events", "Events such as entry and exit. repeat_visit is an extra note about an entry, not another entry.",
          type={**S, "enum": TYPES}, object_type=OBJECT, color=S, zone=ZONE, track_id=S, **WHEN),
    _tool("search_sightings", "Raw sightings grouped by object and zone. Use when events are not enough.",
          object_type=OBJECT, color=S, zone=ZONE, track_id=S, **WHEN),
    _tool("check_coverage", "When the camera was and was not watching a zone. Nothing seen while unwatched proves nothing.",
          ["zone", "start", "end"], zone=ZONE, **WHEN),
    _tool("submit_report", "Finish. Every fact must cite evidence IDs returned by the tools.",
          ["answer", "observed_facts", "uncertainties", "recommendation", "evidence_sufficient"],
          answer={**S, "description": "Direct answer in one or two sentences"}, observed_facts=FACTS, context=FACTS,
          uncertainties={"type": "array", "items": S}, recommendation=S,
          evidence_sufficient={"type": "boolean", "description": "false if the records cannot answer the task"}),
]

LOOK = _tool("request_drone_look", "Ask to send the drone to look at a zone again NOW. A human must approve. Use once, only "
             "when new footage could change your conclusion. It cannot show the past.", ["zone", "reason"],
             zone=ZONE, reason={**S, "description": "What the look should settle, in one sentence"})


class ToolError(Exception):
    pass


class Tools:
    """One instance per investigation. `evidence` holds everything retrieved so far."""

    def __init__(self, store):
        self.store, self.evidence, self.n = store, {}, 0

    def call(self, name, args):
        schema = next((s["parameters"] for s in SCHEMAS if s["name"] == name), None)
        if schema is None or name == "submit_report":
            raise ToolError(f"Unknown tool {name}")
        args = {k: v for k, v in (args or {}).items() if v not in (None, "")}
        for k in schema["required"]:
            if k not in args:
                raise ToolError(f"{name} needs {k}")
        for k, v in args.items():
            rule = schema["properties"].get(k)
            if rule is None:
                raise ToolError(f"{name} has no argument {k}")
            if not isinstance(v, str) or len(v) > 60:
                raise ToolError(f"{k} must be short text")
            if "enum" in rule and v not in rule["enum"]:
                raise ToolError(f"{k} must be one of {rule['enum']}")
        for k in ("start", "end"):
            if k in args:
                try:
                    args[k] = datetime.fromisoformat(args[k]).replace(tzinfo=None)
                except ValueError:
                    raise ToolError(f"{k} must look like 2026-12-28 22:00:00") from None
        return getattr(self, name)(**args)

    def _keep(self, record, *ids):
        for i in ids:
            self.evidence.setdefault(i, []).append(record)
        return record

    def _search_id(self, prefix, record):
        self.n += 1
        return self._keep({"id": f"{prefix}{self.n}", **record}, f"{prefix}{self.n}")

    def _event(self, r):
        frames = [f"F{f}" for f in json.loads(r["evidence"])]
        return self._keep({"id": r["event_id"], "type": r["type"], "time": r["captured_at"][:19],
                           "track_id": r["track_id"], "object": r["object_type"], "color": r["color"], "zone": r["zone"],
                           "frames": frames, "details": json.loads(r["details"]), "log": r["log"]}, r["event_id"], *frames)

    def get_alert(self, alert_id):
        rows = self.store.find("alerts", alert_id=alert_id)
        if not rows:
            raise ToolError(f"No alert {alert_id}")
        r = rows[0]
        out = self._keep({"id": alert_id, "rule": r["rule"], "severity": r["severity"], "time": r["captured_at"][:19],
                          "zone": r["zone"], "track_id": r["track_id"], "message": r["message"],
                          "frames": [f"F{f}" for f in json.loads(r["evidence"])]}, alert_id,
                         *(f"F{f}" for f in json.loads(r["evidence"])))
        if not r["event_id"]:
            return {"alert": out, "event": None}
        return {"alert": out, "event": self._event(self.store.find("events", event_id=r["event_id"])[0])}

    def get_object_history(self, track_id):
        rows = self.store.find("observations", track_id=track_id, limit=100_000)
        parts = self._stretches(rows)
        events = [self._event(e) for e in self.store.find("events", track_id=track_id, limit=LIMIT)]
        return self._search_id("S", {"track_id": track_id, "sightings": len(rows), "stretches": parts[:LIMIT],
                                     "stretches_not_shown": max(0, len(parts) - LIMIT), "events": events,
                                     "note": "First seen is not the same as arrived."})

    def search_events(self, **f):
        rows = self.store.find("events", limit=LIMIT + 1, **f)
        return self._search_id("S", {"query": _text(f), "events": [self._event(r) for r in rows[:LIMIT]],
                                     "more_exist": len(rows) > LIMIT})

    def search_sightings(self, **f):
        rows = self.store.find("observations", limit=100_000, **f)
        parts = self._stretches(rows)
        return self._search_id("S", {"query": _text(f), "sightings": len(rows),
                                     "track_ids": sorted({r["track_id"] for r in rows})[:LIMIT],
                                     "stretches": parts[:LIMIT], "stretches_not_shown": max(0, len(parts) - LIMIT)})

    def _stretches(self, rows, gap=3.5):
        open_, done = {}, []
        for r in rows:
            ts, key = datetime.fromisoformat(r["captured_at"]), (r["track_id"], r["zone"])
            s = open_.get(r["track_id"])
            if s and s["key"] == key and (ts - s["last"]).total_seconds() <= gap:
                s["last"], s["to"], s["last_frame"] = ts, r["captured_at"][:19], f"F{r['frame_id']}"
                continue
            s = {"key": key, "last": ts, "track_id": r["track_id"], "object": r["object_type"], "color": r["color"],
                 "zone": r["zone"], "from": r["captured_at"][:19], "to": r["captured_at"][:19],
                 "first_frame": f"F{r['frame_id']}", "last_frame": f"F{r['frame_id']}"}
            open_[r["track_id"]] = s
            done.append(s)
        out = [{k: v for k, v in s.items() if k not in ("key", "last")} for s in done]
        for s in out[:LIMIT]:
            self._keep(s, s["first_frame"], s["last_frame"])
        return out

    def check_coverage(self, zone, start, end, gap=3.5):
        if end <= start:
            raise ToolError("end must be after start")
        views = [v for v, zones in VIEWS.items() if zone in zones]
        rows = self.store.query(
            f"SELECT captured_at FROM frames WHERE status != 'unreadable' AND drone_view IN ({','.join('?' * len(views))})"
            " AND captured_at BETWEEN ? AND ? ORDER BY captured_at",
            (*views, str(start), str(end) + ".999"))
        times = [datetime.fromisoformat(r[0]) for r in rows]
        holes, watched, last = [], 0, start
        for ts in [*times, end]:
            step = (ts - last).total_seconds()
            if step > gap:
                holes.append({"from": str(last)[:19], "to": str(ts)[:19], "seconds": round(step)})
            else:
                watched += step
            last = ts
        return self._search_id("C", {"zone": zone, "from": str(start), "to": str(end), "watched_seconds": round(watched),
                                     "unwatched": holes[:LIMIT], "fully_watched": not holes})


def _text(f):
    return {k: str(v) for k, v in f.items()}


# ---------- AG4: does the evidence support the words? ----------

NEGATIVE = re.compile(r"\b(no|not|never|without|unknown|cannot|unconfirmed|wasn't|didn't)\b", re.I)
POLICY_TIMES = {"22:00", "06:00", "10:00"}          # restricted hours come from the rules, not from a record
JUDGEMENT = re.compile(r"\b(intruder|burglar|thief|trespasser|criminal|malicious)\b", re.I)


def check_report(report, evidence):
    """Returns a list of problems. Catches invented IDs, times, objects and unsupported entry or exit claims."""
    problems = []
    if not isinstance(report.get("answer"), str) or not report["answer"].strip():
        problems.append("answer is missing")
    if not isinstance(report.get("evidence_sufficient"), bool):
        problems.append("evidence_sufficient must be true or false")
    for k in ("observed_facts", "uncertainties"):
        if not isinstance(report.get(k), list):
            problems.append(f"{k} must be a list")
    facts = [f for k in ("observed_facts", "context") for f in (report.get(k) or []) if isinstance(report.get(k), list)]
    if report.get("evidence_sufficient") and not facts:
        problems.append("a sufficient answer needs at least one cited fact")
    for f in facts:
        text = f.get("statement", "") if isinstance(f, dict) else ""
        ids = f.get("evidence_ids") if isinstance(f, dict) else None
        if not text or not isinstance(ids, list) or not ids:
            problems.append(f"fact without evidence: {text!r}")
            continue
        missing = [i for i in ids if i not in evidence]
        if missing:
            problems.append(f"{missing} was never retrieved, cited for {text!r}")
            continue
        records = [r for i in ids for r in evidence[i]]
        blob = json.dumps(records)
        for clock in set(re.findall(r"\b\d{1,2}:\d{2}\b", text)):
            hour, minute = clock.split(":")
            options = {clock.zfill(5), f"{(int(hour) + 12) % 24:02d}:{minute}"}      # 1:29 AM or 10:05 PM
            if clock.zfill(5) not in POLICY_TIMES and not any(re.search(rf"[ T]{o}", blob) for o in options):
                problems.append(f"time {clock} is not in {ids}, cited for {text!r}")
        for track in set(re.findall(r"\b[TCP]\d+\b", text)) - set(ids):
            if f'"{track}"' not in blob:
                problems.append(f"object {track} is not in {ids}, cited for {text!r}")
        if not NEGATIVE.search(text):
            for words, kinds in ((r"\b(entered|arrived)\b", ("entry", "repeat_visit")), (r"\b(exited|departed)\b", ("exit",))):
                if re.search(words, text, re.I) and not any(f'"type": "{k}"' in blob for k in kinds):
                    problems.append(f"no {kinds[0]} event in {ids}, cited for {text!r}")
    everything = " ".join([str(report.get("answer")), str(report.get("recommendation")),
                           *(str(f.get("statement")) for f in facts if isinstance(f, dict))])
    if JUDGEMENT.search(everything):
        problems.append("describe what was seen, do not judge who the person is")
    return problems
