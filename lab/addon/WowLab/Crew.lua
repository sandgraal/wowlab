-- WowLab: the crew book (docs/LAB_PLAN.md §20.1, ADR-0036, ADR-0026).
--
-- Runs in the game client only; the Lab never loads or runs this file (L3).
-- It remembers the players the owner groups with, in the account-wide saved
-- variable WowLabCrewDB (its own schema, 4; the per-character schema does not
-- change), and says so in the owner's own chat frame when a rated or noted
-- player joins the group again. Nothing is sent anywhere: no chat message,
-- whisper or addon message (tests/addon/test_lab_addon.py refuses the calls).
--
-- Off until turned on (ADR-0036 term 2). While `on` is absent or false no
-- roster event is registered, no unit is read and nothing is created; a book
-- that loaded as nil stays nil. Only `/wowlab crew on` creates the book or
-- sets `on`. Every function that reads the client starts with the on test
-- and then the combat test (crewOn, crewBlocked): nothing is read while
-- InCombatLockdown() is true or cannot be asked, and the pass runs again at
-- PLAYER_REGEN_ENABLED.
--
-- Not section code: `/wowlab skip` does not reach this file; its switch is
-- `on`. Like Core.lua's sections, the first pass after entering the world
-- waits FIRST_PASS_DELAY seconds, so `/wowlab crew off` can stop it first.
--
-- Every value read (name, realm, class, level, role, guild, the instance's
-- name, type and id) goes through `secret` before it is used: a secret name
-- or realm skips the member, any other secret value leaves its field as it
-- was, and each skip adds one to `skipped`. Each member is read inside its
-- own pcall, so one bad value cannot end the pass. A name that is nil or the
-- client's UNKNOWNOBJECT text is skipped without counting and tried again on
-- the next pass. Since M20-11 (owner decision, 2026-11-20, ADR-0036's second
-- note of that date) a member's GUID, race, faction and honor level are kept
-- too, each through the same test.
--
-- Schema 2 (§21.2): the larger list, the near-full line, the migration of a
-- schema 1 book that is on, the scoreboard probe (`probe.pvp`), and, from
-- M20-11, the matches: once a battleground or arena reports a winner and the
-- player is out of combat, the scoreboard is read once (recordMatch), each
-- row copied as plain values (scoreRows), and one `matches` entry written,
-- after the `matched` marker, so a repeated event or a /reload counts it once.
-- Every scoreboard call is made through pcall, after a test that it exists.
--
-- Schema 3 (M21-12): the book's region, once (`region`, the text
-- GetCurrentRegionName() gives), and each kept player's name as the game
-- gives it for their GUID (`resolved_name`, `resolved_realm`,
-- `resolved_eighth`, `resolved_at`, from GetPlayerInfoByGUID). On Forever the
-- name is "<First> <Second>"; the realm was empty for the player checked on
-- 2026-11-23 (retail leaves it empty for your own realm, [verify]); the
-- eighth value was 22 for a level-22 character, so it is probably the level
-- ([verify]). Both are read at the end of a roster pass and of the
-- scoreboard pass, out of combat only (resolveNames, which says the order and
-- the limits). A GUID the client does not name now gives nothing: nothing is
-- stored but the time of the ask (`resolve_tried_at`), which sends it to the
-- back of the queue.
--
-- Schema 4 (M22-12, ADR-0040 (3)): chat the client hands to addons, each
-- kind behind its own switch in `reads`, every one off until the owner turns
-- it on (`/wowlab crew whispers on`, `invites on`, `trade on`), and only
-- while the book is on: whispers in and out (`whispers`), group invites
-- (`invites`) and Trade-channel lines that name an item link (`trades`).
-- Each event's values reach only the pinned handlers, which hand them to the
-- keepers; there every value goes through `secret` first and is skipped
-- (counted in `skipped`) when the client calls it secret, so a secret value
-- is never compared or stored. Nothing is read in combat: the handlers start
-- with the on and combat tests, so a line that arrives in combat is not
-- kept. The combat switch (`reads.combat`) is kept and shown, and reads
-- nothing yet: which reads are safe in combat is [verify]. The chat events
-- are [verify] on Forever.
--
-- API status: every client API used is listed in lab/addon/README.md; all of
-- them are [verify] for this file until the owner's in-game checks (M19-07,
-- and M20-06 for the scoreboard).

local _, ns = ...

-- The book's own version number (§20.1, §21.2; 3 since M21-12, 4 since
-- M22-12). A book of schema 1, 2 or 3 that is on is migrated (crewMigrate);
-- a book of any other
-- schema (a newer WowLab, a restored snapshot) is left wholly alone: crewOn,
-- crewLoaded and the slash handler's first lines test it.
local CREW_SCHEMA = 4
-- The drop order (§20.1 "Limits", §21.2): at most MAX_PLAYERS players. When
-- the book is full, the unrated, un-noted player with the oldest `last` is
-- dropped first (makeRoom); a rated or noted player is never dropped, and
-- when every kept player is rated or noted, new members and new ratings are
-- refused and the owner is told once per session.
local MAX_PLAYERS = 20000
-- At most MAX_MATCHES matches (§21.2), the oldest dropped first (recordMatch).
local MAX_MATCHES = 500
-- At most MAX_ROWS scoreboard rows are read (40 a side is the largest
-- battleground).
local MAX_ROWS = 80
-- The near-full line (§21.1): when either list holds NEAR_FULL_PERCENT of
-- its limit, at most once in NEAR_FULL_SECONDS (seven days), by `warned`.
local NEAR_FULL_PERCENT = 90
local NEAR_FULL_SECONDS = 604800
-- The note rule (§20.1 "Limits"): control characters and | are removed byte
-- by byte (multi-byte text is left alone), spaces are trimmed, and what is
-- left may be at most NOTE_MAX_BYTES bytes. A longer note is refused, never
-- cut (cleanNote, noteFits). 2,000 since M20-14 (owner decision, 2026-11-20;
-- it was 200).
local NOTE_MAX_BYTES = 2000
-- The tooltip line (M20-14) shows at most TIP_NOTE_CHARS characters of a note,
-- cut before a character's first byte (noteStart), never inside one. Only the
-- line is cut; the stored note is not.
local TIP_NOTE_CHARS = 60
-- M22-04: the records wowlab writes for the tooltip's record line, in the
-- account-wide saved variable WowLabDeskDB (its own schema, DESK_SCHEMA).
-- The game loads the table at login or /reload; nothing here writes it, so
-- the game is believed to save it back as it loaded it ([verify]: send, log
-- in, log out, and the table is unchanged). The line's parts are joined by
-- TIP_SEP (" · ") and the fight count ends in TIP_TIMES ("×"), both written
-- as UTF-8 escapes. A day wowlab wrote is shown only in its own form,
-- DESK_DAY (YYYY-MM-DD).
local DESK_SCHEMA = 1
local TIP_SEP = " \194\183 "
local TIP_TIMES = "\195\151"
local DESK_DAY = "^%d%d%d%d%-%d%d%-%d%d$"
-- The debounce the sections use, and the first pass's wait (Core.lua).
local DEBOUNCE = 2
local FIRST_PASS_DELAY = 15
-- The unit tokens walked: raid1 to raid40 in a raid, party1 to party4 in a party.
local MAX_RAID = 40
local MAX_PARTY = 4
-- M21-12: at most MAX_RESOLVES GUIDs met before this session and never named
-- are asked in one pass, and at most MAX_RESOLVES that gave no name in an
-- earlier session in one login or /reload (resolveNames), so a full book is
-- asked a little at a time. Players met this session are not limited.
local MAX_RESOLVES = 100
-- M21-12 fix round 1: a GUID that gave no name is asked once more in the
-- same session, at a pass at least RETRY_SECONDS later. The client has no
-- event for a late answer (the 71037 event list), so asking again is the
-- only way to collect one.
local RETRY_SECONDS = 5
-- M22-12 (schema 4): the chat the client hands to addons, each kind behind
-- its own switch in `reads` (whispers, invites, trade; and combat, which
-- reads nothing yet), every switch off until the owner turns it on, and only
-- while the book is on. Each kind is a list with a limit, the oldest dropped
-- first: at most MAX_WHISPERS whispers (in and out), MAX_INVITES group
-- invites and MAX_TRADES Trade-channel lines. Chat text is other players'
-- text: control characters, |, the bidirectional embeddings and isolates are
-- removed, spaces trimmed, and what is left cut to CHAT_MAX_BYTES bytes
-- before a character's first byte (chatText); a name to KEY_MAX_BYTES. A
-- Trade-channel line is kept only when it names an item link; each link is
-- kept as its item number and name (at most TRADE_MAX_ITEMS a line), and in
-- the text as `[name]`. The same line from the same player again within
-- the last TRADE_SAME_LOOK lines raises its `times` and moves its `at`.
local MAX_WHISPERS = 1000
local MAX_INVITES = 200
local MAX_TRADES = 1000
local CHAT_MAX_BYTES = 255
local KEY_MAX_BYTES = 128
local TRADE_MAX_ITEMS = 8
local TRADE_SAME_LOOK = 50
-- At most this many bytes of an event's text are looked at (a chat line the
-- server sends is far shorter; this bounds the work on anything else).
local CHAT_HEAD_BYTES = 4096
-- The Trade channel's number in the game's channel table (`ChatChannels`
-- row 2, "Trade - %s", at 1.60.1.71037: docs/DATA_SOURCES.md, 2026-11-30);
-- that CHAT_MSG_CHANNEL's `zoneChannelID` is that number on Forever is
-- [verify]. Only when
-- an event gives no number is a channel whose base name starts with "Trade"
-- taken for it (English clients only; a channel a player made gives 0).
local TRADE_CHANNEL_ID = 2

-- The sentence of ADR-0036 term 2 (§20.5), printed when the book is turned on.
-- Changed for M19-10's domain review: battleground and arena teams count
-- (owner decision, 2026-11-19), and the backup "probably" holds it ([verify]).
-- Changed for M20-11: both teams, and what the game shows of each player.
local TERMS = "The crew book keeps, for each player in your party or raid and on either team in a "
    .. "battleground or arena, what the game shows of them: name, realm, guild, class, race, faction, spec, "
    .. "level, role, honor level and the game's ID for the character, when you first and last grouped, "
    .. "how many times and in which instance, how many matches with and against you and how they ended, "
    .. "their scoreboard line from the latest match, the teams of each match, and your own rating and note. "
    .. "It keeps them in WowLab.lua (and probably the game's backup of it, WowLab.lua.bak) in this game account's "
    .. "SavedVariables folder, in wowlab's snapshots of it, and in wowlab's own crew database on this computer, "
    .. "which keeps them after the game's list drops them. While the book is on, that database also "
    .. "keeps what the Spy addon saved for your characters: each player Spy saw, when and where, its "
    .. "kill-on-sight list, its counts and its list of fights. "
    .. "With its chat switches on in game, each off until you turn it on (/wowlab crew whispers on, "
    .. "invites on, trade on), it also keeps the whispers you get and send, the group invites you "
    .. "get and the Trade-channel lines that link an item, each with the time, the other player's "
    .. "name and the game's ID for the character, and what was said. "
    .. "WowLab and wowlab send nothing; an app that backs up SavedVariables (the CurseForge "
    .. "app's addon sync, if it is on) copies this file with the rest. "
    .. "The book knows names, not people: a player who renames or moves realm appears as a new entry, "
    .. "and someone else may later take a name you rated."
local KEPT = "Kept at the next /reload or logout; a crash loses it."

