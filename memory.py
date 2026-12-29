"""B3 to B6: one memory block per object, turned into structured events."""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from observations import VIEWS

OUTSIDE = {"outside"}
INSIDE = {"driveway", "garage", "back_fence"}      # main_gate is the boundary: neither


@dataclass
class Config:
    track_expiry_s: float = 30      # unseen longer than this: track is lost
    max_step_s: float = 3.5         # C1: bridges up to 2 missed frames at 1 FPS
    presence_s: float = 300         # confirmed time in one zone that makes an event


@dataclass
class Event:
    event_id: str
    type: str                       # entry, exit, prolonged_presence, repeat_visit
    ts: datetime
    track_id: str
    object_type: str
    color: Optional[str]
    zone: str
    evidence: list                  # frame IDs
    details: dict = field(default_factory=dict)


@dataclass
class Block:
    track_id: str
    object_type: str
    color: Optional[str]
    source: str
    first_seen: datetime
    last_seen: datetime
    status: str = "present"         # present, unobserved, lost
    why_unseen: Optional[str] = None  # missed, drone_elsewhere, view_unknown
    zone: str = "unknown"           # last KNOWN zone
    last_zone_known: bool = False   # was the latest sighting in a known zone?
    path: list = field(default_factory=list)       # (zone, first frame there)
    side: Optional[str] = None      # last definite side: outside or inside
    side_frame: Optional[int] = None
    gate_frame: Optional[int] = None  # gate sighting since that side
    stay_start: Optional[datetime] = None
    confirmed_s: float = 0
    stay_frames: list = field(default_factory=list)
    presence_reported: bool = False


class Memory:
    def __init__(self, config: Config = None):
        self.cfg = config or Config()
        self.active: dict = {}
        self.closed: list = []
        self.events: list = []
        self.first_event_no = 1         # higher after a restart, so IDs never repeat

    def step(self, ts, drone_view, observations) -> list:
        """Process one frame. Returns only the NEW events."""
        before = len(self.events)
        for key, b in list(self.active.items()):
            if (ts - b.last_seen).total_seconds() > self.cfg.track_expiry_s:
                b.status = "lost"                  # lost is not an exit
                self.closed.append(self.active.pop(key))
        seen = set()
        for o in observations:
            key = (o.source, o.track_id)
            seen.add(key)
            self._update(key, o)
        for key, b in self.active.items():
            if key not in seen and ts > b.last_seen:
                b.status = "unobserved"
                visible = VIEWS.get(drone_view)
                b.why_unseen = ("view_unknown" if visible is None else
                                "missed" if b.zone in visible else "drone_elsewhere")
        return self.events[before:]

    def _update(self, key, o):
        b = self.active.get(key)
        if b is None:
            b = self.active[key] = Block(o.track_id, o.object_type, o.color, o.source,
                                         o.captured_at, o.captured_at)
            gap = None
        else:
            gap = (o.captured_at - b.last_seen).total_seconds()
            if gap <= 0:
                return                             # repeated or late frame
        b.last_seen, b.status, b.why_unseen = o.captured_at, "present", None
        if o.zone == "unknown":
            b.last_zone_known = False              # no transition, no dwell time
            return

        if o.zone != b.zone:                       # zone change: a new stay begins
            b.zone = o.zone
            b.path.append((o.zone, o.frame_id))
            b.stay_start, b.confirmed_s = o.captured_at, 0
            b.stay_frames, b.presence_reported = [], False
        elif b.last_zone_known and gap <= self.cfg.max_step_s:
            b.confirmed_s += gap                   # only watched time counts
        b.last_zone_known = True
        b.stay_frames.append(o.frame_id)
        self._crossing(b, o)

        if b.confirmed_s >= self.cfg.presence_s and not b.presence_reported:
            b.presence_reported = True
            n = len(b.stay_frames)
            self._emit("prolonged_presence", b, o, o.zone,
                       sorted({b.stay_frames[i * (n - 1) // 4] for i in range(5)}),
                       confirmed_s=round(b.confirmed_s),
                       elapsed_s=round((o.captured_at - b.stay_start).total_seconds()))

    def _crossing(self, b, o):
        side = "outside" if o.zone in OUTSIDE else "inside" if o.zone in INSIDE else None
        if side is None:
            b.gate_frame = b.gate_frame or o.frame_id
            return
        if b.side and b.side != side:
            evidence = [f for f in (b.side_frame, b.gate_frame, o.frame_id) if f]
            details = {"via": "main_gate" if b.gate_frame else None}
            if side == "outside":
                self._emit("exit", b, o, o.zone, evidence, **details)
            else:
                self._entry(b, o, evidence, details)
        b.side, b.side_frame, b.gate_frame = side, o.frame_id, None

    def _entry(self, b, o, evidence, details):
        earlier = [e for e in self.events if e.type == "entry"]
        same = [e for e in earlier if e.track_id == b.track_id]
        if b.source != "simulated":                # video IDs do not survive visits
            same = []
            details["similar_earlier_entries"] = [
                e.event_id for e in earlier if b.color and
                (e.object_type, e.color) == (b.object_type, b.color)]
        entry = self._emit("entry", b, o, o.zone, evidence, **details)
        if same:
            self._emit("repeat_visit", b, o, o.zone, evidence, visit=len(same) + 1,
                       entry_events=[e.event_id for e in same] + [entry.event_id])

    def _emit(self, type_, b, o, zone, evidence, **details):
        e = Event(f"E{self.first_event_no + len(self.events):03d}", type_, o.captured_at, b.track_id,
                  b.object_type, b.color, zone, evidence, details)
        self.events.append(e)
        return e


def to_log(e: Event) -> str:
    """Plain template, no LLM."""
    who = f"{e.color} {e.object_type}" if e.color else e.object_type
    who = f"{who[0].upper()}{who[1:]} ({e.track_id})"
    at = e.ts.strftime("%d %b %H:%M:%S")
    via = " through the main gate" if e.details.get("via") else ""
    if e.type == "entry":
        similar = e.details.get("similar_earlier_entries")
        extra = " A visually similar vehicle entered earlier." if similar else ""
        return f"{who} entered{via}, {at}.{extra}"
    if e.type == "exit":
        return f"{who} left{via}, {at}."
    if e.type == "repeat_visit":
        return f"{who} is on visit number {e.details['visit']}, {at}."
    c, t = e.details["confirmed_s"], e.details["elapsed_s"]
    return (f"{who} stayed at {e.zone.replace('_', ' ')}: seen for {c // 60} min {c % 60} s "
            f"over {t // 60} min {t % 60} s, {at}.")
