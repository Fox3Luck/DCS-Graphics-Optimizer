# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-11-10. Tests for the settings file, the model, the optimizer and the scorecard.
import json
import shutil
import time
from pathlib import Path

import pytest

from dcstune import model as M
from dcstune import optimize, rate
from dcstune.bench import BenchError, frame_stats, parse_result
from dcstune.optionslua import (Options, TrialSession, backup, format_value, list_backups,
                                parse_value, recover, sha256)

FIX = Path(__file__).parent / "fixtures"
FILES = sorted(FIX.glob("options.*.lua"))

# The test box as discovered on 2026-11-10.
INFO = {
    "cpu": "AMD Ryzen 7 9800X3D 8-Core Processor", "cores": 8, "ram_gb": 62,
    "gpus": [], "installs": [{"media": "SSD"}], "profiles": [],
    "gpu": {"name": "NVIDIA GeForce RTX 4080", "vram_mb": 16376, "width": 2560, "height": 1440, "refresh": 143},
}
WEAK = {
    "cpu": "Intel(R) Core(TM) i5-9600K CPU", "cores": 6, "ram_gb": 16, "gpus": [], "installs": [],
    "gpu": {"name": "NVIDIA GeForce GTX 1660 SUPER", "vram_mb": 6144, "width": 1920, "height": 1080, "refresh": 60},
}


# -- options.lua -------------------------------------------------------------
@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_roundtrip_is_byte_identical(path):
    assert Options.load(path).dumps() == path.read_bytes()


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_rewriting_every_value_unchanged_is_byte_identical(path):
    o = Options.load(path)
    for section in ("graphics", "VR"):
        for k, v in o.section(section).items():
            o.set(section, k, v)
    assert o.dumps() == path.read_bytes()


def test_set_changes_only_that_line():
    path = FIX / "options.DCS.lua"
    o = Options.load(path)
    assert o.get("graphics", "shadows") == 3 and o.get("graphics", "terrainTextures") == "min"
    o.update({"graphics.shadows": 4, "graphics.terrainTextures": "max", "graphics.sync": False,
              "graphics.forestDistanceFactor": 0.7})
    before, after = path.read_bytes().splitlines(), o.dumps().splitlines()
    assert len(before) == len(after)
    changed = [(a, b) for a, b in zip(before, after) if a != b]
    assert len(changed) == 4
    again = Options(o.dumps().decode())
    assert again.get("graphics", "shadows") == 4 and again.get("graphics", "sync") is False
    assert again.get("graphics", "forestDistanceFactor") == 0.7
    assert again.section("plugins") == Options.load(path).section("plugins")


def test_insert_missing_key_sorted_and_reparsable():
    o = Options.load(FIX / "options.DCS.lua")
    o.set("graphics", "SSAA", 1)
    text = o.dumps().decode()
    assert text.index('["SSAA"]') < text.index('["SSAO"]') > text.index('["MSAA"]')
    assert Options(text).get("graphics", "SSAA") == 1


def test_value_formats():
    for raw in ['"DLAA"', "0.66", "1.7777777777778", "true", "false", "3840", '""', "0"]:
        assert format_value(parse_value(raw)) == raw
    with pytest.raises(ValueError):
        parse_value("{")


def test_trial_session_restores_original(tmp_path):
    p = tmp_path / "options.lua"
    shutil.copy(FIX / "options.DCS.lua", p)
    original = sha256(p)
    with TrialSession(p) as s:
        s.write_trial({"graphics.shadows": 0})
        s.write_trial({"graphics.clouds": 0})           # trials never stack
        assert Options.load(p).get("graphics", "shadows") == 3
        assert Options.load(p).get("graphics", "clouds") == 0
    assert sha256(p) == original
    assert sorted(x.name for x in tmp_path.iterdir()) == ["options.lua"]


def test_recover_after_crash(tmp_path):
    p = tmp_path / "options.lua"
    shutil.copy(FIX / "options.DCS.lua", p)
    original = sha256(p)
    s = TrialSession(p)
    s.begin()
    s.write_trial({"graphics.shadows": 0})
    # ...process dies here; DCS may even have rewritten the file on exit
    p.write_bytes(p.read_bytes() + b"-- junk")
    assert recover(p) == "restored"
    assert sha256(p) == original
    assert recover(p) is False


def test_backup_and_list(tmp_path):
    p = tmp_path / "options.lua"
    shutil.copy(FIX / "options.DCS.lua", p)
    b1, b2 = backup(p), backup(p)
    assert b1 != b2 and list_backups(p) == sorted([b1, b2])
    assert b1.read_bytes() == p.read_bytes()


# -- rating --------------------------------------------------------------------
def test_machine_rating():
    top, weak = rate.rate_machine(INFO), rate.rate_machine(WEAK)
    assert top["grade"] == "A" and not top["estimated"]
    assert weak["grade"] in "DF" and weak["score"] < top["score"]
    unknown = rate.rate_machine({**INFO, "gpu": {"name": "Mystery GPU 9000", "vram_mb": 8000}})
    assert unknown["estimated"]


def test_settings_rating_on_test_box_flags_wasted_headroom():
    flat = rate.flat_options(Options.load(FIX / "options.DCS.lua"))
    fit = rate.rate_settings(INFO, flat, rate.rate_machine(INFO))
    text = " ".join(f["text"] for f in fit["findings"])
    assert "Terrain textures" in text and "Textures are not on High" in text
    assert "3840x2160 but the desktop is 2560x1440" in text
    # the goal a Balanced test would pick on this PC (4K on an RTX 4080), not the screen's full 144 Hz
    assert fit["basis"] == "estimated" and fit["target_fps"] == 90


def test_settings_rating_moves_with_load():
    machine = rate.rate_machine(WEAK)
    base = rate.flat_options(Options.load(FIX / "options.DCS.lua"))
    base.update({"graphics.width": 1920, "graphics.height": 1080})
    light = {**base, **{s["key"]: s["levels"][0]["v"] for s in M.SETTINGS}}
    heavy = {**base, **{s["key"]: s["levels"][-1]["v"] for s in M.SETTINGS},
             "graphics.Upscaling": "OFF", "graphics.AA": "MSAA", "graphics.MSAA": 2}
    r_light, r_heavy = (rate.rate_settings(WEAK, c, machine) for c in (light, heavy))
    assert r_light["fps"] > r_heavy["fps"]
    assert r_heavy["grade"] in "DF"
    measured = rate.rate_settings(WEAK, heavy, machine, {"p1_low_fps": 75, "avg_fps": 90, "vram_peak_mb": 4000})
    assert measured["basis"] == "measured" and measured["score"] > r_heavy["score"]


# -- model + optimizer -----------------------------------------------------------
def test_model_monotonic_and_calibration():
    mdl = M.Model(78, 100, 2560, 1440)
    ladder = M.upscale_ladder("nvidia")
    low = {s["key"]: s["levels"][0]["v"] for s in M.SETTINGS}
    high = {s["key"]: s["levels"][-1]["v"] for s in M.SETTINGS}
    assert mdl.frame_ms(high, ladder[0]) > mdl.frame_ms(low, ladder[0]) > mdl.frame_ms(low, ladder[-1])
    assert mdl.quality(high, ladder[0]) == pytest.approx(M.max_quality("nvidia"))
    mdl.calibrate(high, ladder[0], 50.0, 12000)
    assert mdl.fps(high, ladder[0]) == pytest.approx(50.0)
    assert mdl.vram_mb(high, ladder[0]) == pytest.approx(12000)


def test_level_index():
    s = next(x for x in M.SETTINGS if x["key"] == "graphics.forestDistanceFactor")
    assert M.level_index(s, 0.5) == 1 and M.level_index(s, 0.55) == 1 and M.level_index(s, 1) == 3
    civ = next(x for x in M.SETTINGS if x["key"] == "graphics.civTraffic")
    assert M.level_index(civ, "") == 0 and M.level_index(civ, "high") == 3


def test_choose_respects_budget_and_scales_with_hardware():
    strong, weak = M.Model(92, 100, 2560, 1440), M.Model(20, 45, 2560, 1440)
    cs, rs, fs = optimize.choose(strong, 120, 24000)
    cw, rw, fw = optimize.choose(weak, 60, 6000)
    assert fs and strong.fps(cs, rs) * 0.75 >= 120
    assert strong.quality(cs, rs) > weak.quality(cw, rw)
    assert weak.vram_mb(cw, rw) <= 6000 * optimize.VRAM_BUDGET or not fw
    if fw:
        assert weak.fps(cw, rw) * 0.75 >= 60


