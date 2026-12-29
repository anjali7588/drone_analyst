"""Tests:        python -m pytest -q
Experiments:  python test_memory.py
"""
import random
from datetime import datetime, timedelta

from memory import Config, Memory, to_log
from observations import Observation, from_text
from scenarios import ENTER, LEAVE, Scene, full_day, t

T = t("12:00:00")


def types(m):
    return [e.type for e in m.events]


def gate(seconds):
    return Scene().drone("main_gate", T, seconds)


# normal movement
def test_entry_once_with_evidence():
    s = gate(15).object("blue truck T1", ENTER, T)
    m = s.run(Memory())
    assert types(m) == ["entry"]
    assert m.events[0].evidence == [5, 6, 11]      # last outside, first gate, first inside
    assert to_log(m.events[0]) == "Blue truck (T1) entered through the main gate, 28 Dec 12:00:10."


def test_exit():
    assert types(gate(15).object("blue truck T1", LEAVE, T).run(Memory())) == ["exit"]


def test_reaching_gate_is_not_entry():
    path = [("outside", 5), ("main_gate", 5), ("outside", 5)]
    assert types(gate(15).object("person P1", path, T).run(Memory())) == []


def test_first_seen_inside_is_not_entry():
    assert types(gate(10).object("red car C1", [("driveway", 10)], T).run(Memory())) == []


# several objects
def test_two_objects_do_not_mix():
    m = gate(15).object("blue truck T1", ENTER, T).object("red car C1", LEAVE, T).run(Memory())
    assert sorted((e.track_id, e.type) for e in m.events) == [("C1", "exit"), ("T1", "entry")]


# gaps
def test_short_gap_keeps_block_but_is_not_dwell():
    m = gate(60).object("person P1", [("main_gate", 60)], T, missing=set(range(20, 40))).run(Memory())
    assert len(m.active) == 1 and not m.closed
    assert m.active[("simulated", "P1")].confirmed_s == 38     # 19 s + 19 s, gap excluded


def test_long_gap_loses_track_without_exit():
    m = gate(100).object("person P1", [("main_gate", 100)], T, missing=set(range(20, 60))).run(Memory())
    assert [b.status for b in m.closed] == ["lost"]
    assert types(m) == []


def test_drone_elsewhere_is_not_missed():
    s = gate(10).object("person P1", [("main_gate", 10)], T).drone("garage", T + timedelta(seconds=10), 5)
    b = s.run(Memory()).active[("simulated", "P1")]
    assert (b.status, b.why_unseen) == ("unobserved", "drone_elsewhere")
    s = gate(15).object("person P1", [("main_gate", 10)], T)
    assert s.run(Memory()).active[("simulated", "P1")].why_unseen == "missed"


# unknown zones
def test_lost_telemetry_makes_no_transition_and_no_dwell():
    s = Scene().drone("main_gate", T, 5).object("person P1", [("main_gate", 20)], T)
    s.drone("main_gate", T + timedelta(seconds=15), 5)
    b = s.run(Memory()).active[("simulated", "P1")]
    assert [z for z, _ in b.path] == ["main_gate"]
    assert b.confirmed_s == 10       # 0-6 s (telemetry still fresh) and 15-19 s


# duplicates
def test_presence_reported_once_across_midnight():
    s = Scene().drone("main_gate", t("23:58:00"), 500).object("person P1", [("main_gate", 500)], t("23:58:00"))
    m = s.run(Memory())
    assert types(m) == ["prolonged_presence"]
    assert m.events[0].ts == t("00:03:00", day=1)


def test_repeated_frame_changes_nothing():
    m = Memory()
    for p in gate(15).object("blue truck T1", ENTER, T).packets():
        for _ in range(3):
            m.step(p.ts, p.zone, from_text(p))
    assert types(m) == ["entry"]


# repeat visits
def test_repeat_visit_with_persistent_id():
    m = full_day().run(Memory())
    visits = [e for e in m.events if e.type == "repeat_visit"]
    assert [(e.track_id, e.details["visit"]) for e in visits] == [("T1", 2)]


