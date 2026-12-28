-- SPDX-FileCopyrightText: 2026 hiro98 (vale981) and the ACR Remixer contributors
-- SPDX-License-Identifier: GPL-3.0-or-later

-- StageTest (acr-stagegen): camera tour of a generated stage for screenshots.
--  * when the player is in a car, waits ~10 s, switches to the debug camera
--    and moves its SpectatorPawn to each point of
--    ../points.txt ("label x y z yaw", Unreal cm / degrees)
--  * logs "[StageTest] at <label> want=(..) cam=(..)" at each point, "done" at the end
--  * writes the active CommonUI screens (+ IN_CAR) to ../ui.txt for host-side menu automation
--  * live hook: ../live.lua is re-run whenever it changes
-- All game calls run via ExecuteInGameThread. Teleporting the physics car crashes the game.
local here = debug.getinfo(1, "S").source:sub(2):gsub("\\", "/"):match("(.*/)")
local POINTS, LIVE, UI, GO = here .. "../points.txt", here .. "../live.lua", here .. "../ui.txt", here .. "../go.txt"

local function insts(cls)
    local out = {}
    for _, o in ipairs(FindAllOf(cls) or {}) do
        if o:IsValid() and not string.find(o:GetFName():ToString(), "^Default__") then table.insert(out, o) end
    end
    return out
end
local function inst(cls) return insts(cls)[1] end

local function load_points()
    local f = io.open(POINTS, "r")
    if not f then return nil end
    local t = {}
    for line in f:lines() do
        -- label x y z yaw [pitch] (m, degrees; pitch -15 if left out)
        local lab, x, y, z, yaw, pitch = line:match("^(%S+)%s+(%S+)%s+(%S+)%s+(%S+)%s+(%S+)%s*(%S*)")
        if lab then
            table.insert(t, { lab, tonumber(x), tonumber(y), tonumber(z), tonumber(yaw), tonumber(pitch) or -15 })
        end
    end
    f:close()
    return t
end

local function controller()
    for _, pc in ipairs(insts("PlayerController")) do
        if pc:GetClass():GetFName():ToString() ~= "DebugCameraController" then return pc end
    end
end

local function console(cmd)
    local pc = controller()
    if pc then StaticFindObject("/Script/Engine.Default__KismetSystemLibrary"):ExecuteConsoleCommand(pc, cmd, pc) end
end

local function in_car()
    local pc = controller()
    local p = pc and pc.Pawn
    if not (p and p:IsValid()) then return false end
    return not string.find(p:GetClass():GetFName():ToString(), "Camera")
end

local function debug_cam_active()            -- the debug camera owns the local player while active
    local d = inst("DebugCameraController")
    if not d then return false end
    local ok, p = pcall(function() return d.Player end)
    return ok and p ~= nil and p:IsValid()
end

-- direct mode (level opened straight from the main menu, no rally session):
-- there is no debug camera (ToggleDebugCamera does nothing, forcing cheats on
-- crashed the game), so the tour views through its own camera actor
local direct, cam = false, nil

local function spawn_camera()
    local pc = controller()
    if not pc then return nil end
    local GS = StaticFindObject("/Script/Engine.Default__GameplayStatics")
    local cls = StaticFindObject("/Script/Engine.CameraActor")
    local xf = { Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Translation = { X = 0, Y = 0, Z = 0 },
        Scale3D = { X = 1, Y = 1, Z = 1 } }
    local a = GS:BeginDeferredActorSpawnFromClass(pc, cls, xf, 1, nil, 0) -- 1: always spawn
    if not (a and a:IsValid()) then return nil end
    a = GS:FinishSpawningActor(a, xf, 0)
    if a and a:IsValid() then return a end
    return nil
end

local function place(pt)
    -- K2_SetActorLocation (teleport flag) on the game thread moves the debug camera;
    -- K2_TeleportTo silently does nothing here. View from 15 m behind, 6 m up.
    local yaw = math.rad(pt[5])
    local loc = { X = pt[2] - math.cos(yaw) * 1500, Y = pt[3] - math.sin(yaw) * 1500, Z = pt[4] + 600 }
    local rot = { Pitch = pt[6] or -15, Yaw = pt[5], Roll = 0 }
    if direct then
        if not (cam and cam:IsValid()) then return false end
        cam:K2_SetActorLocationAndRotation(loc, rot, false, {}, true)
        local pc = controller()
        if pc then pc:SetViewTargetWithBlend(cam, 0, 0, 0, false) end -- again: the game may take it back
        return true
    end
    local sp = FindFirstOf("SpectatorPawn")
    if sp and sp:IsValid() then sp:K2_SetActorLocation(loc, false, {}, true) end
    local d = FindFirstOf("DebugCameraController")
    if d and d:IsValid() then d:SetControlRotation(rot) end
    return true
