# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-11-10. Tests that run the real DCS hook in a Lua machine with DCS mocked.
"""Run the real hook file inside a Lua VM with DCS's functions mocked, to prove the
state machine: consume directive -> host -> wait for world -> settle -> scenes ->
result JSON -> exit. (Real-game behavior is verified separately on the test box.)"""
import json
from pathlib import Path

import pytest

lupa = pytest.importorskip("lupa")
from dcstune.bench import KEY_MARK, SCENES, parse_result

HOOK = Path(__file__).resolve().parent.parent / "hook" / "dcstune_bench.lua"

HARNESS = r"""
local W = ...            -- python-provided world
log = { INFO = 1, write = function(tag, lvl, msg) W.logs(msg) end }
lfs = { writedir = function() return W.dir end }
local wall = 0
os.time = function() return math.floor(wall) end
os.clock = function() return wall end
net = {
  json2lua = function(s) return W.json2lua(s) end,
  get_default_server_settings = function() return { advanced = {} } end,
  start_server = function(cfg) W.cfg(cfg.port, cfg.bind_address, cfg.maxPlayers, cfg.advanced.allow_object_export)
    W.hosts = W.hosts + 1
    if W.hosts <= W.host_refusals then return -1 end     -- DCS not signed in to multiplayer yet (#27)
    W.started(cfg.isPublic, cfg.password, cfg.missionList[1]); W.loaded = cfg.missionList[1]
    wall = wall + W.host_delay; return true end,
  stop_network = function() W.netstop() end,
  dostring_in = function(state, code)
    W.asked(state)
    if W.dead_states[state] then return nil end          -- an export state broken by add-ons (#3)
    local name = code:match('UnitName == "([^"]+)"') or code:match('getByName%("([^"]+)"%)')
    if name and code:find(':destroy%(%)') then                 -- the cockpit copy taken out after its scene
      if not W.world_up or W.gone[name] then return 'gone' end
      W.destroy(state, name); W.gone[name] = true; return 'removed'
    end
    if not W.world_up or not name or (W.missing and name == W.missing) or W.gone[name] then return '' end
    return string.format('%.2f %.2f %.2f %.4f', 1000 + wall * 120, 300, 5000, 0.5)
  end,
}
Export = { LoGetWorldObjects = function()
              if W.no_direct then return nil end
              W.asked("direct")
              if not W.world_up then return {} end
              local t = {}
              for _, name in ipairs({"TUNE-CITY-1", "TUNE-RAMP-1", "TUNE-HIGH-1"}) do
                if not (W.missing and name == W.missing) then
                  t[#t + 1] = { UnitName = name, Heading = 0.5, Position = { x = 1000 + wall * 120, y = 300, z = 5000 } }
                end
              end
              return t
            end,
           LoSetCommand = function(c) W.cmd(c) end,
           LoGetSelfData = function()
             if W.world_up and W.in_seat and not W.gone["TUNE-COCKPIT-1"] and not W.gone["TUNE-COCKPIT-2"] then
               return { LatLongAlt = {} } end
             return nil end,
           LoSetCameraPosition = function(p) W.cam(p.p.x, p.p.y, p.p.z, p.x.x, p.x.y, p.x.z) end }
local cb
local live = {}
package.preload['optionsEditor'] = function()
  if W.no_editor then return {} end
  return { setOption = function(k, v) live[k] = v; W.setopt((k:gsub("^graphics%.", "")), v); W.saved() end,
           getOption = function(k) if live[k] == nil then return W.base_opt end return live[k] end }
end
package.preload['Options.Data'] = function()
  return { setGraphics = function(k, v) W.setopt(k, v) end, saveChanges = function() W.saved() end }
end
DCS = { getRealTime = function() return wall end, setPause = function() end,
        getMissionFilename = function()
          if W.foreign_mission then return W.foreign_mission end
          if W.mission_name_unknown then return nil end
          return W.loaded end,
        stopMission = function() W.stopreq() end,
        makeScreenShot = function(n) W.shot(n) end,
        startMission = function(m) W.started(false, nil, m); W.single = W.single + 1; W.loaded = m; return true end,
        exitProcess = function() W.exited() end,
        setUserCallbacks = function(t) cb = t end }
return function(src) local f = assert(load(src, "hook")); f(); return cb end,
       function(dt) wall = wall + dt end
"""


