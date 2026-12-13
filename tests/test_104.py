# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-12-13. Tests for 1.0.4: the optional scene from the pilot's seat (#71).
import io
import zipfile

import pytest

from dcstune import bench, scenes


def _mission_text(miz: bytes) -> str:
    return zipfile.ZipFile(io.BytesIO(miz)).read("mission").decode("utf-8")


def test_cockpit_mission_hands_only_the_low_pass_aircraft_to_the_player():
    src = scenes.MISSION_SRC.read_bytes()
    before, after = _mission_text(src), _mission_text(scenes.cockpit_mission(src))
    assert after.count('["skill"]="Player"') == 1 and '"Player"' not in before
    at = after.index('["name"]="TUNE-CITY-1"')
    assert 0 < after.index('["skill"]="Player"') - at < 1500
    # nothing else differs
    assert len(after) - len(before) == len('"Player"') - len(before[before.index('["skill"]=', at) + 10:].split(",")[0])
    assert zipfile.ZipFile(io.BytesIO(scenes.cockpit_mission(src))).namelist() == zipfile.ZipFile(io.BytesIO(src)).namelist()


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


def test_write_mission_with_cockpit(tmp_path):
    dst = tmp_path / "m.miz"
    assert scenes.write_mission(None, dst, cockpit=True) == scenes.DEFAULT
    assert '["skill"]="Player"' in _mission_text(dst.read_bytes())
    scenes.write_mission(None, dst)
    assert '"Player"' not in _mission_text(dst.read_bytes())


def test_no_cockpit_scene_for_helicopters_or_switched_off_aircraft(tmp_path):
    assert scenes.cockpit_ok(None) is True                       # the default Su-25T
    heli = next((k for k, a in scenes.index()["aircraft"].items() if a.get("helicopter")), None)
    if heli:
        assert scenes.cockpit_ok(("caucasus", heli)) is False
    (tmp_path / "Config").mkdir()
    (tmp_path / "Config" / "pluginsEnabled.lua").write_text('pluginsEnabled = {\n\t["Su-25T"] = false,\n}\n')
    assert scenes.cockpit_ok(None, tmp_path) is False


def test_cockpit_scene_comes_first_and_only_when_asked():
    b = bench.Bench.__new__(bench.Bench)
    b.cockpit, b.busy = False, False
    assert [s["name"] for s in b.scene_list()] == ["city", "airfield", "clouds"]
    b.cockpit, b.busy = True, True
    assert [s["name"] for s in b.scene_list()] == ["cockpit", "city", "airfield", "clouds", "busy"]
    assert b.scene_list()[0]["cockpit"] is True and b.scene_list()[0]["unit"] == scenes.COCKPIT_UNIT
