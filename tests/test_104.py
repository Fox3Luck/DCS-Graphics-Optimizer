# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-12-13. Tests for 1.0.4: the optional scene from the pilot's seat (#71).
import io
import zipfile

import pytest

from dcstune import bench, scenes


def _mission_text(miz: bytes) -> str:
    return zipfile.ZipFile(io.BytesIO(miz)).read("mission").decode("utf-8")


def test_cockpit_mission_adds_a_player_copy_and_delays_the_computers_aircraft():
    src = scenes.MISSION_SRC.read_bytes()
    before, after = _mission_text(src), _mission_text(scenes.cockpit_mission(src, 29))
    assert '"Player"' not in before and after.count('["skill"]="Player"') == 1
    assert after.count('["name"]="TUNE-COCKPIT-1",') == 1 and after.count('["name"]="TUNE-CITY-1",') == 1
    assert after.count("{") == after.count("}")
    # the player's copy has its own numbers
    import re
    for key in ("groupId", "unitId"):
        ids = re.findall(r'^\t+\["%s"\]=(\d+),?$' % key, after, re.M)
        assert len(ids) == len(set(ids)) == len(re.findall(r'^\t+\["%s"\]=(\d+),?$' % key, before, re.M)) + 1
    # the computer's low-pass aircraft, and only it, starts later
    city = after.index('["name"]="TUNE-CITY",')
    assert after.index('["start_time"]=29,') > city and after.count('["start_time"]=29,') == 1
    mine = after.index('["name"]="TUNE-COCKPIT",')
    assert after.index('["start_time"]=0,', mine) - mine < 6000
    # everything else is as it was: taking the copy out and the delay back gives the original
    assert len(after) > len(before) and after.replace('["start_time"]=29,', '["start_time"]=0,').startswith(before[:before.index('["name"]="TUNE-RAMP"') - 2000])


def test_cockpit_mission_refuses_a_mission_without_the_aircraft():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mission", 'mission={["name"]="SOMETHING-ELSE",["skill"]="High"}')
    with pytest.raises(ValueError):
        scenes.cockpit_mission(buf.getvalue())


def test_cockpit_mission_refuses_one_that_already_has_a_player():
    src = scenes.MISSION_SRC.read_bytes()
    with pytest.raises(ValueError):
        scenes.cockpit_mission(scenes.cockpit_mission(src))


def test_cockpit_mission_works_for_packed_missions_with_extra_group_values(tmp_path):
    pick = ("caucasus", "A-10C")              # carries datalink values also called groupId
    if not scenes.valid(pick):
        pytest.skip("no mission pack in this copy")
    dst = tmp_path / "m.miz"
    scenes.write_mission(pick, dst, cockpit=True, delay=12)
    text = _mission_text(dst.read_bytes())
    assert text.count('"Player"') == 1 and text.count("{") == text.count("}") and '["start_time"]=12,' in text


def test_write_mission_with_cockpit(tmp_path):
    dst = tmp_path / "m.miz"
    assert scenes.write_mission(None, dst, cockpit=True, delay=29) == scenes.DEFAULT
    assert '["skill"]="Player"' in _mission_text(dst.read_bytes())
    scenes.write_mission(None, dst)
    assert '"Player"' not in _mission_text(dst.read_bytes())


def test_no_cockpit_scene_for_helicopters_or_switched_off_aircraft(tmp_path):
    assert scenes.cockpit_ok(None) is True                       # the default Su-25T
    heli = next((k for k, a in scenes.index()["aircraft"].items() if a.get("helicopter")), None)
    if heli:
        assert scenes.cockpit_ok(("caucasus", heli)) is False
    (tmp_path / "Config").mkdir()
    (tmp_path / "Config" / "pluginsEnabled.lua").write_text('pluginsEnabled = {\n\t["Su-25T by Eagle Dynamics"] = false,\n}\n')
    assert scenes.cockpit_ok(None, tmp_path) is False