class World:
    def __init__(self, tmp, missing=None):
        self.dir = str(tmp) + "\\"
        self.world_up, self.missing = False, missing
        self.log, self.cams, self.shots, self.cmds = [], [], [], []
        self.exit, self.server = False, None
        self.starts, self.stop_requested, self.opts, self.saves, self.netstops = 0, False, [], 0, 0
        self.no_editor = False
        self.dead_states, self.states_asked = {}, []
        self.loaded = self.foreign_mission = self.base_opt = None
        self.mission_name_unknown = False
        self.in_seat, self.single, self.destroyed = False, 0, []

    def destroy(self, state, name):
        self.destroyed.append((state, name, len(self.log)))

    def asked(self, state):
        if not self.states_asked or self.states_asked[-1] != state:
            self.states_asked.append(state)

    def logs(self, m): self.log.append(str(m))
    def cfg(self, *a): self.server_cfg = a
    def started(self, public, pw, miz):
        self.server = (public, pw, miz); self.starts += 1; self.pending_start = True
    def stopreq(self): self.stop_requested = True
    def setopt(self, k, v): self.opts.append((self.starts, k, v))
    def saved(self): self.saves += 1
    def netstop(self): self.netstops += 1
    def cmd(self, c): self.cmds.append(c)
    def cam(self, *a): self.cams.append(a)
    def shot(self, n): self.shots.append(n)
    def exited(self): self.exit = True


KEY = "0123456789abcdef0123456789abcdef"


def _run(tmp_path, monkeypatch, directive, missing=None, fps=100, max_seconds=400, hook_key=KEY, dead=(),
         wrap_dostring=None, no_direct=True, host_delay=0, host_refusals=0, freeze_after_start=0,
         foreign_mission=None, mission_name_unknown=False, base_opt=None, no_editor=False, no_single=False, in_seat=False):
    (tmp_path / "Config").mkdir()
    # the hook builds Windows paths; map them onto the temp dir
    lua = lupa.LuaRuntime(unpack_returned_tuples=True)
    w = World(tmp_path, missing)
    w.foreign_mission, w.mission_name_unknown, w.base_opt = foreign_mission, mission_name_unknown, base_opt
    w.no_editor = no_editor
    w.dead_states = lua.table_from({st: True for st in dead})
    w.gone = lua.table()                     # units taken out of the world, written by the Lua side
    w.json2lua = lambda s: lua.eval("function(j) return j end")(_to_lua(lua, json.loads(s)))
    files = {}
    real = {w.dir + "Config\\dcstune_directive.json": tmp_path / "Config" / "dcstune_directive.json",
            w.dir + "Config\\dcstune_result.json": tmp_path / "Config" / "dcstune_result.json"}
    if directive is not None:
        directive = dict(directive, mission=str(directive.get("mission")).replace("<profile>", w.dir))
        real[w.dir + "Config\\dcstune_directive.json"].write_text(json.dumps(directive))
    lua.globals().py_open = lambda p, mode: _open(lua, real, p, mode)
    w.removed = []
    lua.globals().py_remove = lambda p: (w.removed.append(p), real[p].unlink() if p in real else None)
    lua.execute("io.open = function(p, m) return py_open(p, m) end; os.remove = function(p) py_remove(p) end")
    w.no_direct = no_direct
    w.in_seat = in_seat                      # the player is in an aircraft (cockpit tests only)
    w.host_delay = host_delay
    w.host_refusals, w.hosts = host_refusals, 0
    load, tick = lua.execute(HARNESS, w)
    if no_single:                            # a DCS without DCS.startMission
        lua.execute("DCS.startMission = nil")
    # another add-on replaces net.dostring_in with a wrapper that returns nothing (#3)
    wrap = "net.dostring_in = function(...) end"
    if wrap_dostring == "before":
        lua.execute(wrap)
    cb = load(HOOK.read_text().replace(KEY_MARK, hook_key) if hook_key else HOOK.read_text())
    if wrap_dostring == "after":
        lua.execute(wrap)
    if cb is None:
        return w, None, real
    dt, t = 1.0 / fps, 0.0
    start_at = None
    while not w.exit and t < max_seconds:
        tick(dt); t += dt
        if getattr(w, "pending_start", False):          # mission takes ~3 s to load
            w.pending_start, start_at = False, t + 3
        if start_at and t >= start_at:
            start_at = None
            cb.onSimulationStart()
            w.world_up = True
            if freeze_after_start:                       # an add-on holds the game right after the start
                tick(freeze_after_start)
        if w.stop_requested:                             # DCS.stopMission ends the mission
            w.stop_requested, w.world_up = False, False
            cb.onSimulationStop()
        cb.onSimulationFrame()
    res = real[w.dir + "Config\\dcstune_result.json"]
    return w, json.loads(res.read_text()) if res.exists() else None, real


