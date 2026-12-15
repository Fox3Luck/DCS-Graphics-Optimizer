-- DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
-- Created 2026-11-10. DCS hook that flies the test scenes and records frame times; only active during a test.
-- dcstune_bench.lua -- DCS Graphics Optimizer benchmark driver (Saved Games\<profile>\Scripts\Hooks)
--
-- Inert unless Config\dcstune_directive.json exists AND carries this copy's key. The
-- optimizer writes a fresh random key into each copy of this file it installs, so a
-- directive written by anything that has not read this copy is ignored, as is one that is
-- out of date or names any mission other than the bundled one. The directive is deleted
-- the moment it is read, so a crash or a manual DCS launch can never replay a benchmark.
-- This file is used once: it deletes itself every time DCS loads it, whether or not it
-- found a valid directive (the code keeps running from memory). The optimizer installs a
-- fresh copy with a new key before each DCS start, so the key never stays on disk after
-- DCS has read it, and a copy left behind by an interrupted test is gone after the next
-- DCS start.
-- A directive may carry several "trials" (each a set of graphics options): they are
-- applied through DCS's own options module and measured one after another in the SAME
-- DCS process, restarting only the mission. Options DCS itself says need a full restart
-- (resolution, visibility range, terrain textures, vsync...) must not be put in trials.
-- Flow: host the bundled mission locally (unlisted, random password), never slot,
-- fly a free camera behind named AI aircraft for each scene, time every rendered
-- frame, write Config\dcstune_result.json, exit DCS.
-- Log lines: grep "DCSTUNE" in dcs.log.

