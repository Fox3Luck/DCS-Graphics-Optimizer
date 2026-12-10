# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-12-10. Tests for 1.0.1: processor speed (#67), the frame-limit note (#66), the HUD/MFD line (#68).
import json
import time

from dcstune import autoexec, bench, rate, report as R, ui

XEON = "Intel(R) Xeon(R) CPU E5-2697 v3 @ 2.60GHz"


def _xeon(**kw):
    return dict({"cpu": XEON, "cores": 14, "cpu_mhz": 2600, "ram_gb": 64,
                 "gpu": {"name": "Intel(R) Arc(TM) B580", "vram_mb": 12288}}, **kw)


# --- #67: processor speed ---------------------------------------------------------------

def test_xeon_is_in_the_table_and_rated_by_measured_speed():
    m = rate.rate_machine(_xeon())
    assert "not in our table" not in m["reasons"][1] and m["cpu_score"] == 22
    fast = rate.rate_machine(_xeon(cpu_measured={"cpu": XEON, "mhz": 3580}))
    assert fast["cpu_score"] == 25 and "3.6 GHz measured while DCS ran" in fast["reasons"][1]
    # close to what the table assumes: the table's score stands
    assert rate.rate_machine(_xeon(cpu_measured={"cpu": XEON, "mhz": 3150}))["cpu_score"] == 22


def test_measured_speed_of_another_processor_is_ignored():
    m = rate.rate_machine(_xeon(cpu_measured={"cpu": "something else", "mhz": 5000}))
    assert m["cpu_score"] == 22
    assert not [r for r in rate.hardware_summary(_xeon(cpu_measured={"cpu": "x", "mhz": 5000}))
                if r["label"] == "Processor speed"]


def test_known_processors_without_a_speed_keep_their_score():
    info = _xeon(cpu="AMD Ryzen 7 9800X3D 8-Core Processor", cpu_mhz=4700,
                 cpu_measured={"cpu": "AMD Ryzen 7 9800X3D 8-Core Processor", "mhz": 5200})
    assert rate.rate_machine(info)["cpu_score"] == 100
    rows = {r["label"]: r["value"] for r in rate.hardware_summary(info)}
    assert rows["Processor speed"] == "5.2 GHz while DCS ran (rated 4.7 GHz)"


def test_unknown_processor_shows_measured_speed_but_keeps_estimate():
    info = _xeon(cpu="Mystery CPU 9000", cpu_measured={"cpu": "Mystery CPU 9000", "mhz": 4100})
    m = rate.rate_machine(info)
    assert m["cpu_score"] == 40 and "it ran at 4.1 GHz while DCS ran" in m["reasons"][1]


def test_measured_mhz_from_scene_samples():
    before = {"scenes": [{"cpu_speed_pct": 136.0}, {"cpu_speed_pct": 138.0}, {"cpu_speed_pct": 137.0}]}
    assert ui._measured_mhz({"cpu_mhz": 2600}, before) == 3562
    assert ui._measured_mhz({}, before) is None
    assert ui._measured_mhz({"cpu_mhz": 2600}, {"scenes": [{}]}) is None
    assert "cpu_speed_pct" in ui._slim({"scenes": [{"name": "city", "cpu_speed_pct": 130}]})["scenes"][0]


def test_cpu_between_takes_the_middle_sample():
    g = bench.GpuSampler()
    g.cpu = [(10.0, 120.0), (13.0, 140.0), (16.0, 130.0), (40.0, 50.0)]
    assert g.cpu_between(9, 17) == 130.0
    assert g.cpu_between(100, 110) is None


# --- #66: frame limit -------------------------------------------------------------------

def _rep(scenes, cap=120, **kw):
    return dict({"fps_cap": cap, "before": {"grade": "B", "score": 80, "findings": []},
                 "before_result": {"avg_fps": 118, "p1_low_fps": 90, "scenes": scenes}}, **kw)


def test_note_when_most_scenes_ran_at_the_limit():
    scenes = [{"name": "city", "avg_fps": 119, "p1_low_fps": 95, "gpu_busy": 45},
              {"name": "airfield", "avg_fps": 118, "p1_low_fps": 92, "gpu_busy": 41},
              {"name": "clouds", "avg_fps": 101, "p1_low_fps": 80, "gpu_busy": 70}]
    html = R.fragment(_rep(scenes, change_list=[{"cost_basis": "estimate"}]))
    assert "ran at the test's frame limit (120 FPS) in 2 of the 3 scenes" in html
    assert "the costs in the table below are estimates" in html
    assert html.count("<td>the test&#x27;s frame limit</td>") == 2          # the two scenes at the limit
    # the slowest scene was below the limit, at 70% busy: the processor
    assert "mostly waiting for the processor" in html