def _to_lua(lua, obj):
    if isinstance(obj, dict):
        return lua.table_from({k: _to_lua(lua, v) for k, v in obj.items()})
    if isinstance(obj, list):
        return lua.table_from([_to_lua(lua, v) for v in obj])
    return obj


def _open(lua, real, path, mode):
    p = real.get(path)
    if p is None or ("r" in mode and not p.exists()):
        return None
    if "r" in mode:
        text = p.read_text()
        return lua.table_from({"read": lambda self, fmt: text, "close": lambda self: None})
    buf = []
    return lua.table_from({"write": lambda self, s: buf.append(s),
                           "close": lambda self: p.write_text("".join(buf))})


class _Directive(dict):
    """The mission path depends on the temp dir of each test, so it is filled in on use."""


DIRECTIVE = {"key": KEY, "not_after": 10 ** 9, "password": "ab" * 16, "port": 43210,
             "mission": "<profile>Missions\\dcstune_bench.miz", "scenes": SCENES, "tag": "t1",
             "scene_sec": 5, "settle_sec": 3, "scene_lead_sec": 1}


def test_inert_without_directive(tmp_path, monkeypatch):
    w, result, _ = _run(tmp_path, monkeypatch, None)
    assert result is None and w.server is None and "inert" in w.log[-1]
    assert w.removed == [w.dir + "Scripts\\Hooks\\dcstune_bench.lua"]       # a leftover copy removes itself


@pytest.mark.parametrize("change, why", [
    ({"key": "f" * 32}, "wrong key"),
    ({"key": None}, "wrong key"),
    ({"not_after": -1}, "out of date"),
    ({"mission": "C:\\evil\\other.miz"}, "not the bundled mission"),
    ({"password": "short"}, "no strong password"),
    ({"port": 10308}, "no port"),
    ({"port": None}, "no port"),
])
def test_directive_refused(tmp_path, monkeypatch, change, why):
    d = {k: v for k, v in dict(DIRECTIVE, **change).items() if v is not None}
    w, result, _ = _run(tmp_path, monkeypatch, d)
    assert result is None and w.server is None and not w.exit
    assert any("directive ignored: " + why in m for m in w.log)
    assert not (tmp_path / "Config" / "dcstune_directive.json").exists()
    assert w.dir + "Scripts\\Hooks\\dcstune_bench.lua" in w.removed


def test_copy_without_key_is_inert(tmp_path, monkeypatch):
    w, result, _ = _run(tmp_path, monkeypatch, DIRECTIVE, hook_key=None)
    assert result is None and w.server is None
    assert any("this copy has no key" in m for m in w.log)


def test_names_from_directive_cannot_break_result(tmp_path, monkeypatch):
    w, raw, _ = _run(tmp_path, monkeypatch, dict(DIRECTIVE, tag='t1","ok":false,"x":"'))
    assert raw["ok"] is True and raw["tag"] == "t1okfalsex"


def test_full_run(tmp_path, monkeypatch):
    w, raw, real = _run(tmp_path, monkeypatch, DIRECTIVE)
    assert not (tmp_path / "Config" / "dcstune_directive.json").exists()      # consumed on read
    public, password, miz = w.server
    assert public is False and password == DIRECTIVE["password"] and miz == w.dir + "Missions\\dcstune_bench.miz"
    assert w.server_cfg == (43210, "127.0.0.1", 1, False)
    assert w.exit and raw["ok"] is True and raw["clock"] == "DCS.getRealTime"
    assert [s["name"] for s in raw["scenes"]] == ["city", "airfield", "clouds"]
    assert w.dir + "Scripts\\Hooks\\dcstune_bench.lua" in w.removed       # used once: gone even after a valid run
    parsed = parse_result(raw)
    for s in parsed["scenes"]:
        assert 480 <= s["frames"] <= 500            # 5 s at 100 fps, lead-in excluded
        assert s["avg_fps"] == pytest.approx(100, rel=0.01) and s["stutters"] == 0
    assert w.shots == ["dcstune_t1_city", "dcstune_t1_airfield", "dcstune_t1_clouds"]
    assert w.cmds == [16]
    # camera sits behind and above a moving subject and looks at it
    px, py, pz, fx, fy, fz = w.cams[-1]
    assert py > 300 and fx > 0 and fy < 0


