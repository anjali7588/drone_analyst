"""Joins the parts: frame -> observations -> memory -> events -> alerts -> database.

One bad frame or one failed write must never stop the monitoring, and never pass silently.
"""
import sqlite3
from collections import Counter
from types import SimpleNamespace

from alerts import AlertEngine
from memory import Memory
from observations import from_text


class Pipeline:
    def __init__(self, store, perceive=from_text, config=None, policy=None, min_confidence=0.4, on_alert=None):
        self.store, self.perceive, self.min_confidence = store, perceive, min_confidence
        self.memory, self.rules = Memory(config), AlertEngine(policy)
        self.memory.first_event_no = store.count("events") + 1
        self.rules.first_alert_no = store.count("alerts") + 1
        self.seen_ids = {r[0] for r in store.query("SELECT frame_id FROM frames")}
        self.last_ts = None
        self.unsaved = []                # waiting to be written again
        self.health = Counter()          # duplicate, late, unreadable, db_error
        self.bad_in_row, self.last_packet = 0, None
        self.on_alert = on_alert         # must return at once, for example a queue's put

    def step(self, packet):
        """Returns (new events, new alerts). Alerts do not wait for the database."""
        first = len(self.rules.alerts)
        events = self._step(packet)
        new = self.rules.alerts[first:]
        if self.on_alert:
            for alert in new:
                self.on_alert(alert)
        return events, new

    def check_feed(self, now):
        """Call from a timer while the drone is flying. Catches a feed that stops completely."""
        p, first = self.last_packet, len(self.rules.alerts)
        if p and (now - p.ts).total_seconds() >= self.rules.p.feed_silent_s:
            self._health_alert("video_feed_silent", "high", SimpleNamespace(ts=now, frame_id=p.frame_id),
                               f"No video since {p.ts:%H:%M:%S}, nothing is being watched")
        return self.rules.alerts[first:]

    def health_report(self):
        """unsaved_frames above 0 means evidence exists only in memory and would be lost in a crash."""
        kinds = ("duplicate", "late", "unreadable", "db_error")
        return {**{k: self.health[k] for k in kinds}, "unsaved_frames": len({b[1][0].frame_id for b in self.unsaved if b[0] == "save"})}

    def _health_alert(self, rule, severity, packet, message):
        first = len(self.rules.alerts)
        self.rules._send(rule, severity, "health", packet, "unknown", None, message, evidence=[packet.frame_id])
        new = self.rules.alerts[first:]
        if new:
            self._write("save_alerts", new)

    def _step(self, packet):
        if packet.frame_id in self.seen_ids:
            self.health["duplicate"] += 1
            return []
        self.seen_ids.add(packet.frame_id)
        if self.last_packet is None or packet.ts >= self.last_packet.ts:
            self.last_packet = packet
        try:
            seen = self.perceive(packet)
        except Exception:
            self.health["unreadable"] += 1
            self._save(packet, [], [], [], "unreadable")   # recorded, but never as "empty"
            self.bad_in_row += 1
            if self.bad_in_row >= self.rules.p.unreadable_in_row:
                self._health_alert("frames_unreadable", "medium", packet,
                                   f"{self.bad_in_row} unreadable frames in a row, nothing can be seen")
            return []
        self.bad_in_row = 0
        if self.last_ts and packet.ts < self.last_ts:
            self.health["late"] += 1
            self._save(packet, seen, [], [], "late")       # kept as evidence, not used for timing
            return []
        self.last_ts = packet.ts
        usable = [o for o in seen if o.confidence is None or o.confidence >= self.min_confidence]
        events = self.memory.step(packet.ts, packet.zone, usable)
        alerts = self.rules.step(packet, usable, self.memory, events)
        self._save(packet, seen, events, alerts, "ok")
        return events

    def _save(self, *batch):
        if not self._write("save", *batch):
            self._health_alert("storage_failing", "high", batch[0],
                               "Database write failed, evidence is only in memory until it recovers")

    def _write(self, method, *args):
        """Writes in order. Whatever fails stays queued and is tried again with the next frame."""
        self.unsaved.append((method, args))
        while self.unsaved:
            method, args = self.unsaved[0]
            try:
                getattr(self.store, method)(*args)
            except sqlite3.Error:
                self.health["db_error"] += 1
                return False
            self.unsaved.pop(0)
        return True

    def run(self, packets):
        for p in packets:
            self.step(p)
        return self