class FakePC:
    """Stands in for DCS: a 'true' machine the optimizer's model does not know."""

    def __init__(self, current, gpu, cpu, w=2560, h=1440, low_ratio=0.7):
        self.truth = M.Model(gpu, cpu, w, h)
        self.current, self.low_ratio, self.calls = current, low_ratio, []

    def measure(self, changes):
        cfg = dict(self.current)
        cfg.update(changes or {})
        self.calls.append(changes)
        rung = M.current_rung(cfg, "nvidia")
        fps = self.truth.fps(cfg, rung)
        return {"avg_fps": fps, "p1_low_fps": fps * self.low_ratio,
                "vram_peak_mb": self.truth.vram_mb(cfg, rung), "scenes": []}


def _current():
    return rate.flat_options(Options.load(FIX / "options.DCS.lua")) | {"graphics.width": 2560, "graphics.height": 1440}


@pytest.mark.parametrize("true_gpu,true_cpu", [(78, 100), (40, 60), (120, 100)])
def test_run_converges_when_model_is_wrong(true_gpu, true_cpu):
    cur = _current()
    pc = FakePC(cur, true_gpu, true_cpu)
    guess = M.Model(78, 100, 2560, 1440)          # what the tier table believes
    out = optimize.run(guess, cur, "nvidia", 120, 16376, pc.measure, log=lambda *_: None)
    assert pc.calls[0] is None and len(pc.calls) <= 1 + optimize.MAX_CONFIRM_RUNS
    rec = out["recommended"]
    if out["target_reached"] and rec:
        assert rec["result"]["p1_low_fps"] >= out["target_fps"] * optimize.HIT_MARGIN
        assert set(rec["changes"]) <= {s["key"] for s in M.SETTINGS} | {
            "graphics.Upscaling", "graphics.AA", "graphics.DLSS_PerfQuality", "graphics.MSAA", "graphics.Scaling"}
    never = set(M.TABLE["never_touch"])
    for h in out["history"]:
        assert not never & set(h["changes"])


def test_run_unreachable_target_recommends_fastest_seen():
    cur = _current()
    pc = FakePC(cur, 6, 20)
    out = optimize.run(M.Model(78, 100, 2560, 1440), cur, "nvidia", 120, 4096, pc.measure, log=lambda *_: None)
    assert not out["target_reached"] and out["recommended"] is not None
    assert out["recommended"]["result"]["p1_low_fps"] >= out["before"]["p1_low_fps"]


def test_full_mode_measures_each_setting_and_uses_costs():
    cur = _current()
    pc = FakePC(cur, 60, 80)
    mdl = M.Model(78, 100, 2560, 1440)
    out = optimize.run(mdl, cur, "nvidia", 120, 16376, pc.measure, full=True, log=lambda *_: None)
    assert set(mdl.measured) == {s["key"] for s in M.SETTINGS if s.get("measure") is not False}
    assert out["history"]


def test_describe_changes():
    cur = _current()
    lst = optimize.describe_changes(cur, {"graphics.shadows": 4, "graphics.textures": 1, "graphics.water": 0})
    assert [c["label"] for c in lst] == ["Shadows", "Water"]
    assert lst[0] == {"key": "graphics.shadows", "label": "Shadows", "from": "Medium", "to": "High", "direction": "up"}


# -- benchmark math -------------------------------------------------------------
def test_frame_stats():
    ms = [10.0] * 990 + [50.0] * 10
    s = frame_stats(ms)
    assert s["p1_low_fps"] == 20.0 and s["stutters"] == 10 and s["frames"] == 1000
    assert s["avg_fps"] == pytest.approx(1000 / 10.4, abs=0.01)
    with pytest.raises(BenchError):
        frame_stats([10.0] * 5)


def test_parse_result_failure_is_reported():
    with pytest.raises(BenchError, match="unit not found"):
        parse_result({"ok": False, "reason": "unit not found: X", "scenes": []})
    r = parse_result({"ok": True, "scenes": [{"name": "city", "shot": "", "frame_ms": ["8.1"] * 100}]})
    assert r["scenes"][0]["name"] == "city" and optimize.summarize(r)["p1_low_fps"] == pytest.approx(123.46, abs=0.01)


# -- fixes after the first real session -------------------------------------------
def test_slider_values_between_levels_are_shown_truthfully():
    cur = _current() | {"graphics.clutterMaxDistance": 750, "graphics.forestDistanceFactor": 0.55}
    lst = {c["key"]: c for c in optimize.describe_changes(
        cur, {"graphics.clutterMaxDistance": 1500, "graphics.forestDistanceFactor": 0.5})}
    assert lst["graphics.clutterMaxDistance"]["from"] == "750 m" and lst["graphics.clutterMaxDistance"]["to"] == "1500 m"
    assert lst["graphics.clutterMaxDistance"]["direction"] == "up"
    assert lst["graphics.forestDistanceFactor"]["from"] == "55%" and lst["graphics.forestDistanceFactor"]["direction"] == "down"
    shadows = next(s for s in M.SETTINGS if s["key"] == "graphics.flatTerrainShadows")
    assert M.level_name(shadows, 0) == "Default"


def test_instant_scorecard_uses_last_benchmark(tmp_path):
    (tmp_path / "Config").mkdir()
    profile = {"path": str(tmp_path)}
    cur = _current()
    pc = FakePC(cur, 55, 80)                      # real PC is slower than the table says
    out = optimize.run(M.Model(78, 100, 2560, 1440), cur, "nvidia", 120, 16376, pc.measure, log=lambda *_: None)
    machine = rate.rate_machine(INFO)
    assert rate.load_calibration(profile, INFO, cur) is None
    rate.save_calibration(profile, INFO, cur, out["learned"])
    calib = rate.load_calibration(profile, INFO, cur)

    rec = out["recommended"]
    applied = cur | rec["changes"] if rec else cur
    measured = (rec["result"] if rec else out["before"])["p1_low_fps"]
    generic = rate.rate_settings(INFO, applied, machine)
    learned = rate.rate_settings(INFO, applied, machine, calibration=calib)
    assert learned["basis"] == "estimated from your last test"
    assert learned["fps"] == pytest.approx(measured, rel=0.03)
    assert abs(generic["fps"] - measured) > abs(learned["fps"] - measured)
    # a different GPU or resolution must not reuse it
    assert rate.load_calibration(profile, {**INFO, "gpu": {"name": "Other"}}, cur) is None
    assert rate.load_calibration(profile, INFO, cur | {"graphics.width": 1920}) is None


def test_full_mode_survives_a_failed_launch():
    cur = _current()
    pc = FakePC(cur, 60, 80)
    calls = {"n": 0}

    def flaky(changes):
        calls["n"] += 1
        if calls["n"] in (3, 4):
            raise RuntimeError("DCS did not finish")
        return pc.measure(changes)
    mdl = M.Model(78, 100, 2560, 1440)
    out = optimize.run(mdl, cur, "nvidia", 120, 16376, flaky, full=True, log=lambda *_: None)
    assert out["recommended"] or out["keep_current"]
    assert 0 < len(mdl.measured) < len(M.SETTINGS) + 1


def test_fast_cost_runs_use_their_own_baseline_and_skip_cheap_settings():
    cur = _current()
    pc = FakePC(cur, 60, 80)
    fast_calls = []

    def fast(changes):
        fast_calls.append(changes)
        r = pc.measure(changes)
        return {**r, "avg_fps": r["avg_fps"] * 1.1}      # a shorter window reads differently
    mdl = M.Model(78, 100, 2560, 1440)
    optimize.run(mdl, cur, "nvidia", 120, 16376, pc.measure, full=True, log=lambda *_: None, measure_fast=fast)
    assert fast_calls[0] is None                          # short baseline first
    touched = {k for c in fast_calls[1:] if c for k in c}
    assert fast_calls.count(None) >= 3                    # baseline re-checked along the way
    assert "graphics.anisotropy" not in touched and "graphics.shadows" in touched
    assert "graphics.anisotropy" not in mdl.measured