def test_missing_unit_fails_cleanly(tmp_path, monkeypatch):
    w, raw, _ = _run(tmp_path, monkeypatch, DIRECTIVE, missing="TUNE-RAMP-1")
    assert w.exit and raw["ok"] is False and "TUNE-RAMP-1" in raw["reason"]
    with pytest.raises(Exception, match="unit not found"):
        parse_result(raw)


def test_never_starting_mission_times_out(tmp_path, monkeypatch):
    d = dict(DIRECTIVE, start_timeout=20, total_timeout=60)
    w, raw, _ = _run(tmp_path, monkeypatch, d, missing="TUNE-CITY-1", fps=30)
    assert w.exit and raw["ok"] is False


def test_slow_hosting_still_waits_for_the_mission(tmp_path, monkeypatch):
    # beta 15 log: hosting held the game for 3 minutes on a PC with many add-ons, then the
    # mission came up 13 s later, but the wait had been counted from DCS start and gave up.
    w, raw, _ = _run(tmp_path, monkeypatch, DIRECTIVE, host_delay=180, max_seconds=600)
    assert w.exit and raw["ok"] is True, raw


def test_addon_freezing_the_game_after_start_is_not_a_failure(tmp_path, monkeypatch):
    # beta 20 log: Tacview exported its terrain files right after the mission started and held
    # the game for six and a half minutes; the aircraft were there, but the wait had run out.
    w, raw, _ = _run(tmp_path, monkeypatch, DIRECTIVE, freeze_after_start=390, max_seconds=900)
    assert w.exit and raw["ok"] is True, raw
    assert any("held up for 390s" in m for m in w.log)


def test_hosting_refused_until_signed_in_is_retried(tmp_path, monkeypatch):
    # #27 log: start_server returned -1 ("login is required"); DCS signed in a moment later.
    w, raw, _ = _run(tmp_path, monkeypatch, DIRECTIVE, host_refusals=2)
    assert w.exit and raw["ok"] is True, raw
    assert w.hosts == 3 and sum("hosting refused" in m for m in w.log) == 2


def test_hosting_refused_for_good_stops_with_a_reason(tmp_path, monkeypatch):
    w, raw, _ = _run(tmp_path, monkeypatch, DIRECTIVE, host_refusals=999, no_single=True)
    assert w.exit and raw["ok"] is False and "refused to host" in raw["reason"]
    assert w.hosts == 20


def test_several_trials_in_one_launch(tmp_path, monkeypatch):
    d = dict(DIRECTIVE, total_timeout=300, trials=[
        {"tag": "a"},
        {"tag": "b", "set": {"shadows": 0, "clouds": 0}},
        {"tag": "c", "set": {"shadows": 4, "clouds": 3}}])
    w, raw, _ = _run(tmp_path, monkeypatch, d)
    assert w.exit and raw["ok"] is True
    assert w.starts == 3 and w.netstops == 2            # one DCS process, three mission starts
    assert [t["tag"] for t in raw["trials"]] == ["a", "b", "c"]
    assert raw["trials"][0]["applied"] == "unchanged" and raw["trials"][1]["applied"] == "clouds=0 shadows=0"
    # options are set BEFORE the mission of that trial starts, never during the first one
    assert sorted(w.opts) == [(1, "clouds", 0), (1, "shadows", 0), (2, "clouds", 3), (2, "shadows", 4)]
    assert w.saves == 4      # optionsEditor path: one accepted change per option
    for t in raw["trials"]:
        assert [s["name"] for s in t["scenes"]] == ["city", "airfield", "clouds"]
        assert all(len(s["frame_ms"]) > 400 for s in t["scenes"])
        # wall-clock window of each timed scene, for matching graphics card load (#31)
        assert all(0 < s["w0"] < s["w1"] for s in t["scenes"])
    assert raw["scenes"] == raw["trials"][0]["scenes"]
    assert "dcstune_b_city" in w.shots and "dcstune_a_clouds" in w.shots