end

local function cam_text()
    local ok, l = pcall(function()
        if direct then return cam:K2_GetActorLocation() end
        return FindFirstOf("DebugCameraController").PlayerCameraManager:GetCameraLocation()
    end)
    return (ok and l) and string.format("(%.0f, %.0f, %.0f)", l.X / 100, l.Y / 100, l.Z / 100) or "?"
end

-- ../hide.txt: component classes (one per line, e.g.
-- HierarchicalInstancedStaticMeshComponent) hidden before the first shot, to
-- find out what draws an artifact
local HIDE = here .. "../hide.txt"
function hide_listed()
    local f = io.open(HIDE, "r")
    if not f then return end
    for cls in f:lines() do
        -- "Class" or "Class name-pattern" (a Lua pattern on the full name)
        local pat
        cls, pat = cls:match("^%s*(%S+)%s*(%S*)")
        if cls then
            local n = 0
            for _, c in ipairs(FindAllOf(cls) or {}) do
                if c:IsValid() and not string.find(c:GetFName():ToString(), "^Default__")
                    and (pat == "" or string.find(c:GetFullName(), pat)) then
                    pcall(function() c:SetVisibility(false, true) end)
                    n = n + 1
                end
            end
            print(string.format("[StageTest] hid %d %s %s\n", n, cls, pat))
        end
    end
    f:close()
end