def test_session_screenshots_are_cleaned_up(tmp_path, monkeypatch):
    from dcstune import bench
    monkeypatch.setattr(bench, "dcs_running", lambda: False)
    cfg = tmp_path / "Config"; cfg.mkdir()
    shutil.copy(FIX / "options.DCS.lua", cfg / "options.lua")
    shots = tmp_path / "ScreenShots"; shots.mkdir()
    (shots / "my_own_screenshot.jpg").write_text("x")
    (shots / "dcstune_r01_city.jpg").write_text("older session")
    b = bench.Bench({"path": str(tmp_path), "name": "DCS", "options": str(cfg / "options.lua")}, tmp_path / "DCS.exe")
    with b:
        for n in ("r01_city", "r02_city", "r03_city"):
            (shots / f"dcstune_{b.session_id}{n}.jpg").write_text("x")
        b.keep_shots.add(f"dcstune_{b.session_id}r01_city")
    left = sorted(p.name for p in shots.iterdir())
    # a new before/recommended set replaces older sessions' leftovers; the player's own files stay
    assert left == sorted(["my_own_screenshot.jpg", f"dcstune_{b.session_id}r01_city.jpg"])
    assert not (tmp_path / "Scripts" / "Hooks" / "dcstune_bench.lua").exists()


def test_hardware_summary_and_overall():
    info = dict(INFO, installs=[{"media": "SSD", "version": "2.9.31.29434"}])
    rows = {r["label"]: r["value"] for r in rate.hardware_summary(info)}
    assert rows["Graphics card"] == "NVIDIA GeForce RTX 4080" and rows["Video memory"] == "16 GB"
    assert rows["Display"] == "2560 x 1440 at 143 Hz" and rows["DCS drive"] == "SSD"
    assert rows["Processor"].endswith("(8 cores)") and rows["DCS version"] == "2.9.31.29434"
    assert [r["label"] for r in rate.hardware_summary({})][:2] == ["Graphics card", "Video memory"]   # never crashes
    total = rate.overall({"score": 90}, {"score": 50, "basis": "measured"})
    assert total == {"score": 66, "grade": "C", "basis": "measured"}
    assert rate.overall({"score": 30}, {"score": 100, "basis": "estimated"})["score"] == 72


# -- lessons from the disturbed thorough run on 2026-11-10 ---------------------------
def test_never_recommends_worse_than_current():
    cur = _current()
    pc = FakePC(cur, 78, 100)
    n = {"i": 0}

    def measure(changes):
        n["i"] += 1
        r = pc.measure(changes)
        if changes:                     # every candidate measures badly (PC got busy)
            r = {**r, "avg_fps": r["avg_fps"] * 0.6, "p1_low_fps": 100.0}
        else:
            r = {**r, "p1_low_fps": 131.0}
        return r
    out = optimize.run(M.Model(78, 100, 2560, 1440), cur, "nvidia", 120, 16376, measure, log=lambda *_: None)
    assert out["keep_current"] and out["recommended"] is None and out["target_reached"]


def test_disturbed_cost_measurements_are_discarded():
    cur = _current()
    pc = FakePC(cur, 60, 80)
    n = {"i": 0}
    logs = []

    def measure(changes):
        n["i"] += 1
        r = pc.measure(changes)
        if 8 <= n["i"] <= 14:           # another program grabs the GPU for a while
            r = {**r, "avg_fps": r["avg_fps"] * 0.75}
        return r
    mdl = M.Model(78, 100, 2560, 1440)
    out = optimize.run(mdl, cur, "nvidia", 120, 16376, measure, full=True, log=logs.append)
    assert out["disturbed"] is True
    assert any("another program" in m for m in logs)
    measurable = {s["key"] for s in M.SETTINGS if s.get("measure") is not False}
    assert 0 < len(mdl.measured) < len(measurable)        # clean blocks kept, disturbed ones dropped
    for costs in mdl.measured.values():                    # nothing absurd survived
        assert all(costs[i] <= costs[j] + 0.3 for i in costs for j in costs if i < j)


def test_clean_full_run_is_not_flagged():
    cur = _current()
    pc = FakePC(cur, 60, 80)
    out = optimize.run(M.Model(78, 100, 2560, 1440), cur, "nvidia", 120, 16376, pc.measure, full=True, log=lambda *_: None)
    assert out["disturbed"] is False


def test_busy_gpu_refuses_to_start(tmp_path, monkeypatch):
    from dcstune import bench
    monkeypatch.setattr(bench, "dcs_running", lambda: False)
    monkeypatch.setattr(bench, "gpu_idle_check", lambda: (42.0, 8089.0))
    cfg = tmp_path / "Config"; cfg.mkdir()
    shutil.copy(FIX / "options.DCS.lua", cfg / "options.lua")
    before = sha256(cfg / "options.lua")
    b = bench.Bench({"path": str(tmp_path), "name": "DCS", "options": str(cfg / "options.lua")}, tmp_path / "DCS.exe")
    with pytest.raises(bench.BenchError, match="Another program is using your graphics card"):
        b.__enter__()
    assert sha256(cfg / "options.lua") == before and sorted(p.name for p in cfg.iterdir()) == ["options.lua"]
    b.allow_busy = True
    with b:
        assert b.other_vram_mb == 8089.0


def test_headset_software_load_does_not_block_a_vr_test(tmp_path, monkeypatch):
    """A VR tester's Mixed Reality portal alone kept the card 38% busy and the test refused to run."""
    from dcstune import bench
    monkeypatch.setattr(bench, "dcs_running", lambda: False)
    monkeypatch.setattr(bench, "gpu_idle_check", lambda: (38.0, 1500.0))
    cfg = tmp_path / "Config"; cfg.mkdir()
    shutil.copy(FIX / "options.DCS.lua", cfg / "options.lua")
    prof = {"path": str(tmp_path), "name": "DCS", "options": str(cfg / "options.lua")}
    with pytest.raises(bench.BenchError):
        bench.Bench(prof, tmp_path / "DCS.exe").__enter__()          # on a monitor 38% is still too busy
    lines = []
    with bench.Bench(prof, tmp_path / "DCS.exe", vr=True, log=lines.append):
        pass
    assert any("headset software" in l for l in lines)
    monkeypatch.setattr(bench, "gpu_idle_check", lambda: (97.0, 1500.0))  # a game running alongside the headset
    with pytest.raises(bench.BenchError, match="Another program is using your graphics card"):
        bench.Bench(prof, tmp_path / "DCS.exe", vr=True).__enter__()


def test_video_memory_held_by_other_programs_is_warned_about(tmp_path, monkeypatch):
    """A local AI model holding video memory does not stop the test, but the player is told."""
    from dcstune import bench, report as R
    assert bench.other_vram_high(7200, 16376) and not bench.other_vram_high(2100, 16376)
    assert bench.other_vram_high(2600, 8192) and not bench.other_vram_high(2600, 16376)    # a share of big cards
    assert bench.other_vram_high(2600) and not bench.other_vram_high(0)                    # card size unknown
    monkeypatch.setattr(bench, "dcs_running", lambda: False)
    cfg = tmp_path / "Config"; cfg.mkdir()
    shutil.copy(FIX / "options.DCS.lua", cfg / "options.lua")
    prof = {"path": str(tmp_path), "name": "DCS", "options": str(cfg / "options.lua")}
    for other, warned in ((7200.0, True), (2100.0, False)):
        monkeypatch.setattr(bench, "gpu_idle_check", lambda: (1.0, other))
        said = []
        with bench.Bench(prof, tmp_path / "DCS.exe", log=said.append, vram_total_mb=16376):
            pass
        assert any("other programs are using 7.0 GB of 16 GB" in m for m in said) is warned


# -- no-restart batches ---------------------------------------------------------------
def _batch_fn(pc, record, disturb=lambda n, i: 1.0, fail=()):
    def batch(changes_list):
        n = len(record)
        record.append(changes_list)
        if n in fail:
            raise RuntimeError("DCS crashed")
        return [{"avg_fps": pc.measure(c)["avg_fps"] * disturb(n, i)} for i, c in enumerate(changes_list)]
    return batch