-- Session state, never saved.
local pending = false -- a debounced pass is waiting
local armed = false -- the roster events are registered
local firstScheduled = false -- the first pass after entering the world is on its timer
local firstDone = false -- ... and has run
local greeted = false -- the login line was printed
local fullSaid = false -- "the book is full" was printed
local rosterAbsent = nil -- why the roster event could not be registered
local tipHooked = false -- the tooltip hook was tried (once per session)
local tipAbsent = nil -- why no tooltip line can be shown
-- The keys of the match being written (recordMatch): makeRoom never drops one.
local roomKeep = nil
-- The instance of the current pass (readWhere): open world true or false,
-- or nil when it could not be read; the name and id when in an instance.
local passOpenWorld = nil
local passWhere = nil
local passWhereId = nil
-- The scoreboard probe (§21.2): inside a battleground or arena since the last
-- pass outside one; the second snapshot taken; a score request made; and the
-- two candidate events counted since entry.
local pvpEntered = false
local pvpWinnerRead = false
local pvpRequested = false
local pvpReasked = false -- the data asked for once more after the winner (recordMatch)
local pvpScoreEvents = 0
local pvpCompleteEvents = 0
-- M21-12: the GUIDs asked for a name in this session (to the time() of the
-- first ask, 0 without a clock), those asked the second time, those met this
-- session (a group member or a scoreboard row), how many asks in all, and how
-- many of players that gave no name in an earlier session.
local resolveTried = {}
local resolveRetried = {}
local resolveSeen = {}
local resolveAsked = 0
local backlogAsked = 0
-- M22-12: the chat events are registered (once per session, while the book
-- is on and a chat switch is on).
local whispersArmed = false
local invitesArmed = false
local tradeArmed = false
-- Why a chat switch that is on cannot keep anything, or nil.
local chatAbsent = nil

local function crewOn()
    return type(WowLabCrewDB) == "table" and WowLabCrewDB.schema == CREW_SCHEMA
        and WowLabCrewDB.on == true
end

local function crewBlocked()
    if type(InCombatLockdown) ~= "function" then
        return true
    end
    local ok, locked = pcall(InCombatLockdown)
    if not ok or locked then
        return true
    end
    return false
end

local function secret(value)
    if type(issecretvalue) ~= "function" then
        return false
    end
    local ok, hidden = pcall(issecretvalue, value)
    return not ok or hidden == true
end

local function say(text)
    print("|cff33ff99WowLab|r: " .. text)
end

