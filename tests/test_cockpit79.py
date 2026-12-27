# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-12-27. Tests for the cockpit scene with an aircraft that sinks when nobody flies it (#79).
import io
import re
import zipfile
from pathlib import Path

import pytest

from dcstune import bench, report, scenes
from tests.test_107 import _Gpu

HOOK = (Path(__file__).resolve().parent.parent / "hook" / "dcstune_bench.lua").read_text(encoding="utf-8")
LOST = {"ok": False, "reason": "the aircraft did not stay in the air for the cockpit scene"}
NOT_IN = {"ok": False, "reason": "could not get into the cockpit of the test aircraft (is it switched off in the module manager?)"}
OK = {"ok": True, "scenes": [{"name": "city", "frame_ms": [20.0] * 1200}]}


def _text(miz): return zipfile.ZipFile(io.BytesIO(miz)).read("mission").decode("utf-8")


def _alts(text): return re.findall(r'\["alt"\]=([^,\n]+),', text)


def test_the_reasons_are_the_hooks_own_words():
    assert HOOK.count(bench.COCKPIT_LOST) == 2 and HOOK.count(bench.COCKPIT_NOT_IN) == 1


@pytest.mark.parametrize("pick", [None, ("caucasus", "F-15C"), ("syria", "F-15C")])
def test_only_the_players_copy_starts_higher(tmp_path, pick):
    if pick and not scenes.valid(pick):
        pytest.skip("no mission pack in this copy")
    scenes.write_mission(pick, tmp_path / "m.miz")
    src = (tmp_path / "m.miz").read_bytes()
    low, high = _text(scenes.cockpit_mission(src, 29)), _text(scenes.cockpit_mission(src, 29, 600))
    a, b = low.split("\n"), high.split("\n")
    changed = [(x, y) for x, y in zip(a, b) if x != y]
    assert len(a) == len(b) and changed and all('["alt"]=' in x for x, _ in changed)
    assert all(float(_alts(y)[0]) - float(_alts(x)[0]) == 600 for x, y in changed)
    # every height of the player's copy (its unit and each point of its route) and no other
    assert len(changed) == _alts(low).count("350") // 2
    assert _alts(high).count("950") == _alts(high).count("350") == len(changed)


def _bench(tmp_path, monkeypatch, answers, higher=0):
    b = bench.Bench.__new__(bench.Bench)
    b.vr, b.runs, b.session_id, b.timeout, b.other_vram_mb = False, 0, "x", 600, 0
    b.cockpit, b._cockpit_higher, b._cockpit_flew = True, higher, False
    b.mission_dst, b._base_mission = tmp_path / "m.miz", b"base"
    b.mission_dst.write_bytes(b"with cockpit")
    b.logged, b.flown = [], []
    b.log = b.logged.append
    answers = list(answers)

    def launch(changes, extra, short, timeout):
        b.flown.append((b.cockpit, b._cockpit_higher, changes, extra["tag"]))
        return answers.pop(0), _Gpu(), 100
    monkeypatch.setattr(b, "_launch", launch)
    return b


def test_a_sinking_aircraft_is_tried_once_more_from_higher_up(tmp_path, monkeypatch):
    b = _bench(tmp_path, monkeypatch, [LOST, OK, OK])
    assert b.measure(None)["avg_fps"] == pytest.approx(50, abs=1)
    b.measure({"graphics.x": 1})
    assert b.flown == [(True, 0, None, "xr01"), (True, 600, None, "xr02"), (True, 600, {"graphics.x": 1}, "xr03")]
    assert any("higher up" in l for l in b.logged) and b.cockpit is True


def test_the_test_goes_on_without_the_scene_when_higher_does_not_help(tmp_path, monkeypatch):
    b = _bench(tmp_path, monkeypatch, [LOST, LOST, OK])
    b.measure(None)
    assert [f[:2] for f in b.flown] == [(True, 0), (True, 600), (False, 600)]
    assert b.cockpit is False and b.mission_dst.read_bytes() == b"base"     # no player aircraft in the mission
    b.busy = False
    assert [s["name"] for s in b.scene_list()] == ["city", "airfield", "clouds"]
    assert any("without the cockpit scene" in l for l in b.logged)


