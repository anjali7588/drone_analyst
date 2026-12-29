"""Decision 1: input and stream.

Turns any frame source (text, recorded video, later a live drone) plus a
separate telemetry feed into one stream of Packets, in time order.
Nothing after this file needs to know where the frames came from.
"""
import time
from bisect import bisect_right
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Iterable, Iterator, Optional


@dataclass
class Frame:
    frame_id: int
    ts: datetime          # when the camera CAPTURED it, not when we process it
    content: Any          # a sentence (simulated) or an image (video)


@dataclass
class Telemetry:
    ts: datetime
    zone: str             # simplification: the zone the drone is looking at
    altitude_m: float


@dataclass
class Packet:
    frame_id: int
    ts: datetime
    content: Any
    zone: str             # "unknown" when telemetry is missing or too old
    altitude_m: Optional[float]
    telemetry_age_s: Optional[float]


# ---------- frame sources: each one only has to yield Frames ----------

def text_source(rows: Iterable[tuple]) -> Iterator[Frame]:
    """rows of (datetime, "blue truck at gate")"""
    for i, (ts, text) in enumerate(rows, start=1):
        yield Frame(i, ts, text)


def video_source(path: str, start: datetime, every_s: float = 1.0) -> Iterator[Frame]:
    """Reads a recorded video and keeps one frame every `every_s` seconds."""
    import cv2  # only needed for real video
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise FileNotFoundError(f"Cannot open video: {path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    step = max(1, round(fps * every_s))
    index = 0
    try:
        while cap.grab():                      # grab is cheap, decoding is not
            if index % step == 0:
                ok, image = cap.retrieve()
                if ok:
                    yield Frame(index, start + timedelta(seconds=index / fps), image)
            index += 1
    finally:
        cap.release()


# ---------- joining the two feeds ----------

def fuse(frames: Iterable[Frame], telemetry: list[Telemetry],
         max_age_s: float = 2.0) -> Iterator[Packet]:
    """Give each frame the latest telemetry at or before it.

    If that reading is older than max_age_s we say "unknown" instead of
    guessing, because the drone may have moved since.
    """
    telemetry = sorted(telemetry, key=lambda t: t.ts)
    times = [t.ts for t in telemetry]
    for f in frames:
        pos = bisect_right(times, f.ts) - 1
        if pos < 0:
            yield Packet(f.frame_id, f.ts, f.content, "unknown", None, None)
            continue
        t = telemetry[pos]
        age = (f.ts - t.ts).total_seconds()
        if age > max_age_s:
            yield Packet(f.frame_id, f.ts, f.content, "unknown", None, age)
        else:
            yield Packet(f.frame_id, f.ts, f.content, t.zone, t.altitude_m, age)


def replay(packets: Iterable[Packet], speed: float = 0) -> Iterator[Packet]:
    """Release packets as if live. speed=1 is real time, 10 is 10x, 0 is no wait."""
    previous = None
    for p in packets:
        if speed and previous is not None:
            time.sleep(max(0.0, (p.ts - previous).total_seconds() / speed))
        previous = p.ts
        yield p
