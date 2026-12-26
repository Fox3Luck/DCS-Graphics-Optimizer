# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-12-26. Tests for 1.0.7: a headset that goes to sleep before or during a test run (#62).
import os
import time

import pytest

from dcstune import bench, headset, optimize

# Lines as Pimax's software writes them (Crystal Light, 2026-11-20), other lines left in between.
LOG = """[26-11-20 15:58:38.100][  332][info][PSRV] proximity: 0
[26-11-20 15:58:39.684][ 4660][warn][PSRV] waitUntil sleep over: count=1 maxOverMs=0.093500 intervalSec=0.000000
[26-11-20 16:09:26.030][ 7464][info][PSRV] standby mode enter.
[26-11-20 17:11:53.500][ 7464][info][PSRV] standby mode leave.
[26-11-20 17:17:54.010][ 7464][info][PSRV] standby mode enter.
"""


def at(hms):
    return time.mktime(time.strptime("26-11-20 " + hms, "%y-%m-%d %H:%M:%S"))


def test_standby_periods_are_read_from_pimax_log():
    ev = headset.standby_events(LOG)
    assert ev == [(at("15:58:38"), False), (at("16:09:26"), True), (at("17:11:53"), False), (at("17:17:54"), True)]
    assert headset.asleep_seconds(ev, at("16:05:57"), at("16:07:51")) == 0            # measured 51 FPS: real
    assert headset.asleep_seconds(ev, at("16:09:00"), at("16:10:00")) == 34           # half asleep: 23 FPS
    assert headset.asleep_seconds(ev, at("16:11:28"), at("16:13:26")) == 118          # 13 FPS
    assert headset.asleep_seconds(ev, at("17:18:00"), at("17:19:00")) == 60           # still asleep at the end
    assert headset.standby_events("") == [] and headset.standby_events("standby mode enter.\n") == []


def test_only_a_running_pimax_headset_can_be_asleep(tmp_path, monkeypatch):
    folder = tmp_path / "Pimax" / "runtime"
    folder.mkdir(parents=True)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(headset, "_service_running", lambda: True)
    assert headset.asleep("Pimax") is None                          # no log yet
    old, new = folder / "pvr_srv_log_26-11-20-15-58-38.txt", folder / "pvr_srv_log_26-11-21-09-00-00.txt"
    old.write_text(LOG)
    assert headset.asleep("Pimax") is True
    assert headset.asleep("Meta") is None and headset.asleep(None) is None       # another headset in use
    new.write_text("[26-11-21 09:00:00.100][  332][info][PSRV] start\n")
    os.utime(old, (1000, 1000))
    assert headset.asleep("Pimax") is False                         # the software started again: awake
    monkeypatch.setattr(headset, "MAX_LOG_BYTES", 40)               # only the end of a very long log is read:
    new.write_text(LOG.splitlines()[2] + "\n" + "[26-11-20 16:20:00.000][1][info] quiet\n")
    assert headset.asleep("Pimax") is None                          # no guess from it
    monkeypatch.setattr(headset, "_service_running", lambda: False)
    assert headset.asleep("Pimax") is None
    monkeypatch.undo()
    assert headset._service_running() is False                      # no tasklist here: never blocks


class _Gpu:
    peak_mb, util = 9000, []
    def busy_between(self, a, b): return None
    def cpu_between(self, a, b): return None


@pytest.fixture
def b(monkeypatch):
    b = bench.Bench.__new__(bench.Bench)
    b.vr, b.runs, b.session_id, b.timeout, b.other_vram_mb = True, 0, "x", 600, 0
    b.logged, b.asleep_runs, b.sounds = [], set(), []
    b.log, b.headset_runtime = b.logged.append, "Pimax"
    scenes = lambda n: [{"name": k, "shot": "", "w0": 1000 * n + 40 * i, "w1": 1000 * n + 40 * i + 25,
                         "frame_ms": [20.0] * 1200} for i, k in enumerate(("city", "low", "cloud"))]
    def launch(changes, extra, short, timeout):
        trials = [{"tag": t["tag"], "applied": True, "scenes": scenes(b.runs)} for t in extra.get("trials", [])]
        return {"ok": True, "scenes": scenes(b.runs), "trials": trials}, _Gpu(), 100
    monkeypatch.setattr(b, "_launch", launch)
    # asleep from the last timed scene of every run in asleep_runs until long after it
    monkeypatch.setattr(headset, "read_events", lambda runtime: [(0, False)] + [
        e for n in sorted(b.asleep_runs) for e in ((1000 * n + 90, True), (1000 * n + 500, False))])
    monkeypatch.setattr(bench, "chime", b.sounds.append)
    class S:
        def note_values(self, v): pass
    b.session = S()
    return b


def test_a_run_the_headset_slept_through_is_flown_again(b):
    b.asleep_runs = {1}
    s = b.measure(None)
    assert b.runs == 2 and "headset_slept" not in s
    assert any("went to sleep during that run" in l for l in b.logged)
    assert b.measure({"graphics.x": 1}) and b.runs == 3              # an awake run is flown once


