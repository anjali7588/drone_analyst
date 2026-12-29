"""C2, C3: alert rules in plain Python. No LLM. All limits are property policy."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from memory import INSIDE
from observations import VIEWS

VEHICLES = {"truck", "car"}


@dataclass
class Policy:
    night_start: int = 22
    night_end: int = 6
    repeat_after_s: float = 600     # C3: quiet time per object and rule
    unwatched_s: float = 600        # rule 5
    min_sightings: int = 2          # rules 2 and 6: one odd frame is not enough
    occupied_s: float = 300         # rule 7
    empty_reset_s: float = 30       # rule 7: gate empty this long starts again
    location_lost_s: float = 60     # rule 8
    feed_silent_s: float = 10       # health: no frames at all
    unreadable_in_row: int = 5      # health
    disabled: frozenset = frozenset()   # rule names this property does not want


@dataclass
class Alert:
    alert_id: str
    rule: str
    severity: str                   # high, medium, low
    category: str                   # security, safety, coverage, health
    ts: datetime
    zone: str
    message: str
    track_id: Optional[str]
    event_id: Optional[str]         # None when no event is behind it
    evidence: list


class AlertEngine:
    def __init__(self, policy: Policy = None):
        self.p = policy or Policy()
        self.alerts, self.last_sent = [], {}
        self.gate_seen = self.gate_frame = None
        self.gap_reported = False
        self.first_alert_no = 1
        self.busy_s, self.busy_last, self.busy_frames, self.busy_ids = 0, None, [], set()
        self.lost_since = None

    def is_night(self, ts):
        return ts.hour >= self.p.night_start or ts.hour < self.p.night_end

    def step(self, packet, observations, memory, new_events) -> list:
        before, ts = len(self.alerts), packet.ts
        self._gate_coverage(packet)

        # Rules 1 and 4 look at the live block, not only at the event. Someone who
        # arrives at 21:50 makes the event at 21:55, but must still alert at 22:00.
        for b in memory.active.values():
            if not (b.presence_reported and b.last_seen == ts and b.zone == "main_gate"):
                continue
            event = next(e for e in reversed(memory.events) if e.type == "prolonged_presence"
                         and e.track_id == b.track_id and e.zone == b.zone)
            seen = f"seen for {int(b.confirmed_s) // 60} min over {int((ts - b.stay_start).total_seconds()) // 60} min"
            if b.object_type == "person" and self.is_night(ts):
                self._send("person_waiting_at_gate", "high", "security", packet, b.zone, b.track_id,
                           f"Person ({b.track_id}) staying at main gate, {seen}", event)
            elif b.object_type in VEHICLES:
                self._send("vehicle_blocking_gate", "medium", "safety", packet, b.zone, b.track_id,
                           f"{b.object_type.capitalize()} ({b.track_id}) blocking main gate, {seen}", event)

        for b in memory.active.values():                        # rules 2 and 6
            if (b.object_type != "person" or b.last_seen != ts or not b.last_zone_known
                    or len(b.stay_frames) < self.p.min_sightings):
                continue
            frames = [b.stay_frames[0], b.stay_frames[-1]]
            if b.zone == "back_fence":
                self._send("person_at_back_fence", "high", "security", packet, b.zone, b.track_id,
                           f"Person ({b.track_id}) at back fence", evidence=frames)
            elif b.zone in INSIDE and self.is_night(ts):
                self._send("person_inside_at_night", "high", "security", packet, b.zone, b.track_id,
                           f"Person ({b.track_id}) inside the property, at {b.zone}", evidence=frames)
        self._gate_occupied(packet, observations, memory)
        self._location_lost(packet)

        for e in new_events:                                    # rule 3
            if e.type == "entry" and e.object_type in VEHICLES and self.is_night(ts):
                name = " ".join(filter(None, (e.color, e.object_type)))
                self._send("vehicle_entry_at_night", "medium", "security", packet, e.zone, e.track_id,
                           f"{name.capitalize()} ({e.track_id}) entered at night", e)
        return self.alerts[before:]

    def _gate_occupied(self, packet, observations, memory):     # rule 7
        """Safety net for tracker mistakes: the gate stays occupied although IDs change."""
        ts, ids = packet.ts, {o.track_id for o in observations
                              if o.object_type == "person" and o.zone == "main_gate"}
        if self.busy_last and (ts - self.busy_last).total_seconds() > self.p.empty_reset_s:
            self.busy_s, self.busy_last, self.busy_frames, self.busy_ids = 0, None, [], set()
        if not ids:
            return
        gap = (ts - self.busy_last).total_seconds() if self.busy_last else 0
        self.busy_s += gap if gap <= memory.cfg.max_step_s else 0
        self.busy_last = ts
        self.busy_frames = [*self.busy_frames[:1], packet.frame_id]
        self.busy_ids |= ids
        if self.busy_s >= self.p.occupied_s and len(self.busy_ids) > 1 and self.is_night(ts):
            explained = any(b.presence_reported and b.zone == "main_gate" and b.object_type == "person"
                            for b in memory.active.values())
            if not explained:
                self._send("gate_occupied_at_night", "medium", "security", packet, "main_gate", None,
                           f"Gate occupied for {int(self.busy_s) // 60} min by {len(self.busy_ids)} track IDs "
                           "(one person re-numbered, or several people)", evidence=list(self.busy_frames))

    def _location_lost(self, packet):                           # rule 8
        if packet.zone != "unknown":
            self.lost_since = None
        elif self.lost_since is None:
            self.lost_since = (packet.ts, packet.frame_id)
        elif (packet.ts - self.lost_since[0]).total_seconds() >= self.p.location_lost_s:
            self._send("drone_location_unknown", "medium", "health", packet, "unknown", None,
                       "Drone location unknown for over 1 min, zone alerts cannot work",
                       evidence=[self.lost_since[1], packet.frame_id])

    def _gate_coverage(self, packet):                           # rule 5
        """Checked on every frame, because it is about nothing happening."""
        ts = packet.ts
        if self.gate_seen is None:
            self.gate_seen, self.gate_frame = ts, packet.frame_id
        start = ts.replace(hour=self.p.night_start, minute=0, second=0, microsecond=0)
        if start > ts:
            start -= timedelta(days=1)
        end = start + timedelta(hours=(self.p.night_end - self.p.night_start) % 24)
        since = max(self.gate_seen, start)
        unwatched = (min(ts, end) - since).total_seconds()
        if unwatched >= self.p.unwatched_s and not self.gap_reported:
            self.gap_reported = True
            self._send("gate_not_watched", "low", "coverage", packet, "main_gate", None,
                       f"Main gate not watched for {int(unwatched) // 60} min, since {since:%H:%M}",
                       evidence=[self.gate_frame, packet.frame_id])
        if "main_gate" in VIEWS.get(packet.zone, set()):
            self.gate_seen, self.gate_frame, self.gap_reported = ts, packet.frame_id, False

    def _send(self, rule, severity, category, packet, zone, track_id, message, event=None, evidence=None):
        if rule in self.p.disabled:
            return
        key, last = (rule, track_id), self.last_sent.get((rule, track_id))
        if last and (packet.ts - last).total_seconds() < self.p.repeat_after_s:
            return
        self.last_sent[key] = packet.ts
        frames = evidence or sorted({*(event.evidence if event else []), packet.frame_id})
        self.alerts.append(Alert(f"A{self.first_alert_no + len(self.alerts):03d}", rule, severity, category, packet.ts,
                                 zone, f"{message}, {packet.ts:%d %b %H:%M}.", track_id,
                                 event.event_id if event else None, frames))