-- tour state machine; ticks every 0.25 s, each tick's work runs on the game thread
local state, points, i, t, done = "wait_car", nil, 0, 0, false
local function step()
    if done then return end
    t = t + 1
    if state == "wait_car" then
        -- the start sequence locks the camera: start only once the host says the
        -- car has driven off the line (it writes ../go.txt). "direct" in it: the
        -- level was opened straight from the main menu (LoadTrace, no rally
        -- session, no car): start as soon as there is a player controller
        local g = io.open(GO, "r")
        direct = false
        if g then
            direct = string.find(g:read("*a") or "", "direct") ~= nil
            g:close()
        end
        if g and ((direct and controller()) or in_car()) then
            os.remove(GO)
            points = load_points()
            if points and #points > 0 then
                state, t = "settle", 0
                print(string.format("[StageTest] in car, %d points\n", #points))
            end
        else
            t = 0
        end
    elseif state == "settle" and t >= 8 then
        if direct then
            local ok, a = pcall(spawn_camera)
            cam = ok and a or nil
            print(string.format("[StageTest] direct: own camera %s\n", cam and "spawned" or ("failed: " .. tostring(a))))
            if not cam then
                done = true
                return
            end
        elseif not debug_cam_active() then
            console("ToggleDebugCamera")
        end
        state, t = "cam", 0
    elseif state == "cam" and t >= 8 then               -- debug camera exists after a moment
        state, i, t = "move", 0, 0
    elseif state == "move" then
        if i == 0 then hide_listed() end
        i = i + 1
        if i > #points then
            -- the debug camera does not give the car back reliably (toggling,
            -- DisableDebugCamera: no effect), so it stays on; tests restart the game
            print("[StageTest] done\n")
            done = true
            return
        end
        place(points[i])
        state, t = "hold", 0
    elseif state == "hold" and t >= 4 then              -- 1 s to stream (all cells are loaded), then shoot
        -- the game's own screenshot (Saved/Screenshots): independent of other
        -- windows on the screen; the host falls back to a screen grab
        pcall(function() console("shot") end)
        print(string.format("[StageTest] at %s want=(%.0f, %.0f) cam=%s\n", points[i][1],
            points[i][2] / 100, points[i][3] / 100, cam_text()))
        -- and the meshes on the view line (as F4), for what shows in each shot
        if StageTestProbeBounds then pcall(StageTestProbeBounds) end
        state, t = "shot", 0
    elseif state == "shot" and t >= 3 then              -- host grabs within 0.75 s
        state = "move"
    end
end

local function restart() state, points, i, t, done = "wait_car", nil, 0, 0, false end
StageTestAPI = { console = console, place = place, restart = restart, insts = insts, inst = inst }

-- nothing touches the game in the first seconds: scheduling game-thread
-- callbacks during the logo intro crashed UE4SS natively (only with bigger
-- mod containers mounted, e.g. a generated Elatia)
local T0 = os.time()
local function warm() return os.time() - T0 >= 20 end

LoopAsync(250, function()
    if not warm() then return false end
    ExecuteInGameThread(function()
        local ok, err = pcall(step)
        if not ok then print("[StageTest] error: " .. tostring(err) .. "\n") end
    end)
    return false
end)

LoopAsync(1000, function()
    if not warm() then return false end
    ExecuteInGameThread(function()
        local act = {}
        pcall(function()
            for _, w in ipairs(insts("CommonActivatableWidget")) do
                local ok, a = pcall(function() return w:IsActivated() end)
                if ok and a then act[w:GetClass():GetFName():ToString()] = true end
            end
        end)
        local l = {}
        for k in pairs(act) do table.insert(l, k) end
        table.sort(l)
        local okc, car = pcall(in_car)
        local f = io.open(UI, "w")
        if f then f:write(table.concat(l, ",") .. ((okc and car) and ",IN_CAR" or "")); f:close() end
    end)
    return false
end)

local live_src = nil
LoopAsync(1000, function()
    if not warm() then return false end
    local f = io.open(LIVE, "r")
    if f then
        local src = f:read("*a"); f:close()
        if live_src == nil then live_src = src end          -- don't re-run a stale file at startup
        if src ~= live_src then
            live_src = src
            ExecuteInGameThread(function()
                local chunk, e = load(src, "live")
                local ok, r = false, e
                if chunk then ok, r = pcall(chunk) end
                print("[StageTest] live: " .. (ok and "ok" or tostring(r)) .. "\n")
            end)
        end
    end
    return false
end)

-- launch straight onto a stage: ../launch.txt ("stage=<track variant row>",
-- written by the host before it starts the game, used once). Through the
-- game's own menu state machines: the logos and the splash screen move on
-- (FSM_UserSelection), the main menu's quick start (FSM_MainPCClient
-- "QuickGoToTrack": a Single Stage that skips its setup screens) runs, and
-- the track the game then picks itself (GarageComponent.SelectTrackVariant,
-- PlayerRaceConfigurationComponent.ServerSetTrack) is swapped for the
-- requested one. Car, weather and options: the last Single Stage's.
local LAUNCH = here .. "../launch.txt"
local launch_stage, launch_fired, launch_at = nil, false, 0
local launch_weather, launch_time = nil, nil -- EWeatherType number, start time (s after midnight)
do
    local f = io.open(LAUNCH, "r")
    if f then
        local txt = f:read("*a") or ""
        f:close()
        os.remove(LAUNCH)
        launch_stage = txt:match("stage=(%S+)")
        launch_weather = tonumber(txt:match("weather=(%S+)") or "")
        launch_time = tonumber(txt:match("time=(%S+)") or "")
        print(string.format("[StageTest] launch request: %s weather %s time %s\n", tostring(launch_stage),
            tostring(launch_weather), tostring(launch_time)))
    end
end

-- the Single Stage's weather and start time (the quick start takes the last
-- Single Stage's: a camera tour needs daylight and a clear view). On the
-- Single Stage settings component, as the game's own weather page sets them.
local function set_weather()
    if launch_weather == nil and launch_time == nil then return end
    for _, s in ipairs(insts("RaceEventRaceSettingsSingleEventComponent")) do
        local ok, err = pcall(function()
            local w = s.WeatherOptions
            print(string.format("[StageTest] launch: weather was %s, start %s s\n",
                tostring(w.Preset.WeatherType), tostring(w.StartingTime.TimeSeconds)))
            if launch_weather ~= nil then
                w.Preset.WeatherType = launch_weather
                w.Preset.bRandom = false
                w.TargetPreset.WeatherType = launch_weather
                w.TargetPreset.bRandom = false
            end
            if launch_time ~= nil then w.StartingTime.TimeSeconds = launch_time end
        end)
        print("[StageTest] launch: weather " .. (ok and "set" or ("not set: " .. tostring(err))) .. "\n")
    end
end

local function fsm_fire(cls, trigger)
    for _, fsm in ipairs(insts(cls)) do
        local key = { Type = 1, Value = FName(trigger) } -- 1: a state transition
        local ok, can = pcall(function() return fsm:IsValidTransition(key) end)
        if ok and can then
            local done_ok, err = pcall(function() fsm:Trigger(key) end)
            print(string.format("[StageTest] launch: %s %s %s\n", cls, trigger, done_ok and "" or tostring(err)))
            return done_ok
        end
    end
    return false
end

local function swap_track(where, param)
    if not (launch_stage and launch_fired and os.time() - launch_at <= 90) then return end
    local ok, err = pcall(function() param:set(FName(launch_stage)) end)
    print(string.format("[StageTest] launch: %s -> %s %s\n", where, launch_stage, ok and "" or tostring(err)))
end

-- the track picker's own call comes right after InitNewRaceEvent has loaded
-- the last Single Stage's settings: only now do the stage (the race's own
-- setting, not just the picker's) and the weather stick. Set at the quick
-- start itself, the last Single Stage's stage was loaded anyway.
local function after_event_init()
    if not (launch_stage and launch_fired and os.time() - launch_at <= 90) then return end
    local pc = controller()
    local lib = StaticFindObject("/Script/acr.Default__AcrGameUtilsFunctionLibrary")
    local ok, err = pcall(function() lib:GetPlayerRaceConfigurationComponent(pc):ServerSetTrack(FName(launch_stage)) end)
    print("[StageTest] launch: race track set " .. (ok and "" or tostring(err)) .. "\n")
    set_weather()
end

-- the service park before the stage: its own state machine's way on to the
-- stage (a pad's A needs the game window in front, which it isn't always)
local SP_TRIGGERS = { "GoToRace", "Race", "StartSession", "ReadyToRace", "Proceed" }
local sp_done = false
local function service_park_page_up()
    for _, w in ipairs(insts("WB_ServiceParkPage_C")) do
        local ok, a = pcall(function() return w:IsActivated() end)
        if ok and a then return true end
    end
    return false
end
local function leave_service_park()
    if sp_done or not launch_fired or os.time() - launch_at > 300 then return end
    if in_car() then
        sp_done = true
        return
    end
    if not service_park_page_up() then return end -- (its state machine passes through others first)
    for _, trig in ipairs(SP_TRIGGERS) do
        if fsm_fire("FSM_ServiceParkClient_C", trig) then return end -- again next time, until in the car
    end
end

if launch_stage then
    for _, path in ipairs({ "/Script/acr.GarageComponent:SelectTrackVariant",
        "/Script/acr.PlayerRaceConfigurationComponent:ServerSetTrack" }) do
        local ok, err = pcall(function()
            RegisterHook(path, function(_, track)
                swap_track(path:match(":(.*)"), track)
                if path:find("SelectTrackVariant") then after_event_init() end
            end)
        end)
        print(string.format("[StageTest] launch: hook %s %s\n", path, ok and "set" or tostring(err)))
    end
    LoopAsync(500, function()
        -- the logos are skipped from 8 s on (the 20 s wait of the rest kept
        -- them on screen; nothing else touches the game that early)
        if os.time() - T0 < 8 then return false end
        if launch_fired then return true end
        ExecuteInGameThread(function()
            if launch_fired then return end
            fsm_fire("FSM_UserSelection_C", "Proceed")
            fsm_fire("FSM_UserSelection_C", "UserSelected")
            if fsm_fire("FSM_MainPCClient_C", "QuickGoToTrack") then
                launch_fired, launch_at = true, os.time()
            end
        end)
        return false
    end)
    LoopAsync(2000, function() -- then, in the service park, on to the stage
        if sp_done or (launch_fired and os.time() - launch_at > 300) then return true end
        if not launch_fired then return false end
        ExecuteInGameThread(function()
            local ok, err = pcall(leave_service_park)
            if not ok then print("[StageTest] launch: service park: " .. tostring(err) .. "\n") end
        end)
        return false
    end)
end
-- F3: what the view points at (a ray from the camera, 300 m): the actor and
-- component hit on the visibility and the camera channel, and where. For
-- questions like "which component gives that tree its collision?"
local function probe()
    local pc = FindFirstOf("PlayerController")
    if not pc or not pc:IsValid() then return print("[StageTest] probe: no player controller\n") end
    local ksl = StaticFindObject("/Script/Engine.Default__KismetSystemLibrary")
    local kml = StaticFindObject("/Script/Engine.Default__KismetMathLibrary")
    local cm = pc.PlayerCameraManager
    local a = cm:GetCameraLocation()
    local f = kml:GetForwardVector(cm:GetCameraRotation())
    local b = { X = a.X + f.X * 30000, Y = a.Y + f.Y * 30000, Z = a.Z + f.Z * 30000 }
    local none = { R = 0, G = 0, B = 0, A = 0 }
    local pawn = pc.Pawn
    if pawn and pawn:IsValid() then
        local l = pawn:K2_GetActorLocation()
        print(string.format("[StageTest] probe car at %.0f %.0f %.0f, camera at %.0f %.0f %.0f\n",
            l.X, l.Y, l.Z, a.X, a.Y, a.Z))
    end
    for ch = 0, 1 do -- TraceTypeQuery1 visibility, 2 camera
        local hit = {}
        local ok = ksl:LineTraceSingle(pc.Pawn, a, b, ch, true, {}, 0, hit, true, none, none, 0.0)
        if ok then
            local act = hit.HitObjectHandle and hit.HitObjectHandle.ReferenceObject:Get()
            local comp = hit.Component and hit.Component:Get()
            print(string.format("[StageTest] probe ch%d: %s | %s | at %.0f %.0f %.0f\n", ch,
                act and act:IsValid() and act:GetFullName() or "?", comp and comp:IsValid() and comp:GetFullName() or "?",
                hit.Location.X, hit.Location.Y, hit.Location.Z))
            -- a visibility hit says nothing about the car: log the physics side
            -- (ECollisionEnabled: 0 none, 1 query only, 2 physics only, 3 both;
            -- the response to the hitting component's own object type and to
            -- PhysicsBody (5) and Vehicle (6): 0 ignore, 1 overlap, 2 block)
            if comp and comp:IsValid() then
                local ok2, txt = pcall(function()
                    return string.format("enabled %s, object type %s, PhysicsBody %s, Vehicle %s, profile %s",
                        tostring(comp:GetCollisionEnabled()), tostring(comp:GetCollisionObjectType()),
                        tostring(comp:GetCollisionResponseToChannel(5)), tostring(comp:GetCollisionResponseToChannel(6)),
                        comp:GetCollisionProfileName():ToString())
                end)
                print("[StageTest] probe ch" .. ch .. " collision: " .. (ok2 and txt or tostring(txt)) .. "\n")
            end
        else
            print(string.format("[StageTest] probe ch%d: nothing\n", ch))
        end
    end
end
-- ../rays.txt ("label x1 y1 z1 x2 y2 z2", Unreal cm), once the player has a
-- pawn: each ray traced (visibility channel), "[StageTest] ray <label>: <component>
-- at <z>" logged, then the file removed. Offline checks of what blocks where
-- (do the trees planted by a generated road have collision?)
local RAYS = here .. "../rays.txt"
local function trace_rays()
    local f = io.open(RAYS, "r")
    if not f then return end
    local lines = {}
    for line in f:lines() do lines[#lines + 1] = line end
    f:close()
    local pc = FindFirstOf("PlayerController")
    if not pc or not pc:IsValid() or not pc.Pawn or not pc.Pawn:IsValid() then return end
    os.remove(RAYS)
    local ksl = StaticFindObject("/Script/Engine.Default__KismetSystemLibrary")
    local none = { R = 0, G = 0, B = 0, A = 0 }
    for _, line in ipairs(lines) do
        local lab, x1, y1, z1, x2, y2, z2 = line:match("(%S+)%s+(%S+)%s+(%S+)%s+(%S+)%s+(%S+)%s+(%S+)%s+(%S+)")
        if lab then
            local hit = {}
            local ok = ksl:LineTraceSingle(pc.Pawn, { X = tonumber(x1), Y = tonumber(y1), Z = tonumber(z1) },
                { X = tonumber(x2), Y = tonumber(y2), Z = tonumber(z2) }, 0, true, {}, 0, hit, true, none, none, 0.0)
            local comp = ok and hit.Component and hit.Component:Get()
            print(string.format("[StageTest] ray %s: %s at %.0f\n", lab,
                ok and (comp and comp:IsValid() and comp:GetFName():ToString() or "?") or "nothing",
                ok and hit.Location.Z or 0))
        end
    end
end
LoopAsync(3000, function()
    ExecuteInGameThread(function()
        local ok, err = pcall(trace_rays)
        if not ok then print("[StageTest] rays: " .. tostring(err) .. "\n") end
    end)
    return false
end)
RegisterKeyBind(Key.F3, function() ExecuteInGameThread(function()
    local ok, err = pcall(probe)
    if not ok then print("[StageTest] probe: " .. tostring(err) .. "\n") end
end) end)
-- F4: every visible mesh component whose bounds the camera's view line
-- (300 m) passes through, nearest first: finds meshes without collision
-- (traces go through them), e.g. a leftover road strip or what shows in a hole
local function probe_bounds()
    local pc = FindFirstOf("PlayerController")
    if not pc or not pc:IsValid() then return end
    local ksl = StaticFindObject("/Script/Engine.Default__KismetSystemLibrary")
    local kml = StaticFindObject("/Script/Engine.Default__KismetMathLibrary")
    local cm = pc.PlayerCameraManager
    local a = cm:GetCameraLocation()
    local f = kml:GetForwardVector(cm:GetCameraRotation())
    local hits = {}
    for _, comp in ipairs(FindAllOf("StaticMeshComponent") or {}) do
        -- (foliage and grass instances: their boxes span whole cells)
        local cls = comp:IsValid() and comp:GetClass():GetFName():ToString() or ""
        if comp:IsValid() and comp:IsVisible() and not cls:find("Instanced") and not cls:find("Grass") then
            local o, e, r = {}, {}, {}
            ksl:GetComponentBounds(comp, o, e, r)
            -- slab test of the ray against the box (cm)
            local t0, t1 = 0, 30000
            for _, ax in ipairs({ "X", "Y", "Z" }) do
                local lo, hi = o[ax] - e[ax], o[ax] + e[ax]
                if math.abs(f[ax]) < 1e-9 then
                    if a[ax] < lo or a[ax] > hi then t0 = 1; t1 = 0 end
                else
                    local u, v = (lo - a[ax]) / f[ax], (hi - a[ax]) / f[ax]
                    if u > v then u, v = v, u end
                    t0, t1 = math.max(t0, u), math.min(t1, v)
                end
            end
            -- skip the huge (sky, backdrop) boxes: their size says nothing
            if t0 <= t1 and (math.max(e.X, e.Y) < 50000 or StageTestBigBoxes) then
                hits[#hits + 1] = { t0, comp, e }
            end
        end
    end
    table.sort(hits, function(x, y) return x[1] < y[1] end)
    print(string.format("[StageTest] bounds from %.0f %.0f %.0f: %d meshes on the view line\n", a.X, a.Y, a.Z, #hits))
    for i = 1, math.min(#hits, 25) do
        local t, comp, e = hits[i][1], hits[i][2], hits[i][3]
        local mesh = comp.StaticMesh
        print(string.format("[StageTest] bounds %5.0f m: %s | %s | box %.0fx%.0fx%.0f m\n", t / 100,
            comp:GetFullName(), mesh and mesh:IsValid() and mesh:GetFullName() or "?", e.X / 50, e.Y / 50, e.Z / 50))
    end
end
StageTestProbeBounds = probe_bounds -- (the tour's step, defined above, calls it after each shot)
-- ../bigboxes.txt present: list the huge boxes too (backdrop, sky, filler)
local bb_ = io.open(here .. "../bigboxes.txt", "r")
StageTestBigBoxes = bb_ ~= nil
if bb_ then bb_:close() end
RegisterKeyBind(Key.F4, function() ExecuteInGameThread(function()
    local ok, err = pcall(probe_bounds)
    if not ok then print("[StageTest] bounds: " .. tostring(err) .. "\n") end
end) end)
print("[StageTest] loaded\n")