def test_batches_measure_everything_except_restart_settings():
    cur = _current()
    pc, batches, singles = FakePC(cur, 60, 80), [], []

    def fast(c):
        singles.append(c)
        return pc.measure(c)
    mdl = M.Model(78, 100, 2560, 1440)
    out = optimize.run(mdl, cur, "nvidia", 120, 16376, pc.measure, full=True, log=lambda *_: None,
                       measure_fast=fast, measure_batch=_batch_fn(pc, batches))
    assert out["disturbed"] is False
    in_batches = {k for b in batches for c in b if c for k in c}
    in_singles = {k for c in singles if c for k in c}
    assert in_singles == {s["key"] for s in M.SETTINGS if s.get("restart")}
    assert in_singles == {"graphics.terrainTextures", "graphics.textures"} and "graphics.visibRange" in in_batches
    assert not in_batches & in_singles and "graphics.shadows" in in_batches
    for b in batches:
        assert b[0] is None and b[-1] is None and len(b) <= optimize.BATCH_SIZE + 2
    measurable = {s["key"] for s in M.SETTINGS if s.get("measure") is not False}
    assert set(mdl.measured) == measurable
    # the measured cost equals the true cost on the fake PC
    shadows = next(s for s in M.SETTINGS if s["key"] == "graphics.shadows")
    rung = M.current_rung(cur, "nvidia")
    true = pc.truth.frame_ms(cur | {"graphics.shadows": 4}, rung) - pc.truth.frame_ms(cur | {"graphics.shadows": 0}, rung)
    assert mdl.measured["graphics.shadows"][len(shadows["levels"]) - 1] == pytest.approx(true, rel=0.02)


def test_disturbed_or_failed_batch_is_discarded_but_others_kept(monkeypatch):
    monkeypatch.setattr(optimize, "BATCH_SIZE", 4)
    cur = _current()
    pc, batches, logs = FakePC(cur, 60, 80), [], []
    slow_tail = lambda n, i: 0.8 if (n == 0 and i >= 4) else 1.0     # PC slows mid-way through batch 0
    mdl = M.Model(78, 100, 2560, 1440)
    out = optimize.run(mdl, cur, "nvidia", 120, 16376, pc.measure, full=True, log=logs.append,
                       measure_batch=_batch_fn(pc, batches, slow_tail))
    assert out["disturbed"] is True and any("speed changed during this run" in m for m in logs)
    first_batch_keys = {k for c in batches[0] if c for k in c}
    assert len(batches) >= 2 and mdl.measured                      # later batch still counted
    kept = set(mdl.measured)
    later_only = {k for b in batches[1:] for c in b if c for k in c} - first_batch_keys
    assert later_only <= kept and not (first_batch_keys - later_only) & kept

    mdl2, batches2 = M.Model(78, 100, 2560, 1440), []
    out2 = optimize.run(mdl2, cur, "nvidia", 120, 16376, pc.measure, full=True, log=lambda *_: None,
                        measure_batch=_batch_fn(pc, batches2, fail={0}))
    assert out2["disturbed"] is True and (out2["recommended"] or out2["keep_current"])


def test_bench_batch_builds_self_resetting_trials(tmp_path, monkeypatch):
    from dcstune import bench
    monkeypatch.setattr(bench, "dcs_running", lambda: False)
    monkeypatch.setattr(bench, "gpu_idle_check", lambda: (1.0, 2000.0))
    cfg = tmp_path / "Config"; cfg.mkdir()
    shutil.copy(FIX / "options.DCS.lua", cfg / "options.lua")
    b = bench.Bench({"path": str(tmp_path), "name": "DCS", "options": str(cfg / "options.lua")}, tmp_path / "DCS.exe")
    seen = {}

    def fake_run_trials(trials, short=True, screenshots=True):
        seen.update(trials=trials, screenshots=screenshots)
        return [{"avg_fps": 100.0 + n} for n, _ in enumerate(trials)]
    with b:
        monkeypatch.setattr(b, "run_trials", fake_run_trials)
        out = b.measure_batch([None, {"graphics.shadows": 0}, {"graphics.clouds": 0}, None])
    # the warm-up trial's result is dropped
    assert [r["avg_fps"] for r in out] == [101.0, 102.0, 103.0, 104.0] and seen["screenshots"] is False
    sets = [t["set"] for t in seen["trials"]]
    # fixture values: shadows 3, clouds 3. Every trial names both, so each undoes the one before.
    assert sets == [{"shadows": 3, "clouds": 3}, {"shadows": 3, "clouds": 3}, {"shadows": 0, "clouds": 3},
                    {"shadows": 3, "clouds": 0}, {"shadows": 3, "clouds": 3}]
    assert [t["settle_sec"] for t in seen["trials"]] == [20, 10, 10, 10, 10]   # equal waits for all measured trials


def test_marginal_candidate_does_not_replace_settings_that_already_hold_the_goal():
    """Clean thorough run 2026-11-10: current 138 FPS lows (goal 120); the candidate looked
    slightly better on paper but measured 118. That is not a recommendation."""
    cur = _current()
    pc = FakePC(cur, 78, 100)

    def measure(changes):
        r = pc.measure(changes)
        return {**r, "p1_low_fps": 118.0 if changes else 138.0}
    out = optimize.run(M.Model(78, 100, 2560, 1440), cur, "nvidia", 120, 16376, measure, log=lambda *_: None)
    assert out["keep_current"] and out["recommended"] is None and out["target_reached"]


def test_scorecard_shows_measured_numbers_for_settings_that_were_tested(tmp_path):
    (tmp_path / "Config").mkdir()
    profile = {"path": str(tmp_path)}
    cur = _current()
    machine = rate.rate_machine(INFO)
    rec = cur | {"graphics.shadows": 4, "graphics.forestDistanceFactor": 1}
    learned = {"calibration": 1.0, "vram_offset": 0, "low_ratio": 0.7, "measured": {}}
    rate.save_calibration(profile, INFO, cur, learned, [
        (cur, {"p1_low_fps": 166, "avg_fps": 260, "vram_peak_mb": 6334}),
        (rec, {"p1_low_fps": 123, "avg_fps": 171, "vram_peak_mb": 7901})])
    # 1 and 1.0 are the same setting once DCS or the tool has rewritten the file
    applied = rec | {"graphics.forestDistanceFactor": 1.0}
    fit = rate.rate_settings(INFO, applied, machine, calibration=rate.load_calibration(profile, INFO, applied))
    assert fit["basis"] == "measured in your last test" and fit["fps"] == 123 and fit["vram_mb"] == 7901
    other = rec | {"graphics.shadows": 2}
    assert rate.rate_settings(INFO, other, machine, calibration=rate.load_calibration(profile, INFO, other))["basis"] \
        == "estimated from your last test"
    # a later test keeps earlier results
    rate.save_calibration(profile, INFO, cur, learned, [(other, {"p1_low_fps": 140, "avg_fps": 190})])
    assert len(rate.load_calibration(profile, INFO, cur)["results"]) == 3


# -- the hook cannot be left behind or driven by a stray file --------------------------
def _bench(tmp_path, monkeypatch):
    from dcstune import bench
    monkeypatch.setattr(bench, "dcs_running", lambda: False)
    monkeypatch.setattr(bench, "gpu_idle_check", lambda: (0.0, 0.0))
    cfg = tmp_path / "Config"; cfg.mkdir()
    shutil.copy(FIX / "options.DCS.lua", cfg / "options.lua")
    return bench, bench.Bench({"path": str(tmp_path), "name": "DCS", "options": str(cfg / "options.lua")},
                              tmp_path / "DCS.exe")


def test_each_installed_hook_has_its_own_key_and_directive_carries_it(tmp_path, monkeypatch):
    bench, b = _bench(tmp_path, monkeypatch)
    hook = tmp_path / "Scripts" / "Hooks" / "dcstune_bench.lua"
    seen = []

    class Proc:
        def __init__(self, args, cwd): seen.append(dict(json.loads(b.directive.read_text()), hook=hook.read_text()))
        def wait(self, timeout=None): b.result.write_text('{"ok":true}')
    monkeypatch.setattr(bench.subprocess, "Popen", Proc)
    monkeypatch.setattr(bench.time, "sleep", lambda s: None)
    with b:
        text = hook.read_text()
        assert bench.KEY_MARK not in text and f'"{b.key}"' in text and len(b.key) == 32
        b._launch(None, {"tag": "x"}, True, 100)
        b._launch(None, {"tag": "y"}, True, 100)
    d1, d2 = seen
    assert d1["key"] != d2["key"] and d2["key"] == b.key                         # new hook and key for every DCS start
    assert f'"{d1["key"]}"' in d1["hook"] and f'"{d2["key"]}"' in d2["hook"]
    assert len(d1["password"]) == 32 and d1["password"] != d2["password"]       # new for every DCS start
    assert 20000 <= d1["port"] < 60000 and d1["mission"] == str(b.mission_dst)
    assert 0 < d1["not_after"] - time.time() <= bench.DIRECTIVE_VALID_SEC
    assert not hook.exists()
    first = b.key
    with b:
        assert b.key != first


