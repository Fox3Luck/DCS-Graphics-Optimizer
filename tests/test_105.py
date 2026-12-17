# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-12-14. Tests for the December 21 release: what the upscaler really draws and the note when a
# recommendation trades sharpness for detail (#65).
from dcstune import model as M
from dcstune import rate, report


def _rung(name):
    return next(r for r in M.upscale_ladder("nvidia") if r["name"] == name)


def test_render_size_on_a_monitor_and_share_in_a_headset():
    opts = {"graphics.width": 2560, "graphics.height": 1440}
    assert rate._render(_rung("DLAA (native)"), opts, None) is None
    r = rate._render(_rung("DLSS Performance"), opts, None)
    assert (r["w"], r["h"], r["out_w"], r["out_h"]) == (1280, 720, 2560, 1440)
    vr = rate._render(_rung("DLSS Performance"), opts, {"headset": "h"})
    assert vr == {"scale": 0.5}                         # the per-eye size is the headset's business
    assert rate._render(_rung("DLSS Quality"), {}, None) == {"scale": 0.667}


def test_report_shows_what_is_drawn():
    assert "drawn at 1280 x 720, shown at 2560 x 1440" in report.render_text(
        {"render": {"scale": 0.5, "w": 1280, "h": 720, "out_w": 2560, "out_h": 1440}})
    assert "50% of the picture size" in report.render_text({"render": {"scale": 0.5}})
    assert report.render_text({"aa": "DLAA (native)"}) == ""


def test_sharpness_note_only_when_the_picture_gets_visibly_smaller():
    dlaa, quality = {"aa": "DLAA (native)"}, {"aa": "DLSS Quality", "render": {"scale": 0.667}}
    perf, bal = {"aa": "DLSS Performance", "render": {"scale": 0.5}}, {"aa": "DLSS Balanced", "render": {"scale": 0.58}}
    assert "trades sharpness for detail" in report.sharpness_note(dlaa, perf)
    assert "DLSS Performance" in report.sharpness_note(quality, perf) and "DLSS Quality" in report.sharpness_note(quality, perf)
    assert report.sharpness_note(dlaa, bal)
    assert report.sharpness_note(dlaa, quality) == ""       # DLSS Quality holds up
    assert report.sharpness_note(perf, perf) == ""          # the player already runs it
    assert report.sharpness_note(perf, bal) == ""           # sharper than before
    assert report.sharpness_note(dlaa, None) == "" and report.sharpness_note(dlaa, dlaa) == ""


# --- read-only stutter checks (#64) ---
from dcstune import stutter


def _profile(tmp_path, autoexec=None, export=None, hooks=None):
    (tmp_path / "Config").mkdir(); (tmp_path / "Scripts" / "Hooks").mkdir(parents=True)
    if autoexec is not None:
        (tmp_path / "Config" / "autoexec.cfg").write_text(autoexec)
    if export is not None:
        (tmp_path / "Scripts" / "Export.lua").write_text(export)
    for name, body in (hooks or {}).items():
        (tmp_path / "Scripts" / "Hooks" / name).write_text(body)
    return tmp_path


def test_hotplug_line_is_found_and_a_commented_one_is_not(tmp_path):
    p = _profile(tmp_path, autoexec="-- no_device_hotplug = true\n")
    assert stutter.hotplug(p)["key"] == "hotplug"
    (p / "Config" / "autoexec.cfg").write_text("options = {}\nno_device_hotplug = true\n")
    assert stutter.hotplug(p) is None


def test_export_lua_repeated_lines(tmp_path):
    line = 'dofile(lfs.writedir()..[[Scripts\\Addon\\Export.lua]])\n'
    p = _profile(tmp_path, export=line + "-- " + line + line.replace("Addon", "Other"))
    assert stutter.export_twice(p) is None
    (p / "Scripts" / "Export.lua").write_text(line + line.replace("dofile(", "dofile( ") + line)
    assert "1 line" in stutter.export_twice(p)["text"]