def test_cockpit_scene_comes_first_and_only_when_asked():
    b = bench.Bench.__new__(bench.Bench)
    b.cockpit, b.busy = False, False
    assert [s["name"] for s in b.scene_list()] == ["city", "airfield", "clouds"]
    b.cockpit, b.busy = True, True
    assert [s["name"] for s in b.scene_list()] == ["cockpit", "city", "airfield", "clouds", "busy"]
    assert b.scene_list()[0]["cockpit"] is True and b.scene_list()[0]["unit"] == scenes.COCKPIT_UNIT


def test_cockpit_choice_is_saved_refused_for_helicopters_and_shown_on_the_scorecard(tmp_path, monkeypatch):
    from dcstune import ui, report
    e = ui.Engine.__new__(ui.Engine)
    (tmp_path / "Config").mkdir()
    e.profile = {"name": "DCS", "path": str(tmp_path), "options": str(tmp_path / "Config" / "options.lua")}
    e.info = {"bench_scene": None}
    monkeypatch.setattr(ui.Engine, "_use_prefs", lambda self: self.info.update(
        bench_cockpit=__import__("dcstune.prefs", fromlist=["x"]).get_pref(self.profile, "bench_cockpit") is True))
    assert e._cockpit_on(None) is False
    assert "pilot's seat" in e.set_cockpit(True) and e._cockpit_on(None) is True
    assert e._cockpit_on(None) is True                            # 1.0.5 (#73): also in a headset test
    assert "off" in e.set_cockpit(False) and e._cockpit_on(None) is False
    heli = next((k for k, a in scenes.index()["aircraft"].items() if a.get("helicopter")), None)
    if heli:
        e.info["bench_scene"] = ["caucasus", heli]
        with pytest.raises(ValueError):
            e.set_cockpit(True)
    assert "with the cockpit scene" in report._meta({"cockpit": True, "kind": "Test and optimize"})
    assert report.SCENE_LABELS["cockpit"]


def test_headset_calibration_with_cockpit_is_its_own_set(monkeypatch):
    # 1.0.5 (#73): the cockpit scene is flown in the headset too; headset numbers stay apart from
    # monitor numbers through "vr", and cockpit numbers apart from outside-only numbers through "cockpit"
    from dcstune import rate
    info = {"gpu": {"name": "g"}, "cpu": "c", "bench_cockpit": True}
    mon = rate._fingerprint(info, {})
    assert mon.get("cockpit") is True and "vr" not in mon
    monkeypatch.setattr(rate.V, "state", lambda i, o: {"headset": "h", "render_quality": 1.0})
    hs = rate._fingerprint(info, {})
    assert hs.get("cockpit") is True and hs["vr"] == ["h", 1.0] and hs != mon
    assert rate._fingerprint(dict(info, bench_cockpit=False), {}) != hs


def test_cockpit_option_is_offered_in_the_headset_too(tmp_path, monkeypatch):
    from dcstune import ui
    e = ui.Engine.__new__(ui.Engine)
    (tmp_path / "Config").mkdir()
    e.profile = {"name": "DCS", "path": str(tmp_path), "options": str(tmp_path / "Config" / "options.lua")}
    e.info = {"bench_scene": None, "bench_cockpit": True}
    monkeypatch.setattr(ui.Engine, "_install_root", lambda self: None)
    monkeypatch.setattr(ui.Engine, "_flat", lambda self: {})
    monkeypatch.setattr(ui.scenes if hasattr(ui, "scenes") else scenes, "installed",
                        lambda root, path: {"maps": [{"key": "caucasus"}], "aircraft": []})
    monkeypatch.setattr("dcstune.vr.state", lambda info, flat: None)
    card = e._scene_card()
    assert card["cockpit_ok"] is True and card["cockpit"] is True          # on the monitor
    monkeypatch.setattr("dcstune.vr.state", lambda info, flat: {"headset": "h"})
    monkeypatch.setattr(ui.Engine, "_vr_bench", lambda self: True)
    card = e._scene_card()
    assert card["cockpit_ok"] is True and card["cockpit"] is True          # in the headset (1.0.5, #73)
    monkeypatch.setattr(ui.Engine, "_vr_bench", lambda self: False)        # VR profile, but tested on the monitor
    assert e._scene_card()["cockpit_ok"] is True
