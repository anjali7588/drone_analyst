"""B1: one observation format for every input. Unknown stays None or "unknown"."""
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

# Prototype assumption: which property zones the camera can see from each drone post.
VIEWS = {
    "main_gate": {"outside", "main_gate", "driveway"},
    "garage": {"driveway", "garage"},
    "back_fence": {"back_fence"},
}


@dataclass
class Observation:
    frame_id: int
    captured_at: datetime             # used for all reasoning
    processed_at: datetime            # used only to measure latency
    track_id: str
    object_type: str
    color: Optional[str]
    zone: str                         # "unknown" if we cannot place it
    position: Optional[tuple]         # pixels, video only
    confidence: Optional[float]       # detector score, video only
    source: str                       # "simulated" or "video"


PHRASE = re.compile(r"^(?:(?P<color>\w+) )?(?P<type>truck|car|person) (?P<id>\w+) at (?P<zone>\w+)$")


def from_text(packet) -> list[Observation]:
    """Text frame, e.g. "blue truck T1 at main_gate; person P1 at driveway".

    It says only what is visible and where, never "entered" or "loitering".
    """
    found = []
    for phrase in filter(None, (p.strip() for p in packet.content.split(";"))):
        m = PHRASE.match(phrase)
        if not m:
            raise ValueError(f"Frame {packet.frame_id}: cannot read {phrase!r}")
        # Without fresh telemetry, or outside the camera's view, the place is unknown.
        zone = m["zone"] if m["zone"] in VIEWS.get(packet.zone, set()) else "unknown"
        found.append(Observation(packet.frame_id, packet.ts, datetime.now(), m["id"],
                                 m["type"], m["color"], zone, None, None, "simulated"))
    return found
