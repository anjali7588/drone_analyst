"""C4, C5: SQLite. Every processed frame is indexed, even empty ones."""
import json
import sqlite3
import threading
from datetime import datetime

from memory import to_log

TABLES = """
CREATE TABLE IF NOT EXISTS frames(
  frame_id INTEGER PRIMARY KEY, captured_at TEXT NOT NULL, processed_at TEXT NOT NULL,
  drone_view TEXT NOT NULL, altitude_m REAL, telemetry_age_s REAL, content TEXT, objects INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'ok');      -- ok, late, unreadable
CREATE TABLE IF NOT EXISTS observations(
  id INTEGER PRIMARY KEY, frame_id INTEGER NOT NULL REFERENCES frames(frame_id), captured_at TEXT NOT NULL,
  track_id TEXT NOT NULL, object_type TEXT NOT NULL, color TEXT, zone TEXT NOT NULL,
  position TEXT, confidence REAL, source TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events(
  event_id TEXT PRIMARY KEY, type TEXT NOT NULL, captured_at TEXT NOT NULL, track_id TEXT NOT NULL,
  object_type TEXT NOT NULL, color TEXT, zone TEXT NOT NULL, evidence TEXT NOT NULL, details TEXT, log TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS alerts(
  alert_id TEXT PRIMARY KEY, rule TEXT NOT NULL, severity TEXT NOT NULL, category TEXT NOT NULL,
  captured_at TEXT NOT NULL, created_at TEXT NOT NULL, zone TEXT NOT NULL, track_id TEXT,
  event_id TEXT REFERENCES events(event_id), evidence TEXT NOT NULL, message TEXT NOT NULL);
"""
INDEXES = """
CREATE INDEX IF NOT EXISTS i_frames_time ON frames(captured_at);
CREATE INDEX IF NOT EXISTS i_obs_object ON observations(object_type, captured_at);
CREATE INDEX IF NOT EXISTS i_obs_zone ON observations(zone, captured_at);
CREATE INDEX IF NOT EXISTS i_obs_track ON observations(track_id, captured_at);
CREATE INDEX IF NOT EXISTS i_obs_frame ON observations(frame_id);
CREATE INDEX IF NOT EXISTS i_events_time ON events(captured_at);
"""


def iso(ts):
    return ts.isoformat(sep=" ", timespec="milliseconds")   # full date, so midnight sorts


class Store:
    def __init__(self, path=":memory:", indexes=True):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()    # the dashboard and the agent share this connection
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(TABLES + (INDEXES if indexes else ""))

    def save(self, p, observations, events, alerts, status="ok"):
        """One frame and everything it caused, saved together or not at all."""
        now = iso(datetime.now())
        with self.lock, self.db:
            content = p.content if isinstance(p.content, str) else None   # images are not stored here
            self.db.execute("INSERT INTO frames VALUES(?,?,?,?,?,?,?,?,?)",
                            (p.frame_id, iso(p.ts), now, p.zone, p.altitude_m, p.telemetry_age_s,
                             content, len(observations), status))
            self.db.executemany(
                "INSERT INTO observations(frame_id,captured_at,track_id,object_type,color,zone,position,"
                "confidence,source) VALUES(?,?,?,?,?,?,?,?,?)",
                [(o.frame_id, iso(o.captured_at), o.track_id, o.object_type, o.color, o.zone,
                  json.dumps(o.position) if o.position else None, o.confidence, o.source) for o in observations])
            self.db.executemany("INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?)",
                [(e.event_id, e.type, iso(e.ts), e.track_id, e.object_type, e.color, e.zone,
                  json.dumps(e.evidence), json.dumps(e.details), to_log(e)) for e in events])
            self.db.executemany("INSERT INTO alerts VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                [(a.alert_id, a.rule, a.severity, a.category, iso(a.ts), now, a.zone, a.track_id,
                  a.event_id, json.dumps(a.evidence), a.message) for a in alerts])

    def save_alerts(self, alerts):
        """For health alerts, which can happen without a new frame."""
        now = iso(datetime.now())
        with self.lock, self.db:
            self.db.executemany("INSERT INTO alerts VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                [(a.alert_id, a.rule, a.severity, a.category, iso(a.ts), now, a.zone, a.track_id,
                  a.event_id, json.dumps(a.evidence), a.message) for a in alerts])

    def query(self, sql, values=()):
        """Every read goes through here, so two threads never mix their results."""
        with self.lock:
            return self.db.execute(sql, values).fetchall()

    def find(self, table, start=None, end=None, limit=500, **filters):
        """find("observations", object_type="truck", zone="main_gate", start=..., end=...)"""
        if table not in ("frames", "observations", "events", "alerts"):
            raise ValueError(f"Unknown table: {table}")
        columns = {r["name"] for r in self.query(f"PRAGMA table_info({table})")}
        where, values = [], []
        for name, value in filters.items():
            if name not in columns:
                raise ValueError(f"{table} has no column {name}")
            if value is not None:
                where.append(f"{name} = ?")
                values.append(value)
        for op, ts in ((">=", start), ("<=", end)):
            if ts is not None:
                where.append(f"captured_at {op} ?")
                values.append(iso(ts))
        sql = f"SELECT * FROM {table}" + (" WHERE " + " AND ".join(where) if where else "")
        return [dict(r) for r in self.query(sql + " ORDER BY captured_at LIMIT ?", (*values, limit))]

    def count(self, table):
        return self.query(f"SELECT COUNT(*) FROM {table}")[0][0]