def test_world_objects_names_the_file_and_skips_the_tools_own_hook(tmp_path):
    p = _profile(tmp_path, hooks={"radar.lua": "local o = LoGetWorldObjects()", "ok.lua": "-- LoGetWorldObjects()",
                                  stutter.OWN_HOOK: "LoGetWorldObjects()"})
    f = stutter.world_objects(p)
    assert "radar.lua" in f["text"] and "ok.lua" not in f["text"] and stutter.OWN_HOOK not in f["text"]


def test_page_file_only_on_pcs_with_little_memory_and_a_growing_file():
    assert stutter.page_file(64, [r"?:\pagefile.sys"]) is None
    assert stutter.page_file(32, [r"c:\pagefile.sys 16384 16384"]) is None
    assert stutter.page_file(32, [r"?:\pagefile.sys"])["key"] == "page_file"
    assert stutter.page_file(16, [r"c:\pagefile.sys 0 0"])
    assert stutter.page_file(16, [r"c:\pagefile.sys 4096 16384"])
    assert stutter.page_file(16, []) is None            # could not be read: say nothing


def test_frame_limit_that_does_not_fit_the_screen():
    o = lambda cap, sync=False: {"graphics.maxFPS": cap, "graphics.sync": sync}
    assert stutter.frame_limit(o(60), 144, False)["key"] == "frame_limit"
    assert stutter.frame_limit(o(72), 144, False) is None
    assert stutter.frame_limit(o(180), 144, False) is None       # above the refresh rate: no limit in practice
    assert stutter.frame_limit(o(60, True), 144, False) is None  # V-Sync has its own note
    assert stutter.frame_limit(o(60), 144, True) is None and stutter.frame_limit(o(60), None, False) is None


def test_checks_never_raise_and_show_in_the_report(tmp_path):
    found = stutter.checks(tmp_path / "missing", {"gpu": {"refresh": 144}, "ram_gb": 64}, {"graphics.maxFPS": 60})
    assert [f["key"] for f in found] == ["frame_limit", "hotplug"]
    html = "".join(report.stutter_section({"stutter": found}))
    assert "Stutter checks" in html and "changed none of them" in html and report.stutter_section({}) == []


def test_checks_survive_bad_input_and_odd_file_names(tmp_path):
    assert stutter.checks(None, None, {}) == []
    p = _profile(tmp_path, hooks={"a<b>.lua": "LoGetWorldObjects ()", "n.lua": "x = LoGetWorldObjectsCount"})
    f = stutter.world_objects(p)
    assert "a<b>.lua" in f["text"] and "n.lua" not in f["text"] and " asks " in f["text"]
    assert "a&lt;b&gt;.lua" in "".join(report.stutter_section({"stutter": [f]}))
    assert stutter._code("a --[[ x\ny ]] b\n--[[ never closed\nc") == ["a  b"]


def test_dcs_starts_from_bin_not_the_leftover_bin_mt_copy(tmp_path):
    """#76: bin-mt is a copy of bin kept for old shortcuts and will be removed; start the DCS.exe the launcher starts."""
    from dcstune import bench, sysinfo
    for sub in ("bin", "bin-mt"):
        (tmp_path / sub).mkdir()
        (tmp_path / sub / "DCS.exe").write_bytes(b"x")
    assert sysinfo.dcs_exe({"path": str(tmp_path)}) == tmp_path / "bin" / "DCS.exe"
    (tmp_path / "bin" / "DCS.exe").unlink()                                       # an old install with bin-mt only
    assert sysinfo.dcs_exe({"path": str(tmp_path)}) == tmp_path / "bin-mt" / "DCS.exe"
    assert "bin folder" in bench.NEEDS_ADMIN and "bin-mt" not in bench.NEEDS_ADMIN