def video(m, track, start):
    for i, zone in enumerate(["outside", "main_gate", "driveway"]):
        ts = start + timedelta(seconds=i)
        m.step(ts, "main_gate", [Observation(i, ts, datetime.now(), track, "truck", "blue",
                                             zone, (10, 10), 0.9, "video")])


def test_video_never_claims_same_vehicle():
    m = Memory()
    video(m, "7", T)
    video(m, "7", T + timedelta(hours=5))          # even if the tracker reuses the number
    assert types(m) == ["entry", "entry"]
    assert "visually similar" in to_log(m.events[1])


# ---------- experiments ----------

def experiment_stateful(runs=200, detection=0.9, seed=1):
    """Two trucks: one enters twice, one enters once. True entries: 3."""
    rng = random.Random(seed)
    totals = {"every sighting inside": 0, "compare with previous frame": 0, "object memory": 0}
    exact = dict.fromkeys(totals, 0)
    for _ in range(runs):
        s = Scene()
        path = [("outside", 10), ("main_gate", 5), ("driveway", 20)]
        for name, clock in (("blue truck T1", "12:00:00"), ("red truck T2", "12:00:05"),
                            ("blue truck T1", "17:00:00")):
            s.drone("main_gate", t(clock), 40)
            s.object(name, path, t(clock), {i for i in range(35) if rng.random() > detection})
        previous, a, b = set(), 0, 0
        for p in s.packets():
            now = {o.track_id for o in from_text(p) if o.zone == "driveway"}
            a += len(now)
            b += len(now - previous)
            previous = now
        c = sum(e.type == "entry" for e in s.run(Memory()).events)
        for name, n in zip(totals, (a, b, c)):
            totals[name] += n
            exact[name] += n == 3
    print(f"\nExperiment 1: count truck entries (truth 3, {detection:.0%} of sightings detected, {runs} runs)")
    for name in totals:
        print(f"  {name:<28} average {totals[name] / runs:5.1f}   exactly right {exact[name] / runs:.0%}")


def experiment_missed_detections(runs=100, seed=1):
    """Person really stands at the gate. When is the 5 minute event raised?"""
    print(f"\nExperiment 2: when is 5 min of presence reported? ({runs} runs, average)")
    print(f"{'detected':>9} {'strict: 0 missed frames bridged':>33} {'up to 2 missed frames bridged':>31}")
    for detection in (1.0, 0.95, 0.9, 0.8):
        cells = []
        for step in (1.5, 3.5):
            rng, times = random.Random(seed), []
            for _ in range(runs):
                missing = {i for i in range(900) if rng.random() > detection}
                m = gate(900).object("person P1", [("main_gate", 900)], T, missing).run(Memory(Config(max_step_s=step)))
                times += [(e.ts - T).total_seconds() for e in m.events[:1]]
            avg = sum(times) / len(times)
            cells.append(f"{int(avg // 60)} min {int(avg % 60):02d} s ({len(times)}/{runs})")
        print(f"{detection:>9.0%} {cells[0]:>33} {cells[1]:>31}")


def experiment_expiry():
    print("\nExperiment 3: one person at the gate, unseen for a while. Number of tracks made (truth 1)")
    print(f"{'expiry':>8}" + "".join(f"{f'{g} s gap':>11}" for g in (5, 20, 45, 90)))
    for expiry in (10, 30, 60):
        row = []
        for g in (5, 20, 45, 90):
            m = gate(200).object("person P1", [("main_gate", 200)], T, set(range(50, 50 + g)))
            m = m.run(Memory(Config(track_expiry_s=expiry)))
            assert not m.events
            row.append(len(m.closed) + len(m.active))
        print(f"{expiry:>6} s" + "".join(f"{n:>11}" for n in row))


if __name__ == "__main__":
    print("Full day log:")
    for e in full_day().run(Memory()).events:
        print(" ", e.event_id, to_log(e), "frames", e.evidence)
    experiment_stateful()
    experiment_missed_detections()
    experiment_expiry()
