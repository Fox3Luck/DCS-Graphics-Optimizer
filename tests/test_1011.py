# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-12-31. 1.0.11 (#58): an old unfinished test record must not bring back an old options.lua, and
# DCS starts without the Lua search paths a LuaJIT or LuaRocks install leaves in Windows.
import os
import subprocess

from dcstune import optionslua as O
from dcstune import winproc

OLD = ('options = {\n\t["difficulty"] = {\n\t\t["Coordinate_Display"] = "Lat Long",\n\t},\n'
       '\t["graphics"] = {\n\t\t["clouds"] = 2,\n\t\t["mirrorsResolution"] = 512,\n\t\t["shadows"] = 4,\n\t},\n'
       '\t["miscellaneous"] = {\n\t\t["x"] = true,\n\t},\n}\n')
NEW = ('options = {\n\t["difficulty"] = {\n\t\t["Coordinate_Display"] = "MGRS",\n\t},\n'
       '\t["graphics"] = {\n\t\t["DLSS"] = 1,\n\t\t["clouds"] = 0,\n\t\t["mirrorsResolution"] = 1024,\n\t\t["shadows"] = 1,\n\t},\n'
       '\t["miscellaneous"] = {\n\t\t["x"] = true,\n\t},\n'
       '\t["player"] = {\n\t\t["callsign"] = "Test",\n\t\t["list"] = {\n\t\t\t[1] = "a",\n\t\t},\n\t},\n}\n')


def _open_record(tmp_path, tried):
    p = tmp_path / "options.lua"
    p.write_text(OLD)
    s = O.TrialSession(p)
    s.begin()
    s.note_values(tried)
    return p


def _copies(tmp_path, kind):
    return [f.read_text() for f in tmp_path.glob(f"options.lua.dcstune-{kind}-*")]


def test_old_record_keeps_every_section_of_the_current_file(tmp_path):
    p = _open_record(tmp_path, {"graphics.shadows": 1, "graphics.DLSS": 1})
    p.write_text(NEW)
    assert O.recover(p, keep_player_edits=True) == "kept"
    # only the two test values are out: shadows is the player's again, the added DLSS line is gone
    assert p.read_text() == NEW.replace('\t\t["DLSS"] = 1,\n', "").replace('["shadows"] = 1', '["shadows"] = 4')
    assert _copies(tmp_path, "bak") == [NEW] and _copies(tmp_path, "before-test") == [OLD]
    assert O.recover(p, keep_player_edits=True) is False


def test_change_outside_graphics_alone_is_enough_to_keep_the_file(tmp_path):
    p = _open_record(tmp_path, {"graphics.shadows": 1})
    p.write_text(OLD.replace("Lat Long", "MGRS").replace('["shadows"] = 4', '["shadows"] = 1'))
    assert O.recover(p, keep_player_edits=True) == "kept"
    assert p.read_text() == OLD.replace("Lat Long", "MGRS")


def test_only_test_values_left_restores_the_original_exactly(tmp_path):
    p = _open_record(tmp_path, {"graphics.shadows": 1, "graphics.DLSS": 1})
    p.write_text(OLD.replace('["shadows"] = 4', '["shadows"] = 1.0').replace('\t\t["clouds"]', '\t\t["DLSS"] = 1,\n\t\t["clouds"]'))
    assert O.recover(p, keep_player_edits=True) == "restored"
    assert p.read_text() == OLD
    assert not _copies(tmp_path, "bak") and not _copies(tmp_path, "before-test")


def test_a_damaged_current_file_is_saved_and_the_original_comes_back(tmp_path):
    for n, cut in enumerate((NEW[:150], NEW[:NEW.index('\t["player"]')], "garbage")):
        d = tmp_path / str(n)
        d.mkdir()
        p = _open_record(d, {"graphics.shadows": 1})
        p.write_text(cut)
        assert O.recover(p, keep_player_edits=True) == "restored"
        assert p.read_text() == OLD and _copies(d, "damaged") == [cut] and not O.list_backups(p)


def test_the_end_of_a_test_still_puts_the_original_back(tmp_path):
    p = tmp_path / "options.lua"
    p.write_text(OLD)
    with O.TrialSession(p) as s:
        s.write_trial({"graphics.shadows": 1})
    assert p.read_text() == OLD and [f.name for f in tmp_path.iterdir()] == ["options.lua"]


def test_undo_after_a_kept_recovery_brings_the_found_file_back(tmp_path):
    p = _open_record(tmp_path, {"graphics.shadows": 1})
    p.write_text(NEW)
    O.recover(p, keep_player_edits=True)
    assert O.list_backups(p)[-1].read_text() == NEW


LUA = {"LUA_PATH": "x", "Lua_CPath": "y", "LUA_PATH_5_1": "z", "LUA_CPATH_5_1": "w", "PATH": "p", "LUAX": "keep"}


def test_dcs_starts_without_lua_search_paths(monkeypatch):
    assert winproc.clean_env(LUA) == {"PATH": "p", "LUAX": "keep"}
    seen = []
    monkeypatch.setattr(subprocess, "Popen", lambda args, **kw: seen.append(kw) or "proc")
    monkeypatch.setattr(winproc, "_bundle_dir", lambda: None)
    winproc.popen(["DCS.exe"], env=dict(LUA))
    monkeypatch.setenv("LUA_PATH", "x")
    winproc.popen(["DCS.exe"])
    assert seen[0]["env"] == {"PATH": "p", "LUAX": "keep"}
    assert "LUA_PATH" not in seen[1]["env"] and os.environ["LUA_PATH"] == "x"      # only DCS's copy changes


def test_the_packaged_app_drops_them_too(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(subprocess, "Popen", lambda args, **kw: seen.append(kw) or "proc")
    monkeypatch.setattr(winproc, "_bundle_dir", lambda: str(tmp_path / "_MEI1"))
    monkeypatch.setattr(winproc, "IS_WINDOWS", False)
    winproc.popen(["DCS.exe"], env=dict(LUA, _MEIPASS2="m"))
    assert seen[0]["env"] == {"PATH": "p", "LUAX": "keep"}