def test_run_line_shows_each_scene_for_slow_first_runs():
    # #75: the log line of every run names each scene's average, card load and processor speed
    from dcstune.bench import scene_detail
    line = scene_detail([{"name": "city", "avg_fps": 71.4, "gpu_busy": 60, "cpu_speed_pct": 55.2},
                         {"name": "clouds", "avg_fps": 89.0},
                         {"name": "bad", "avg_fps": None}, "junk"])
    assert line == " [city 71 card 60% cpu 55%; clouds 89]"
    assert scene_detail([]) == "" and scene_detail(None) == "" and scene_detail(5) == "" and scene_detail("x") == ""
    assert scene_detail([{"name": "city", "avg_fps": 60, "gpu_busy": True}]) == " [city 60]"


def test_impossible_card_load_samples_are_dropped():
    # 1.0.5 test run: one Windows counter sample of 16676396177372% ruined a scene's card load
    from dcstune.bench import sane_load
    assert sane_load(94) == 94.0 and sane_load(130.5) == 100.0 and sane_load(0) == 0.0
    assert sane_load(260) == 100.0                       # several engines summed on a busy card: fully busy
    for bad in (16676396177372.0, -3, float("nan"), float("inf"), None, "x", 1001):
        assert sane_load(bad) is None


def test_each_test_setup_keeps_its_own_measurements(tmp_path):
    # 1.0.5: switching the test aircraft or the cockpit option no longer throws the other set away
    import json
    from dcstune import rate
    (tmp_path / "Config").mkdir()
    profile = {"path": str(tmp_path)}
    info = {"gpu": {"name": "RTX"}, "cpu": "CPU"}
    flat = {"graphics.width": 3840, "graphics.height": 2160}
    cockpit = dict(info, bench_scene=["caucasus", "FA-18C_hornet"], bench_cockpit=True)
    other = dict(info, bench_scene=["syria", "F-14B"])
    rate.save_calibration(profile, cockpit, flat, {"low_ratio": 0.7})
    rate.save_calibration(profile, info, flat, {"low_ratio": 0.8})
    assert rate.load_calibration(profile, cockpit, flat)["low_ratio"] == 0.7
    assert rate.load_calibration(profile, info, flat)["low_ratio"] == 0.8
    assert rate.load_calibration(profile, other, flat) is None
    rate.save_calibration(profile, info, flat, {"low_ratio": 0.9})          # replaces only its own set
    assert rate.load_calibration(profile, info, flat)["low_ratio"] == 0.9
    assert rate.load_calibration(profile, cockpit, flat)["low_ratio"] == 0.7
    data = json.loads((tmp_path / "Config" / rate.CALIBRATION_NAME).read_text())
    assert len(data["sets"]) == 2 and data["sets"][-1]["low_ratio"] == 0.9


def test_a_1_0_4_calibration_file_still_loads_and_is_kept(tmp_path):
    import json
    from dcstune import rate
    (tmp_path / "Config").mkdir()
    profile = {"path": str(tmp_path)}
    info = {"gpu": {"name": "RTX"}, "cpu": "CPU"}
    flat = {"graphics.width": 1920, "graphics.height": 1080}
    path = tmp_path / "Config" / rate.CALIBRATION_NAME
    path.write_text(json.dumps({"low_ratio": 0.6, "fingerprint": rate._fingerprint(info, flat), "results": {}}))
    assert rate.load_calibration(profile, info, flat)["low_ratio"] == 0.6
    rate.save_calibration(profile, dict(info, bench_busy=True, bench_scene=["caucasus", "Su-25T"]), flat, {"low_ratio": 0.5})
    assert rate.load_calibration(profile, info, flat)["low_ratio"] == 0.6      # the old set survives a new setup
    for junk in ("[]", "{}", "not json", '{"sets": [1, {"fingerprint": "x"}]}'):
        path.write_text(junk)
        assert rate.load_calibration(profile, info, flat) is None


def test_only_the_newest_setups_are_kept(tmp_path):
    import json
    from dcstune import rate
    (tmp_path / "Config").mkdir()
    profile = {"path": str(tmp_path)}
    flat = {"graphics.width": 1920, "graphics.height": 1080}
    for i in range(rate.MAX_SETS + 3):
        rate.save_calibration(profile, {"gpu": {"name": f"card{i}"}, "cpu": "CPU"}, flat, {"n": i})
    sets = json.loads((tmp_path / "Config" / rate.CALIBRATION_NAME).read_text())["sets"]
    assert len(sets) == rate.MAX_SETS and sets[0]["n"] == 3 and sets[-1]["n"] == rate.MAX_SETS + 2