def test_leftovers_of_an_interrupted_test_are_removed_at_start(tmp_path, monkeypatch):
    bench, b = _bench(tmp_path, monkeypatch)
    b.__enter__()                                   # ...and the program is killed here
    b.directive.write_text("{}")
    assert b.hook_dst.exists() and b.mission_dst.exists()
    assert sorted(bench.remove_leftovers(tmp_path)) == ["dcstune_bench.lua", "dcstune_bench.miz", "dcstune_directive.json"]
    assert not b.hook_dst.exists() and not b.mission_dst.exists() and not b.directive.exists()
    assert bench.remove_leftovers(tmp_path) == []


def test_primary_display_replaces_the_cards_own_figures():
    """Two monitors: the card reported the second one (1440p 144 Hz) while DCS runs on the
    primary (4K 60 Hz). The primary one must set the resolution and the frame-rate goal."""
    from dcstune.sysinfo import normalize
    raw = {"gpus": [{"name": "NVIDIA GeForce RTX 4080", "vram_mb": 16376, "width": 2560, "height": 1440, "refresh": 143}],
           "display": {"width": 3840, "height": 2160, "refresh": 60, "count": 2}}
    g = normalize(raw)["gpu"]
    assert (g["width"], g["height"], g["refresh"]) == (3840, 2160, 60) and g["vram_mb"] == 16376
    assert raw["gpus"][0]["width"] == 2560                      # the input is not altered
    for missing in (None, {}, {"width": 0, "height": 0}):       # no answer from Windows: keep the card's figures
        g = normalize(dict(raw, display=missing))["gpu"]
        assert (g["width"], g["height"], g["refresh"]) == (2560, 1440, 143)
    assert normalize(dict(raw, display={"width": 3840, "height": 2160, "refresh": None}))["gpu"]["refresh"] == 143


# -- VR: monitor numbers must never be reported as headset numbers ----------------------
# Lines DCS 2.9.31 really wrote on 2026-11-13: first with no headset behind the VR software,
# then with a (simulated) headset that accepted the picture.
LOG_NO_HEADSET = """INFO    VISUALIZER (Main): [00:57:49.896][Info   ] OpenXR: Instance RuntimeName=Pimax OpenXR RuntimeVersion=0.1.0
WARNING VISUALIZER (Main): [00:57:49.897][Warning] OpenXR: waiting for HMD to warm up...
ERROR   VISUALIZER (Main): OpenXR failure XrResult failure [XR_ERROR_FORM_FACTOR_UNAVAILABLE]
ERROR   VISUALIZER (Main): OpenXR exception: XrResult failure [XR_ERROR_FORM_FACTOR_UNAVAILABLE]
"""
LOG_IN_HEADSET = """INFO    VISUALIZER (Main): [01:01:01.783][Info   ] OpenXR: Instance RuntimeName=SteamVR/OpenXR RuntimeVersion=2.18.4
INFO    VISUALIZER (21588): [01:01:09.068][Info   ] OpenXR: Creating swapchain for view 0 with dimensions Width=2880 Height=2880 SampleCount=1
INFO    VISUALIZER (21588): [01:01:09.070][Info   ] OpenXR: Creating swapchain for view 1 with dimensions Width=2880 Height=2880 SampleCount=1
"""


def test_vr_run_that_fell_back_to_the_monitor_is_refused(tmp_path, monkeypatch):
    bench, b = _bench(tmp_path, monkeypatch)
    assert bench.vr_started(LOG_IN_HEADSET) and not bench.vr_started(LOG_NO_HEADSET) and not bench.vr_started("")
    b.vr = True
    logs = tmp_path / "Logs"; logs.mkdir()

    class Proc:
        def __init__(self, args, cwd): assert ("--force_enable_VR" in args) is b.vr
        def wait(self, timeout=None): b.result.write_text('{"ok":true}')       # DCS finished - on the monitor
    monkeypatch.setattr(bench.subprocess, "Popen", Proc)
    monkeypatch.setattr(bench.time, "sleep", lambda s: None)
    (logs / "dcs.log").write_text(LOG_NO_HEADSET)
    with b:
        with pytest.raises(bench.BenchError, match="ran on the monitor instead"):
            b._launch(None, {"tag": "x"}, True, 100)
        assert not b.result.exists() and not b.directive.exists()
        assert (tmp_path / "Config" / "dcstune-last-failure.log").read_text() == LOG_NO_HEADSET
        (logs / "dcs.log").write_text(LOG_IN_HEADSET)
        assert b._launch(None, {"tag": "y"}, True, 100)[0] == {"ok": True}
        (logs / "dcs.log").unlink()                                            # no log to prove it: refuse
        with pytest.raises(bench.BenchError, match="ran on the monitor instead"):
            b._launch(None, {"tag": "z"}, True, 100)
    b.vr = False                                                               # monitor tests never look at it
    with b:
        assert b._launch(None, {"tag": "m"}, True, 100)[0] == {"ok": True}


def test_headset_software_is_not_counted_as_another_program(tmp_path, monkeypatch):
    from dcstune import bench
    # 2026-11-13: 3.6 GB in use before DCS started, 1.5 GB of it SteamVR - no warning in VR, a warning on the monitor
    assert bench.other_vram_high(3600, 16376) and not bench.other_vram_high(3600, 16376, vr=True)
    assert bench.other_vram_high(7200, 16376, vr=True)                         # an AI model on top still warns
    monkeypatch.setattr(bench, "dcs_running", lambda: False)
    monkeypatch.setattr(bench, "gpu_idle_check", lambda: (1.0, 3600.0))
    cfg = tmp_path / "Config"; cfg.mkdir()
    shutil.copy(FIX / "options.DCS.lua", cfg / "options.lua")
    prof = {"path": str(tmp_path), "name": "DCS", "options": str(cfg / "options.lua")}
    for vr in (True, False):
        said = []
        with bench.Bench(prof, tmp_path / "DCS.exe", log=said.append, vr=vr, vram_total_mb=16376):
            pass
        assert any("other programs are using" in m for m in said) is (not vr)


def test_busy_dcs_gets_more_time_but_not_forever(tmp_path):
    # past the deadline, DCS keeps going only while its log is still being written
    import os, time, types
    from dcstune import bench
    (tmp_path / "Logs").mkdir()
    log = tmp_path / "Logs" / "dcs.log"
    log.write_text("x")
    me = types.SimpleNamespace(profile_dir=tmp_path, log=lambda *a: None)
    now = time.time()
    assert bench.Bench._still_working(me, deadline=now - 10)
    assert not bench.Bench._still_working(me, deadline=now - bench.BUSY_EXTRA_SEC - 10)
    os.utime(log, (now - 600, now - 600))
    assert not bench.Bench._still_working(me, deadline=now - 10)


def test_gpu_counters_work_on_non_english_windows(monkeypatch):
    from dcstune import bench
    """#21: Get-Counter needs translated counter names on non-English Windows, so the sampler
    falls back to the WMI classes, whose names never change, and reads numbers in invariant culture."""
    cap = {}

    def fake(args, **kw):
        cap["cmd"] = args[-1]
        return type("R", (), {"stdout": "8123;97.5\n"})()
    monkeypatch.setattr(bench.subprocess, "run", fake)
    g = bench.GpuSampler()
    g._nvidia = None
    assert g._sample() == (8123.0, 97.5)
    for want in ("Win32_PerfFormattedData_GPUPerformanceCounters_GPUAdapterMemory", "DedicatedUsage",
                 "Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine", "InvariantCulture"):
        assert want in cap["cmd"], want


def test_scene_load_uses_windows_counter_even_with_nvidia_smi(monkeypatch):
    """#31: nvidia-smi's utilization read 99% whether the card was full or not; Task Manager's
    counter told them apart, so scene load always comes from it."""
    from dcstune import bench

    def fake(args, **kw):
        out = "8000, 99\n" if "nvidia" in str(args[0]) else "8100;90.0\n"
        return type("R", (), {"stdout": out})()
    monkeypatch.setattr(bench.subprocess, "run", fake)
    g = bench.GpuSampler()
    g._nvidia = "nvidia-smi"
    assert g._sample() == (8000.0, 99.0) and g._windows_load() == 90.0
    assert bench.GpuSampler()._load_thread is None or g._nvidia


