"""Runs the agent beside the monitoring: automatically for High alerts, or when asked.

One background worker, so monitoring never waits for the LLM and only one thread writes.
"""
import queue
import threading
from datetime import timedelta

from agent import investigate_alert, resume, summarise
from scenarios import SECOND_LOOK
from stream import Frame, Telemetry, fuse

VIEW_FOR = {"outside": "main_gate", "main_gate": "main_gate", "driveway": "main_gate",
            "garage": "garage", "back_fence": "back_fence"}


def fly(pipeline, zone, world=SECOND_LOOK, travel_s=60, look_s=30):
    """Simulated flight. New frames go through the normal pipeline, like any others."""
    view, last = VIEW_FOR[zone], pipeline.last_packet.ts
    start, first_id = last + timedelta(seconds=travel_s), max(pipeline.seen_ids) + 1
    times = [start + timedelta(seconds=i) for i in range(look_s)]
    before = len(pipeline.rules.alerts)
    pipeline.run(fuse([Frame(first_id + i, ts, world[view]) for i, ts in enumerate(times)],
                      [Telemetry(ts, view, 20) for ts in times]))
    return start, times[-1], [a.alert_id for a in pipeline.rules.alerts[before:]]


class Analyst:
    def __init__(self, llm, max_auto=3, with_summary=True):
        self.llm, self.max_auto, self.autos = llm, max_auto, 0
        self.results, self.jobs, self.flying, self.summary = {}, queue.Queue(), False, None
        self.with_summary = with_summary

    def on_alert(self, alert):
        """Give this to Pipeline(on_alert=...). Returns at once."""
        if alert.severity != "high" or alert.category != "security" or self.flying or self.autos >= self.max_auto:
            return                           # alerts raised during a look belong to that investigation
        self.autos += 1
        self.request(alert.alert_id)

    def request(self, alert_id):
        self.results[alert_id] = "working"
        self.jobs.put(("investigate", alert_id, None))

    def decide(self, alert_id, approved):
        inv = self.results.get(alert_id)
        if getattr(inv, "status", "") != "awaiting_approval":
            return                           # someone already answered
        self.results[alert_id] = "working"
        self.jobs.put(("decide", alert_id, (inv, approved)))

    def start(self, pipeline):
        self.pipeline = pipeline
        if self.with_summary:
            self.jobs.put(("summary", None, None))
        threading.Thread(target=self._work, daemon=True).start()
        return self

    def _work(self):
        while True:
            self.do(*self.jobs.get())
            self.jobs.task_done()

    def do(self, kind, alert_id, extra):
        try:
            if kind == "summary":
                self.summary = summarise(self.pipeline.store, self.llm)
            elif kind == "investigate":
                self.results[alert_id] = investigate_alert(self.pipeline.store, self.llm, alert_id, allow_look=True)
            else:
                self.results[alert_id] = resume(*extra, self._fly)
        except Exception as e:
            self.results[alert_id] = f"failed: {type(e).__name__}: {e}"[:200]

    def _fly(self, zone):
        self.flying = True
        try:
            return fly(self.pipeline, zone)
        finally:
            self.flying = False