def test_all_scenes_at_limit_and_no_estimates():
    scenes = [{"name": n, "avg_fps": 120, "p1_low_fps": 110, "gpu_busy": 40} for n in ("city", "airfield", "clouds")]
    html = R.fragment(_rep(scenes))
    assert "in every scene" in html and "estimates" not in html
    assert "Even the slowest scene" in html and "room to spare" in html


def test_no_note_below_the_limit_or_without_a_limit():
    scenes = [{"name": "city", "avg_fps": 80, "p1_low_fps": 60, "gpu_busy": 97}]
    assert "frame limit" not in R.fragment(_rep(scenes))
    assert "frame limit" not in R.fragment(_rep([dict(scenes[0], avg_fps=200)], cap=None))


def test_vr_note_says_refresh_rate():
    scenes = [{"name": "city", "avg_fps": 90, "p1_low_fps": 85, "gpu_busy": 60}]
    assert "ran at the headset's refresh rate (90 FPS)" in R.fragment(_rep(scenes, cap=90, vr=True))


# --- #68: HUD and MFDs after upscaling --------------------------------------------------

def test_uses_upscaler():
    assert autoexec.uses_upscaler({"graphics.Upscaling": "DLSS"})
    assert autoexec.uses_upscaler({"graphics.Upscaling": "FSR"})
    assert autoexec.uses_upscaler({"graphics.AA": "DLAA"})
    assert not autoexec.uses_upscaler({"graphics.AA": "MSAA", "graphics.Upscaling": "OFF"})


def test_add_and_remove_keep_the_players_lines(tmp_path):
    p = autoexec.path(tmp_path)
    p.parent.mkdir()
    original = b"disable_write_track = true\r\noptions.graphics.something = 1"     # CRLF, no final newline
    p.write_bytes(original)
    state = autoexec.add(p)
    text = p.read_bytes()
    assert state["created"] is False and state["backup"] and (p.parent / state["backup"]).read_bytes() == original
    assert text.startswith(original + b"\r\n") and text.endswith(b"HUD_MFD_after_DLSS = true\r\n")
    assert autoexec.is_on(p) and autoexec.add(p) is None          # never added twice
    assert autoexec.remove(p, state)
    assert p.read_bytes() == original                             # byte for byte, as on the test PC
    assert not autoexec.remove(p, state)                          # nothing of ours left


def test_created_file_is_deleted_on_remove_unless_the_player_added_to_it(tmp_path):
    p = autoexec.path(tmp_path)
    state = autoexec.add(p)
    assert state["created"] and p.exists() and autoexec.is_on(p)
    autoexec.remove(p, state)
    assert not p.exists()
    state = autoexec.add(p)
    p.write_text(p.read_text() + "my_line = 1\n")
    autoexec.remove(p, state)
    assert p.read_text() == "my_line = 1\n"


def test_players_own_setting_counts_as_on(tmp_path):
    p = autoexec.path(tmp_path)
    p.parent.mkdir()
    p.write_text("  HUD_MFD_after_DLSS = true -- mine\n")
    assert autoexec.is_on(p) and autoexec.add(p) is None
    p.write_text("-- HUD_MFD_after_DLSS = true\nHUD_MFD_after_DLSS = false\n")
    assert not autoexec.is_on(p)


def test_hud_offer_is_its_own_unchecked_box():
    rep = {"before": {"grade": "B", "score": 80, "findings": []}, "hud_tip": True}
    html = R.fragment(rep, pick=True)
    assert '<input type="checkbox" class="hud">' in html and "checked" not in html.split('class="hud"')[1][:20]
    page = R.fragment(rep)
    assert 'class="hud"' not in page and "turn it on in the app" in page
    assert "On: DCS draws the HUD" in R.fragment(dict(rep, hud_applied={"created": True}), pick=True)


def _engine(tmp_path, monkeypatch, report):
    from test_ui import TmpEngine
    monkeypatch.setattr(bench, "dcs_running", lambda: False)
    eng = TmpEngine(tmp_path)
    eng.report_path().write_text(json.dumps(report))
    return eng