def test_dlss_through_optiscaler_on_an_amd_card_keeps_dlss_choices():
    """Discord, 2026-11-17: a player runs DLSS on an RX 9070 XT through OptiScaler. The tool used to
    offer such a card only FSR, TAA and MSAA; with DLSS already selected it now keeps the DLSS choices."""
    from dcstune import sysinfo
    amd = {"gpu": {"name": "AMD Radeon RX 9070 XT"}}
    assert sysinfo.upscaling_vendor(amd, {"graphics.Upscaling": "FSR"}) == "other"
    assert sysinfo.upscaling_vendor(amd, {"graphics.Upscaling": "DLSS", "graphics.DLSS_PerfQuality": 1}) == "nvidia"
    assert sysinfo.upscaling_vendor(amd, {"graphics.AA": "DLAA"}) == "nvidia"
    assert sysinfo.upscaling_vendor({"gpu": {"name": "NVIDIA GeForce RTX 4080"}}, {}) == "nvidia"
    assert any("DLSS" in r["name"] for r in M.upscale_ladder(sysinfo.upscaling_vendor(amd, {"graphics.Upscaling": "DLSS"})))
    assert not any("DLSS" in r["name"] for r in M.upscale_ladder(sysinfo.upscaling_vendor(amd, {})))


def _capped(pc, cap):
    """A PC measured under a frame-rate limit: nothing reads higher than the limit."""
    def measure(changes):
        r = pc.measure(changes)
        fps = min(r["avg_fps"], cap)
        return dict(r, avg_fps=fps, p1_low_fps=min(r["p1_low_fps"], fps))
    return measure


@pytest.mark.parametrize("true_gpu,true_cpu", [(78, 100), (160, 140), (300, 200)])
def test_run_under_a_frame_rate_limit_still_finds_a_setup_that_holds_the_goal(true_gpu, true_cpu):
    # The test runs limited to twice the goal (2026-11-18). A fast PC then reads "at least", and the
    # search has to work from that without recommending something that misses the goal.
    cur = _current()
    cap = 120                                              # goal 60
    logs = []
    capped = FakePC(cur, true_gpu, true_cpu)
    out = optimize.run(M.Model(78, 100, 2560, 1440), cur, "nvidia", 60, 16376, _capped(capped, cap),
                       log=logs.append, fps_cap=cap)
    free = FakePC(cur, true_gpu, true_cpu)
    ref = optimize.run(M.Model(78, 100, 2560, 1440), cur, "nvidia", 60, 16376, free.measure, log=lambda *_: None)
    assert out["target_reached"] and ref["target_reached"]
    assert len(capped.calls) <= 1 + optimize.MAX_CONFIRM_RUNS
    for o in (out,):
        rec = o["recommended"]
        if rec:                                            # what is recommended really holds the goal on the true PC
            true = capped.truth.fps(dict(cur, **{k: v for k, v in rec["changes"].items()}),
                                    M.current_rung(dict(cur, **rec["changes"]), "nvidia"))
            assert true * capped.low_ratio >= 60 * optimize.HIT_MARGIN
    at_limit = capped.truth.fps(cur, M.current_rung(cur, "nvidia")) >= cap * optimize.AT_CAP
    assert any("reach the test's limit of 120 FPS" in l for l in logs) == at_limit
    # the limit never makes the recommendation look worse than what an unlimited test would pick by much
    q = lambda o: o["recommended"]["quality"] if o["recommended"] else o["current_quality"]
    assert q(out) >= q(ref) - 0.1 * out["max_quality"]


def test_full_mode_does_not_learn_costs_from_runs_at_the_limit():
    cur = _current()
    pc = FakePC(cur, 400, 300)                             # far faster than the limit whatever is set
    mdl = M.Model(78, 100, 2560, 1440)
    logs = []
    out = optimize.run(mdl, cur, "nvidia", 60, 16376, _capped(pc, 120), full=True, log=logs.append, fps_cap=120)
    assert not mdl.measured                                # every cost run sat at the limit: estimates kept
    assert not out["disturbed"]                            # and that is not "another program was using the PC"
    assert any("can't be measured; using the estimate" in l for l in logs)
    assert not any("do not make sense" in l for l in logs)
    slow = FakePC(cur, 30, 50)                             # a PC under the limit: costs are learned as before
    mdl2 = M.Model(78, 100, 2560, 1440)
    optimize.run(mdl2, cur, "nvidia", 60, 16376, _capped(slow, 120), full=True, log=lambda *_: None, fps_cap=120)
    assert mdl2.measured


def test_optiscaler_found_next_to_dcs_exe(tmp_path):
    """#56: OptiScaler's settings file next to DCS.exe (bin-mt or bin) is detected; nothing else is."""
    from dcstune import sysinfo
    (tmp_path / "bin-mt").mkdir()
    (tmp_path / "bin").mkdir()
    inst = {"path": str(tmp_path)}
    assert not sysinfo.optiscaler(inst)
    assert not sysinfo.optiscaler(None) and not sysinfo.optiscaler({})
    (tmp_path / "bin" / "dxgi.dll").write_bytes(b"x")          # a generic proxy name alone is not proof
    assert not sysinfo.optiscaler(inst)
    (tmp_path / "bin-mt" / "OptiScaler.ini").write_text("[Upscalers]\n")
    assert sysinfo.optiscaler(inst)


def test_report_explains_optiscaler():
    from dcstune import report
    base = {"before": None}
    for flags, words in (({"optiscaler_dlss": True}, "turns into FSR or XeSS"),
                         ({"optiscaler_nvidia": True}, "measured with it running."),
                         ({}, "select DLSS or DLAA in DCS first")):
        html = report.fragment(dict(base, optiscaler=True, **flags))
        assert "OptiScaler is installed" in html and words in html
    assert "OptiScaler" not in report.fragment(base)
def test_headset_software_holding_video_memory_is_named():
    from dcstune import bench
    per = [("PimaxHome-Win64-Shipping", 11800.0), ("pi_server", 400.0), ("chrome", 600.0)]
    mb, text = bench.headset_vram_note(per, 16376)
    assert round(mb) == 12200 and "Pimax Home" in text and "11.9 GB" in text and "16 GB" in text
    assert bench.headset_vram_note([("PimaxHome-Win64-Shipping", 900.0)], 16376) is None
    assert bench.headset_vram_note(per, 0) is None
    assert bench.headset_vram_note([("PimaxHome-Win64-Shipping", 107224.0), ("pi_server", 400.0)], 16376) is None   # impossible reading ignored
    from dcstune import report
    assert "headset software was holding 11.9 GB" in report.fragment({"vram_headset_mb": 12200})




def test_settings_search_runs_only_when_the_usual_places_found_nothing():
    """Saved Games moved to a drive that is gone (Discord, 2026-11-26): the scan script looks for
    ...\\DCS*\\Config\\options.lua through Windows Search, then a limited walk of each drive, and marks
    what it found; a profile found that way still has to pass the same checks."""
    from dcstune import sysinfo
    ps = sysinfo._PS
    i = ps.index("if ($profiles.Count -eq 0)")
    assert ps.index("$profiles = @(); $pseen = @{}") < i < ps.index("$xr = 'SOFTWARE")
    block = ps[i:ps.index("$xr = 'SOFTWARE")]
    assert "SystemIndex" in block and "options.lua" in block and "found='search'" in block
    assert "AddSeconds(25)" in block and "-ge 5" in block and "ReparsePoint" in block
    assert "Program Files" in block and "Windows" in block            # system folders are skipped
    import re
    pat = r'\\(DCS[^\\]*)\\Config\\options\.lua$'
    assert re.search(pat, r"E:\Games\Saved Games\DCS\Config\options.lua")
    assert re.search(pat, r"D:\Users\me\Saved Games\DCS.openbeta\Config\options.lua")
    assert not re.search(pat, r"D:\Mods\something\Config\options.lua")


def test_not_found_message_says_how_to_create_the_settings():
    from dcstune import sysinfo
    import pytest as _p
    with _p.raises(sysinfo.SetupNeeded) as e:
        sysinfo.pick_profile({"profiles": []})
    assert "searching your drives" in str(e.value) and "press OK" in str(e.value) and "Browse" in str(e.value)


