"""Run the tests:        python -m pytest test_stream.py -q
Run the experiments:  python test_stream.py
"""
import random
from datetime import datetime, timedelta

from stream import Frame, Telemetry, fuse, replay, text_source

T0 = datetime(2026, 12, 29, 23, 58, 0)


def at(seconds):
    return T0 + timedelta(seconds=seconds)


# ---------- tests ----------

def test_frame_gets_latest_earlier_telemetry():
    tel = [Telemetry(at(0), "main_gate", 20), Telemetry(at(5), "garage", 25)]
    out = list(fuse(text_source([(at(1), "a"), (at(5), "b"), (at(6), "c")]), tel))
    assert [p.zone for p in out] == ["main_gate", "garage", "garage"]


def test_old_telemetry_becomes_unknown():
    tel = [Telemetry(at(0), "main_gate", 20)]
    out = list(fuse(text_source([(at(2), "a"), (at(3), "b")]), tel, max_age_s=2))
    assert [p.zone for p in out] == ["main_gate", "unknown"]


def test_no_telemetry_does_not_crash():
    out = list(fuse(text_source([(at(0), "person at gate")]), []))
    assert out[0].zone == "unknown"


def test_midnight_keeps_correct_order_and_duration():
    out = list(replay(fuse(text_source([(at(0), "a"), (at(300), "b")]), [])))
    assert (out[1].ts - out[0].ts).total_seconds() == 300   # 23:58 -> 00:03


# ---------- experiments ----------

def experiment_sampling(trials=20000, seed=1):
    """A person is visible for a few seconds. Do we catch them at all?"""
    rng = random.Random(seed)
    print("\nExperiment A: chance of seeing a short visit at least once")
    print(f"{'one frame every':>16} {'frames/day':>11} {'2s visit':>9} {'5s visit':>9} {'20s visit':>10}")
    for gap in (1 / 30, 1, 2, 5, 10):
        rates = []
        for visit in (2, 5, 20):
            # time from the visit starting to the next sampled frame
            hits = sum(rng.uniform(0, gap) <= visit for _ in range(trials))
            rates.append(100 * hits / trials)
        label = "1/30 s" if gap < 1 else f"{gap} s"
        print(f"{label:>16} {86400 / gap:>11,.0f} {rates[0]:>8.0f}% {rates[1]:>8.0f}% {rates[2]:>9.0f}%")


def experiment_stale_telemetry(trials=500, seed=1):
    """Telemetry drops for 20 s. The drone turns at a RANDOM moment in the gap.

    The first version always turned 5 s into the gap, which made a 5 s limit
    look perfect by coincidence. See ENGINEERING_JOURNAL.md, entry 1.
    """
    rng = random.Random(seed)
    turns = [rng.uniform(30, 50) for _ in range(trials)]
    frames = [Frame(s, at(s), "") for s in range(60)]
    print(f"\nExperiment B: 60 frames, telemetry lost from second 30 to 50, "
          f"average of {trials} runs")
    print(f"{'max age allowed':>16} {'correct':>8} {'WRONG zone':>11} {'unknown':>8} "
          f"{'runs with any wrong':>20}")
    for max_age in (float("inf"), 10, 5, 2, 1):
        wrong_total = unknown_total = bad_runs = 0
        for turn in turns:
            def true_zone(s):
                return "main_gate" if s < turn else "garage"
            tel = [Telemetry(at(i / 5), true_zone(i / 5), 20)
                   for i in range(60 * 5) if not 30 <= i / 5 < 50]
            out = list(fuse(frames, tel, max_age_s=max_age))
            wrong = sum(p.zone not in ("unknown", true_zone(p.frame_id)) for p in out)
            unknown_total += sum(p.zone == "unknown" for p in out)
            wrong_total += wrong
            bad_runs += wrong > 0
        w, u = wrong_total / trials, unknown_total / trials
        label = "no limit" if max_age == float("inf") else f"{max_age} s"
        print(f"{label:>16} {60 - w - u:>8.1f} {w:>11.1f} {u:>8.1f} {100 * bad_runs / trials:>19.0f}%")


def experiment_clock():
    """Person really stays 200 s. The model needs 2 s per frame, 1 frame per s."""
    capture = [float(s) for s in range(201)]
    finished, clock = [], 0.0
    for c in capture:
        clock = max(clock, c) + 2.0
        finished.append(clock)
    print("\nExperiment C: how long did the person stay? (truth: 200 s, alert limit: 300 s)")
    for name, times in (("capture time", capture), ("processing time", finished)):
        stay = times[-1] - times[0]
        print(f"{name:>16}: {stay:.0f} s -> {'FALSE ALERT' if stay >= 300 else 'no alert'}")


if __name__ == "__main__":
    experiment_sampling()
    experiment_stale_telemetry()
    experiment_clock()