def test_apply_hud_only_then_undo_takes_only_the_line_out(tmp_path, monkeypatch):
    eng = _engine(tmp_path, monkeypatch, {"before": {}, "hud_tip": True})
    options_before = (tmp_path / "Config" / "options.lua").read_bytes()
    msg = eng.apply(hud=True)
    assert "drawn after upscaling" in msg and autoexec.is_on(autoexec.path(tmp_path))
    assert (tmp_path / "Config" / "options.lua").read_bytes() == options_before
    assert eng._report()["hud_applied"]["created"] is True and "applied" not in eng._report()
    assert "out of autoexec.cfg" in eng.undo()
    assert not autoexec.path(tmp_path).exists()
    assert (tmp_path / "Config" / "options.lua").read_bytes() == options_before


def test_hud_is_not_added_unless_checked(tmp_path, monkeypatch):
    eng = _engine(tmp_path, monkeypatch, {"before": {}, "hud_tip": True,
                                         "changes": {"graphics.shadows": 2},
                                         "change_list": [{"key": "graphics.shadows"}]})
    eng.apply()
    assert not autoexec.path(tmp_path).exists()


def test_hud_is_not_added_when_it_was_not_offered(tmp_path, monkeypatch):
    import pytest
    eng = _engine(tmp_path, monkeypatch, {"before": {}})
    with pytest.raises(RuntimeError, match="no recommendation"):
        eng.apply(hud=True)
    assert not autoexec.path(tmp_path).exists()


def test_undo_after_a_later_hud_step_takes_out_only_the_line(tmp_path, monkeypatch):
    eng = _engine(tmp_path, monkeypatch, {"before": {}, "hud_tip": True,
                                         "changes": {"graphics.shadows": 2},
                                         "change_list": [{"key": "graphics.shadows"}]})
    opts = tmp_path / "Config" / "options.lua"
    original = opts.read_bytes()
    eng.apply()
    applied = opts.read_bytes()
    eng.apply(hud=True)                       # a second, later step
    assert "out of autoexec.cfg" in eng.undo()
    assert opts.read_bytes() == applied and not autoexec.path(tmp_path).exists()
    assert eng.undo() == "Your previous settings are back." and opts.read_bytes() == original


def test_settings_and_line_together_undo_together(tmp_path, monkeypatch):
    eng = _engine(tmp_path, monkeypatch, {"before": {}, "hud_tip": True,
                                         "changes": {"graphics.shadows": 2},
                                         "change_list": [{"key": "graphics.shadows"}]})
    opts = tmp_path / "Config" / "options.lua"
    original = opts.read_bytes()
    eng.apply(hud=True)
    assert autoexec.has_ours(autoexec.path(tmp_path))
    assert eng.undo() == "Your previous settings are back."
    assert opts.read_bytes() == original and not autoexec.path(tmp_path).exists() and eng._hud_state() is None


def test_line_the_player_already_has_is_not_claimed(tmp_path, monkeypatch):
    eng = _engine(tmp_path, monkeypatch, {"before": {}, "hud_tip": True})
    p = autoexec.path(tmp_path)
    p.write_text("HUD_MFD_after_DLSS = true\n")
    assert "already on" in eng.apply(hud=True)
    assert "hud_applied" not in eng._report() and eng._hud_state() is None
    assert p.read_text() == "HUD_MFD_after_DLSS = true\n"


def test_create_never_overwrites_a_file_that_appeared(tmp_path, monkeypatch):
    p = autoexec.path(tmp_path)
    p.parent.mkdir()
    real_read = autoexec._read
    calls = []

    def racy(path):                 # first look: missing; then the player's file is there
        calls.append(1)
        if len(calls) == 1:
            path.write_text("mine = 1\n")
            return None
        return real_read(path)
    monkeypatch.setattr(autoexec, "_read", racy)
    state = autoexec.add(p)
    assert state["created"] is False and p.read_text().startswith("mine = 1\n") and autoexec.has_ours(p)


def test_round_trip_is_exact_for_the_test_pc_file(tmp_path):
    p = autoexec.path(tmp_path)
    p.parent.mkdir()
    for original in (b"disable_write_track = true", b"disable_write_track = true\n", b"a = 1\r\nb = 2\r\n", b""):
        p.write_bytes(original)
        state = autoexec.add(p)
        assert autoexec.remove(p, state) and p.read_bytes() == original, original