def test_measured_results_stay_with_their_own_setup(tmp_path):
    from dcstune import rate
    (tmp_path / "Config").mkdir()
    profile = {"path": str(tmp_path)}
    info = {"gpu": {"name": "RTX"}, "cpu": "CPU"}
    cockpit = dict(info, bench_scene=["caucasus", "FA-18C_hornet"], bench_cockpit=True)
    a = {"graphics.width": 3840, "graphics.height": 2160, "graphics.AA": "DLAA"}
    b = dict(a, **{"graphics.AA": "DLSS"})
    rate.save_calibration(profile, cockpit, a, {}, [(a, {"p1_low_fps": 70, "avg_fps": 95, "vram_peak_mb": 8000})])
    rate.save_calibration(profile, info, a, {}, [(b, {"p1_low_fps": 90, "avg_fps": 118, "vram_peak_mb": 7500})])
    assert list(rate.load_calibration(profile, cockpit, a)["results"]) == [rate.config_key(a)]
    assert list(rate.load_calibration(profile, info, a)["results"]) == [rate.config_key(b)]
    assert rate.load_calibration(profile, cockpit, a)["results"][rate.config_key(a)]["p1_low_fps"] == 70


def test_parked_cores_only_when_dcs_logged_it(tmp_path):
    p = _profile(tmp_path); (p / "Logs").mkdir()
    assert stutter.parked_cores(p) is None                       # no log at all
    (p / "Logs" / "dcs.log").write_text("INFO APP (Main): CPU cores: 8, threads: 16\nall CPU cores have the same efficiency class 0\n")
    assert stutter.parked_cores(p) is None
    (p / "Logs" / "dcs.log").write_text("INFO APP (Main): CPU cores: 24\nWARNING EDCORE (Main): CPU HAS PARKED LOGICAL CORES\n")
    assert stutter.parked_cores(p)["key"] == "parked_cores"


def test_memory_compression_only_on_small_memory_pcs_with_it_on():
    assert stutter.memory_compression(64, True) is None
    assert stutter.memory_compression(32, False) is None
    assert stutter.memory_compression(None, True) is None
    assert stutter.memory_compression(32, True) is not None           # a 32 GB PC is included
    f = stutter.memory_compression(16, True)
    assert f["key"] == "memory_compression" and "16 GB" in f["text"] and "Enable-MMAgent" in f["fix"]


def test_powershell_true_false_read_in_any_encoding():
    assert stutter._parse_bool(b"True\r\n") is True
    assert stutter._parse_bool("\ufeffFalse\r\n") is False
    assert stutter._parse_bool("True\r\n".encode("utf-16-le")) is True
    assert stutter._parse_bool("WARNING: something\r\nTrue\r\n") is True
    assert stutter._parse_bool(b"") is None and stutter._parse_bool(b"Access denied") is None


def test_checks_include_the_new_findings_and_leave_out_failures(tmp_path, monkeypatch):
    p = _profile(tmp_path, autoexec="no_device_hotplug = true\n"); (p / "Logs").mkdir()
    (p / "Logs" / "dcs.log").write_text("CPU HAS PARKED LOGICAL CORES\n")
    monkeypatch.setattr(stutter, "_compression_on", lambda: True)
    monkeypatch.setattr(stutter, "_paging_files", lambda: None)
    keys = [f["key"] for f in stutter.checks(p, {"ram_gb": 16}, {})]
    assert "parked_cores" in keys and "memory_compression" in keys
    monkeypatch.setattr(stutter, "_compression_on", lambda: 1 / 0)
    keys = [f["key"] for f in stutter.checks(p, {"ram_gb": 16}, {})]
    assert "parked_cores" in keys and "memory_compression" not in keys