def test_a_headset_capped_result_leads_to_a_better_picture_not_the_floor():
    # 2026-11-20, Crystal Light at 90 Hz: one starved first reading, then "everything lowest" held a
    # locked 90 FPS with the card 70% busy and the search stopped there. Results at the limit are
    # "at least": the search must try a better-looking setup that still holds the goal.
    cur = _current()
    pc = FakePC(cur, 160, 140)
    logs = []
    def measure(changes):
        r = _capped(pc, 90)(changes)
        if changes is None:      # the player's own settings are starved of video memory, every time they run
            return dict(r, avg_fps=20.0, p1_low_fps=8.0)       # (a one-off slow first run is #75's business)
        return r
    out = optimize.run(M.Model(78, 100, 2560, 1440), cur, "nvidia", 45, 16376, measure, log=logs.append, fps_cap=90)
    rec = out["recommended"]
    assert rec and out["target_reached"]
    assert any("room for a better picture" in l for l in logs)
    qualities = [h["quality"] for h in out["history"]]
    assert len(qualities) >= 2 and max(qualities) > qualities[0]          # it climbed back up
    assert rec["quality"] == max(h["quality"] for h in out["history"] if h["hit"])
    assert rec["result"]["p1_low_fps"] >= 45 * optimize.HIT_MARGIN


def _headset(pc, hz=90, low_ratio=0.85):
    """A PC measured in a headset with motion smoothing off: every frame waits for the next refresh,
    so only hz, hz/2, hz/3 ... are ever shown, and the card is busy for the share it really works."""
    import math
    def measure(changes):
        r = pc.measure(changes)
        true = r["avg_fps"]
        shown = hz / max(1, math.ceil(hz / true - 1e-9))
        low_true = true * low_ratio
        low = hz / max(1, math.ceil(hz / low_true - 1e-9))
        busy = round(min(99.0, 99.0 * shown / true))
        return dict(r, avg_fps=shown, p1_low_fps=min(low, shown),
                    scenes=[{"name": "city", "avg_fps": shown, "p1_low_fps": low, "gpu_busy": busy}])
    return measure


def test_headset_reading_through_refresh_steps():
    r = lambda shown, busy: {"avg_fps": shown, "scenes": [{"gpu_busy": busy}]}
    assert optimize.headset_fps(r(30.0, 75), 90) == pytest.approx(38.0, abs=0.5)    # could draw ~38, showed 30
    assert optimize.headset_fps(r(30.0, 40), 90) < 45                                 # never past the next step up
    assert optimize.headset_fps(r(30.0, 99), 90) == 30.0                              # flat out: what it showed
    assert optimize.headset_fps(r(90.0, 70), 90) == pytest.approx(122, abs=1)         # at the refresh rate, 70% busy
    assert optimize.headset_fps({"avg_fps": 90.0, "scenes": []}, 90) == pytest.approx(90 * optimize.AT_CAP_HEADROOM)


@pytest.mark.parametrize("gpu,cpu", [(78, 100), (110, 120), (60, 90)])


def test_headset_search_finds_the_middle_not_the_floor(gpu, cpu):
    # 2026-11-20, Crystal Light: shown frame rates jump 90 -> 29 -> 13 and the search swung between
    # "everything lowest" and much heavier setups. Reading through the steps it must land in between.
    cur = _current()
    pc = FakePC(cur, gpu, cpu, w=4600, h=2400)
    measure = _headset(pc)
    out = optimize.run(M.Model(78, 100, 4600, 2400), cur, "nvidia", 45, 16376, measure,
                       log=lambda *_: None, fps_cap=90, vr_hz=90)
    floor_cfg, floor_rung, _ = optimize.choose(M.Model(78, 100, 4600, 2400), 10_000, 16376)
    floor_q = M.Model(78, 100, 4600, 2400).quality(floor_cfg, floor_rung)
    rec = out["recommended"]
    if rec:
        true = pc.truth.fps(dict(cur, **rec["changes"]), M.current_rung(dict(cur, **rec["changes"]), "nvidia"))
        assert true * 0.85 >= 45 * optimize.HIT_MARGIN * 0.9           # it really holds about the goal
        assert rec["quality"] > floor_q                               # and is not "everything lowest"
    assert len(out["history"]) <= optimize.MAX_CONFIRM_RUNS


def test_a_headset_run_held_to_a_flat_rate_is_measured_again_and_never_learned_from():
    # Crystal Light, 2026-11-20: DLSS Performance measured exactly 13 FPS in every scene (the runtime held
    # DCS back), right after the same setup had held a locked 90.
    flat = {"avg_fps": 13.0, "p1_low_fps": 13.0, "scenes": [{"avg_fps": 13.0, "p1_low_fps": 12.9}] * 3}
    real = {"avg_fps": 29.0, "p1_low_fps": 11.0, "scenes": [{"avg_fps": 30.8, "p1_low_fps": 15.0},
                                                            {"avg_fps": 29.9, "p1_low_fps": 12.9},
                                                            {"avg_fps": 25.9, "p1_low_fps": 11.2}]}
    assert optimize.held_back(flat) and not optimize.held_back(real)
    assert not optimize.held_back({"scenes": [{"avg_fps": 90.0, "p1_low_fps": 89.0}] * 3})       # locked at refresh is real
    cur = _current()
    pc = FakePC(cur, 40, 140, w=4600, h=2400)
    measure = _headset(pc)
    calls, logs = {"n": 0}, []
    def flaky(changes):
        calls["n"] += 1
        if calls["n"] in (3, 4):                     # the second candidate is held back twice in a row
            return dict(flat)
        return measure(changes)
    out = optimize.run(M.Model(78, 100, 4600, 2400), cur, "nvidia", 90, 16376, flaky, log=logs.append,
                       fps_cap=90, vr_hz=90)
    assert any("wasn't a real measurement" in l for l in logs) and any("Leaving this setup out" in l for l in logs)
    assert not (out["recommended"] or {}).get("held_back")
    assert all(not h.get("held_back") or not h["hit"] for h in out["history"])


def test_red_team_fixes_2026_11_30(tmp_path):
    """Beta 39: the six High findings of the pre-1.0 red-team review."""
    import json as _json
    from dcstune import optionslua as O, bench, winproc
    # recover() only restores from our own saved-original file
    opts = tmp_path / "options.lua"; opts.write_text("options = {}\n")
    (tmp_path / O.JOURNAL_NAME).write_text(_json.dumps({"original": "options.lua", "sha256": "x", "tried": {}}))
    import pytest as _p
    assert O.recover(opts) == "suspect"                     # 1.0: set aside, never raise
    assert opts.read_text() == "options = {}\n" and not (tmp_path / O.JOURNAL_NAME).exists()
    assert list(tmp_path.glob(O.JOURNAL_NAME + ".unexpected-*"))
    # atomic_write uses a fresh temp file and leaves none behind
    O.atomic_write(tmp_path / "a.txt", b"hello")
    assert (tmp_path / "a.txt").read_bytes() == b"hello"
    assert not [p for p in tmp_path.iterdir() if p.name.endswith(".dcstune-tmp")]
    # new keys must be plain names
    src = 'options = {\n\t["graphics"] = {\n\t\t["a"] = 1,\n\t},\n}\n'
    o = O.Options(src)
    with _p.raises(ValueError):
        o.update({'graphics.x"]=1; os.execute("x") --': 1})
    o.update({"graphics.zz_new": 2})
    # only the DCS this test started is closed; the hook stands down on a foreign mission
    import inspect
    assert "_taskkill_dcs" not in inspect.getsource(bench) and "_kill_pids" in inspect.getsource(bench)
    hook = (bench.HOOK_SRC).read_text()
    assert "missionIsOurs" in hook and "local function disarm" in hook and "state.hosting = true" in hook
    assert "explorer.exe\", sys.executable" not in inspect.getsource(winproc)


