"""Dashboard. Every number and sentence comes from the database or a checked agent report."""
import json
import os
from datetime import datetime

import altair as alt
import pandas as pd
import streamlit as st

from agent import investigate
from analyst import Analyst
from gemini import Gemini
from pipeline import Pipeline
from scenarios import demo_day
from storage import Store

st.set_page_config(page_title="Drone Security Analyst", page_icon="🛰️", layout="wide")
MAX_RUNS = 10                                    # per visitor session, protects the free quota
ICON = {"high": "🔴 High", "medium": "🟠 Medium", "low": "🔵 Low"}
RED, ORANGE, BLUE, TEAL = "#E5604D", "#E0A03A", "#5B9BD5", "#4FB3BF"
ZONES = ["outside", "main_gate", "driveway", "garage", "back_fence"]


def nice(text):
    return str(text).replace("_", " ")


def get_llm():
    try:
        key, model = st.secrets.get("GEMINI_API_KEY", ""), st.secrets.get("GEMINI_MODEL", "")
    except Exception:                            # no secrets file on this machine
        key = model = ""
    key = key or os.environ.get("GEMINI_API_KEY", "")
    return Gemini(key, model or None, fallbacks=["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]) if key else None


@st.cache_resource(show_spinner="Replaying the simulated day...")
def load():
    """Shared by all visitors, so each High alert is investigated once, not once per visitor."""
    llm = get_llm()
    analyst = Analyst(llm) if llm else None
    pipeline = Pipeline(Store(), on_alert=analyst.on_alert if analyst else None).run(demo_day().packets())
    return pipeline, analyst.start(pipeline) if analyst else None


monitor, analyst = load()
db = monitor.store


def may_run():
    used = st.session_state.get("used", 0)
    if used >= MAX_RUNS:
        st.error("Limit reached for this session.")
        return False
    st.session_state["used"] = used + 1
    return True


def show(inv):
    r = inv.report
    if inv.source != "agent":
        st.warning(f"Standard template, not an AI investigation ({nice(inv.status)}). {inv.error}")
    st.markdown(f"**{r['answer']}**")
    if not r["evidence_sufficient"]:
        st.info("The records do not contain enough evidence.")
    left, right = st.columns(2)
    with left:
        for title, key in (("What was seen", "observed_facts"), ("Context", "context")):
            if r.get(key):
                st.markdown(f"**{title}**\n" + "\n".join(f"- {f['statement']} `{'` `'.join(f['evidence_ids'])}`" for f in r[key]))
    with right:
        if r["uncertainties"]:
            st.markdown("**Uncertain or missing**\n" + "\n".join(f"- {u}" for u in r["uncertainties"]))
        st.markdown(f"**Recommendation**\n\n{r['recommendation']}")
    with st.expander(f"How the agent worked: {inv.tool_calls} tool calls, {inv.seconds} s, {inv.model or 'no model'}"):
        for step in inv.trace:
            args = ", ".join(f"{k}={v}" for k, v in step["arguments"].items())
            st.markdown(f"{step['turn']}. `{step['tool']}({args})` → {step['result']}  \n"
                        f"Evidence: {', '.join(step['evidence'][:12]) or 'none new'}")


@st.fragment(run_every=5)
def summary():
    s = analyst.summary if analyst else None
    if s and s["source"] == "agent":
        st.info(f"**AI summary:** {s['text']}")
    elif s:
        st.info(f"**Summary (template, not AI):** {s['text']}")
    elif analyst:
        st.info("**AI summary:** being written...")


@st.fragment(run_every=3)
def investigations():
    for alert_id, inv in list(analyst.results.items()):
        with st.container(border=True):
            st.markdown(f"##### {alert_id} · {db.find('alerts', alert_id=alert_id)[0]['message']}")
            if isinstance(inv, str):
                st.write("Investigating..." if inv == "working" else inv)
            elif inv.status == "awaiting_approval":
                st.warning(f"The agent asks to send the drone to **{nice(inv.pending['zone'])}**. Reason: {inv.pending['reason']}")
                yes, no, _ = st.columns([2, 1, 3])
                if yes.button("Approve flight (simulated)", key=f"yes_{alert_id}", type="primary"):
                    analyst.decide(alert_id, True)
                    st.rerun()
                if no.button("Decline", key=f"no_{alert_id}"):
                    analyst.decide(alert_id, False)
                    st.rerun()
            else:
                show(inv)


st.title("Drone Security Analyst")
st.caption("One property, watched by one drone. Simulated frames and telemetry, not a live feed.")
summary()
alerts, events = db.find("alerts"), db.find("events")
for col, (label, n) in zip(st.columns(4), (("Frames indexed", db.count("frames")), ("Sightings", db.count("observations")),
                                           ("Events", len(events)), ("Alerts", len(alerts)))):
    col.metric(label, f"{n:,}", border=True)
overview, ai, log, frames, system = st.tabs(["Alerts", "AI analyst", "Activity log", "Frame search", "System"])

with overview:
    points = pd.DataFrame([{"time": a["captured_at"], "kind": f"{a['severity'].capitalize()} alert", "what": a["message"]} for a in alerts]
                          + [{"time": e["captured_at"], "kind": "Event", "what": e["log"]} for e in events])
    points["time"] = pd.to_datetime(points["time"])
    kinds = ["High alert", "Medium alert", "Low alert", "Event"]
    st.altair_chart(alt.Chart(points).mark_point(size=130, filled=True, opacity=0.9).encode(
        x=alt.X("time:T", title=None, axis=alt.Axis(format="%H:%M")), y=alt.Y("kind:N", title=None, sort=kinds),
        color=alt.Color("kind:N", scale=alt.Scale(domain=kinds, range=[RED, ORANGE, BLUE, TEAL]), legend=None),
        tooltip=[alt.Tooltip("time:T", format="%d %b %H:%M:%S"), "kind", "what"]).properties(height=170))
    levels = st.multiselect("Severity", list(ICON), default=list(ICON), format_func=ICON.get)
    for a in sorted(alerts, key=lambda a: (list(ICON).index(a["severity"]), a["captured_at"])):
        if a["severity"] in levels:
            with st.container(border=True):
                left, right = st.columns([5, 2])
                left.markdown(f"**{ICON[a['severity']]}** · {a['message']}")
                right.caption(f"{a['alert_id']} · {a['category']} · frames {', '.join(map(str, json.loads(a['evidence'])))}")
    st.caption("An alert means the property's rules were met. It does not mean the person is an intruder.")

with ai:
    if analyst is None:
        st.error("The AI analyst has no API key. Alerts, log and search still work.")
    else:
        with st.form("ask"):
            question = st.text_input("Ask about the recording", placeholder="What objects were in the video?", max_chars=300)
            chosen = st.selectbox("Or investigate an alert again", ["none", *(a["alert_id"] for a in alerts)],
                                  format_func=lambda i: next((f"{i}: {a['message']}" for a in alerts if a["alert_id"] == i), i))
            go = st.form_submit_button("Ask the analyst", type="primary")
        if go and question.strip() and may_run():
            with st.spinner("Investigating..."):
                st.session_state["inv"] = investigate(db, analyst.llm, question.strip())
        elif go and chosen != "none" and analyst.results.get(chosen) != "working" and may_run():
            analyst.request(chosen)
        if "inv" in st.session_state:
            with st.container(border=True):
                st.markdown(f"##### {st.session_state['inv'].task}")
                show(st.session_state["inv"])
        st.subheader("Automatic investigations")
        st.caption("Each High alert is investigated without a click. The drone flies only if you approve.")
        investigations()

with log:
    st.dataframe(pd.DataFrame([{"Time": e["captured_at"][:19], "Activity": e["log"], "Type": nice(e["type"]), "Zone": nice(e["zone"]),
                                "Evidence frames": ", ".join(map(str, json.loads(e["evidence"])))} for e in events]),
                 hide_index=True)

with frames:
    first, last = (datetime.fromisoformat(x[:19]) for x in db.query("SELECT MIN(captured_at), MAX(captured_at) FROM frames")[0])
    a, b, c = st.columns(3)
    kind = a.selectbox("Object", ["any", "truck", "car", "person"])
    zone = b.selectbox("Zone", ["any", *ZONES], format_func=nice)
    colour = c.selectbox("Colour", ["any", "blue", "red", "white", "black"])
    start, end = st.slider("Time", first, last, (first, last), format="DD MMM HH:mm")
    pick = lambda v: None if v == "any" else v
    rows = db.find("observations", start=start, end=end, limit=2000, object_type=pick(kind), zone=pick(zone), color=pick(colour))
    st.write(f"{len(rows):,} sightings" + (" (first 2,000)" if len(rows) == 2000 else ""))
    if rows:
        st.dataframe(pd.DataFrame([{"Frame": r["frame_id"], "Time": r["captured_at"][:19], "Object": " ".join(filter(None, (r["color"], r["object_type"]))),
                                    "Track ID": r["track_id"], "Zone": nice(r["zone"])} for r in rows]), hide_index=True, height=300)
    number = st.number_input("Open one frame", 1, db.count("frames"), rows[0]["frame_id"] if rows else 1)
    found = db.find("frames", frame_id=int(number))
    if found:
        f = found[0]
        with st.container(border=True):
            st.markdown(f"**Frame {f['frame_id']}** · {f['captured_at'][:19]} · drone at {nice(f['drone_view'])}, {f['altitude_m'] or '?'} m")
            st.code(f["content"] or "(nothing visible)", language=None)

with system:
    health = monitor.health_report()
    if any(health.values()):
        st.warning("Problems were found and recorded.")
    else:
        st.success("Every frame was read and saved.")
    for col, (k, v) in zip(st.columns(len(health)), health.items()):
        col.metric(nice(k).capitalize(), v)
    st.markdown("**How it works:** frame and telemetry → sightings → one memory block per object → events → alert rules → database. "
                "The AI analyst reads the database through fixed tools and can ask for another drone look. "
                "Rules raise the alerts, so monitoring keeps working without the AI.")