def test_a_setup_lost_twice_is_left_out_but_a_test_with_nothing_measured_stops(b):
    b.asleep_runs = {1, 2, 4, 5, 6, 7, 8}
    with pytest.raises(bench.BenchError, match="Put the headset on"):
        b.measure(None)
    assert b.measure(None) and b.runs == 3
    assert b.measure({"graphics.x": 1})["headset_slept"] is True and b.runs == 5
    with pytest.raises(bench.BenchError, match="Put the headset on"):        # short runs have nothing to fall back on
        b.measure_fast({"graphics.x": 1})
    with pytest.raises(bench.BenchError, match="Put the headset on"):
        b.run_trials([{"tag": "a", "set": {}}])
    b.vr = False                                                      # on the monitor nothing of this applies
    b.asleep_runs = {9}
    assert "headset_slept" not in b.measure(None) and b.runs == 9


def test_a_moment_at_the_edge_of_a_scene_does_not_count(b, monkeypatch):
    monkeypatch.setattr(headset, "read_events", lambda runtime: [(0, False), (1024, True), (1025, False)])
    assert "headset_slept" not in b.measure(None) and b.runs == 1
    monkeypatch.setattr(headset, "read_events", lambda runtime: [(0, False), (2026, True), (2039, False)])
    assert "headset_slept" not in b.measure(None) and b.runs == 2    # asleep only between two scenes
    monkeypatch.setattr(headset, "read_events", lambda runtime: None)
    assert "headset_slept" not in b.measure(None) and b.runs == 3    # a headset that can't tell


def _clock(monkeypatch):
    now = [1000.0]
    class T:
        time = staticmethod(lambda: now[0])
        @staticmethod
        def sleep(s): now[0] += s
    monkeypatch.setattr(bench, "time", T)
    return now


def test_the_test_waits_with_a_sound_until_the_headset_is_awake(b, monkeypatch):
    now = _clock(monkeypatch)
    monkeypatch.setattr(headset, "asleep", lambda r: now[0] < 1031)
    b._wait_awake()
    assert 1031 <= now[0] <= 1034 and not b._wake_timed_out
    assert b.sounds.count("wake") == 4                                # at the start, then every ten seconds
    assert "asleep" in b.logged[0] and "awake" in b.logged[-1]


def test_waiting_ends_and_a_headset_that_cannot_tell_never_waits(b, monkeypatch):
    now = _clock(monkeypatch)
    for answer in (None, False):
        monkeypatch.setattr(headset, "asleep", lambda r: answer)
        b._wait_awake()
        assert now[0] == 1000.0 and not b.logged
    monkeypatch.setattr(headset, "asleep", lambda r: True)
    b._wait_awake()
    assert b._wake_timed_out and now[0] - 1000 <= bench.WAKE_WAIT_SEC + 2
    b._stopped = True                                                 # the program is closing: don't keep it waiting
    t = now[0]
    b._wait_awake()
    assert now[0] == t
    b.vr, b.sounds[:] = False, []
    b._wait_awake()
    assert b.sounds == []


def test_after_waiting_in_vain_a_slept_run_stops_the_test_at_once(b):
    b._seen_awake, b._wake_timed_out, b.asleep_runs = True, True, {1}
    with pytest.raises(bench.BenchError, match="Put the headset on"):
        b.measure({"graphics.x": 1})
    assert b.runs == 1
    b.asleep_runs = set()                                             # the log was late: the run was real after all
    assert b.measure({"graphics.x": 1})


def test_the_wait_comes_before_the_trial_settings_are_written(b, monkeypatch):
    order = []
    class Stop(Exception): pass
    class S:
        def write_trial(self, t):
            order.append("write")
            raise Stop
    b.session = S()
    monkeypatch.setattr(b, "_wait_awake", lambda: order.append("wait"))
    with pytest.raises(Stop):
        bench.Bench._launch(b, None, {"tag": "x"}, False, 600)
    assert order == ["wait", "write"]


def test_the_search_leaves_a_slept_setup_out_without_measuring_it_a_third_time():
    from dcstune import model as M
    calls = []
    good = {"avg_fps": 60.0, "p1_low_fps": 40.0, "scenes": [{"avg_fps": 58.0, "p1_low_fps": 40.0}, {"avg_fps": 62.0, "p1_low_fps": 44.0}]}
    bad = {"avg_fps": 23.0, "p1_low_fps": 13.0, "headset_slept": True,
           "scenes": [{"avg_fps": 43.0, "p1_low_fps": 20.0}, {"avg_fps": 13.0, "p1_low_fps": 13.0}]}
    assert not optimize.held_back(bad)                                # what 1.0.6 took for a real result
    def measure(changes):
        calls.append(changes)
        return dict(good if changes is None else bad)
    mdl = M.Model(100, 100, 3840, 2160, "nvidia")
    out = optimize.run(mdl, {}, "nvidia", 90, 16000, measure, log=lambda m: None, steps=[90, 45], vr_hz=90)
    tried = [c for c in calls if c is not None]
    assert tried and all(h["held_back"] and not h["hit"] for h in out["history"])
    assert len(tried) == len(out["history"])                          # no third measurement