def test_missing_unit_name_cannot_break_result(tmp_path, monkeypatch):
    bad = 'X","ok":true,"y":"'
    scenes = [SCENES[0], dict(SCENES[1], unit=bad), SCENES[2]]
    # the mock world reads the name up to the first quote of the escaped string: X\
    w, raw, _ = _run(tmp_path, monkeypatch, dict(DIRECTIVE, scenes=scenes), missing="X\\", max_seconds=200)
    assert raw["ok"] is False and raw["reason"].startswith("unit not found") and '"' not in raw["reason"]
    assert set(raw) == {"ok", "reason", "tag", "clock", "scenes", "trials"}


def test_broken_export_state_falls_back_to_the_mission_state(tmp_path, monkeypatch):
    # Issue #3: on some players' PCs DCS's export state answers nothing (add-ons replace it),
    # so the aircraft "never appeared". The mission state on this host is asked instead.
    w, raw, _ = _run(tmp_path, monkeypatch, DIRECTIVE, dead=("export",))
    assert w.exit and raw["ok"] is True
    assert any("positions come from the server state" in m for m in w.log)
    assert "server" in w.states_asked and w.states_asked[-1] == "server"


def test_both_position_sources_dead_says_why(tmp_path, monkeypatch):
    d = dict(DIRECTIVE, start_timeout=20, total_timeout=60)
    w, raw, _ = _run(tmp_path, monkeypatch, d, fps=30, dead=("export", "server"))
    assert w.exit and raw["ok"] is False and "never appeared" in raw["reason"]
    assert any(m.startswith("position source export: no answer") for m in w.log)
    assert any(m.startswith("position source server: no answer") for m in w.log)


def test_working_export_state_is_still_used(tmp_path, monkeypatch):
    w, raw, _ = _run(tmp_path, monkeypatch, DIRECTIVE)
    assert raw["ok"] is True and any("positions come from the export state" in m for m in w.log)
    assert set(w.states_asked) == {"export"}


def test_dostring_replaced_after_load_still_finds_aircraft(tmp_path, monkeypatch):
    # beta 15 logs: both sources answered nothing because another hook replaced net.dostring_in
    w, raw, _ = _run(tmp_path, monkeypatch, DIRECTIVE, wrap_dostring="after")
    assert raw["ok"] is True and any("positions come from the export state" in m for m in w.log)


def test_dostring_replaced_before_load_falls_back_to_direct(tmp_path, monkeypatch):
    w, raw, _ = _run(tmp_path, monkeypatch, DIRECTIVE, wrap_dostring="before", no_direct=False)
    assert raw["ok"] is True and any("positions come from the direct state" in m for m in w.log)
    px, py, pz, fx, fy, fz = w.cams[-1]
    assert py > 300 and fx > 0 and fy < 0                    # camera still behind and above the subject


def test_all_sources_dead_logs_each_reason(tmp_path, monkeypatch):
    d = dict(DIRECTIVE, start_timeout=20, total_timeout=60)
    w, raw, _ = _run(tmp_path, monkeypatch, d, fps=30, wrap_dostring="before")
    assert raw["ok"] is False and "never appeared" in raw["reason"]
    assert any(m.startswith("position source direct: no") for m in w.log)
    assert any(m == "net.dostring_in replaced by another script: false" for m in w.log)


def test_same_folder_spelled_differently_still_runs(tmp_path, monkeypatch):
    """Beta 18 logs: "directive ignored: not the bundled mission" when the tool and DCS spelled the
    same Saved Games folder differently (moved or linked folder, forward slashes). The hook found the
    directive in its own Config folder, so it runs, and always hosts its own copy of the mission."""
    d = dict(DIRECTIVE, mission="D:/Games/Saved Games/DCS/Missions/DCSTUNE_BENCH.miz")
    w, raw, _ = _run(tmp_path, monkeypatch, d)
    assert raw["ok"] is True and w.server[2] == w.dir + "Missions\\dcstune_bench.miz"
    assert any("mission path as DCS spells it" in m for m in w.log)
    for i, bad in enumerate(("C:\\evil\\other.miz", "C:\\evil\\dcstune_bench.miz", "C:\\x\\Missions\\dcstune_bench.miz.lua")):
        (tmp_path / f"bad{i}").mkdir()
        w, raw, _ = _run(tmp_path / f"bad{i}", monkeypatch, dict(DIRECTIVE, mission=bad))
        assert raw is None and any("not the bundled mission" in m for m in w.log)