def test_settings_wait_for_the_dcs_this_test_started(tmp_path, monkeypatch):
    """Red-team re-reviews 2026-12-01: never put the settings back while a DCS this test started (or Steam
    started for it) is open, never on a guess when Windows can't be asked, and never close any other DCS."""
    import threading, time as _t
    from dcstune import bench
    b = bench.Bench.__new__(bench.Bench)
    b._cleaned = b._stopped = False
    b._session_started, b._pids_before = _t.time() - 100, {111}       # the player's own DCS was already open
    b._followed_pids = {222}                                           # the one Steam started for the test
    b._lock = threading.RLock()
    logs, ended, killed = [], [], []
    b.log = logs.append
    b._cleanup = lambda: ended.append(1)
    monkeypatch.setattr(bench, "dcs_running", lambda: True)
    monkeypatch.setattr(bench.time, "sleep", lambda s: None)
    clock = iter(range(0, 10_000, 30))
    monkeypatch.setattr(bench.time, "time", lambda: 1_000_000 + next(clock))
    live = {"pids": {111, 222}}
    monkeypatch.setattr(bench, "dcs_pids", lambda: live["pids"])
    monkeypatch.setattr(bench.winproc, "run", lambda args, **k: killed.append(args[2]))
    assert bench._kill_pids(b._ours()) == 1 and killed == ["222"]       # only ours, never the player's 111
    b.cleanup()
    assert not ended and "not put back yet" in logs[-1]                 # 222 still open: wait, keep the journal
    live["pids"] = None                                                 # Windows can't be asked: no guessing
    b.cleanup()
    assert not ended
    live["pids"] = {111}                                                # only the player's own DCS is left
    b.cleanup()
    assert ended == [1]


def test_dcs_pids_reads_tasklist(monkeypatch):
    from dcstune import bench
    class R: stdout = '"DCS.exe","4242","Console","1","5,000,000 K"\r\n"DCS.exe","77","Services","0","1 K"\r\n'
    monkeypatch.setattr(bench.winproc, "run", lambda *a, **k: R())
    assert bench.dcs_pids() == {4242, 77}
    def boom(*a, **k): raise OSError
    monkeypatch.setattr(bench.winproc, "run", boom)
    assert bench.dcs_pids() is None


def test_directive_carries_the_players_original_values(tmp_path):
    """The hook gets the player's own values for every setting a trial changes (re-review of beta 40)."""
    from types import SimpleNamespace
    from dcstune import bench
    opts = tmp_path / "options.lua"
    opts.write_text('options = {\n\t["graphics"] = {\n\t\t["shadows"] = 4,\n\t\t["clouds"] = 2,\n\t},\n}\n')
    b = bench.Bench.__new__(bench.Bench)
    b.session = SimpleNamespace(saved=tmp_path / "options.lua.dcstune-original", path=opts)
    got = b._originals({"trials": [{"set": {"shadows": 1}}, {"set": {"clouds": 0, "missing": 3}}]})
    assert got == {"shadows": 4, "clouds": 2}
    assert b._originals({}) == {}


def test_beta41_review_fixes(tmp_path, monkeypatch):
    """Re-review of beta 41: an empty process list while DCS runs is 'unknown' (no restore), and a Steam
    hand-off only claims a new DCS when exactly one appeared."""
    import threading
    from dcstune import bench
    b = bench.Bench.__new__(bench.Bench)
    b._cleaned = b._stopped = False
    b._session_started, b._pids_before, b._followed_pids = 1.0, set(), set()
    b._lock = threading.RLock()
    logs, ended = [], []
    b.log = logs.append
    b._cleanup = lambda: ended.append(1)
    monkeypatch.setattr(bench.time, "sleep", lambda s: None)
    clock = iter(range(0, 10_000, 30))
    monkeypatch.setattr(bench.time, "time", lambda: 1_000_000 + next(clock))
    monkeypatch.setattr(bench, "dcs_running", lambda: True)
    monkeypatch.setattr(bench, "dcs_pids", lambda: set())          # Windows says DCS runs, list unreadable
    b.cleanup()
    assert not ended
    # hand-off: two new DCS at once -> claim neither
    b2 = bench.Bench.__new__(bench.Bench)
    b2._pids_before, b2._followed_pids, b2.log = set(), set(), logs.append
    b2.result = tmp_path / "r.json"; b2.directive = tmp_path / "d.json"
    state = {"n": 0}
    def running():
        state["n"] += 1
        return state["n"] < 3
    monkeypatch.setattr(bench, "dcs_running", running)
    monkeypatch.setattr(bench, "dcs_pids", lambda: {501, 502})
    monkeypatch.setattr(bench, "steam_running", lambda: True, raising=False)
    b2._still_working = lambda d: True
    b2._follow_handoff(deadline=2_000_000, wait=10)
    assert b2._followed_pids == set() and any("More than one new DCS" in m for m in logs)


def test_close_only_a_dcs_from_this_install(tmp_path, monkeypatch):
    """1.0 review: a claimed DCS is closed only when Windows confirms it is a DCS.exe from this install; one whose
    path is hidden (running as administrator) or from another install is left alone. The test's own DCS stops
    counting as ours once it has exited, so a reused process id is never closed."""
    from types import SimpleNamespace
    from dcstune import bench
    exe = tmp_path / "DCS World" / "bin" / "DCS.exe"
    paths = {11: str(tmp_path / "DCS World" / "bin-mt" / "DCS.exe"),       # same install, the other bin folder
             12: str(tmp_path / "Other DCS" / "bin-mt" / "DCS.exe"),       # a second install
             13: None}                                                       # hidden (administrator)
    monkeypatch.setattr(bench, "dcs_pids", lambda: {11, 12, 13})
    monkeypatch.setattr(bench, "_process_path", lambda pid: paths[pid])
    killed = []
    monkeypatch.setattr(bench.winproc, "run", lambda args, **k: killed.append(int(args[2])))
    assert bench._kill_pids({11, 12, 13}, exe) == 1 and killed == [11]
    b = bench.Bench.__new__(bench.Bench)
    b._followed_pids = set()
    b._proc = SimpleNamespace(pid=99, poll=lambda: 0)                      # already exited
    assert b._ours() == set()
    b._proc = SimpleNamespace(pid=99, poll=lambda: None)                   # still running
    assert b._ours() == {99}



def test_recover_never_loses_or_promotes_settings(tmp_path):
    """1.0 review: a missing saved original keeps the record and changes nothing; a bad journal never stops
    the program from opening; quotes and line breaks in a value can't break options.lua."""
    import hashlib, json as _json
    from dcstune import optionslua as O
    opts = tmp_path / "options.lua"
    opts.write_text('options = {\n\t["graphics"] = {\n\t\t["shadows"] = 0,\n\t},\n}\n')
    j = tmp_path / O.JOURNAL_NAME
    j.write_text(_json.dumps({"original": "options.lua.dcstune-original", "sha256": "x", "tried": {}}))
    assert O.recover(opts, keep_player_edits=True) == "missing"
    assert not j.exists() and list(tmp_path.glob(O.JOURNAL_NAME + ".no-original-*"))
    j.write_text("{not json")
    assert O.recover(opts) == "suspect"
    saved = tmp_path / "options.lua.dcstune-original"
    saved.write_bytes(b"x")
    j.write_text(_json.dumps({"original": saved.name, "sha256": "0" * 64}))
    assert O.recover(opts) == "suspect" and saved.exists()          # hash mismatch: keep the copy, change nothing
    assert O.format_value('a"b\nc\\d') == '"a\\"b\\010c\\\\d"'


def test_new_test_waits_when_settings_cannot_be_confirmed(tmp_path):
    """1.0 re-review: after an interrupted test whose saved original is gone, the next test does not take the
    current file (which may hold test values) as the new original; it asks the player to check first. The
    record is set aside, so the following start works normally."""
    import json as _json, pytest as _p
    from dcstune import optionslua as O
    opts = tmp_path / "options.lua"
    opts.write_text('options = {\n\t["graphics"] = {\n\t\t["shadows"] = 0,\n\t},\n}\n')
    (tmp_path / O.JOURNAL_NAME).write_text(_json.dumps({"original": "options.lua.dcstune-original", "sha256": "x"}))
    s = O.TrialSession(opts)
    with _p.raises(O.SettingsUncertain):
        s.begin()
    assert not (tmp_path / "options.lua.dcstune-original").exists()
    s.begin()                                                   # next time: a normal start
    assert (tmp_path / "options.lua.dcstune-original").exists()
    s.end()


def test_player_edits_compare_numbers_by_value():
    """1 and 1.0 are the same value the test tried; only a real change by the player counts (1.0 re-review)."""
    from dcstune.optionslua import _without_test_values
    orig = b'options = {\n\t["graphics"] = {\n\t\t["shadows"] = 4,\n\t\t["clouds"] = 2,\n\t},\n}\n'
    cur = b'options = {\n\t["graphics"] = {\n\t\t["shadows"] = 1.0,\n\t\t["clouds"] = 0,\n\t},\n}\n'
    out = _without_test_values(cur, orig, {"graphics.shadows": ["1"]})
    assert out == cur.replace(b'= 1.0,', b'= 4,')
