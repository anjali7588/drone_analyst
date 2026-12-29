"""Simulated frames and telemetry at 1 frame per second. No behaviour words."""
from datetime import datetime, timedelta

from observations import from_text
from stream import Telemetry, fuse, text_source

DAY = datetime(2026, 12, 28)


def t(clock, day=0):
    h, m, s = (int(x) for x in clock.split(":"))
    return DAY + timedelta(days=day, hours=h, minutes=m, seconds=s)


class Scene:
    def __init__(self):
        self.frames, self.telemetry = {}, {}

    def drone(self, view, start, seconds):
        for i in range(seconds):
            ts = start + timedelta(seconds=i)
            self.frames.setdefault(ts, [])
            self.telemetry[ts] = Telemetry(ts, view, 20)
        return self

    def object(self, name, zones, start, missing=()):
        """zones: [(zone, seconds), ...]; missing: offsets when it is not detected."""
        i = 0
        for zone, seconds in zones:
            for _ in range(seconds):
                if i not in missing:
                    self.frames.setdefault(start + timedelta(seconds=i), []).append(f"{name} at {zone}")
                i += 1
        return self

    def packets(self):
        rows = [(ts, "; ".join(p)) for ts, p in sorted(self.frames.items())]
        return list(fuse(text_source(rows), list(self.telemetry.values())))

    def run(self, memory):
        for p in self.packets():
            memory.step(p.ts, p.zone, from_text(p))
        return memory


ENTER = [("outside", 5), ("main_gate", 5), ("driveway", 5)]
LEAVE = [("driveway", 5), ("main_gate", 5), ("outside", 5)]


def full_day():
    """Truck visits twice, a car visits once, a person waits at the gate at midnight."""
    s = Scene()
    s.drone("main_gate", t("12:00:00"), 20).object("blue truck T1", ENTER, t("12:00:00"))
    s.object("red car C1", ENTER, t("12:00:03"))
    s.drone("main_gate", t("12:15:00"), 20).object("blue truck T1", LEAVE, t("12:15:00"))
    s.drone("main_gate", t("17:00:00"), 20).object("blue truck T1", ENTER, t("17:00:00"))
    s.drone("main_gate", t("23:58:00"), 420).object("person P1", [("main_gate", 400)],
                                                  t("23:58:00"), missing={60, 61, 62})
    return s


def demo_day():
    """The demo: a day with visits, then a night patrol from 21:55 to 02:05."""
    s = Scene()
    s.drone("main_gate", t("12:00:00"), 20).object("blue truck T1", ENTER, t("12:00:00"))
    s.object("red car C1", ENTER, t("12:00:03"))
    s.drone("main_gate", t("12:15:00"), 20).object("blue truck T1", LEAVE, t("12:15:00"))
    s.drone("main_gate", t("14:00:00"), 400)
    s.object("white truck T2", [("outside", 5), ("main_gate", 380), ("outside", 5)], t("14:00:00"))
    s.drone("main_gate", t("17:00:00"), 20).object("blue truck T1", ENTER, t("17:00:00"))

    s.drone("main_gate", t("21:55:00"), 6 * 60)
    s.drone("garage", t("22:01:00"), 12 * 60)
    s.drone("main_gate", t("22:13:00"), 195 * 60)
    s.drone("back_fence", t("01:28:00", 1), 4 * 60)
    s.drone("main_gate", t("01:32:00", 1), 33 * 60)
    s.object("person P3", [("outside", 10), ("main_gate", 40), ("outside", 10)], t("22:30:00"))
    s.object("person P1", [("main_gate", 400)], t("23:58:00"), missing={60, 61, 62})
    s.object("person P2", [("back_fence", 25)], t("01:29:00", 1))
    s.object("black car C2", ENTER, t("02:00:00", 1))
    return s


# What a second look would find after the demo ends. The agent never sees this table,
# only the frames the drone brings back.
SECOND_LOOK = {"main_gate": "", "garage": "black car C2 at garage", "back_fence": "person P4 at back_fence"}