def test_stands_down_on_a_mission_it_did_not_host(tmp_path, monkeypatch):
    """Red-team review 2026-11-30 and re-review 2026-12-01: another add-on (or the player) gets a different
    mission running. The hook must stand down: no driving, no closing DCS, and the graphics values it
    set inside DCS go back to what they were."""
    d = dict(DIRECTIVE, trials=[{"tag": "a", "set": {"shadows": 1}}])
    w, raw, _ = _run(tmp_path, monkeypatch, d, foreign_mission="C:\\Other\\Missions\\their_test.miz",
                     base_opt=4, max_seconds=60)
    assert raw is not None and raw["ok"] is False and "another mission" in raw["reason"]
    assert w.exit is False and not w.cams
    assert w.opts[-1][1:] == ("shadows", 4)                     # the original value is back in DCS
    assert any("stood down" in m for m in w.log)


def test_stands_down_when_dcs_cannot_name_the_mission(tmp_path, monkeypatch):
    """Fail closed: if DCS will not say which mission is running, the hook does not assume it is ours."""
    w, raw, _ = _run(tmp_path, monkeypatch, DIRECTIVE, mission_name_unknown=True, max_seconds=60)
    assert raw["ok"] is False and "another mission" in raw["reason"] and w.exit is False


def test_same_file_name_in_another_folder_is_not_ours(tmp_path, monkeypatch):
    """Only the full path of our own copy counts, not just a file called dcstune_bench.miz."""
    w, raw, _ = _run(tmp_path, monkeypatch, DIRECTIVE,
                     foreign_mission="C:\\Elsewhere\\dcstune_bench.miz", max_seconds=60)
    assert raw["ok"] is False and w.exit is False


def test_stand_down_puts_values_back_through_the_fallback_interface(tmp_path, monkeypatch):
    """Re-review of beta 40: with only Options.Data available (no optionsEditor), the hook still puts the
    player's own values back when it stands down, using the originals the optimizer read from options.lua.
    Odd names or values in that list are ignored."""
    d = dict(DIRECTIVE, trials=[{"tag": "a", "set": {"shadows": 1}}],
             originals={"shadows": 4, 'x"]=1 --': 9, "clouds": {"bad": 1}})
    w, raw, _ = _run(tmp_path, monkeypatch, d, foreign_mission="C:\\Other\\their.miz", max_seconds=60,
                     no_editor=True)
    assert raw["ok"] is False and w.exit is False
    assert any("optionsEditor unusable" in m for m in w.log)         # really the fallback path
    assert w.opts[-1][1:] == ("shadows", 4)
    assert not any(k not in ("shadows",) for _, k, _v in w.opts)


def test_normal_finish_puts_the_players_values_back_before_closing(tmp_path, monkeypatch):
    """1.0 review: before DCS closes at the end of a test, the hook sets the player's own values again, so DCS
    never saves a trial value on exit (and a session that fails to close keeps the player's settings)."""
    d = dict(DIRECTIVE, trials=[{"tag": "a", "set": {}}, {"tag": "b", "set": {"shadows": 1}}])
    w, raw, _ = _run(tmp_path, monkeypatch, d, base_opt=4)
    assert raw["ok"] is True and w.exit
    assert w.opts[-1][1:] == ("shadows", 4)
    assert ("shadows", 1) in [o[1:] for o in w.opts]                 # the trial value was used before that


def test_unusual_trial_settings_never_reach_dcs(tmp_path, monkeypatch):
    """1.0 review: a trial can only set plain names to numbers, booleans or strings."""
    d = dict(DIRECTIVE, trials=[{"tag": "a", "set": {"shadows": 1, 'x"]=1 --': 2, "clouds": {"t": 1}}}])
    w, raw, _ = _run(tmp_path, monkeypatch, d)
    assert raw["ok"] is True
    assert [o[1] for o in w.opts if o[2] != 4] == ["shadows"] or all(o[1] == "shadows" for o in w.opts)
    assert any("ignored an unusual trial setting" in m for m in w.log)


# ---- 1.0.5: cockpit leftovers and the single-player fallback (#63), 2026-12-15
COCKPIT = {"name": "cockpit", "unit": "TUNE-COCKPIT-1", "cockpit": True}


