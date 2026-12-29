"""Tests:        python -m pytest -q
Experiments:  python test_alerts.py
"""
import random
import sqlite3
import time
from datetime import timedelta

import pytest

from pipeline import Pipeline
from scenarios import ENTER, Scene, demo_day, t
from storage import Store


def run(scene, path=":memory:"):
    return Pipeline(Store(path)).run(scene.packets())


def rules(p):
    return [(a.rule, a.severity) for a in p.rules.alerts]


def stay(name, zone, start, seconds, view="main_gate"):
    return Scene().drone(view, start, seconds).object(name, [(zone, seconds)], start)


# rules
def test_loitering_at_midnight():
    p = run(stay("person P1", "main_gate", t("23:58:00"), 400))
    assert rules(p) == [("person_waiting_at_gate", "high")]
    assert p.rules.alerts[0].ts == t("00:03:00", 1)
    assert p.rules.alerts[0].event_id == "E001"


def test_same_stay_by_day_is_logged_not_alerted():
    p = run(stay("person P1", "main_gate", t("12:00:00"), 400))
    assert rules(p) == [] and p.store.count("events") == 1


def test_arriving_before_10pm_still_alerts_at_10pm():
    p = run(stay("person P1", "main_gate", t("21:50:00"), 700))
    assert [a.ts for a in p.rules.alerts] == [t("22:00:00")]


def test_passer_by_at_night_is_quiet():
    assert rules(run(stay("person P1", "main_gate", t("23:00:00"), 60))) == []


def test_back_fence_alert_has_frames_but_no_event():
    p = run(stay("person P2", "back_fence", t("12:00:00"), 20, "back_fence"))
    assert rules(p) == [("person_at_back_fence", "high")]
    assert p.rules.alerts[0].event_id is None and p.rules.alerts[0].evidence == [1, 2]


def test_vehicle_entry_only_alerts_at_night():
    for clock, expected in (("23:00:00", [("vehicle_entry_at_night", "medium")]), ("12:00:00", [])):
        s = Scene().drone("main_gate", t(clock), 15).object("black car C2", ENTER, t(clock))
        assert rules(run(s)) == expected


def test_vehicle_blocking_gate_by_day():
    assert rules(run(stay("white truck T2", "main_gate", t("14:00:00"), 330))) == [("vehicle_blocking_gate", "medium")]


def test_unwatched_gate():
    s = Scene().drone("main_gate", t("22:30:00"), 60).drone("garage", t("22:31:00"), 1500)
    p = run(s)
    assert rules(p) == [("gate_not_watched", "low")]            # once per gap, not per frame
    assert "since 22:30" in p.rules.alerts[0].message
    assert rules(run(Scene().drone("garage", t("12:00:00"), 1500))) == []


def test_unwatched_gate_when_no_frames_arrive():
    s = Scene().drone("main_gate", t("23:00:00"), 5).drone("main_gate", t("07:00:00", 1), 5)
    assert rules(run(s)) == [("gate_not_watched", "low")]


def test_quiet_time_between_repeats():
    p = run(stay("person P1", "main_gate", t("23:00:00"), 1000))
    assert [a.ts for a in p.rules.alerts] == [t("23:05:00"), t("23:15:00")]


# storage
def test_search_by_object_time_and_zone():
    db = run(demo_day()).store
    trucks = db.find("observations", object_type="truck")
    assert trucks and {r["object_type"] for r in trucks} == {"truck"}
    night = db.find("observations", object_type="person", zone="main_gate", start=t("23:59:00"), end=t("00:01:00", 1))
    assert night and all("2026-12-28 23:59" <= r["captured_at"][:16] <= "2026-12-29 00:01" for r in night)


def test_every_frame_is_indexed_even_empty_ones():
    s = demo_day()
    db = run(s).store
    assert db.count("frames") == len(s.packets())
    assert db.find("frames", objects=0)


def test_evidence_points_to_real_frames():
    import json
    db = run(demo_day()).store
    for row in db.find("events") + db.find("alerts"):
        for f in json.loads(row["evidence"]):
            assert db.find("frames", frame_id=f)


def test_history_survives_restart(tmp_path):
    path = str(tmp_path / "security.db")
    p = run(stay("person P1", "main_gate", t("23:58:00"), 400), path)
    p.store.db.close()
    assert Store(path).find("alerts")[0]["rule"] == "person_waiting_at_gate"