-- The migration (§21.2), pinned whole: a schema 1 book gains an empty
-- `matches` (schema 2's one change), and a schema 1 or 2 book the new number
-- (M21-12: schema 3 adds only fields that are left out until read; M22-12:
-- so does schema 4, and a schema 3 book gains only the number), and
-- nothing else. Called only for a book that is on (crewLoaded) or is being
-- turned on (the slash handler's head). A book that is off keeps its schema;
-- any other schema is left alone.
local function crewMigrate()
    if type(WowLabCrewDB) ~= "table" then
        return
    end
    if WowLabCrewDB.schema ~= 1 and WowLabCrewDB.schema ~= 2 and WowLabCrewDB.schema ~= 3 then
        return
    end
    if WowLabCrewDB.schema == 1 then
        WowLabCrewDB.matches = {}
    end
    WowLabCrewDB.schema = CREW_SCHEMA
end

-- The probe's helpers (§21.2), pinned whole. True only in an instance whose
-- type is `pvp` (a battleground) or `arena`.
local function pvpInstance()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if type(GetInstanceInfo) ~= "function" then
        return false
    end
    local _, kind = GetInstanceInfo()
    if secret(kind) then
        return false
    end
    return kind == "pvp" or kind == "arena"
end

-- True once the client reports a winner for the match.
local function pvpWon()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if type(GetBattlefieldWinner) ~= "function" then
        return false
    end
    local ok, winner = pcall(GetBattlefieldWinner)
    if ok and not secret(winner) then
        return winner ~= nil
    end
    return false
end

-- One probe run: whether each candidate call exists; the first row's field
-- names and their type names (the table form) or the type at each position
-- (the several-values form); the row count and whether a request was made;
-- the two event counts; the first row's side, the player's own and the
-- winner as whole numbers; and three yes-or-no answers about the first
-- row's name. No name, GUID or other value is kept: each value of the row is
-- handed to `type` only, and its GUID field is never indexed.
local function pvpSnapshot()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    local snap = { calls = {}, positions = {}, fields = {} }
    snap.calls.GetScoreInfo = type(C_PvP) == "table" and type(C_PvP.GetScoreInfo) == "function"
    snap.calls.GetNumBattlefieldScores = type(GetNumBattlefieldScores) == "function"
    snap.calls.GetBattlefieldScore = type(GetBattlefieldScore) == "function"
    snap.calls.RequestBattlefieldScoreData = type(RequestBattlefieldScoreData) == "function"
    snap.calls.GetBattlefieldWinner = type(GetBattlefieldWinner) == "function"
    snap.calls.GetBattlefieldArenaFaction = type(GetBattlefieldArenaFaction) == "function"
    snap.calls.IsActiveBattlefieldArena = type(IsActiveBattlefieldArena) == "function"
    snap.requested = pvpRequested == true
    snap.score_events = ns.Number(pvpScoreEvents)
    snap.complete_events = ns.Number(pvpCompleteEvents)
    if snap.calls.GetNumBattlefieldScores then
        local okRows, rows = pcall(GetNumBattlefieldScores)
        if okRows and not secret(rows) and type(rows) == "number" then
            snap.rows = ns.Number(rows)
        end
    end
    local read = false
    local name = nil
    local side = nil
    if snap.calls.GetScoreInfo then
        local okRow, row = pcall(C_PvP.GetScoreInfo, 1)
        if okRow and not secret(row) and type(row) == "table" then
            for field, value in pairs(row) do
                if not secret(field) and type(field) == "string" then
                    snap.fields[field] = type(value)
                end
            end
            read = true
            name = row.name
            side = row.faction
        end
    end
    if snap.calls.GetBattlefieldScore then
        local okScore, packed = pcall(function()
            return ns.Pack(GetBattlefieldScore(1))
        end)
        if okScore and type(packed) == "table" then
            for i = 1, ns.Number(packed.n) or 0 do
                snap.positions[i] = type(packed[i])
            end
            -- M21-11: only a row the wrapper found. At 71037 the 12.0.1
            -- deprecation wrapper answers for a row C_PvP.GetScoreInfo does
            -- not have, with a nil name and side 0, so the sixth value is a
            -- side only when the first is not nil (type only, never compared).
            if not read and type(packed[1]) ~= "nil" then
                name = packed[1]
                side = packed[6]
            end
        end
    end
    snap.name_string = type(name) == "string"
    snap.name_secret = secret(name)
    snap.name_dash = type(name) == "string" and not secret(name) and string.find(name, "-", 1, true) ~= nil
    if not secret(side) and type(side) == "number" then
        snap.first_side = ns.Number(side)
    end
    if snap.calls.GetBattlefieldArenaFaction then
        local okMine, mine = pcall(GetBattlefieldArenaFaction)
        if okMine and not secret(mine) and type(mine) == "number" then
            snap.own_side = ns.Number(mine)
        end
    end
    if snap.calls.GetBattlefieldWinner then
        local okWinner, winner = pcall(GetBattlefieldWinner)
        if okWinner and not secret(winner) and type(winner) == "number" then
            snap.winner = ns.Number(winner)
        end
    end
    if snap.calls.RequestBattlefieldScoreData and not pvpRequested then
        pvpRequested = pcall(RequestBattlefieldScoreData) == true
    end
    return snap
end

-- A field as it is printed: the bidirectional embeddings and isolates
-- (U+202A to U+202E, U+2066 to U+2069, as UTF-8 bytes) and line breaks
-- removed, and | doubled, at the moment it is printed, whatever was done when
-- it was stored (a record can also come from a desk edit, a restored snapshot
-- or a merge). So a stored note cannot reorder or split the line.
local function shown(text)
    if type(text) ~= "string" then
        return ""
    end
    local embeds = string.gsub(text, "\226\128[\170-\174]", "")
    local isolates = string.gsub(embeds, "\226\129[\166-\169]", "")
    local flat = string.gsub(isolates, "[\r\n]", "")
    local safe = string.gsub(flat, "|", "||")
    return safe
end

-- The note rule, as stored in game: control characters and | removed (byte
-- by byte: %c is the bytes 0 to 31 and 127, so multi-byte text is left
-- alone), then spaces trimmed.
local function cleanNote(text)
    if type(text) ~= "string" then
        return ""
    end
    local removed = string.gsub(text, "[%c|]", "")
    local trimmed = string.match(removed, "^%s*(.-)%s*$")
    return trimmed or ""
end

-- The note rule's limit, measured in bytes after cleanNote.
local function noteFits(note)
    return #note <= NOTE_MAX_BYTES
end

local function plural(count, one, many)
    if count == 1 then
        return "1 " .. one
    end
    return count .. " " .. many
end

-- A stamp `date` can print: a number of seconds after 1970 and before 2100.
local function printable(stamp)
    if type(stamp) ~= "number" then
        return false
    end
    if stamp > 0 and stamp < 4102444800 then
        return true
    end
    return false
end

-- How many players the book keeps.
local function countPlayers()
    local kept = 0
    for _ in pairs(WowLabCrewDB.players) do
        kept = kept + 1
    end
    return kept
end

-- Both tables can be walked (a desk edit could have left something else).
local function bookIntact()
    local kept = 0
    for _ in pairs(WowLabCrewDB.players) do
        kept = kept + 1
    end
    for _ in pairs(WowLabCrewDB.current) do
        kept = kept + 1
    end
    return kept >= 0
end

local function addSkipped()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    WowLabCrewDB.skipped = (ns.Number(WowLabCrewDB.skipped) or 0) + 1
end

-- M21-11: a read of a member the game named with no second part (no second
-- name on Forever, no realm elsewhere) while no home realm was found is
-- skipped, and counted here, one per read (each roster pass), never reset
-- while the book lasts, so the owner's check can see whether it happens
-- [verify].
local function addNoSecond()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    WowLabCrewDB.no_second = (ns.Number(WowLabCrewDB.no_second) or 0) + 1
end

-- Why the book cannot record at all, or nil.
local function featureMissing()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if rosterAbsent ~= nil then
        return rosterAbsent
    end
    if type(UnitName) ~= "function" then
        return "the client has no UnitName function, so no one is recorded"
    end
    if type(UnitIsUnit) ~= "function" then
        return "the client has no UnitIsUnit function, so no one is recorded"
    end
    if type(IsInGroup) ~= "function" or type(IsInRaid) ~= "function" then
        return "the client has no IsInGroup or IsInRaid function, so no one is recorded"
    end
    return nil
end

-- The owner's home realm, the realm part of a same-realm player's key
-- (M20-17), or nil; and true when the source gave a value the client calls
-- secret. GetNormalizedRealmName() only, kept with every space and hyphen
-- removed, the way the client is believed to normalize a realm name
-- ([verify], not yet confirmed). M21-11: the second return of
-- UnitFullName("player") is no longer taken when that gives none. On a
-- client whose realm calls give no realm (Forever: the owner's runs on
-- 71037, 2026-11-20) that slot holds the character's second name, not a
-- realm (UnitName("target") gave "Tay", "Soulrend" on 2026-11-23), and it
-- would have keyed another player with the owner's second name; [verify]
-- with /dump UnitFullName("player") and /dump GetNormalizedRealmName().
-- Read when a key needs it; kept for the session once found, never while
-- the source gave none.
local homeFound = nil
local function homeRealm()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if homeFound ~= nil then
        return homeFound, false
    end
    local hidden = false
    if type(GetNormalizedRealmName) == "function" then
        local normalized = GetNormalizedRealmName()
        if secret(normalized) then
            hidden = true
        end
        if not secret(normalized) and type(normalized) == "string" then
            local bare = string.gsub(normalized, "[%s%-]", "")
            if bare ~= "" then
                homeFound = bare
                return homeFound, false
            end
        end
    end
    return nil, hidden
end

-- Why a field is never filled, or nil.
local function fieldsMissing()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    local missing = ""
    -- M21-11: said only when a member was skipped that way (addNoSecond).
    local noSecond = ns.Number(WowLabCrewDB.no_second) or 0
    if noSecond > 0 then
        missing = missing
            .. " "
            .. noSecond
            .. " reads of a group member came back with no second name or realm and were skipped,"
            .. " since the book was started (not yet confirmed)."
    end
    if type(UnitClass) ~= "function" then
        missing = missing .. " No class: the client has no UnitClass function."
    end
    if type(UnitLevel) ~= "function" then
        missing = missing .. " No level: the client has no UnitLevel function."
    end
    if type(UnitGroupRolesAssigned) ~= "function" then
        missing = missing .. " No role: the client has no UnitGroupRolesAssigned function."
    end
    if type(GetGuildInfo) ~= "function" then
        missing = missing .. " No guild: the client has no GetGuildInfo function."
    end
    if type(GetInstanceInfo) ~= "function" then
        missing = missing .. " No instance: the client has no GetInstanceInfo function."
    end
    if type(time) ~= "function" then
        missing = missing .. " No dates: the client has no time function."
    end
    if type(UnitIsPlayer) ~= "function" then
        missing = missing .. " Your target cannot be rated: the client has no UnitIsPlayer function."
    end
    if type(GetPlayerInfoByGUID) ~= "function" then
        missing = missing .. " No names by character id: the client has no GetPlayerInfoByGUID function."
    end
    if type(GetCurrentRegionName) ~= "function" then
        missing = missing .. " No region: the client has no GetCurrentRegionName function."
    end
    if type(issecretvalue) ~= "function" then
        missing = missing .. " Values are not tested for secrets: the client has no issecretvalue function."
    end
    if tipAbsent ~= nil then
        missing = missing .. tipAbsent
    end
    if missing == "" then
        return nil
    end
    return missing
end

-- The drop order (§20.1 "Limits"). Returns true when a new player may be
-- added: the book holds fewer than MAX_PLAYERS, or the unrated, un-noted
-- player with the oldest `last` (or, for a player met only on a scoreboard,
-- `pvp_last`) was just dropped. A rated or noted player is never dropped, nor
-- one in the match being written (roomKeep); when there is no one to drop it
-- returns false and says so once per session. Each call walks the book once.
-- Proven only by reading this code: no in-game check can fill 20,000 entries.
local function makeRoom()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    local kept = 0
    local oldest
    local oldestLast = 0
    for key, entry in pairs(WowLabCrewDB.players) do
        kept = kept + 1
        local held = type(roomKeep) == "table" and roomKeep[key] == true
        if type(entry) == "table" and entry.rating == nil and entry.note == nil and not held then
            local last = ns.Number(entry.last) or ns.Number(entry.pvp_last) or 0
            if oldest == nil or last < oldestLast then
                oldest = key
                oldestLast = last
            end
        end
    end
    if kept < MAX_PLAYERS then
        return true
    end
    if oldest == nil then
        if not fullSaid then
            fullSaid = true
            say(
                "the crew book is full: all "
                    .. MAX_PLAYERS
                    .. " players in it are rated or noted, so no new player or rating is added."
            )
        end
        return false
    end
    local players = WowLabCrewDB.players
    local current = WowLabCrewDB.current
    players[oldest] = nil
    current[oldest] = nil
    return true
end

-- The kept entry for `key`, added with no group counted when there is room;
-- nil when the book is full of rated and noted players.
local function admit(key)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    local players = WowLabCrewDB.players
    if players[key] == nil and makeRoom() then
        players[key] = { met = 0 }
    end
    return players[key]
end

-- The warning line for one kept player, as the book holds them now.
local function lineFor(label)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    local entry = WowLabCrewDB.players[label]
    if type(entry) ~= "table" then
        return "a player named " .. shown(label) .. " is no longer in the crew book."
    end
    local text = "a player named " .. shown(label)
    if type(entry.guild) == "string" and entry.guild ~= "" then
        text = text .. " (last seen in <" .. shown(entry.guild) .. ">)"
    end
    if entry.rating == "good" then
        text = text .. ", whom you rated good"
    elseif entry.rating == "bad" then
        text = text .. ", whom you rated bad"
    end
    local met = ns.Number(entry.met) or 0
    local last = ns.Number(entry.last)
    if met > 0 and type(date) == "function" and printable(last) then
        text = text .. ". Grouped " .. plural(met, "time", "times") .. ", the last on " .. date("%Y-%m-%d", last) .. "."
    elseif met > 0 then
        text = text .. ". Grouped " .. plural(met, "time", "times") .. "."
    else
        text = text .. ". Not grouped with before."
    end
    if type(entry.note) == "string" and entry.note ~= "" then
        text = text .. " Your note: " .. shown(entry.note)
    end
    return text .. " (The book knows names, not people.)"
end

-- The start of a note for the tooltip line: at most TIP_NOTE_CHARS
-- characters, cut before the first byte of the next character (a byte below
-- 128 or from 192 up starts one), so no character is split. Only the line is
-- cut; the stored note is never shortened.
local function noteStart(note)
    if type(note) ~= "string" then
        return ""
    end
    local size = #note
    local cut = size
    local chars = 0
    for i = 1, size do
        local byte = string.byte(note, i)
        if byte < 128 or byte >= 192 then
            chars = chars + 1
            if chars > TIP_NOTE_CHARS then
                cut = i - 1
                break
            end
        end
    end
    if cut < size then
        return string.sub(note, 1, cut) .. "..."
    end
    return string.sub(note, 1, size)
end

-- The tooltip line for one kept player (M20-14): the rating, the matches with
-- and against you, and the start of the note, in the warning's words; nil
-- when the book holds none of the three. One lookup, no walk of the book.
local function tipText(key)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    local entry = WowLabCrewDB.players[key]
    if type(entry) ~= "table" then
        return nil
    end
    local text = ""
    if entry.rating == "good" then
        text = text .. " You rated good."
    elseif entry.rating == "bad" then
        text = text .. " You rated bad."
    end
    local allied = ns.Number(entry.allied) or 0
    local faced = ns.Number(entry.faced) or 0
    if allied > 0 or faced > 0 then
        -- The owner's wording (2026-11-21).
        text = text .. " Battlegrounds: " .. allied .. " with you, " .. faced .. " against."
    end
    if type(entry.note) == "string" and entry.note ~= "" then
        text = text .. " Your note: " .. shown(noteStart(entry.note))
    end
    if text == "" then
        return nil
    end
    return "Crew book:" .. text
end

-- A count from a saved table (the book's or wowlab's): a whole number from 0
-- to below a billion; anything else (another type, NaN, a negative or a
-- larger number) counts as 0.
local function wholeCount(value)
    if type(value) ~= "number" or value ~= value or value < 0 or value >= 1000000000 then
        return 0
    end
    return value - value % 1
end

-- The players table wowlab wrote (M22-04), when the game loaded one of the
-- schema this file reads; nil otherwise, and while the book is off or in
-- combat.
local function deskPlayers()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if type(WowLabDeskDB) ~= "table" or WowLabDeskDB.schema ~= DESK_SCHEMA then
        return nil
    end
    if type(WowLabDeskDB.players) ~= "table" then
        return nil
    end
    return WowLabDeskDB.players
end

-- The day wowlab wrote the table, when it is in DESK_DAY's form; nil
-- otherwise (so nothing else from the file reaches the line).
local function deskDay()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if deskPlayers() == nil or type(WowLabDeskDB.day) ~= "string" then
        return nil
    end
    if string.find(WowLabDeskDB.day, DESK_DAY) == nil then
        return nil
    end
    return WowLabDeskDB.day
end

-- The record line (M22-04): how often you fought the player, the killing
-- blows each way (yours first), the matches your side won against theirs,
-- and the Nemesis, Rival team and kill-on-sight marks; nil when there is
-- none of them. Two sources, one lookup each. The book's own counters of
-- matches against the player, live. And the row wowlab wrote, which holds
-- the record as wowlab added it up (the open-world fights from combat logs,
-- the matches its database kept) and the book's counters as they were when
-- it wrote them (`book_faced`, `book_won`), so only the matches recorded
-- since are added: the difference, or the whole counter when it is lower
-- (the book dropped the player and started again), as wowlab adds them up.
-- The marks are wowlab's (their rules live there), and the line ends with
-- the day it wrote them. Every value comes from a saved table, none from the
-- client.
local function recordText(key)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    local kept = WowLabCrewDB.players[key]
    local row = nil
    local desk = deskPlayers()
    if desk ~= nil and type(desk[key]) == "table" then
        row = desk[key]
    end
    local faced = 0
    local won = 0
    if type(kept) == "table" then
        faced = wholeCount(kept.faced)
        won = wholeCount(kept.faced_won)
    end
    local fights = 0
    local kills = 0
    local deaths = 0
    local matches = 0
    local wins = 0
    if row ~= nil then
        local sentFaced = wholeCount(row.book_faced)
        local sentWon = wholeCount(row.book_won)
        if faced >= sentFaced then
            faced = faced - sentFaced
        end
        if won >= sentWon then
            won = won - sentWon
        end
        fights = wholeCount(row.fights)
        kills = wholeCount(row.kills)
        deaths = wholeCount(row.deaths)
        matches = wholeCount(row.matches)
        wins = wholeCount(row.won)
    end
    if won > faced then
        won = faced
    end
    fights = fights + faced
    matches = matches + faced
    wins = wins + won
    local text = ""
    local sep = ""
    if fights > 0 then
        text = text .. "Fought " .. fights .. TIP_TIMES
        sep = TIP_SEP
    end
    if kills > 0 or deaths > 0 then
        text = text .. sep .. "your kills " .. kills .. ", theirs " .. deaths
        sep = TIP_SEP
    end
    if matches > 0 then
        text = text .. sep .. "matches won " .. wins .. " of " .. matches
        sep = TIP_SEP
    end
    if row ~= nil and row.nemesis == true then
        text = text .. sep .. "Nemesis"
        sep = TIP_SEP
    end
    if row ~= nil and row.rival == true then
        text = text .. sep .. "Rival team"
        sep = TIP_SEP
    end
    if row ~= nil and row.kos == true then
        text = text .. sep .. "on a Spy KOS list"
    end
    if text == "" then
        return nil
    end
    local day = deskDay()
    if row ~= nil and day ~= nil then
        text = text .. " (wowlab, " .. shown(day) .. ")"
    end
    return text
end

-- The key of the player under the mouse, built as the roster pass builds a
-- member's (name-realm, a missing realm being the owner's own); nil for
-- anything else, and when the name or realm is a secret value.
local function hoverKey()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if type(UnitIsPlayer) ~= "function" or type(UnitName) ~= "function" then
        return nil
    end
    local isPlayer = UnitIsPlayer("mouseover")
    local name, realm = UnitName("mouseover")
    if secret(isPlayer) or secret(name) or secret(realm) then
        return nil
    end
    if
        not secret(isPlayer)
        and isPlayer
        and not secret(name)
        and not secret(realm)
        and type(name) == "string"
        and name ~= ""
        and name ~= UNKNOWNOBJECT
    then
        if type(realm) == "string" and realm ~= "" then
            local key = name .. "-" .. realm
            return key
        else
            local home = homeRealm()
            if type(home) == "string" then
                local key = name .. "-" .. home
                return key
            end
        end
    end
    return nil
end

-- Adds the lines to the game's tooltip: the book's line when the book holds
-- the player, then the record line (M22-04) when there is a record.
local function tipShow()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    local key = hoverKey()
    if type(key) ~= "string" then
        return
    end
    local text = tipText(key)
    if type(text) == "string" then
        GameTooltip:AddLine(text, 1, 0.82, 0, true)
    end
    local record = recordText(key)
    if type(record) == "string" then
        GameTooltip:AddLine(record, 1, 0.82, 0, true)
    end
end

-- The tooltip hook (M20-14). Installed only while the book is on (hookTooltip);
-- once installed it stays for the session, so it starts with the on and combat
-- tests: with the book off or in combat it does nothing. Only the game's own
-- tooltip gets the line, and the work runs inside pcall, so an error cannot
-- break the tooltip. [verify] on the Forever client: the hook call, that the
-- tooltip's unit is "mouseover", that adding a line taints nothing, and
-- whether a name is a secret value in an instance.
local function onTooltip(tooltip)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if tooltip ~= GameTooltip then
        return
    end
    pcall(tipShow)
end

-- Installs the tooltip hook, once per session, only while the book is on and
-- out of combat, the modern way (TooltipDataProcessor), tested for first. A
-- client without it gets no tooltip line, and `/wowlab crew` says why.
local function hookTooltip()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if tipHooked then
        return
    end
    tipHooked = true
    if type(TooltipDataProcessor) ~= "table" or type(TooltipDataProcessor.AddTooltipPostCall) ~= "function" then
        tipAbsent = " No tooltip line: the client has no TooltipDataProcessor.AddTooltipPostCall function."
        return
    end
    if type(Enum) ~= "table" or type(Enum.TooltipDataType) ~= "table" then
        tipAbsent = " No tooltip line: the client has no Enum.TooltipDataType table."
        return
    end
    local unitType = Enum.TooltipDataType.Unit
    if secret(unitType) then
        tipAbsent = " No tooltip line: the client did not say which tooltips show a unit."
        return
    end
    if not secret(unitType) and type(unitType) ~= "number" then
        tipAbsent = " No tooltip line: the client did not say which tooltips show a unit."
        return
    end
    if not pcall(TooltipDataProcessor.AddTooltipPostCall, unitType, onTooltip) then
        tipAbsent = " No tooltip line: the client refused the tooltip hook."
    end
end

-- The instance the owner is in now, for this pass.
local function readWhere()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    passOpenWorld = nil
    passWhere = nil
    passWhereId = nil
    if type(GetInstanceInfo) ~= "function" then
        return
    end
    local where, kind, _, _, _, _, _, whereId = GetInstanceInfo()
    if secret(where) or secret(kind) or secret(whereId) then
        addSkipped()
        return
    end
    if kind == "none" then
        passOpenWorld = true
    elseif type(kind) == "string" then
        passOpenWorld = false
        if type(where) == "string" then
            passWhere = string.gsub(where, "|", "")
        end
        passWhereId = ns.Number(whereId)
    end
end

-- Reads one group member into the book. `unit` is "raidN" or "partyN".
local function readMember(unit)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    local me = UnitIsUnit(unit, "player")
    if secret(me) then
        addSkipped()
        return
    end
    if not secret(me) and me then
        return
    end
    local name, realm = UnitName(unit)
    if secret(name) or secret(realm) then
        addSkipped()
        return
    end
    local current = WowLabCrewDB.current
    local entry
    local counted = false
    local label
    if
        not secret(name)
        and not secret(realm)
        and type(name) == "string"
        and name ~= ""
        and name ~= UNKNOWNOBJECT
    then
        if type(realm) == "string" and realm ~= "" then
            local key = name .. "-" .. realm
            entry = admit(key)
            counted = current[key] == true
            if entry ~= nil then
                current[key] = true
            end
            label = key
        else
            -- A nil or empty realm is the owner's own realm (homeRealm).
            local home, hidden = homeRealm()
            if home == nil and hidden then
                addSkipped()
                return
            end
            -- M21-11: with no home realm the member is skipped, and counted.
            if home == nil then
                addNoSecond()
            end
            if type(home) == "string" then
                local key = name .. "-" .. home
                entry = admit(key)
                counted = current[key] == true
                if entry ~= nil then
                    current[key] = true
                end
                label = key
            end
        end
    end
    if type(entry) ~= "table" then
        return
    end
    local now = nil
    if type(time) == "function" then
        now = ns.Number(time())
    end
    if not counted then
        -- First counted in this group: warn about a rated or noted player,
        -- with the groups and the date as they were before this one.
        if entry.rating ~= nil or entry.note ~= nil then
            say(lineFor(label))
        end
        entry.met = (ns.Number(entry.met) or 0) + 1
        entry.first = ns.Number(entry.first) or now
        if passOpenWorld == true then
            entry.where = nil
            entry.where_id = nil
        end
    end
    if passOpenWorld == false then
        entry.where = ns.String(passWhere)
        entry.where_id = ns.Number(passWhereId)
    end
    entry.last = now or ns.Number(entry.last)
    if type(UnitClass) == "function" then
        local _, classFile = UnitClass(unit)
        if secret(classFile) then
            addSkipped()
        end
        if not secret(classFile) and type(classFile) == "string" and classFile ~= "" then
            entry.class = ns.String(classFile)
        end
    end
    if type(UnitLevel) == "function" then
        local level = UnitLevel(unit)
        if secret(level) then
            addSkipped()
        end
        if not secret(level) and type(level) == "number" and level > 0 then
            entry.level = ns.Number(level)
        end
    end
    if type(UnitGroupRolesAssigned) == "function" then
        local role = UnitGroupRolesAssigned(unit)
        if secret(role) then
            addSkipped()
        end
        if not secret(role) and type(role) == "string" and role ~= "" and role ~= "NONE" then
            entry.role = ns.String(role)
        end
    end
    if type(GetGuildInfo) == "function" then
        local guild = GetGuildInfo(unit)
        if secret(guild) then
            addSkipped()
        end
        if not secret(guild) and type(guild) == "string" and guild ~= "" then
            entry.guild = ns.String(guild)
        end
    end
    -- M20-11: the GUID, race (the client's localized name, as a scoreboard
    -- row gives it), faction (the English name) and honor level.
    if type(UnitGUID) == "function" then
        local guid = UnitGUID(unit)
        if secret(guid) then
            addSkipped()
        end
        if not secret(guid) and type(guid) == "string" and guid ~= "" then
            entry.guid = ns.String(guid)
            -- M21-12: met now, so the client knows them: asked first.
            resolveSeen[guid] = true
        end
    end
    if type(UnitRace) == "function" then
        local race = UnitRace(unit)
        if secret(race) then
            addSkipped()
        end
        if not secret(race) and type(race) == "string" and race ~= "" then
            entry.race = ns.String(race)
        end
    end
    if type(UnitFactionGroup) == "function" then
        local faction = UnitFactionGroup(unit)
        if secret(faction) then
            addSkipped()
        end
        if not secret(faction) and type(faction) == "string" and faction ~= "" then
            entry.faction = ns.String(faction)
        end
    end
    if type(UnitHonorLevel) == "function" then
        local honor = UnitHonorLevel(unit)
        if secret(honor) then
            addSkipped()
        end
        if not secret(honor) and type(honor) == "number" and honor > 0 then
            entry.honor_level = ns.Number(honor)
        end
    end
end

-- M21-12: the book's region, once per book: the text GetCurrentRegionName()
-- gives ("US" on the owner's launch client, 2026-11-23), kept as given, with
-- the time() it was recorded (`region_at`). A secret or empty answer stores
-- nothing and is asked again at the next pass.
local function readRegion()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if WowLabCrewDB.region ~= nil then
        return
    end
    if type(GetCurrentRegionName) ~= "function" then
        return
    end
    local region = GetCurrentRegionName()
    if secret(region) then
        addSkipped()
    end
    if not secret(region) and type(region) == "string" and region ~= "" then
        WowLabCrewDB.region = ns.String(region)
        -- Fix round 1: when it was recorded, so the desk can date it.
        if type(time) == "function" then
            WowLabCrewDB.region_at = ns.Number(time())
        end
    end
end

-- M21-12: the names the game gives for the GUIDs of kept players that have
-- none yet, out of combat (the gate). GetPlayerInfoByGUID's sixth value is
-- the name ("<First> <Second>" on Forever), the seventh the realm (empty for
-- the player checked on 2026-11-23; retail leaves it empty for your own
-- realm, [verify]), the eighth probably the level ([verify]; 22 for a
-- level-22 character). The client is believed to name only a player it has
-- met lately, so the order is (fix round 1): players met this session
-- (resolveSeen: a group member, a scoreboard row), not limited; then players
-- never asked; then one more ask, at least RETRY_SECONDS after the first, of
-- a GUID that gave nothing this session; then players that gave nothing in an
-- earlier session, the oldest ask first. All but the first kind share
-- MAX_RESOLVES per pass, and the last kind also MAX_RESOLVES per login or
-- /reload. A GUID that gives no name keeps the time of the ask
-- (`resolve_tried_at`), so it goes to the back of the queue; a name clears it.
local function resolveNames()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if type(GetPlayerInfoByGUID) ~= "function" then
        return
    end
    local now = nil
    if type(time) == "function" then
        now = ns.Number(time())
    end
    -- Each list holds keys (type-checked text), never the entries.
    local seen, fresh, again, older, olderAt = {}, {}, {}, {}, {}
    local olderRoom = MAX_RESOLVES - backlogAsked
    for key, entry in pairs(WowLabCrewDB.players) do
        local guid = nil
        if type(entry) == "table" and entry.resolved_name == nil then
            guid = ns.String(entry.guid)
        end
        if guid ~= nil and string.find(guid, "^Player%-") ~= nil then
            local asked = resolveTried[guid]
            local due = asked == nil
            if asked ~= nil and resolveRetried[guid] == nil and now ~= nil and now - asked >= RETRY_SECONDS then
                due = true
            end
            local tried = ns.Number(entry.resolve_tried_at)
            if due and resolveSeen[guid] == true then
                seen[#seen + 1] = ns.String(key)
            elseif due and asked ~= nil then
                again[#again + 1] = ns.String(key)
            elseif due and tried == nil then
                fresh[#fresh + 1] = ns.String(key)
            elseif due and olderRoom > 0 and type(key) == "string" then
                -- Kept oldest first, at most olderRoom long.
                if #older < olderRoom or tried < olderAt[#older] then
                    if #older >= olderRoom then
                        older[#older] = nil
                        olderAt[#olderAt] = nil
                    end
                    local at = #older + 1
                    while at > 1 and olderAt[at - 1] > tried do
                        older[at] = ns.String(older[at - 1])
                        olderAt[at] = ns.Number(olderAt[at - 1])
                        at = at - 1
                    end
                    older[at] = ns.String(key)
                    olderAt[at] = ns.Number(tried)
                end
            end
        end
    end
    -- The queue in that order; kinds: 1 met this session, 2 never asked or
    -- asked again, 3 from an earlier session.
    local queue, kinds = {}, {}
    for i = 1, #seen do
        queue[#queue + 1] = ns.String(seen[i])
        kinds[#queue] = 1
    end
    for i = 1, #fresh do
        queue[#queue + 1] = ns.String(fresh[i])
        kinds[#queue] = 2
    end
    for i = 1, #again do
        queue[#queue + 1] = ns.String(again[i])
        kinds[#queue] = 2
    end
    for i = 1, #older do
        queue[#queue + 1] = ns.String(older[i])
        kinds[#queue] = 3
    end
    local passRoom = MAX_RESOLVES
    for i = 1, #queue do
        local entry = WowLabCrewDB.players[queue[i]]
        local kind = kinds[i]
        local guid = nil
        if type(entry) == "table" then
            guid = ns.String(entry.guid)
        end
        if guid ~= nil and (kind == 1 or passRoom > 0) then
            if kind ~= 1 then
                passRoom = passRoom - 1
            end
            if kind == 3 then
                backlogAsked = backlogAsked + 1
            end
            if resolveTried[guid] == nil then
                resolveTried[guid] = now or 0
            else
                resolveRetried[guid] = true
            end
            resolveAsked = resolveAsked + 1
            local _, _, _, _, _, name, realm, eighth = GetPlayerInfoByGUID(guid)
            if secret(name) or secret(realm) or secret(eighth) then
                addSkipped()
            end
            entry.resolve_tried_at = now
            if not secret(name) and type(name) == "string" and name ~= "" and name ~= UNKNOWNOBJECT then
                entry.resolved_name = ns.String(name)
                entry.resolved_at = now
                entry.resolve_tried_at = nil
                if not secret(realm) and type(realm) == "string" then
                    entry.resolved_realm = ns.String(realm)
                end
                if not secret(eighth) and type(eighth) == "number" then
                    entry.resolved_eighth = ns.Number(eighth)
                end
            end
        end
    end
end

-- One pass over the group.
local function pass()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if not firstDone then
        return
    end
    -- The login line is said even when nothing can be recorded, with why.
    local missing = featureMissing()
    local intact = pcall(bookIntact)
    if missing ~= nil or not intact then
        if not greeted then
            greeted = true
            if not intact then
                say("Crew book on, but it cannot be read, so nothing is recorded. /wowlab crew off to stop.")
            else
                say("Crew book on, but nothing is recorded: " .. missing .. ". /wowlab crew off to stop.")
            end
        end
        return
    end
    local inGroup = IsInGroup()
    local inRaid = IsInRaid()
    if secret(inGroup) or secret(inRaid) then
        addSkipped()
        return
    end
    if not inGroup then
        local current = WowLabCrewDB.current
        for key in pairs(WowLabCrewDB.current) do
            current[key] = nil
        end
    else
        readWhere()
        if inRaid then
            for i = 1, MAX_RAID do
                local unit = "raid" .. i
                local ok = pcall(function()
                    readMember(unit)
                end)
                if not ok then
                    addSkipped()
                end
            end
        else
            for i = 1, MAX_PARTY do
                local unit = "party" .. i
                local ok = pcall(function()
                    readMember(unit)
                end)
                if not ok then
                    addSkipped()
                end
            end
        end
    end
    if not greeted then
        greeted = true
        say("Crew book on: " .. plural(ns.Number(countPlayers()) or 0, "player", "players") .. ". /wowlab crew off to stop.")
    end
    -- M21-12: the region once, then the names the game gives by GUID.
    pcall(readRegion)
    pcall(resolveNames)
end

-- A pass after `delay` seconds, once however many events ask for it.
local function schedule(delay)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if pending then
        return
    end
    if type(C_Timer) ~= "table" or type(C_Timer.After) ~= "function" then
        firstDone = true
        pcall(pass)
        return
    end
    pending = true
    local after = C_Timer.After
    after(delay, function()
        pending = false
        firstDone = true
        pcall(pass)
    end)
end

-- The first pass waits FIRST_PASS_DELAY seconds; later ones the debounce.
local function kick()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if not firstScheduled then
        firstScheduled = true
        schedule(FIRST_PASS_DELAY)
    elseif firstDone then
        schedule(DEBOUNCE)
    end
end

local function onRoster()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    kick()
end

-- The scoreboard as the client gives it now (§21.2, as built by M20-11): one
-- plain copy per row, at most MAX_ROWS, of each field whose name is a string
-- and whose value is a number, a string or true/false and not a secret value.
-- A table in a row (the client's per-battleground `stats` is believed to be
-- one) is not copied. Empty when the newer score call is missing or there are
-- no rows yet. [verify] every field name, in M20-06.
local function scoreRows()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    local rows = {}
    if type(C_PvP) ~= "table" or type(C_PvP.GetScoreInfo) ~= "function" then
        return rows
    end
    if type(GetNumBattlefieldScores) ~= "function" then
        return rows
    end
    local okCount, counted = pcall(GetNumBattlefieldScores)
    local count = 0
    if okCount and not secret(counted) and type(counted) == "number" then
        count = ns.Number(counted) or 0
    end
    if count > MAX_ROWS then
        count = MAX_ROWS
    end
    for i = 1, count do
        local okRow, row = pcall(C_PvP.GetScoreInfo, i)
        if okRow and not secret(row) and type(row) == "table" then
            local copy = {}
            for field, value in pairs(row) do
                if not secret(field) and not secret(value) and type(field) == "string" then
                    if type(value) == "number" then
                        copy[field] = ns.Number(value)
                    elseif type(value) == "string" then
                        copy[field] = ns.String(value)
                    elseif type(value) == "boolean" then
                        copy[field] = ns.Bool(value)
                    end
                end
            end
            rows[#rows + 1] = copy
        end
    end
    return rows
end

-- M24-01: the book's players by GUID, for the match pass: each kept
-- player's `guid` to its key, or false when two players hold the same GUID
-- (which one is meant cannot be told, so neither is taken). Built once per
-- match pass, at the first row that needs it, into `guidKeys`, which
-- recordMatch empties before and after its rows.
local guidKeys = nil
local function keysByGuid()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    local byGuid = {}
    for key, entry in pairs(WowLabCrewDB.players) do
        if type(key) == "string" and type(entry) == "table" and type(entry.guid) == "string" then
            if byGuid[entry.guid] == nil then
                byGuid[entry.guid] = ns.String(key)
            else
                byGuid[entry.guid] = false
            end
        end
    end
    return byGuid
end

-- M24-01: the second part of the owner's own name, as the game gives it
-- for the owner's GUID (GetPlayerInfoByGUID's sixth value, "<First>
-- <Second>" on Forever), or nil. Read only to refuse a book key that ends
-- in it: from M20-17 to M21-11 the addon keyed players without a realm
-- `<name>-<the owner's second name>` and kept their GUID. UnitFullName is
-- not asked (M21-11).
local function ownSecondPart()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if type(UnitGUID) ~= "function" or type(GetPlayerInfoByGUID) ~= "function" then
        return nil
    end
    local own = UnitGUID("player")
    if not secret(own) and type(own) == "string" and string.find(own, "^Player%-") ~= nil then
        local _, _, _, _, _, ownName = GetPlayerInfoByGUID(own)
        if not secret(ownName) and type(ownName) == "string" then
            local _, ownSecond = string.match(ownName, "^([^ \t\n\r\v\f%-]+) ([^ \t\n\r\v\f%-]+)$")
            if type(ownSecond) == "string" then
                return ownSecond
            end
        end
    end
    return nil
end

-- M24-01: a scoreboard row's key by its GUID, for a row whose name has no
-- `-` while no home realm was found (Forever: GetNormalizedRealmName() gave
-- an empty string in game on 2026-11-30, and every row came back unkeyed).
-- First the game: GetPlayerInfoByGUID's sixth value, "<First> <Second>" on
-- Forever (the owner's check of 2026-11-23), turned into `<First>-<Second>`
-- at its one space, and only when its seventh value (the realm) is nil or
-- empty; so a renamed player gets the name they have now. A name with no
-- space, two spaces, any other blank or a `-` gives none; the blanks are
-- listed, not `%s`, so no locale can take a byte of an accented name for
-- one. Else the book's player with that GUID (keysByGuid: the roster keys a
-- member `<First>-<Second>` and keeps their GUID), but only when the key's
-- second part is known not to be the owner's own (ownSecondPart): a key
-- the addon built from M20-17 to M21-11 may end in it. Either key is kept
-- only when the row's own name is its first part or the whole "<First>
-- <Second>" (which of the two a row holds is not yet known). recordMatch
-- asks only when the player's own GUID is known, so the own row is never
-- sent here. Out of combat only (the gate). [verify] in a battleground on
-- Forever (M24-O1).
local function rowKeyByGuid(guid, rowName)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if type(guid) ~= "string" or string.find(guid, "^Player%-") == nil then
        return nil
    end
    if type(rowName) ~= "string" then
        return nil
    end
    local key = nil
    if type(GetPlayerInfoByGUID) == "function" then
        local _, _, _, _, _, name, realm = GetPlayerInfoByGUID(guid)
        if secret(name) or secret(realm) then
            addSkipped()
        end
        if
            not secret(name)
            and not secret(realm)
            and type(name) == "string"
            and name ~= UNKNOWNOBJECT
            and (realm == nil or realm == "")
        then
            local first, second = string.match(name, "^([^ \t\n\r\v\f%-]+) ([^ \t\n\r\v\f%-]+)$")
            if type(first) == "string" and type(second) == "string" then
                key = first .. "-" .. second
            end
        end
    end
    if key == nil then
        if guidKeys == nil then
            guidKeys = keysByGuid()
        end
        if type(guidKeys) == "table" and type(guidKeys[guid]) == "string" then
            local known = ns.String(guidKeys[guid])
            local _, knownSecond = string.match(known, "^([^%-]+)%-(.+)$")
            local ownSecond = ownSecondPart()
            if type(knownSecond) == "string" and type(ownSecond) == "string" and knownSecond ~= ownSecond then
                key = known
            end
        end
    end
    if type(key) ~= "string" then
        return nil
    end
    local keyFirst, keySecond = string.match(key, "^([^%-]+)%-(.+)$")
    if type(keyFirst) ~= "string" or type(keySecond) ~= "string" then
        return nil
    end
    if rowName == keyFirst or rowName == keyFirst .. " " .. keySecond then
        return key
    end
    return nil
end

-- One finished match (§21.2, as built by M20-11): read once a winner is
-- reported and the player is out of combat. Everything that can fail is read
-- and built first; then, with nothing fallible between, the `matched` marker
-- (the map's id and the time) is written, then the players and counters, then
-- the entry. So a repeated score event or a /reload in the same instance
-- counts the match once, and an error cannot leave it half counted. A pass
-- outside a battleground or arena empties the marker (pvpPass). Nothing is
-- written while the scoreboard has no rows (the data is asked for once more,
-- and read at the next score event), or when the player's own side cannot be
-- found (the own row by GUID, else GetBattlefieldArenaFaction). The player's
-- own row is left out by GUID and by key. A row with no side is in neither
-- list. Each row's player is added as a group member is (the drop order
-- applies, and no one in this match is dropped), with the row's plain values
-- as `score`, and the match lands in `matches`, the oldest dropped at
-- MAX_MATCHES. A solo shuffle (one arena, six rounds, sides changing each
-- round) is kept as `kind = "shuffle"`, everyone in `team`, no `won`, and no
-- counter raised. [verify] in M20-06: that a row's `name` holds "Name-Realm"
-- for another realm and the bare name for the player's own; that `faction` is
-- the team number (0 or 1) and GetBattlefieldWinner's value the winning
-- team's; that `guid`, `raceName`, `classToken`, `talentSpec` and
-- `honorLevel` are what their names say; that C_PvP.IsSoloShuffle exists.
local function recordMatch()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if type(GetInstanceInfo) ~= "function" or type(time) ~= "function" or type(UnitGUID) ~= "function" then
        return
    end
    local where, kind, _, _, _, _, _, whereId = GetInstanceInfo()
    if secret(where) or secret(kind) or secret(whereId) then
        addSkipped()
        return
    end
    local mapId = ns.Number(whereId)
    local marker = WowLabCrewDB.matched
    if type(marker) == "table" and marker.map_id == mapId then
        return
    end
    local mine = nil
    local own = UnitGUID("player")
    if not secret(own) and type(own) == "string" and own ~= "" then
        mine = own
    end
    local home = homeRealm()
    local ownKey = nil
    if type(UnitName) == "function" then
        local myName = UnitName("player")
        if not secret(myName) and type(myName) == "string" and myName ~= "" and home ~= nil then
            ownKey = myName .. "-" .. home
        end
    end
    local rows = scoreRows()
    if type(rows) ~= "table" or #rows == 0 then
        -- Asked for once more; the next score event reads again.
        if not pvpReasked and type(RequestBattlefieldScoreData) == "function" then
            pvpReasked = true
            pcall(RequestBattlefieldScoreData)
        end
        return
    end
    local shuffle = false
    if type(C_PvP) == "table" and type(C_PvP.IsSoloShuffle) == "function" then
        local okShuffle, isShuffle = pcall(C_PvP.IsSoloShuffle)
        if okShuffle and not secret(isShuffle) and isShuffle == true then
            shuffle = true
        end
    end
    -- Each row's key, built as a group member's is; the own row left out.
    local keys = {}
    local ownAt = nil
    -- M21-11: rows whose name has no second part while no home realm was
    -- found get no key; counted in the match record as `rows_unkeyed`, the
    -- player's own row (known by its GUID) left out of the count. M24-01:
    -- such a row is keyed by its GUID first (rowKeyByGuid), and counted only
    -- when that gives none.
    local unkeyed = 0
    guidKeys = nil
    for i = 1, #rows do
        local score = rows[i]
        local name = score.name
        local key = nil
        local ownGuid = mine ~= nil and score.guid == mine
        if type(name) == "string" and name ~= "" and name ~= UNKNOWNOBJECT then
            if string.find(name, "-", 1, true) ~= nil then
                key = name
            elseif home ~= nil then
                key = name .. "-" .. home
            elseif not ownGuid then
                -- Only with the player's own GUID known: without it the own
                -- row cannot be told from the others here.
                if mine ~= nil then
                    key = rowKeyByGuid(score.guid, name)
                end
                if key == nil then
                    unkeyed = unkeyed + 1
                end
            end
        end
        local isOwn = (ownKey ~= nil and key == ownKey) or ownGuid
        if isOwn then
            key = nil
            ownAt = i
        end
        keys[i] = ns.String(key)
        -- M21-12: every row's player is met now, so asked first.
        if type(score.guid) == "string" then
            resolveSeen[score.guid] = true
        end
    end
    guidKeys = nil
    local ownSide = nil
    if ownAt ~= nil then
        ownSide = ns.Number(rows[ownAt].faction)
    end
    if ownSide == nil and type(GetBattlefieldArenaFaction) == "function" then
        local okSide, side = pcall(GetBattlefieldArenaFaction)
        if okSide and not secret(side) and type(side) == "number" then
            ownSide = ns.Number(side)
        end
    end
    if ownSide == nil and not shuffle then
        return
    end
    local winner = nil
    if type(GetBattlefieldWinner) == "function" then
        local okWinner, won = pcall(GetBattlefieldWinner)
        if okWinner and not secret(won) and type(won) == "number" then
            winner = ns.Number(won)
        end
    end
    local now = ns.Number(time())
    local mapName = nil
    if type(where) == "string" then
        mapName = string.gsub(where, "|", "")
    end
    local matchKind = "bg"
    if shuffle then
        matchKind = "shuffle"
    elseif kind == "arena" then
        matchKind = ns.String(kind)
    end
    local result = nil
    if not shuffle and (winner == 0 or winner == 1) then
        result = winner == ownSide
    end
    -- Who is with you, against you, or (a shuffle) in it; a row with no
    -- side is in neither list.
    local team = {}
    local foes = {}
    local sides = {}
    local inMatch = {}
    for i = 1, #rows do
        local key = keys[i]
        local side = ns.Number(rows[i].faction)
        if key ~= nil and (shuffle or side ~= nil) then
            inMatch[key] = true
            if shuffle or side == ownSide then
                team[#team + 1] = ns.String(key)
                sides[i] = "with"
            else
                foes[#foes + 1] = ns.String(key)
                sides[i] = "against"
            end
        end
    end
    local free = MAX_PLAYERS - (ns.Number(countPlayers()) or 0)
    -- From here nothing reads the client: the marker first, then the
    -- players and their counters, then the entry.
    WowLabCrewDB.matched = { map_id = mapId, at = now }
    local players = WowLabCrewDB.players
    roomKeep = inMatch
    for i = 1, #rows do
        local key = keys[i]
        local score = rows[i]
        if sides[i] ~= nil and players[key] == nil and (free > 0 or makeRoom()) then
            players[key] = { met = 0 }
            free = free - 1
        end
        local entry = nil
        if sides[i] ~= nil then
            entry = players[key]
        end
        if type(entry) == "table" then
            if not shuffle and sides[i] == "with" then
                entry.allied = (ns.Number(entry.allied) or 0) + 1
                if result == true then
                    entry.allied_won = (ns.Number(entry.allied_won) or 0) + 1
                end
                entry.pvp_side = "with"
            elseif not shuffle then
                entry.faced = (ns.Number(entry.faced) or 0) + 1
                if result == true then
                    entry.faced_won = (ns.Number(entry.faced_won) or 0) + 1
                end
                entry.pvp_side = "against"
            end
            entry.pvp_last = now
            entry.pvp_map = ns.String(mapName)
            entry.first = ns.Number(entry.first) or now
            entry.guid = ns.String(score.guid) or ns.String(entry.guid)
            entry.race = ns.String(score.raceName) or ns.String(entry.race)
            entry.class = ns.String(score.classToken) or ns.String(entry.class)
            entry.spec = ns.String(score.talentSpec) or ns.String(entry.spec)
            entry.honor_level = ns.Number(score.honorLevel) or ns.Number(entry.honor_level)
            score.name = nil
            score.guid = nil
            score.at = now
            entry.score = score
        end
    end
    roomKeep = nil
    local record = { at = now, map = ns.String(mapName), map_id = mapId, kind = matchKind, team = team, foes = foes }
    if result ~= nil then
        record.won = result
    end
    if unkeyed > 0 then
        record.rows_unkeyed = unkeyed
    end
    if type(WowLabCrewDB.matches) ~= "table" then
        WowLabCrewDB.matches = {}
    end
    local list = WowLabCrewDB.matches
    while #list >= MAX_MATCHES do
        table.remove(list, 1)
    end
    list[#list + 1] = record
end

-- The scoreboard probe's schedule (§21.2): in a battleground or arena, one
-- snapshot after entry and a second once a winner is reported; again in the
-- next match (a pass outside the instance resets it). Each stores into
-- `probe.pvp` and nowhere else.
local function pvpPass()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if not pvpInstance() then
        pvpEntered = false
        pvpWinnerRead = false
        -- Outside a battleground or arena: the next match is a new one.
        if pvpInstance() == false then
            WowLabCrewDB.matched = nil
        end
        return
    end
    if type(WowLabCrewDB.probe) ~= "table" then
        return
    end
    if not pvpEntered then
        pvpWinnerRead = false
        pvpRequested = false
        pvpReasked = false
        pvpScoreEvents = 0
        pvpCompleteEvents = 0
        WowLabCrewDB.probe.pvp = { pvpSnapshot() }
        -- Set only once the store is made, so a snapshot that failed never
        -- lets this match's second one land beside another match's first.
        pvpEntered = true
        return
    end
    if not pvpWinnerRead and pvpWon() then
        pvpWinnerRead = true
        WowLabCrewDB.probe.pvp[2] = pvpSnapshot()
    end
    -- The match, once a winner is reported: tried at each pass until the
    -- scoreboard has rows, then held off by the `matched` marker.
    if pvpWon() then
        pcall(recordMatch)
        -- M21-12: the scoreboard's players, while the client knows them.
        pcall(resolveNames)
    end
end

local function onScore()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    pvpScoreEvents = pvpScoreEvents + 1
    pcall(pvpPass)
end

-- ─── M22-12: chat the client hands to addons (schema 4) ────────────────────
--
-- Chat text as the book keeps it: the bidirectional embeddings, overrides
-- and isolates removed, then control characters and |, then the
-- bidirectional sequences again until none is left (a removal can join two
-- halves into a new one; it can never make a control character or |),
-- spaces trimmed, then cut to
-- CHAT_MAX_BYTES bytes (KEY_MAX_BYTES for a name, `short`) before a
-- character's first byte, never inside one. The value is a string the
-- caller has already handed to `secret`; anything else gives nil. At most
-- CHAT_HEAD_BYTES of it are looked at.
local function chatText(value, short)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if type(value) ~= "string" then
        return nil
    end
    local most = CHAT_MAX_BYTES
    if short == true then
        most = KEY_MAX_BYTES
    end
    local head = string.sub(value, 1, CHAT_HEAD_BYTES)
    local embeds = string.gsub(head, "\226\128[\170-\174]", "")
    local isolates = string.gsub(embeds, "\226\129[\166-\169]", "")
    local removed = string.gsub(isolates, "[%c|]", "")
    local changed = true
    while changed do
        local again = string.gsub(removed, "\226\128[\170-\174]", "")
        local rest = string.gsub(again, "\226\129[\166-\169]", "")
        changed = rest ~= removed
        removed = rest
    end
    local trimmed = string.match(removed, "^%s*(.-)%s*$") or ""
    if #trimmed <= most then
        return trimmed
    end
    local cut = most
    local after = string.byte(trimmed, cut + 1) or 0
    while cut > 0 and after >= 128 and after < 192 do
        cut = cut - 1
        after = string.byte(trimmed, cut + 1) or 0
    end
    local kept = string.sub(trimmed, 1, cut)
    return kept
end

-- A Trade-channel line's text with each hyperlink (`|H...|h[name]|h`) kept
-- as its `[name]` and the colour codes taken out, then as chatText keeps it.
local function tradeText(value)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if type(value) ~= "string" then
        return nil
    end
    local head = string.sub(value, 1, CHAT_HEAD_BYTES)
    local linked = string.gsub(head, "|H[^|]*|h(%[[^%]|]*%])|h", "%1")
    local named = string.gsub(linked, "|cn[^:|]*:", "")
    local colours = string.gsub(named, "|c%x%x%x%x%x%x%x%x", "")
    local plain = string.gsub(colours, "|r", "")
    return chatText(plain, false)
end

-- The item links of a Trade-channel line, in order: each item's number and
-- name, at most TRADE_MAX_ITEMS.
local function tradeItems(value)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    local items = {}
    if type(value) ~= "string" then
        return items
    end
    local head = string.sub(value, 1, CHAT_HEAD_BYTES)
    for id, name in string.gmatch(head, "|Hitem:(%d+)[^|]*|h%[([^%]|]*)%]|h") do
        local number = tonumber(id)
        local label = chatText(name, false)
        if #items < TRADE_MAX_ITEMS and type(number) == "number" and number > 0 and number < 2147483648 then
            if type(label) == "string" and label ~= "" then
                items[#items + 1] = { id = ns.Number(number), name = ns.String(label) }
            end
        end
    end
    return items
end

-- The book's key for a name an event gave, as the roster keys a player
-- (`Name-Realm`, or `<First>-<Second>` on Forever): as given when it holds
-- one "-" with text on each side, else with the home realm when it holds no
-- space, else nil and the name's shape (never the name), which the caller
-- counts: "empty", "long" (as long as KEY_MAX_BYTES, cut, so its realm may
-- be gone, or the home realm would take it past it), "dashes" (more than
-- one "-", such as a four-part `First-Second-Realm-Region`, or one at an
-- end), "space" (no "-" and a space, such as `First Second`) or "bare" (no
-- "-", no space, no home realm). Which form Forever's chat gives is
-- [verify].
local function chatKey(value)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    local name = chatText(value, true)
    if type(name) ~= "string" or name == "" then
        return nil, "empty"
    end
    if #name >= KEY_MAX_BYTES then
        return nil, "long"
    end
    local _, dashes = string.gsub(name, "%-", "")
    if dashes > 1 or string.find(name, "^%-") ~= nil or string.find(name, "%-$") ~= nil then
        return nil, "dashes"
    end
    if dashes == 1 then
        return name
    end
    if string.find(name, " ", 1, true) ~= nil then
        return nil, "space"
    end
    local home = homeRealm()
    if type(home) ~= "string" then
        return nil, "bare"
    end
    if #name + 1 + #home > KEY_MAX_BYTES then
        return nil, "long"
    end
    local key = name .. "-" .. home
    return key
end

-- A player GUID an event gave, in the client's shape, or nil.
local function chatGuid(value)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if type(value) ~= "string" then
        return nil
    end
    local guid = string.match(value, "^(Player%-%d+%-%x+)$")
    return guid
end

-- Whether a chat switch is on (`reads`, schema 4).
local function chatOn(kind)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if type(WowLabCrewDB.reads) ~= "table" then
        return false
    end
    if kind == "whispers" then
        return WowLabCrewDB.reads.whispers == true
    elseif kind == "invites" then
        return WowLabCrewDB.reads.invites == true
    elseif kind == "trade" then
        return WowLabCrewDB.reads.trade == true
    end
    return false
end

-- A chat line whose name gave no key, counted, with its shape (chatKey's
-- second answer) counted in `chat_names`; the name is never kept.
local function addUnkeyed(shape)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    WowLabCrewDB.chat_unkeyed = (ns.Number(WowLabCrewDB.chat_unkeyed) or 0) + 1
    if type(WowLabCrewDB.chat_names) ~= "table" then
        WowLabCrewDB.chat_names = {}
    end
    local names = WowLabCrewDB.chat_names
    if shape == "bare" then
        names.bare = (ns.Number(names.bare) or 0) + 1
    elseif shape == "space" then
        names.space = (ns.Number(names.space) or 0) + 1
    elseif shape == "dashes" then
        names.dashes = (ns.Number(names.dashes) or 0) + 1
    elseif shape == "long" then
        names.long = (ns.Number(names.long) or 0) + 1
    else
        names.empty = (ns.Number(names.empty) or 0) + 1
    end
end

-- A chat line skipped because the client called one of its values secret,
-- counted apart from the roster's `skipped`.
local function addChatSkipped()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    WowLabCrewDB.chat_skipped = (ns.Number(WowLabCrewDB.chat_skipped) or 0) + 1
end

-- A whisper in (`outgoing` false) or out, kept in `whispers`.
local function keepWhisper(outgoing, said, sender, guid)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if not chatOn("whispers") then
        return
    end
    if secret(said) or secret(sender) or secret(guid) then
        addChatSkipped()
        return
    end
    if type(time) ~= "function" then
        return
    end
    local body = chatText(said, false)
    if type(body) ~= "string" or body == "" then
        return
    end
    local key, shape = chatKey(sender)
    if type(key) ~= "string" then
        addUnkeyed(shape)
        return
    end
    local entry = { at = ns.Number(time()), dir = "in", who = ns.String(key), text = ns.String(body) }
    if outgoing == true then
        entry.dir = "out"
    end
    local id = chatGuid(guid)
    if type(id) == "string" then
        entry.guid = ns.String(id)
    end
    if type(WowLabCrewDB.whispers) ~= "table" then
        WowLabCrewDB.whispers = {}
    end
    local list = WowLabCrewDB.whispers
    while #list >= MAX_WHISPERS do
        table.remove(list, 1)
    end
    list[#list + 1] = entry
end

-- A group invite, kept in `invites`.
local function keepInvite(sender, guid)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if not chatOn("invites") then
        return
    end
    if secret(sender) or secret(guid) then
        addChatSkipped()
        return
    end
    if type(time) ~= "function" then
        return
    end
    local key, shape = chatKey(sender)
    if type(key) ~= "string" then
        addUnkeyed(shape)
        return
    end
    local entry = { at = ns.Number(time()), who = ns.String(key) }
    local id = chatGuid(guid)
    if type(id) == "string" then
        entry.guid = ns.String(id)
    end
    if type(WowLabCrewDB.invites) ~= "table" then
        WowLabCrewDB.invites = {}
    end
    local list = WowLabCrewDB.invites
    while #list >= MAX_INVITES do
        table.remove(list, 1)
    end
    list[#list + 1] = entry
end

-- A Trade-channel line that names an item link, kept in `trades`; the same
-- line from the same player among the last TRADE_SAME_LOOK raises `times`.
local function keepTrade(said, sender, zone, base, guid)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if not chatOn("trade") then
        return
    end
    if secret(said) or secret(sender) or secret(zone) or secret(base) or secret(guid) then
        addChatSkipped()
        return
    end
    if type(time) ~= "function" or type(said) ~= "string" then
        return
    end
    local inTrade = false
    if type(zone) == "number" then
        if zone == TRADE_CHANNEL_ID then
            inTrade = true
        end
    elseif type(base) == "string" and string.find(base, "^Trade") ~= nil then
        inTrade = true
    end
    if not inTrade or string.find(said, "|Hitem:", 1, true) == nil then
        return
    end
    local body = tradeText(said)
    local items = tradeItems(said)
    if type(body) ~= "string" or body == "" or #items == 0 then
        return
    end
    local key, shape = chatKey(sender)
    if type(key) ~= "string" then
        addUnkeyed(shape)
        return
    end
    local now = ns.Number(time())
    if type(WowLabCrewDB.trades) ~= "table" then
        WowLabCrewDB.trades = {}
    end
    local list = WowLabCrewDB.trades
    local first = #list - TRADE_SAME_LOOK + 1
    if first < 1 then
        first = 1
    end
    for i = #list, first, -1 do
        local held = list[i]
        if type(held) == "table" and held.who == key and held.text == body then
            local times = ns.Number(held.times) or 1
            if times < 1000000000 then
                held.times = times + 1
            end
            held.at = now
            return
        end
    end
    while #list >= MAX_TRADES do
        table.remove(list, 1)
    end
    local entry = { at = now, first = now, who = ns.String(key), text = ns.String(body), times = 1, items = items }
    local id = chatGuid(guid)
    if type(id) == "string" then
        entry.guid = ns.String(id)
    end
    list[#list + 1] = entry
end

-- The handlers, one per event, pinned whole: Core.lua calls each as
-- fn(event, ...), and each hands the values it names to its keeper. The
-- positions are the client's documented ones ([verify] on Forever):
-- CHAT_MSG_WHISPER and CHAT_MSG_WHISPER_INFORM give the text first, the
-- other player's name second and their GUID twelfth; PARTY_INVITE_REQUEST
-- the inviter's name first and GUID seventh; CHAT_MSG_CHANNEL the text, the
-- name, the channel's number seventh, its base name ninth and the GUID
-- twelfth.
local function onWhisperIn(_, said, sender, _, _, _, _, _, _, _, _, _, guid)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    keepWhisper(false, said, sender, guid)
end

local function onWhisperOut(_, said, sender, _, _, _, _, _, _, _, _, _, guid)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    keepWhisper(true, said, sender, guid)
end

local function onInvite(_, sender, _, _, _, _, _, guid)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    keepInvite(sender, guid)
end

local function onChannel(_, said, sender, _, _, _, _, zone, _, base, _, _, guid)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    keepTrade(said, sender, zone, base, guid)
end

-- Registers the chat events of each switch that is on, once per session,
-- while the book is on and out of combat; a switch turned on in combat is
-- registered when the fight ends.
local function armChat()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if chatOn("whispers") and not whispersArmed then
        whispersArmed = true
        if not ns.On("CHAT_MSG_WHISPER", onWhisperIn) then
            chatAbsent = "the client does not know the whisper events, so no whisper is kept"
        end
        if not ns.On("CHAT_MSG_WHISPER_INFORM", onWhisperOut) then
            chatAbsent = "the client does not know the event of a whisper you send, so no sent whisper is kept"
        end
    end
    if chatOn("invites") and not invitesArmed then
        invitesArmed = true
        if not ns.On("PARTY_INVITE_REQUEST", onInvite) then
            chatAbsent = "the client does not know the group invite event, so no invite is kept"
        end
    end
    if chatOn("trade") and not tradeArmed then
        tradeArmed = true
        if not ns.On("CHAT_MSG_CHANNEL", onChannel) then
            chatAbsent = "the client does not know the channel event, so no Trade line is kept"
        end
    end
end

-- How many entries a book list holds (0 for anything but a table).
local function heldIn(list)
    if type(list) ~= "table" then
        return 0
    end
    return #list
end

-- `/wowlab crew`'s line about the chat switches.
local function chatSaid()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    local whispers = "whispers off"
    local invites = "invites off"
    local trade = "Trade lines off"
    local combat = "combat reads off"
    if chatOn("whispers") then
        local held = ns.Number(heldIn(WowLabCrewDB.whispers)) or 0
        whispers = "whispers on (" .. plural(held, "line", "lines") .. " kept)"
    end
    if chatOn("invites") then
        local held = ns.Number(heldIn(WowLabCrewDB.invites)) or 0
        invites = "invites on (" .. plural(held, "invite", "invites") .. " kept)"
    end
    if chatOn("trade") then
        local held = ns.Number(heldIn(WowLabCrewDB.trades)) or 0
        trade = "Trade lines on (" .. plural(held, "line", "lines") .. " kept)"
    end
    if type(WowLabCrewDB.reads) == "table" and WowLabCrewDB.reads.combat == true then
        combat = "combat reads on (nothing is read in combat yet)"
    end
    say("chat: " .. whispers .. ", " .. invites .. ", " .. trade .. ", " .. combat .. ".")
    local unkeyed = ns.Number(WowLabCrewDB.chat_unkeyed) or 0
    if unkeyed > 0 then
        say(
            plural(unkeyed, "chat line was", "chat lines were")
                .. " not kept: the sender's name gave no key (not yet confirmed)."
        )
    end
    local hidden = ns.Number(WowLabCrewDB.chat_skipped) or 0
    if hidden > 0 then
        say(plural(hidden, "chat line was", "chat lines were") .. " not kept: the game marked a value secret.")
    end
    if chatAbsent ~= nil then
        say("not recording chat: " .. chatAbsent .. ".")
    end
end

-- Out of combat again: a pass, and the probe (a winner may have been
-- reported while the player was in combat).
local function onRegen()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    pcall(pvpPass)
    hookTooltip()
    armChat()
    kick()
end

local function onComplete()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    pvpCompleteEvents = pvpCompleteEvents + 1
    pcall(pvpPass)
end

-- The near-full line (§21.1): when either list holds 90% of its limit, once
-- in seven days at most, by `warned` (`time()` of the last such line). A
-- list at its limit stays there, so without the seven days it would print
-- at every login.
local function nearFull()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if type(time) ~= "function" then
        return
    end
    local now = ns.Number(time())
    local last = ns.Number(WowLabCrewDB.warned) or 0
    local held = 0
    for _ in pairs(WowLabCrewDB.players) do
        held = held + 1
    end
    local kept = 0
    if type(WowLabCrewDB.matches) == "table" then
        kept = #WowLabCrewDB.matches
    end
    if
        now ~= nil
        and now - last >= NEAR_FULL_SECONDS
        and (held * 100 >= MAX_PLAYERS * NEAR_FULL_PERCENT or kept * 100 >= MAX_MATCHES * NEAR_FULL_PERCENT)
    then
        WowLabCrewDB.warned = now
        say(
            "the crew book is nearly full (it keeps at most 20,000 players and 500 matches): "
                .. "open wowlab so nothing is lost."
        )
    end
end

-- Registers the roster events, once per session, and asks for a pass.
local function onWorld()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if not armed then
        armed = true
        if not ns.On("GROUP_ROSTER_UPDATE", onRoster) then
            rosterAbsent = "the client does not know the GROUP_ROSTER_UPDATE event, so no one is recorded"
        end
        ns.On("UNIT_NAME_UPDATE", onRoster)
        ns.On("PLAYER_REGEN_ENABLED", onRegen)
        ns.On("UPDATE_BATTLEFIELD_SCORE", onScore)
        ns.On("PVP_MATCH_COMPLETE", onComplete)
    end
    pcall(nearFull)
    pcall(pvpPass)
    hookTooltip()
    armChat()
    kick()
end

-- At this addon's load: a book that is on is migrated from schema 1, then
-- `probe.loads` is raised in place (so `probe.pvp` survives a load) for a
-- book of this schema only. A book that is off is not touched beyond that.
local function crewLoaded(_, name)
    if name ~= "WowLab" or type(WowLabCrewDB) ~= "table" then
        return
    end
    if WowLabCrewDB.on == true then
        crewMigrate()
    end
    if WowLabCrewDB.schema ~= CREW_SCHEMA then
        return
    end
    local prior = WowLabCrewDB.probe
    if type(prior) == "table" and type(prior.loads) == "number" then
        prior.loads = ns.Number(prior.loads + 1)
        prior.lost = nil
    else
        WowLabCrewDB.probe = { loads = 1, lost = true }
    end
end

-- Rating the target: when it is another player, its key, after adding it
-- to the book (with no group counted) if `create` and there is room; or false,
-- after saying why. Nothing (nil) while the book is off or in combat.
local function targetKey(create)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if type(UnitIsPlayer) ~= "function" or type(UnitIsUnit) ~= "function" or type(UnitName) ~= "function" then
        say("this client cannot say who your target is.")
        return false
    end
    local unit = "target"
    local isPlayer = UnitIsPlayer(unit)
    local me = UnitIsUnit(unit, "player")
    local name, realm = UnitName(unit)
    if secret(isPlayer) or secret(me) or secret(name) or secret(realm) then
        addSkipped()
        say("the client did not say who your target is.")
        return false
    end
    if
        not secret(isPlayer)
        and isPlayer
        and not secret(me)
        and not me
        and not secret(name)
        and not secret(realm)
        and type(name) == "string"
        and name ~= ""
        and name ~= UNKNOWNOBJECT
    then
        if type(realm) == "string" and realm ~= "" then
            local key = name .. "-" .. realm
            if create then
                admit(key)
            end
            return key
        else
            local home = homeRealm()
            if type(home) == "string" then
                local key = name .. "-" .. home
                if create then
                    admit(key)
                end
                return key
            end
        end
    end
    say("target another player, or type their name-realm.")
    return false
end

-- `/wowlab crew who`: the warning line for every kept member of the group.
local function whoLines()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if not pcall(bookIntact) then
        say("the crew book cannot be read; nothing was shown.")
        return true
    end
    firstDone = true
    pcall(pass)
    if type(IsInGroup) == "function" then
        local inGroup = IsInGroup()
        if not secret(inGroup) and not inGroup then
            say("you are not in a group.")
            return true
        end
    end
    local any = false
    for key in pairs(WowLabCrewDB.current) do
        if WowLabCrewDB.players[key] ~= nil then
            any = true
            say(lineFor(key))
        end
    end
    if not any then
        say("no one in your group is in the crew book yet.")
    end
    return true
end

-- The `/wowlab crew` status line's reasons, when the book can be asked.
local function reasons()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    local whole = featureMissing()
    if whole ~= nil then
        say("not recording: " .. whole .. ".")
    end
    local fields = fieldsMissing()
    if fields ~= nil then
        say("missing:" .. fields)
    end
end

-- `/wowlab crew`'s line about the records wowlab wrote (M22-04), as the game
-- loaded them at login or /reload.
local function deskSaid()
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if type(WowLabDeskDB) ~= "table" then
        return
    end
    if deskPlayers() == nil then
        say("the records from wowlab were written by another version of wowlab, so the tooltip does not show them.")
        return
    end
    local day = deskDay()
    local held = ns.Number(wholeCount(WowLabDeskDB.count)) or 0
    if day == nil then
        say("records from wowlab: " .. plural(held, "player", "players") .. "; the tooltip adds the matches recorded since.")
        return
    end
    say(
        "records from wowlab: "
            .. plural(held, "player", "players")
            .. ", written "
            .. shown(day)
            .. "; the tooltip adds the matches recorded since."
    )
end

-- What each chat switch keeps and where (ADR-0036 term 2), said when it is
-- turned on.
local CHAT_WHERE = "It keeps them in WowLab.lua (and probably the game's backup of it, WowLab.lua.bak) in this "
    .. "game account's SavedVariables folder, in wowlab's snapshots of it, and in wowlab's own crew database "
    .. "on this computer. WowLab and wowlab send nothing; an app that backs up SavedVariables (the CurseForge "
    .. "app's addon sync, if it is on) copies this file with the rest. A line that arrives while you are in "
    .. "combat, or that the game marks secret, is not kept."
local WHISPERS_TERMS = "Whispers on: the crew book keeps each character whisper (/w) you get and send, with the "
    .. "time, the other player's name, the game's ID for the character and what was said (up to 255 bytes, "
    .. "control characters and | removed), at most 1,000, the oldest dropped first. Battle.net whispers are "
    .. "not kept. "
    .. CHAT_WHERE
local INVITES_TERMS = "Invites on: the crew book keeps each invite to a group you get from a player, with the "
    .. "time, the inviter's name and the game's ID for the character, at most 200, the oldest dropped first. "
    .. CHAT_WHERE
local TRADE_TERMS = "Trade lines on: the crew book keeps each Trade-channel line that links an item, with the "
    .. "time, the writer's name, the game's ID for the character, the items and what was said (up to 255 "
    .. "bytes), at most 1,000, the oldest dropped first; a line said again counts once more. "
    .. CHAT_WHERE
local COMBAT_TERMS = "Combat reads on: this version reads nothing new in combat yet; the switch is kept for "
    .. "when the game's safe reads there are confirmed."

-- `/wowlab crew whispers | invites | trade | combat  on | off`: one switch,
-- kept in the book's `reads`; true when done. Each is off until turned on.
local function chatCommand(kind, word)
    if not crewOn() then
        return
    end
    if crewBlocked() then
        return
    end
    if word ~= "on" and word ~= "off" then
        chatSaid()
        say("/wowlab crew whispers | invites | trade | combat  on | off  (each off until you turn it on)")
        return true
    end
    if type(WowLabCrewDB.reads) ~= "table" then
        WowLabCrewDB.reads = {}
    end
    local reads = WowLabCrewDB.reads
    local value = nil
    if word == "on" then
        value = true
    end
    if kind == "whispers" then
        reads.whispers = value
    elseif kind == "invites" then
        reads.invites = value
    elseif kind == "trade" then
        reads.trade = value
    elseif kind == "combat" then
        reads.combat = value
    end
    local label = "combat"
    if kind == "whispers" then
        label = "whispers"
    elseif kind == "invites" then
        label = "invites"
    elseif kind == "trade" then
        label = "trade"
    end
    if word == "off" then
        say(label .. " off: nothing more of it is kept; what the book holds is kept. " .. KEPT)
        return true
    end
    if kind == "whispers" then
        say(WHISPERS_TERMS)
    elseif kind == "invites" then
        say(INVITES_TERMS)
    elseif kind == "trade" then
        say(TRADE_TERMS)
    else
        say(COMBAT_TERMS)
    end
    say("/wowlab crew " .. label .. " off stops it. " .. KEPT)
    armChat()
    return true
end

ns.On("ADDON_LOADED", crewLoaded)
ns.On("PLAYER_ENTERING_WORLD", onWorld)

-- `/wowlab crew ...`, called by Core.lua's slash handler with the whole typed
-- text. The name and the note are not lowercased; the typed text is only
-- compared, measured and, for a note, stored after cleanNote. A book of
-- another schema is left wholly alone (the pinned second test).
function ns.CrewCommand(word)
    if type(word) ~= "string" then
        return
    end
    if string.match(string.lower(word), "^%s*%S+%s+on%s*$") ~= nil then
        crewMigrate()
    end
    if type(WowLabCrewDB) == "table" and WowLabCrewDB.schema ~= CREW_SCHEMA then
        print("|cff33ff99WowLab|r: this crew book was written by another version of WowLab, so it has been left alone.")
        return
    end
    local rest = string.match(word, "^%s*%S+%s*(.-)%s*$") or ""
    local verb, tail = string.match(rest, "^(%S*)%s*(.-)$")
    verb = string.lower(verb or "")
    tail = tail or ""
    if verb == "on" then
        if type(WowLabCrewDB) ~= "table" then
            -- Without the client's time function the book starts with no date.
            local startedAt = nil
            if type(time) == "function" then
                startedAt = ns.Number(time())
            end
            WowLabCrewDB = {
                schema = CREW_SCHEMA,
                on = true,
                started = startedAt,
                probe = { loads = 1 },
                skipped = 0,
                players = {},
                current = {},
                matches = {},
            }
            say("a new, empty crew book was started.")
        elseif not pcall(bookIntact) then
            if WowLabCrewDB.on == true then
                say("the crew book cannot be read; nothing is recorded.")
            else
                -- An off schema 1 book was given the new version number by the
                -- first lines of this handler before this test; nothing else.
                say(
                    "this crew book cannot be read, so it stays off and nothing is recorded. "
                        .. "At most its version number was updated; the players in it were not touched."
                )
            end
            return
        elseif WowLabCrewDB.on ~= true then
            -- Nothing was counted while it was off: the group the player is
            -- in now is counted afresh.
            local current = WowLabCrewDB.current
            for key in pairs(WowLabCrewDB.current) do
                current[key] = nil
            end
            WowLabCrewDB.on = true
        end
        -- This notice stands for the login line in this session.
        greeted = true
        say("Crew book on. " .. TERMS)
        say(
            "Recording starts out of combat. The book keeps up to 20,000 players and says when it is nearly full. "
                .. "/wowlab crew off stops it and keeps what is stored. "
                .. KEPT
        )
    end
    if type(WowLabCrewDB) ~= "table" then
        say("the crew book is off and holds no one. /wowlab crew on starts it.")
        return
    end
    -- The roster events are registered once per session, only while the
    -- book is on: here, or at a loading screen out of combat (onWorld).
    local waiting = WowLabCrewDB.on == true and not armed and verb ~= "on"
    if WowLabCrewDB.on == true and not armed then
        armed = true
        if not ns.On("GROUP_ROSTER_UPDATE", onRoster) then
            rosterAbsent = "the client does not know the GROUP_ROSTER_UPDATE event, so no one is recorded"
        end
        ns.On("UNIT_NAME_UPDATE", onRoster)
        ns.On("PLAYER_REGEN_ENABLED", onRegen)
        ns.On("UPDATE_BATTLEFIELD_SCORE", onScore)
        ns.On("PVP_MATCH_COMPLETE", onComplete)
        onWorld()
    end
    if verb == "on" then
        return
    end
    if verb == "off" then
        WowLabCrewDB.on = false
        local ok, kept = pcall(countPlayers)
        if ok then
            -- The group counted so far is forgotten: a later group is counted
            -- afresh once the book is on again.
            local current = WowLabCrewDB.current
            for key in pairs(WowLabCrewDB.current) do
                current[key] = nil
            end
            say(
                "Crew book off: nothing more is recorded; the "
                    .. plural(ns.Number(kept) or 0, "player", "players")
                    .. " in it are kept. /wowlab crew on starts it again. "
                    .. KEPT
            )
        else
            say("Crew book off: nothing more is recorded; what it holds is kept. " .. KEPT)
        end
        return
    end
    if verb == "" then
        local ok, kept = pcall(countPlayers)
        local count = "an unreadable number of players"
        if ok then
            count = plural(ns.Number(kept) or 0, "player", "players")
        end
        local since = ", start date unknown"
        local started = ns.Number(WowLabCrewDB.started)
        if type(date) == "function" and printable(started) then
            since = ", started " .. date("%Y-%m-%d", started)
        end
        if WowLabCrewDB.on == true then
            say("Crew book on: " .. count .. since .. ".")
        else
            say("Crew book off: " .. count .. " kept" .. since .. ".")
        end
        if waiting then
            say(
                "it was waiting for the next loading screen or a /wowlab crew command: you were in combat "
                    .. "when the world loaded. It records from now on, out of combat."
            )
        end
        reasons()
        deskSaid()
        chatSaid()
        say("/wowlab crew on | off | who | good | bad | clear | note  (a name-realm, or your target)")
        say("/wowlab crew whispers | invites | trade | combat  on | off  (each off until you turn it on)")
        return
    end
    if verb == "who" then
        if not whoLines() then
            say("nothing is read while the crew book is off or you are in combat.")
        end
        return
    end
    if verb == "whispers" or verb == "invites" or verb == "trade" or verb == "combat" then
        if WowLabCrewDB.on ~= true then
            say("the crew book is off, and these switches work only while it is on. /wowlab crew on starts it.")
        elseif not chatCommand(verb, string.lower(tail)) then
            say("nothing is changed while you are in combat. Type it again after the fight.")
        end
        return
    end
    if verb ~= "good" and verb ~= "bad" and verb ~= "clear" and verb ~= "note" then
        say("/wowlab crew on | off | who | good | bad | clear | note  (a name-realm, or your target)")
        return
    end
    if WowLabCrewDB.on ~= true then
        say("the crew book is off. /wowlab crew on starts it.")
        return
    end
    -- A first word is a name only if it holds a "-"; otherwise the target.
    -- good, bad and clear take nothing else: a word without "-" is refused,
    -- so a mistyped name never lands on the target.
    local first, after = string.match(tail, "^(%S*)%s*(.-)$")
    local typed = type(first) == "string" and string.find(first, "-", 1, true) ~= nil
    if not typed and verb ~= "note" and tail ~= "" then
        say(
            "type the player's name-realm (with the -), or target the player and type the command "
                .. "with nothing after it. Nothing was changed."
        )
        return
    end
    local text = tail
    if typed then
        text = after or ""
    end
    -- The note rule, checked before anything is read or added.
    local tidy = cleanNote(text)
    if verb == "note" and not noteFits(tidy) then
        say(
            "that note is "
                .. #tidy
                .. " bytes after removing control characters and |; a note holds at most "
                .. NOTE_MAX_BYTES
                .. " bytes (about 666 characters of Chinese, Japanese or Korean). Nothing was changed."
        )
        return
    end
    if not pcall(bookIntact) then
        say("the crew book cannot be read. Nothing was changed.")
        return
    end
    local wanted = nil
    if typed then
        wanted = first
        -- A member of the group not yet in the book is added first.
        firstDone = true
        pcall(pass)
    else
        local create = verb == "good" or verb == "bad" or (verb == "note" and tidy ~= "")
        local ok, key = pcall(targetKey, create)
        if not ok then
            say("your target could not be read. Nothing was changed.")
            return
        end
        if key == false then
            return
        end
        if key == nil then
            say("nothing is read while you are in combat. Nothing was changed.")
            return
        end
        wanted = key
    end
    -- Find the kept key: the exact one, or the only one that differs in case.
    local found
    local exact = false
    local matches = 0
    local lowered = string.lower(wanted)
    for key in pairs(WowLabCrewDB.players) do
        if key == wanted then
            found = key
            exact = true
        elseif not exact and type(key) == "string" and string.lower(key) == lowered then
            matches = matches + 1
            found = key
        end
    end
    if not exact and matches > 1 then
        say("more than one player in the crew book is named " .. shown(wanted) .. "; type the name exactly.")
        return
    end
    if found == nil then
        if verb == "clear" then
            say(shown(wanted) .. " is not in the crew book. Nothing was changed.")
        elseif verb == "note" then
            say(
                shown(wanted)
                    .. " is not in the crew book or your group (or the book is full; a first word with a - "
                    .. "is read as a name). Nothing was changed."
            )
        else
            say(
                shown(wanted)
                    .. " is not in the crew book or your group (or the book is full). Nothing was changed."
            )
        end
        return
    end
    local entry = WowLabCrewDB.players[found]
    if type(entry) ~= "table" then
        say(shown(found) .. " cannot be read in the crew book. Nothing was changed.")
        return
    end
    local whom = shown(found)
    if not typed then
        whom = "your target, " .. shown(found)
    end
    if verb == "good" then
        entry.rating = "good"
        say(whom .. ": rated good. " .. KEPT)
    elseif verb == "bad" then
        entry.rating = "bad"
        say(whom .. ": rated bad. " .. KEPT)
    elseif verb == "clear" then
        entry.rating = nil
        say(whom .. ": rating removed. " .. KEPT)
    elseif tidy == "" then
        entry.note = nil
        say(whom .. ": note removed. " .. KEPT)
    else
        entry.note = ns.String(tidy)
        say(whom .. ": note kept. " .. KEPT)
    end
end