def test_cockpit_copy_leaves_the_world_before_the_outside_scenes(tmp_path, monkeypatch):
    w, raw, _ = _run(tmp_path, monkeypatch, dict(DIRECTIVE, scenes=[COCKPIT] + SCENES), in_seat=True)
    assert w.exit and raw["ok"] is True, raw
    assert w.single == 1 and w.hosts == 0                  # a cockpit test never hosts
    assert [s["name"] for s in raw["scenes"]] == ["cockpit", "city", "airfield", "clouds"]
    assert [(st, n) for st, n, _ in w.destroyed] == [("server", "TUNE-COCKPIT-1")]
    at = w.destroyed[0][2]
    before, after = "\n".join(w.log[:at]), "\n".join(w.log[at:])
    assert "scene 1 done" in before and "scene 2 'city' start" in after   # between the two scenes
    assert any("cockpit aircraft after its scene (server): true removed" in l for l in w.log)
    assert all(len(s["frame_ms"]) > 400 for s in raw["scenes"])


def test_cockpit_copy_removal_falls_back_to_the_mission_state(tmp_path, monkeypatch):
    w, raw, _ = _run(tmp_path, monkeypatch, dict(DIRECTIVE, scenes=[COCKPIT] + SCENES), dead=("server",), in_seat=True)
    assert raw["ok"] is True, raw
    assert [(st, n) for st, n, _ in w.destroyed] == [("mission", "TUNE-COCKPIT-1")]


def test_test_without_cockpit_removes_nothing(tmp_path, monkeypatch):
    w, raw, _ = _run(tmp_path, monkeypatch, DIRECTIVE)
    assert raw["ok"] is True and w.destroyed == [] and w.single == 0


def test_not_in_the_seat_fails_plainly(tmp_path, monkeypatch):
    w, raw, _ = _run(tmp_path, monkeypatch, dict(DIRECTIVE, scenes=[COCKPIT] + SCENES), max_seconds=120)
    assert raw["ok"] is False and "cockpit" in raw["reason"] and w.destroyed == []


def test_host_refused_falls_back_to_single_player(tmp_path, monkeypatch):
    w, raw, _ = _run(tmp_path, monkeypatch, dict(DIRECTIVE, total_timeout=600), host_refusals=10 ** 6, max_seconds=600)
    assert raw["ok"] is True, raw
    assert w.hosts == 20 and w.single == 1        # never asks to host again after the switch
    assert [s["name"] for s in raw["scenes"]] == ["city", "airfield", "clouds"]


def test_cockpit_copy_that_cannot_be_removed_stops_the_test(tmp_path, monkeypatch):
    w, raw, _ = _run(tmp_path, monkeypatch, dict(DIRECTIVE, scenes=[COCKPIT] + SCENES),
                     dead=("server", "mission"), in_seat=True)
    assert raw["ok"] is False and "out of the world" in raw["reason"] and w.destroyed == []
    assert "scene 2 'city' start" not in "\n".join(w.log)


def test_cockpit_as_the_last_scene(tmp_path, monkeypatch):
    w, raw, _ = _run(tmp_path, monkeypatch, dict(DIRECTIVE, scenes=SCENES + [COCKPIT]), in_seat=True)
    assert raw["ok"] is True, raw
    assert [s["name"] for s in raw["scenes"]] == ["city", "airfield", "clouds", "cockpit"]
    assert [(st, n) for st, n, _ in w.destroyed] == [("server", "TUNE-COCKPIT-1")]


def test_removal_uses_the_scene_unit_name(tmp_path, monkeypatch):
    other = dict(COCKPIT, unit="TUNE-COCKPIT-2")
    w, raw, _ = _run(tmp_path, monkeypatch, dict(DIRECTIVE, scenes=[other] + SCENES), in_seat=True)
    assert [n for _, n, _ in w.destroyed] == ["TUNE-COCKPIT-2"]


def test_first_outside_scene_after_the_cockpit_gets_a_longer_lead(tmp_path, monkeypatch):
    w, raw, _ = _run(tmp_path, monkeypatch, dict(DIRECTIVE, scenes=[COCKPIT] + SCENES), in_seat=True)
    assert raw["ok"] is True, raw
    sc = {s["name"]: s for s in raw["scenes"]}
    assert sc["city"]["w0"] - sc["cockpit"]["w1"] >= 10          # untimed: the town seen from outside first
    assert sc["airfield"]["w0"] - sc["city"]["w1"] <= 2            # later scenes keep the short lead
    w2, raw2, _ = _run(tmp_path / "plain", monkeypatch, DIRECTIVE) if (tmp_path / "plain").mkdir() is None else (None, None, None)
    sc2 = {s["name"]: s for s in raw2["scenes"]}
    assert sc2["airfield"]["w0"] - sc2["city"]["w1"] <= 2