def test_bad_column_is_refused():
    with pytest.raises(ValueError):
        Store().find("events", **{"1=1; --": "x"})


def test_failed_save_leaves_nothing_behind():
    db = Store()
    packet = stay("person P1", "main_gate", t("12:00:00"), 1).packets()[0]
    db.save(packet, [], [], [])
    with pytest.raises(sqlite3.IntegrityError):
        db.save(packet, [], [], [])                             # same frame twice
    assert db.count("frames") == 1


def test_demo_covers_every_rule():
    assert rules(run(demo_day())) == [
        ("vehicle_blocking_gate", "medium"), ("gate_not_watched", "low"), ("person_waiting_at_gate", "high"),
        ("person_at_back_fence", "high"), ("vehicle_entry_at_night", "medium")]


# ---------- experiments ----------

def experiment_alert_logic(runs=200, detection=0.9, seed=1):
    rng = random.Random(seed)
    stats = {"single frame": [0, 0, 0, 0], "temporal": [0, 0, 0, 0]}    # tp, fp, fn, messages
    for i in range(runs):
        loiterer = i % 2 == 0
        seconds = rng.randint(330, 900) if loiterer else rng.randint(10, 270)
        s = Scene().drone("main_gate", t("23:00:00"), seconds)
        s.object("person P1", [("main_gate", seconds)], t("23:00:00"),
                 {k for k in range(seconds) if rng.random() > detection})
        single = sum("person" in p.content for p in s.packets())
        temporal = len(run(s).rules.alerts)
        for name, n in (("single frame", single), ("temporal", temporal)):
            stats[name][0] += loiterer and n > 0
            stats[name][1] += (not loiterer) and n > 0
            stats[name][2] += loiterer and n == 0
            stats[name][3] += n
    print(f"\nExperiment 4: {runs} people at the gate at night, half stay over 5 min, {detection:.0%} detected")
    for name, (tp, fp, fn, n) in stats.items():
        print(f"  {name:<13} precision {tp / (tp + fp):.0%}  recall {tp / (tp + fn):.0%}  false alarms {fp}  messages sent {n}")


def experiment_index(rows=500_000, seed=1):
    print(f"\nExperiment 5: find people at the back fence in one hour, {rows:,} observations")
    for indexed in (False, True):
        rng, db = random.Random(seed), Store(indexes=indexed)
        db.db.execute("INSERT INTO frames VALUES(1,'x','x','x',0,0,'',0,'ok')")
        start = t("00:00:00")
        db.db.executemany(
            "INSERT INTO observations(frame_id,captured_at,track_id,object_type,zone,source) VALUES(1,?,?,?,?,'simulated')",
            (((start + timedelta(seconds=i)).isoformat(sep=" ", timespec="milliseconds"), f"X{i % 999}",
              rng.choice(["truck", "car", "person"]), rng.choice(["main_gate", "driveway", "garage", "back_fence"]))
             for i in range(rows)))
        times = []
        for _ in range(20):
            a = time.perf_counter()
            found = db.find("observations", object_type="person", zone="back_fence",
                            start=start + timedelta(days=3), end=start + timedelta(days=3, hours=1))
            times.append(1000 * (time.perf_counter() - a))
        print(f"  {'with' if indexed else 'without'} index: {sorted(times)[10]:.2f} ms, {len(found)} rows")


def experiment_speed():
    packets = demo_day().packets()
    a = time.perf_counter()
    run_ = Pipeline(Store()).run(packets)
    s = time.perf_counter() - a
    print(f"\nExperiment 6: {len(packets):,} frames in {s:.1f} s = {len(packets) / s:,.0f} frames/s "
          f"(text frames, database in RAM, no vision model)")
    return run_


if __name__ == "__main__":
    p = experiment_speed()
    print("\nDemo alerts:")
    for r in p.store.find("alerts"):
        print(f"  {r['alert_id']} {r['severity']:<6} {r['message']} event={r['event_id']} frames={r['evidence']}")
    print("\nDemo log:")
    for r in p.store.find("events"):
        print("  ", r["log"])
    experiment_alert_logic()
    experiment_index()