local function L(msg) log.write("DCSTUNE", log.INFO, tostring(msg)) end
-- Kept as DCS gave it when this file loaded: other add-ons' hooks sometimes replace
-- net.dostring_in with a wrapper that returns nothing (beta issue #3, 2026-11-14 logs).
local DOSTRING_IN = net and net.dostring_in

local DIRECTIVE = lfs.writedir() .. "Config\\dcstune_directive.json"
local RESULT    = lfs.writedir() .. "Config\\dcstune_result.json"

local SELF      = lfs.writedir() .. "Scripts\\Hooks\\dcstune_bench.lua"
local MISSION   = lfs.writedir() .. "Missions\\dcstune_bench.miz"
local KEY       = "@DCSTUNE_KEY@"     -- replaced with a random key when the optimizer installs this file

-- Why a directive must not be obeyed, or nil when it is acceptable.
local function refuse(tbl)
  if #KEY < 32 or KEY:find("@", 1, true) then return "this copy has no key" end
  if type(tbl.key) ~= "string" or tbl.key ~= KEY then return "wrong key" end
  if type(tbl.not_after) ~= "number" or os.time() > tbl.not_after then return "out of date" end
  -- The tool and DCS can spell the same Saved Games folder differently (a moved or linked folder,
  -- slashes; beta 18 logs), so only the file name is compared. The directive was found in this
  -- profile's own Config folder, and the mission loaded is always this profile's copy (MISSION).
  if type(tbl.mission) ~= "string" or not tbl.mission:gsub("/", "\\"):lower():find("\\missions\\dcstune_bench%.miz$") then
    return "not the bundled mission"
  end
  if type(tbl.password) ~= "string" or #tbl.password < 32 or tbl.password:find("[^%w]") then return "no strong password" end
  local port = tonumber(tbl.port)
  if not port or port < 1024 or port > 65535 or port == 10308 then return "no port" end
  return nil
end

local D
do
  local f = io.open(DIRECTIVE, "r")
  if f then
    local raw = f:read("*a"); f:close()
    os.remove(DIRECTIVE)
    local ok, tbl = pcall(net.json2lua, raw)
    if ok and type(tbl) == "table" and type(tbl.scenes) == "table" then
      local why = refuse(tbl)
      if why then L("directive ignored: " .. why) else D = tbl end
    else L("directive parse failed") end
  end
end
pcall(function() os.remove(SELF) end)     -- one use only, valid directive or not
if not D then
  L("no directive -- hook inert and removed")
  return
end

-- Text from the directive ends up in file names and in the result file: keep it plain.
local function plain(s) return (tostring(s):gsub("[^%w_%-]", "")) end
D.tag = plain(D.tag or "run")
for _, sc in ipairs(D.scenes) do if type(sc) == "table" and sc.name then sc.name = plain(sc.name) end end
if type(D.trials) == "table" then
  for i, t in ipairs(D.trials) do if type(t) == "table" then t.tag = plain(t.tag or i) end end
end
if D.mission:lower() ~= MISSION:lower() then L("mission path as DCS spells it: " .. MISSION) end
D.mission = MISSION
L("directive loaded: mission=" .. tostring(D.mission) .. " scenes=" .. #D.scenes)

local cfg = {
  settle_sec    = tonumber(D.settle_sec) or 20,   -- texture streaming after the world appears
  scene_sec     = tonumber(D.scene_sec) or 25,
  scene_lead    = tonumber(D.scene_lead_sec) or 4, -- untimed seconds after each camera move
  view_cmd      = tonumber(D.view_cmd) or 16,
  start_timeout = tonumber(D.start_timeout) or 120,
  total_timeout = tonumber(D.total_timeout) or 600,
  screenshots   = D.screenshots ~= false,
  tag           = tostring(D.tag or "run"),
}

local COCKPIT_VIEW_CMD = 7      -- iCommandViewCockpit, the F1 key
local SINGLE = D.single == true  -- single player instead of a local hosted session: a cockpit scene, or asked for
for _, sc in ipairs(D.scenes) do
  if type(sc) == "table" and sc.cockpit == true then SINGLE = true end
end

local function now()
  if DCS.getRealTime then return DCS.getRealTime() end
  return os.clock()
end

local trials = (type(D.trials) == "table" and #D.trials > 0) and D.trials or { { tag = tostring(D.tag or "run") } }

-- Hosting is refused until DCS has signed in to its multiplayer service, which it does in the
-- background: the menu can be up before that is done (a Steam edition log from #27: refused with
-- "login is required", signed in 0.4 s later; the hook then waited two minutes for nothing).
-- So a refusal is retried every few seconds for up to a minute.
local HOST_RETRY_SEC, HOST_TRIES = 3, 20

-- A gap this long between two frames means DCS was held up, not that the test is stuck: an add-on
-- can freeze the game for minutes doing one-time work (a beta 20 log: Tacview exporting its terrain
-- files for six and a half minutes right after the mission started). That time is not counted
-- against the waits below.
local FROZEN_GAP_SEC = 10

local state = {
  t0 = os.time(), frames = 0, hosted = false, running = false, finished = false,
  ready_at = nil, scene_i = 0, scene_t0 = nil, last = nil, results = {},
  trial_i = 1, trial_t0 = os.time(), menu_frames = 0, stopping = false, stop_step = 0,
  done = {}, applied = "", host_tries = 0, host_next = nil,
  subj = nil, subj_t = 0, vel = { x = 0, y = 0, z = 0 }, fwd = { x = 1, z = 0 },
}

local function scenesJson(results)
  local parts = {}
  for _, r in ipairs(results) do
    -- w0/w1: wall clock (seconds) while the scene was timed, so the program can match its
    -- graphics card load samples to each scene (#31).
    parts[#parts + 1] = string.format('{"name":"%s","shot":"%s","w0":%d,"w1":%d,"frame_ms":[%s]}',
      r.name, r.shot or "", r.w0 or 0, r.w1 or 0, table.concat(r.ms, ","))
  end
  return table.concat(parts, ",")
end

local function writeResult(ok, reason)
  local tparts = {}
  for _, t in ipairs(state.done) do
    tparts[#tparts + 1] = string.format('{"tag":"%s","applied":"%s","scenes":[%s]}',
      plain(t.tag), (tostring(t.applied):gsub('[%c"\\]', "")), scenesJson(t.scenes))
  end
  local f = io.open(RESULT, "w")
  if f then
    -- "scenes" = the first trial, so a single-trial directive reads exactly as before
    f:write(string.format('{"ok":%s,"reason":"%s","tag":"%s","clock":"%s","scenes":[%s],"trials":[%s]}',
      tostring(ok), (tostring(reason or ""):gsub('[%c"\\]', "")), cfg.tag,
      DCS.getRealTime and "DCS.getRealTime" or "os.clock",
      scenesJson(state.done[1] and state.done[1].scenes or state.results), table.concat(tparts, ",")))
    f:close()
  end
  L("result written ok=" .. tostring(ok) .. " reason=" .. tostring(reason or ""))
end

local restoreOriginals          -- defined below; finish needs it (1.0 review)

local function finish(ok, reason)
  if state.finished then return end
  state.finished = true
  writeResult(ok, reason)
  -- Put the player's own graphics values back inside DCS before it closes, so DCS never saves the test's
  -- values on exit, even if closing fails and the player keeps flying in this session (1.0 review).
  if restoreOriginals then pcall(restoreOriginals) end
  pcall(function() DCS.exitProcess() end)
end

-- Apply a trial's graphics options from inside DCS; they take effect when the next
-- mission starts. The hook's Lua state offers 'optionsEditor' (the interface mods such
-- as SRS use); 'Options.Data' is the options screen's own module and is the fallback.
-- Red-team review 2026-11-30: once armed, never act on a mission that is not ours (another add-on's
-- mission, or anything the player starts). Stand down without touching settings or closing DCS.
-- Put back the graphics values this test changed inside the running DCS (beta 40, red-team re-review):
-- after a stand-down the player's own session must not keep the trial settings.
restoreOriginals = function()
  -- The player's own values: as DCS reported them before the first trial, else as the optimizer read them
  -- from the player's options.lua (works for the Options.Data fallback too; re-review of beta 40).
  local orig = {}
  if type(D.originals) == "table" then
    for k, v in pairs(D.originals) do
      local tv = type(v)
      if type(k) == "string" and k:match("^[%w_]+$") and (tv == "number" or tv == "boolean" or tv == "string") then
        orig[k] = v
      end
    end
  end
  if type(state.orig) == "table" then for k, v in pairs(state.orig) do orig[k] = v end end
  if next(orig) == nil then return end
  local ok, err = pcall(function()
    local okE, editor = pcall(require, 'optionsEditor')
    if okE and type(editor) == "table" and type(editor.setOption) == "function" then
      for k, v in pairs(orig) do editor.setOption("graphics." .. k, v) end
      return
    end
    local data = require('Options.Data')
    for k, v in pairs(orig) do data.setGraphics(k, v) end
    data.saveChanges()
  end)
  L("put back the original graphics values in DCS: " .. tostring(ok) .. (ok and "" or (" " .. tostring(err))))
end

local function disarm(reason)
  if state.finished then return end
  state.finished = true
  restoreOriginals()
  writeResult(false, reason)
  L("stood down: " .. tostring(reason))
end

local function normPath(p)
  return (tostring(p):lower():gsub("/", "\\"))
end

-- True only when DCS positively reports our own test mission file. Unknown counts as not ours
-- (fail closed), and a full path must match the full path the optimizer gave us, not just the name.
local function missionIsOurs()
  local ok, fn = pcall(function() return DCS.getMissionFilename() end)
  if not ok or type(fn) ~= "string" or fn == "" then return false, "unknown" end
  local got, want = normPath(fn), normPath(D.mission)
  if got:find("\\", 1, true) then return got == want, fn end
  return got == want:match("([^\\]+)$"), fn                 -- DCS gave a bare file name
end

local function keysOf(t)
  if type(t) ~= "table" then return type(t) end
  local k = {}
  for name in pairs(t) do k[#k + 1] = tostring(name) end
  table.sort(k)
  return table.concat(k, ",")
end

local function applyOptions(set)
  if type(set) ~= "table" then return "unchanged" end
  -- Only plain setting names with simple values ever reach DCS (1.0 review).
  local clean = {}
  for k, v in pairs(set) do
    local tv = type(v)
    if type(k) == "string" and k:match("^[%w_]+$") and (tv == "number" or tv == "boolean" or tv == "string") then
      clean[k] = v
    else
      L("ignored an unusual trial setting: " .. tostring(k))
    end
  end
  set = clean
  local names, how = {}, nil
  local ok, err = pcall(function()
    local okE, editor = pcall(require, 'optionsEditor')
    if okE and type(editor) == "table" and type(editor.setOption) == "function" then
      state.orig = state.orig or {}
      for k, v in pairs(set) do
        state.seen = state.seen or {}
        if not state.seen[k] then             -- only before the test first touches it, never a trial value
          state.seen[k] = true
          local okG, cur = pcall(editor.getOption, "graphics." .. k)
          if okG and cur ~= nil then state.orig[k] = cur end
        end
        editor.setOption("graphics." .. k, v)
        names[#names + 1] = k .. "=" .. tostring(v)
      end
      how = "optionsEditor"
      return
    end
    L("optionsEditor unusable: " .. tostring(okE) .. " " .. keysOf(editor))
    local data = require('Options.Data')
    if type(data) ~= "table" or type(data.setGraphics) ~= "function" then
      error("no usable options interface; Options.Data has: " .. keysOf(data))
    end
    for k, v in pairs(set) do
      data.setGraphics(k, v)
      names[#names + 1] = k .. "=" .. tostring(v)
    end
    data.saveChanges()
    how = "Options.Data"
  end)
  table.sort(names)
  if not ok then L("applyOptions FAILED: " .. tostring(err)); return "FAILED" end
  -- read back what DCS now reports, as proof the change was accepted
  local back = {}
  pcall(function()
    local editor = require('optionsEditor')
    for k in pairs(set) do back[#back + 1] = k .. "=" .. tostring(editor.getOption("graphics." .. k)) end
  end)
  table.sort(back)
  L("applied via " .. tostring(how) .. "; DCS reports: " .. table.concat(back, " "))
  return table.concat(names, " ")
end

local startSingle        -- defined below; tryHost falls back to it when DCS will not host

local function tryHost()
  -- once the test has moved to single player (#63), it never asks DCS to host again
  if SINGLE then state.host_next = nil; startSingle(); return end
  state.host_tries, state.host_next = state.host_tries + 1, nil
  if type(net.start_server) ~= "function" then state.hosted = true; finish(false, "net.start_server missing"); return end
  local scfg
  if type(net.get_default_server_settings) == "function" then
    local ok1, c1 = pcall(function() return net.get_default_server_settings(D.mission) end)
    if ok1 and type(c1) == "table" then scfg = c1 else
      local ok2, c2 = pcall(function() return net.get_default_server_settings() end)
      if ok2 and type(c2) == "table" then scfg = c2 end
    end
  end
  if type(scfg) ~= "table" then scfg = {} end
  if type(scfg["advanced"]) ~= "table" then scfg["advanced"] = {} end
  scfg["advanced"]["resume_mode"] = 1
  scfg["advanced"]["pause_on_load"] = false
  scfg["advanced"]["external_views"] = true
  scfg["advanced"]["allow_external_views"] = true
  scfg["advanced"]["allow_object_export"] = false
  scfg["missionList"]    = { D.mission }
  scfg["listStartIndex"] = 1
  scfg["port"]           = tonumber(D.port)     -- a random port chosen for this run, never the usual 10308
  scfg["bind_address"]   = "127.0.0.1"          -- this PC only
  scfg["name"]           = "DCSTUNE-LOCAL-BENCH"
  scfg["isPublic"]       = false   -- never advertised; exists only because hooks cannot start single-player
  scfg["password"]       = D.password           -- 128 random bits from the optimizer, new for every start
  scfg["maxPlayers"]     = 1
  scfg["require_pure_clients"] = false
  state.hosting = true                -- our own mission may start inside this call
  local ok, ret = pcall(function() return net.start_server(scfg) end)
  state.hosting = false
  L("net.start_server ok=" .. tostring(ok) .. " ret=" .. tostring(ret) .. " try=" .. state.host_tries)
  if not ok then state.hosted = true; finish(false, "start_server failed"); return end
  if type(ret) == "number" and ret < 0 then          -- refused; DCS's own log says why
    if state.host_tries >= HOST_TRIES then
      -- Hosting needs the DCS online sign-in; single player does not (#63). The outside scenes are
      -- filmed the same way in both, so fall back instead of giving up.
      if type(DCS.startMission) == "function" then
        L("DCS refused to host " .. state.host_tries .. " times; starting the test mission in single player instead")
        SINGLE, D.single = true, true
        state.host_next = nil
        startSingle()
        return
      end
      state.hosted = true
      finish(false, "DCS refused to host the test mission " .. state.host_tries ..
                    " times (not logged in to DCS multiplayer?)")
      return
    end
    state.host_next = os.time() + HOST_RETRY_SEC
    L("hosting refused; trying again in " .. HOST_RETRY_SEC .. "s")
    return
  end
  state.hosted = true
  -- Hosting can hold this call for minutes on a PC with many add-ons (beta 15 log: 3 minutes).
  -- The wait for the mission is counted from here, not from when DCS started.
  state.trial_t0 = os.time()
end

-- The cockpit scene (#71) needs the player in an aircraft. Hosting cannot do that from a hook (the
-- host stays on the coalition screen), so a test with a cockpit scene starts the same bundled
-- mission in single player, where the aircraft marked as the player's is entered without a click.
-- Nothing is hosted and no port is opened in this mode.
startSingle = function()
  state.host_tries = state.host_tries + 1
  if type(DCS.startMission) ~= "function" then state.hosted = true; finish(false, "DCS.startMission missing"); return end
  state.hosting = true                -- our own mission may start inside this call
  local ok, ret = pcall(function() return DCS.startMission(D.mission) end)
  state.hosting = false
  L("DCS.startMission ok=" .. tostring(ok) .. " ret=" .. tostring(ret))
  if not ok or ret == false then state.hosted = true; finish(false, "single-player start failed"); return end
  state.hosted = true
  state.trial_t0 = os.time()
end

-- Position + heading of a named AI unit. Polled a few times a second only; the camera is
-- extrapolated in between so the per-frame cost of the benchmark itself stays negligible.
-- Two sources: the export state (LoGetWorldObjects), and as a fallback the mission's own
-- scripting state on this host (Unit.getByName). On some players' PCs the export state
-- answers nothing at all - add-ons replace or break it (beta issue #3) - so the first
-- source that answers is kept for the rest of the run. Both use the same world axes
-- (x north, y up, z east) and a heading in radians clockwise from north.
local SUBJECT_CODE = {
  export = [[
    if type(LoGetWorldObjects) ~= 'function' then return 'ERR no LoGetWorldObjects' end
    local objs = LoGetWorldObjects()
    if objs then
      for _, o in pairs(objs) do
        if o and o.UnitName == %q and o.Position then
          return string.format('%%.2f %%.2f %%.2f %%.4f', o.Position.x, o.Position.y, o.Position.z, o.Heading or 0)
        end
      end
    end
    return ''
  ]],
  server = [[
    if not (Unit and Unit.getByName) then return 'ERR no Unit' end
    local u = Unit.getByName(%q)
    if not u or not u:isExist() then return '' end
    local p = u:getPosition()
    local h = math.atan2(p.x.z, p.x.x)
    if h < 0 then h = h + 2 * math.pi end
    return string.format('%%.2f %%.2f %%.2f %%.4f', p.p.x, p.p.y, p.p.z, h)
  ]],
}
local subject_src = nil            -- the source that answered first; nil until one has
local subject_err = {}             -- last thing each source said, for the log on failure

-- Third source, no net.dostring_in at all: this hook state's own Export table.
local function askDirect(unitName)
  if not (Export and type(Export.LoGetWorldObjects) == "function") then
    subject_err.direct = "no Export.LoGetWorldObjects here"; return nil
  end
  local ok, objs = pcall(Export.LoGetWorldObjects)
  if not ok then subject_err.direct = "pcall: " .. tostring(objs); return nil end
  if type(objs) ~= "table" then subject_err.direct = "no answer (" .. tostring(objs) .. ")"; return nil end
  for _, o in pairs(objs) do
    if type(o) == "table" and o.UnitName == unitName and type(o.Position) == "table" then
      subject_err.direct = nil
      return { x = o.Position.x, y = o.Position.y, z = o.Position.z, h = o.Heading or 0 }
    end
  end
  subject_err.direct = "answers, unit not there yet"
  return false
end

local function dostring(src, code)
  local ok, s, ok2 = pcall(DOSTRING_IN, src, code)
  if ok and type(s) == "string" then return ok, s, ok2 end
  if net.dostring_in ~= DOSTRING_IN then          -- replaced after we loaded: try the current one too
    local okb, sb, ok2b = pcall(net.dostring_in, src, code)
    if okb and type(sb) == "string" then return okb, sb, ok2b end
  end
  return ok, s, ok2
end

local function askSubject(src, unitName)
  if src == "direct" then return askDirect(unitName) end
  local ok, s, ok2 = dostring(src, string.format(SUBJECT_CODE[src], unitName))
  if not ok then subject_err[src] = "pcall: " .. tostring(s); return nil end
  if type(s) ~= "string" then subject_err[src] = "no answer (" .. tostring(s) .. ", " .. tostring(ok2) .. ")"; return nil end
  if s:sub(1, 4) == "ERR " then subject_err[src] = s; return nil end
  subject_err[src] = (s == "" and "answers, unit not there yet") or nil
  if s == "" then return false end
  local x, y, z, h = s:match("([-%d%.]+) ([-%d%.]+) ([-%d%.]+) ([-%d%.]+)")
  if not x then subject_err[src] = "unreadable: " .. s:sub(1, 60); return nil end
  return { x = tonumber(x), y = tonumber(y), z = tonumber(z), h = tonumber(h) }
end

local function pollSubject(unitName)
  if subject_src then
    local p = askSubject(subject_src, unitName)
    return p or nil
  end
  local forced = { server = { "server" }, direct = { "direct" } }
  local order = forced[D.subject_source] or { "export", "server", "direct" }
  for _, src in ipairs(order) do
    local p = askSubject(src, unitName)
    if p then
      subject_src = src
      L("aircraft positions come from the " .. src .. " state")
      return p
    end
  end
  return nil
end

local function updateSubject(scene, t)
  local p = pollSubject(scene.unit)
  if not p then return false end
  if state.subj and t > state.subj_t then
    local dt = t - state.subj_t
    state.vel = { x = (p.x - state.subj.x) / dt, y = (p.y - state.subj.y) / dt, z = (p.z - state.subj.z) / dt }
  end
  state.subj, state.subj_t = p, t
  state.fwd = { x = math.cos(p.h), z = math.sin(p.h) }   -- DCS: x north, z east, heading from north
  return true
end

local function setCamera(scene, t)
  local s = state.subj
  if not s then return end
  local dt = t - state.subj_t
  local ax, ay, az = s.x + state.vel.x * dt, s.y + state.vel.y * dt, s.z + state.vel.z * dt
  local back, up, side = tonumber(scene.back) or 30, tonumber(scene.up) or 6, tonumber(scene.side) or 0
  local fwx, fwz = state.fwd.x, state.fwd.z
  local px = ax - fwx * back - fwz * side
  local pz = az - fwz * back + fwx * side
  local py = ay + up
  local fx, fy, fz = ax - px, ay - py, az - pz
  local fl = math.sqrt(fx * fx + fy * fy + fz * fz)
  if fl < 0.01 then return end
  fx, fy, fz = fx / fl, fy / fl, fz / fl
  local rx, rz = -fz, fx
  local rl = math.sqrt(rx * rx + rz * rz)
  if rl < 0.001 then rx, rz, rl = 1, 0, 1 end
  rx, rz = rx / rl, rz / rl
  local ux, uy, uz = -rz * fy, rz * fx - rx * fz, rx * fy
  pcall(function()
    Export.LoSetCameraPosition({
      x = { x = fx, y = fy, z = fz }, y = { x = ux, y = uy, z = uz },
      z = { x = rx, y = 0, z = rz },  p = { x = px, y = py, z = pz } })
  end)
end

-- A cockpit scene is seen from the pilot's seat of the player's own aircraft (F1); every other
-- scene uses the free camera. The view is switched only when the kind of scene changes.
local function setView(scene)
  local want = scene.cockpit and COCKPIT_VIEW_CMD or cfg.view_cmd
  if state.view_cmd == want then return end
  state.view_cmd = want
  local ok = pcall(function() Export.LoSetCommand(want) end)
  L("view command " .. want .. " ok=" .. tostring(ok))
end

-- Is the player really in an aircraft? When the aircraft is switched off in DCS's module manager,
-- single player shows the map instead (seen on the test PC with the Su-25T), and timing that would
-- report a frame rate that means nothing.
local function inCockpit()
  local ok, d = pcall(function() return Export.LoGetSelfData() end)
  return ok and type(d) == "table" and type(d.LatLongAlt) == "table"
end

-- After the cockpit scene the player's copy would keep flying the route ahead of the computer's
-- aircraft, so the outside scenes would draw and simulate one aircraft more than in a test without
-- the cockpit scene. Take it out of the world; the free camera of the next scene does not need it.
-- If it cannot be taken out, the test stops with a reason rather than report outside scenes that
-- carried the extra aircraft.
local COCKPIT_REMOVE_CODE = [[
  if not (Unit and Unit.getByName) then return 'ERR no Unit' end
  local u = Unit.getByName(%q)
  if not u then return 'gone' end
  local ok = pcall(function() u:destroy() end)
  if not ok then return 'ERR destroy' end
  return 'removed'
]]
local function removeCockpitAircraft(unit)
  for _, src in ipairs({ "server", "mission" }) do
    local ok, s = dostring(src, string.format(COCKPIT_REMOVE_CODE, tostring(unit or "TUNE-COCKPIT-1")))
    L("cockpit aircraft after its scene (" .. src .. "): " .. tostring(ok) .. " " .. tostring(s))
    if ok and (s == "removed" or s == "gone") then return true end
  end
  return false
end

-- The first outside scene after the cockpit scene sees the town from outside for the first time in
-- this DCS start (without the cockpit scene it had the whole settle time for that), so it gets a longer
-- untimed lead: on a cold first run the first seconds held one long hitch (1.0.5 test, city 1% low
-- 37 FPS at a 98 FPS average, 77 on the repeat).
local AFTER_COCKPIT_LEAD = 10

local function startScene(i, t)
  state.scene_i, state.scene_t0, state.last = i, t, nil
  local prev = D.scenes[i - 1]
  state.lead = (prev and prev.cockpit and not D.scenes[i].cockpit)
               and math.max(cfg.scene_lead, AFTER_COCKPIT_LEAD) or cfg.scene_lead
  state.subj, state.vel = nil, { x = 0, y = 0, z = 0 }
  local scene = D.scenes[i]
  state.results[i] = { name = tostring(scene.name), ms = {} }
  if scene.cockpit and not inCockpit() then
    finish(false, "could not get into the cockpit of the test aircraft (is it switched off in the module manager?)")
    return
  end
  if not updateSubject(scene, t) then
    finish(false, scene.cockpit and "the aircraft did not stay in the air for the cockpit scene"
                  or ("unit not found: " .. tostring(scene.unit)))
    return
  end
  setView(scene)
  L("scene " .. i .. " '" .. tostring(scene.name) .. "' start")
end

local function endScene(t)
  local i = state.scene_i
  local r = state.results[i]
  r.w1 = os.time()
  L(string.format("scene %d done: %d frames", i, #r.ms))
  if D.scenes[i].cockpit and not inCockpit() then
    finish(false, "the aircraft did not stay in the air for the cockpit scene")
    return
  end
  if cfg.screenshots then
    r.shot = string.format("dcstune_%s_%s", tostring(trials[state.trial_i].tag or cfg.tag), r.name)
    pcall(function() DCS.makeScreenShot(r.shot) end)
  end
  if D.scenes[i].cockpit and not removeCockpitAircraft(D.scenes[i].unit) then
    finish(false, "could not take the test aircraft out of the world after the cockpit scene")
    return
  end
  if i < #D.scenes then startScene(i + 1, t); return end
  local trial = trials[state.trial_i]
  state.done[#state.done + 1] = { tag = tostring(trial.tag or state.trial_i), applied = state.applied, scenes = state.results }
  if state.trial_i >= #trials then finish(true, ""); return end
  -- more trials: stop only the mission, keep DCS running
  state.trial_i = state.trial_i + 1
  state.results, state.scene_i, state.ready_at, state.running = {}, 0, nil, false
  state.stopping, state.stop_step, state.stop_t = true, 0, os.time()
end

-- Stopping a hosted mission from a hook is not documented; try the known calls in turn
-- and log which one worked.
local STOP_CALLS = {
  { "DCS.stopMission", function() DCS.stopMission() end },
  { "net.stop_game",   function() net.stop_game() end },
  { "net.stop_network", function() net.stop_network() end },
}
local function driveStop()
  local waited = os.time() - state.stop_t
  local due = math.floor(waited / 15) + 1
  if due > #STOP_CALLS then finish(false, "could not stop the mission between trials"); return end
  if due > state.stop_step then
    state.stop_step = due
    local c = STOP_CALLS[due]
    local ok, err = pcall(c[2])
    L("stop attempt " .. c[1] .. " ok=" .. tostring(ok) .. " " .. tostring(err or ""))
  end
end

local h = {}

function h.onSimulationStart()
  if state.finished then return end
  local ours, fn = missionIsOurs()
  L("mission started: " .. tostring(fn))
  if not (state.hosted or state.hosting) or not ours then
    -- A mission started that this test did not host (another add-on hosting its own, or the player).
    disarm("another mission was started in DCS (" .. tostring(fn)
           .. "); another add-on or script may be running its own test")
    return
  end
  state.running = true
  L("simulation started")
end

function h.onSimulationStop()
  if state.stopping then
    L("mission stopped after " .. tostring(STOP_CALLS[state.stop_step] and STOP_CALLS[state.stop_step][1]))
    local ok, err = pcall(function() if net.stop_network then net.stop_network() end end)
    L("net.stop_network after stop ok=" .. tostring(ok) .. " " .. tostring(err or ""))
    state.stopping, state.hosted, state.menu_frames, state.trial_t0 = false, false, 0, os.time()
    return
  end
  if not state.finished then finish(false, "simulation stopped early") end
end

function h.onSimulationFrame()
  if state.finished then return end
  state.frames = state.frames + 1
  local wall = os.time()
  if state.last_wall and wall - state.last_wall >= FROZEN_GAP_SEC then
    local gap = wall - state.last_wall
    state.t0, state.trial_t0 = state.t0 + gap, state.trial_t0 + gap
    L("DCS was held up for " .. gap .. "s (an add-on doing one-time work?); not counted against the test")
  end
  state.last_wall = wall
  if os.time() - state.t0 > cfg.total_timeout then finish(false, "total timeout"); return end
  local elapsed = os.time() - state.trial_t0
  if state.stopping then driveStop(); return end
  if not state.hosted then
    state.menu_frames = state.menu_frames + 1
    if state.menu_frames == 30 then
      state.applied = applyOptions(trials[state.trial_i].set)
      L("trial " .. state.trial_i .. "/" .. #trials .. " options: " .. state.applied)
      state.host_tries = 0
      if SINGLE then startSingle() else tryHost() end
    elseif state.host_next and os.time() >= state.host_next then
      -- the options are already set; only start again (a cockpit test never hosts)
      if SINGLE then startSingle() else tryHost() end
    end
    return
  end
  if not state.running then
    if elapsed > cfg.start_timeout then finish(false, "mission never started (not logged in, or mission failed to load?)") end
    return
  end

  local t = now()
  if not state.ready_at then
    -- wait for the first AI unit to exist, then let textures stream in
    if state.frames % 30 == 0 and pollSubject(D.scenes[1].unit) then
      local settle = tonumber(trials[state.trial_i].settle_sec) or cfg.settle_sec
      state.ready_at = t + settle
      pcall(function() DCS.setPause(false) end)
      state.view_cmd = nil
      setView(D.scenes[1])
      updateSubject(D.scenes[1], t)
      L("world up; settling " .. settle .. "s")
    elseif elapsed > cfg.start_timeout then
      L("net.dostring_in replaced by another script: " .. tostring(net.dostring_in ~= DOSTRING_IN))
      local okd, names = pcall(function() return DOSTRING_IN("export", [[
        local t, n = {}, 0
        local objs = LoGetWorldObjects()
        if not objs then return 'LoGetWorldObjects=nil' end
        for _, o in pairs(objs) do
          n = n + 1
          if n <= 30 and o then t[#t+1] = tostring(o.Name) .. '/' .. tostring(o.UnitName) end
        end
        return 'count=' .. n .. ' ' .. table.concat(t, ', ')
      ]]) end)
      L("world objects seen: " .. tostring(okd) .. " " .. tostring(names))
      for src, why in pairs(subject_err) do L("position source " .. src .. ": " .. tostring(why)) end
      finish(false, "benchmark aircraft never appeared")
    end
    return
  end
  if state.scene_i == 0 then
    if not D.scenes[1].cockpit then setCamera(D.scenes[1], t) end
    if t >= state.ready_at then startScene(1, t) end
    return
  end

  local scene = D.scenes[state.scene_i]
  if state.frames % 12 == 0 then updateSubject(scene, t) end
  if not scene.cockpit then setCamera(scene, t) end
  local since = t - state.scene_t0
  if since >= state.lead then
    if state.last then
      local ms = state.results[state.scene_i].ms
      ms[#ms + 1] = string.format("%.3f", (t - state.last) * 1000)
    else
      state.results[state.scene_i].w0 = os.time()
    end
    state.last = t
  end
  if since >= state.lead + cfg.scene_sec then endScene(t) end
end

DCS.setUserCallbacks(h)
L("armed")