def test_an_aircraft_that_starts_higher_already_gets_no_second_try(tmp_path, monkeypatch):
    b = _bench(tmp_path, monkeypatch, [LOST, OK], higher=600)
    b.measure(None)
    assert [f[0] for f in b.flown] == [True, False]


def test_a_cockpit_nobody_can_enter_is_left_out(tmp_path, monkeypatch):
    b = _bench(tmp_path, monkeypatch, [NOT_IN, OK])
    b.measure(None)
    assert [f[0] for f in b.flown] == [True, False]


def test_scenes_never_change_after_the_first_measurement(tmp_path, monkeypatch):
    b = _bench(tmp_path, monkeypatch, [OK, LOST])
    b.measure(None)
    with pytest.raises(bench.BenchError, match="Also test from the cockpit"):
        b.measure({"graphics.x": 1})
    assert b.runs == 2 and b.cockpit is True


def test_other_failures_are_not_retried(tmp_path, monkeypatch):
    b = _bench(tmp_path, monkeypatch, [{"ok": False, "reason": "total timeout"}])
    with pytest.raises(bench.BenchError, match="total timeout"):
        b.measure(None)
    assert b.runs == 1
    b = _bench(tmp_path, monkeypatch, [dict(LOST)])
    b.cockpit = False
    with pytest.raises(bench.BenchError):
        b.measure(None)


def test_the_known_sinkers_are_real_aircraft():
    assert "F-15C" in bench.COCKPIT_SINKS and bench.COCKPIT_SINKS <= set(scenes.index()["aircraft"])


@pytest.mark.parametrize("flies", [True, False])
def test_a_scene_left_out_is_told_and_the_numbers_are_kept_as_a_test_without_it(tmp_path, monkeypatch, flies):
    from dcstune import prefs, rate
    from tests import test_vr as T
    eng = T._engine(tmp_path, monkeypatch, **{"VR.enable": False})

    class B(T._FakeBench):
        def __init__(self, *a, cockpit=False, **k):
            super().__init__(*a, **k)
            self.cockpit = cockpit

        def measure(self, changes):
            self.cockpit = self.cockpit and flies
            return super().measure(changes)
        measure_fast = measure
    monkeypatch.setattr(bench, "Bench", B)
    prefs.set_pref(eng.profile, "bench_cockpit", True)
    eng.info["bench_cockpit"] = True
    rep = eng.optimize(False, lambda m: None)
    assert rep["cockpit"] is flies and bool(rep.get("cockpit_left_out")) is not flies
    assert ("The cockpit scene was left out" in report.fragment(rep)) is not flies
    assert prefs.get_pref(eng.profile, "bench_cockpit") is flies and eng.info["bench_cockpit"] is flies
    # the scorecard finds these measurements again right away
    assert rate.load_calibration(eng.profile, eng.info, eng._flat())
    assert eng.scorecard()["settings"]["basis"].startswith("measured")


def test_the_f15c_starts_higher_from_the_first_run_and_others_do_not(tmp_path):
    for pick, more in ((("caucasus", "F-15C"), 600), (("caucasus", "FA-18C_hornet"), 0), (None, 0)):
        if pick and not scenes.valid(pick):
            pytest.skip("no mission pack in this copy")
        assert bench.cockpit_start_higher(scenes.write_mission(pick, tmp_path / "m.miz")) == more


def test_after_the_scene_is_dropped_no_start_puts_the_player_back(tmp_path):
    b = bench.Bench.__new__(bench.Bench)
    b.mission_dst, b.scene_sec, b.runs, b.log = tmp_path / "m.miz", 25, 1, lambda m: None
    b._base_mission = scenes.MISSION_SRC.read_bytes()
    b.cockpit, b._cockpit_higher, b._cockpit_flew = True, 0, False
    b._write_cockpit_mission(False)
    assert "350" in _alts(_text(b.mission_dst.read_bytes())) and "950" not in _alts(_text(b.mission_dst.read_bytes()))
    assert b._cockpit_again(LOST)
    b._write_cockpit_mission(False)
    assert "950" in _alts(_text(b.mission_dst.read_bytes()))
    assert b._cockpit_again(LOST)
    b._write_cockpit_mission(True)
    assert '"Player"' not in _text(b.mission_dst.read_bytes())
