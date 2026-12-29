"""Read-only Hearthstone Battlegrounds Power.log live tracker & tactical advisor (Scheme B v2).

100% read-only: opens only text logs under Hearthstone's Logs/ folder (never touches
game memory, network, or input). Reuses Season 15 `cards.json` for Chinese card names.

Verified against real Season 15 (37.2.2) Power.log / Power_old.log captures:
- Exact local_pid & bob_pid from `Player EntityID=... PlayerID=... GameAccountId=[hi=...]`
- Exact Turn 0 4-pick Hero Select (`ChoiceType=MULLIGAN`), Timewarp Tavern (`BG34_BlackMarket`),
  and Discover/Triple choices (`DebugPrintEntityChoices` / `DebugPrintEntitiesChosen`)
- Exact Tavern Shop (`CONTROLLER == bob_pid`, `ZONE == PLAY`, `ZONE_POSITION 1..7`,
  `CARDTYPE in (MINION, BATTLEGROUND_SPELL)`) with Attack/Health/Tier/Frozen!
- Exact Board (`CONTROLLER == local_pid`) & Hand (`ZONE == HAND`) with slot dedup
- Exact live upgrade cost from `TB_BaconShopTechUp0*_Button` (`tag=COST`)
- Exact Turn, Gold/MaxGold (`RESOURCES - RESOURCES_USED + TEMP_RESOURCES`), Alive count
"""

import json
import re
import threading
import time
from collections import Counter
import os
from pathlib import Path


def detect_log_root() -> Path:
    """Auto-detect Hearthstone Logs directory across OSes; override with HS_LOG_ROOT env var."""
    env = os.environ.get("HS_LOG_ROOT", "").strip()
    if env:
        return Path(env)
    candidates = [
        Path(r"C:\Program Files (x86)\Hearthstone\Logs"),
        Path(r"C:\Program Files\Hearthstone\Logs"),
        Path(r"D:\Hearthstone\Logs"),
        Path(r"E:\Hearthstone\Logs"),
        Path(r"D:\Games\Hearthstone\Logs"),
        Path(r"C:\Games\Hearthstone\Logs"),
        Path("/Applications/Hearthstone/Logs"),
        Path.home() / ".local/share/Steam/steamapps/compatdata" / "Hearthstone/Logs",
    ]
    for c in candidates:
        if c.exists():
            return c
    return candidates[0]


LOG_ROOT = detect_log_root()
CARDS_JSON = Path(__file__).resolve().parent / "AutoTavern/crates/taverngym/data/cards.json"

RE_PLAYER_HDR = re.compile(
    r"Player\s+EntityID=(\d+)\s+PlayerID=(\d+)\s+GameAccountId=\[hi=(\d+)\s+lo=(\d+)\]"
)
RE_PLAYER_NAME = re.compile(r"PlayerID=(\d+),\s*PlayerName=(.+)$")
RE_ENTITY_HEADER = re.compile(
    r"(?:TAG_CHANGE\s+Entity=|FULL_ENTITY\s+-\s+(?:Creating|Updating)\s+|SHOW_ENTITY\s+-\s+Updating\s+Entity=)"
    r"(\[[^\]]+\]|[^\s]+)"
)
RE_INLINE_TAG = re.compile(r"tag=(\w+)\s+value=(\S+)")
RE_POWER_LINE = re.compile(r"PowerTaskList\.DebugPrintPower\(\)\s*-\s*(.+)$")
RE_CHOICE_HDR = re.compile(
    r"DebugPrintEntityChoices\(\)\s*-\s*id=(\d+)\s+Player=(.+?)\s+TaskList=\d+\s+ChoiceType=(\w+)"
)
RE_CHOICE_SRC = re.compile(r"DebugPrintEntityChoices\(\)\s*-\s*Source=(\[[^\]]+\]|[^\s]+)")
RE_CHOICE_ENT = re.compile(r"DebugPrintEntityChoices\(\)\s*-\s*Entities\[\d+\]=(\[[^\]]+\])")
RE_CHOICE_DONE = re.compile(r"(?:SendChoices\(\)\s*-\s*id=(\d+)|DebugPrintEntitiesChosen\(\)\s*-\s*id=(\d+))")
RE_BLOCK_ATTACK = re.compile(r"BLOCK_START\s+BlockType=ATTACK\s+Entity=(\[[^\]]+\]|\S+)")
RE_BLOCK_PLAY = re.compile(r"BLOCK_START\s+BlockType=PLAY\s+Entity=(\[[^\]]+\]|\S+)")


def find_last_create_game_offset(path: Path, max_scan_bytes: int = 128_000_000) -> int:
    """Scan backward from EOF in 4 MB chunks to find the last PowerTaskList CREATE_GAME line.

    Guarantees `Player EntityID` / `bob_pid` / `local_pid` headers are never skipped in >12 MB logs.
    """
    sz = path.stat().st_size
    if sz <= 12_000_000:
        return 0
    needle = b"CREATE_GAME"
    ptl_tag = b"PowerTaskList.DebugPrintPower()"
    chunk = 4_000_000
    pos = sz
    scanned = 0
    overlap = b""
    while pos > 0 and scanned < max_scan_bytes:
        read_sz = min(chunk, pos)
        pos -= read_sz
        scanned += read_sz
        with path.open("rb") as f:
            f.seek(pos)
            buf = f.read(read_sz) + overlap
        search_end = len(buf)
        while True:
            idx = buf.rfind(needle, 0, search_end)
            if idx == -1:
                break
            nl = buf.rfind(b"\n", 0, idx)
            nl_end = buf.find(b"\n", idx)
            line_start = nl + 1 if nl != -1 else 0
            line_end = nl_end if nl_end != -1 else len(buf)
            line = buf[line_start:line_end]
            if ptl_tag in line:
                return pos + line_start
            search_end = line_start
        overlap = buf[:512]
    return max(0, sz - 12_000_000)

COMBAT_KW_TAGS = (
    "TAUNT",
    "DIVINE_SHIELD",
    "WINDFURY",
    "MEGA_WINDFURY",
    "REBORN",
    "VENOMOUS",
    "POISONOUS",
    "STEALTH",
)


def load_card_meta():
    names, tiers = {}, {}
    try:
        raw = json.loads(CARDS_JSON.read_text(encoding="utf-8"))
        for c in raw.get("cards", []):
            cid = c.get("id", "")
            if cid:
                names[cid] = c.get("name_zh") or c.get("name") or cid
                tiers[cid] = int(c.get("tier") or 0)
    except Exception:
        pass
    return names, tiers


def base_card_id(cid: str) -> str:
    if not cid:
        return ""
    if cid.endswith("_G"):
        return cid[:-2]
    return re.sub(r"_SKIN_[A-Z0-9]+$", "", cid)


def parse_entity_token(tok: str) -> dict:
    if tok.startswith("[") and tok.endswith("]"):
        d = {}
        # entityName can contain spaces in rare cards, match up to ` id=`
        nm = re.search(r"entityName=(.*?)\s+id=(\d+)", tok)
        if nm:
            d["entityName"] = nm.group(1).strip()
            d["id"] = int(nm.group(2))
        for m in re.finditer(r"(zone|zonePos|cardId|player)=([^\s\]]+)", tok):
            d[m.group(1)] = m.group(2)
        if "id" not in d:
            im = re.search(r"\bid=(\d+)", tok)
            if im:
                d["id"] = int(im.group(1))
        return d
    return {"raw": tok}


def is_hero_card(ent: dict) -> bool:
    cid = ent.get("cardId", "")
    if (
        not cid
        or "HERO" not in cid
        or "HERO_POWER" in cid
        or "HERO_PH" in cid
        or "KelThuzad" in cid
        or "_Buddy" in cid
    ):
        return False
    ct = ent["tags"].get("CARDTYPE", "")
    if ct and ct != "HERO":
        return False
    if re.search(r"HERO_\d+p", cid):
        return False
    return True


def find_latest_power_log():
    if not LOG_ROOT.exists():
        return None, False
    dirs = sorted(
        [d for d in LOG_ROOT.iterdir() if d.is_dir() and d.name.startswith("Hearthstone_")],
        key=lambda d: d.stat().st_mtime,
        reverse=True,
    )
    for d in dirs[:6]:
        p = d / "Power.log"
        if p.exists() and p.stat().st_size > 0:
            return p, True
        po = d / "Power_old.log"
        if po.exists() and po.stat().st_size > 0:
            return po, False
    return None, False


class HSLogTracker:
    def __init__(self, combat_sim=None, record_replays: bool = False):
        self.card_names, self.card_tiers = load_card_meta()
        self.combat_sim = combat_sim
        self.record_replays = bool(record_replays)
        self._sim_seq = 0
        self.lock = threading.Lock()
        self.log_path = None
        self.is_active_name = False
        self.file_pos = 0
        self.last_update_ts = 0.0
        self.reset_game()
        self._stop = False
        self._thread = None

    def reset_game(self):
        self.entities = {}  # eid -> {id, cardId, name, tags}
        self.current_eid = None
        self.turn = 0
        self.game_turn = 0
        self.current_step = ""
        self.local_pid = None
        self.bob_pid = None
        self.local_name = None
        self.player_names = {}  # pid -> name
        self.resources = 0
        self.resources_used = 0
        self.temp_resources = 0
        self.events_seen = 0
        self.activate_used_eids = set()
        # Active pending choice (hero select / Timewarp Tavern / Discover)
        self._parsing_choice = None
        self.active_choice = None
        self.hero_options = []  # Turn 0 hero select cards (kept until local hero enters PLAY)
        # Combat tracking (HDT-style Monte Carlo win-rate simulation)
        self.in_combat = False
        self.combat_frozen = False
        self.combat_opp_eid = None
        self.combat_opp_name = ""
        self.combat_opp_tier = 1
        self.combat_opp_hp = 30
        self.combat_opp_armor = 0
        self.combat_snapshot = None
        self.combat_pre_snapshot = None
        self.combat_result = None
        self.last_combat = None
        self.replay_rounds = []
        self._pending_round = None
        self._pending_opp_eid = None
        self.game_complete = False
        self.astral_counts = {}  # pid -> BG_TTN_401pe TAG_SCRIPT_DATA_NUM_1
        self._sim_seq += 1

    def start(self):
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop = True

    def _run_loop(self):
        while not self._stop:
            try:
                self.poll_once()
            except Exception as e:
                print("HSLogTracker err:", e)
            time.sleep(0.75)

    def poll_once(self, force_path: Path = None):
        if force_path is not None:
            path, is_live_name = force_path, (force_path.name == "Power.log")
        else:
            path, is_live_name = find_latest_power_log()
        if path is None:
            return

        if self.log_path != path:
            with self.lock:
                self.log_path = path
                self.is_active_name = is_live_name
                self.reset_game()
                self.file_pos = find_last_create_game_offset(path)

        sz = path.stat().st_size
        if sz < self.file_pos:
            self.file_pos = 0
        if sz == self.file_pos:
            return

        with path.open("r", encoding="utf-8", errors="replace") as f:
            f.seek(self.file_pos)
            data = f.read()
            self.file_pos = f.tell()

        if not data:
            return
        with self.lock:
            for line in data.splitlines():
                self._process_line(line)
            self.last_update_ts = time.time()

    def _ensure_entity(self, eid: int):
        if eid not in self.entities:
            self.entities[eid] = {"id": eid, "cardId": "", "name": "", "tags": {}}
        return self.entities[eid]

    def _process_line(self, line: str):
        # 1. Player identity lines (gives EXACT local_pid & bob_pid before Turn 0!)
        if "Player EntityID=" in line and "GameAccountId=" in line:
            pm = RE_PLAYER_HDR.search(line)
            if pm:
                p_eid, pid, hi = int(pm.group(1)), int(pm.group(2)), int(pm.group(3))
                ent = self._ensure_entity(p_eid)
                ent["tags"]["CARDTYPE"] = "PLAYER"
                ent["tags"]["CONTROLLER"] = str(pid)
                if hi == 0:
                    self.bob_pid = pid
                else:
                    self.local_pid = pid
            return
        if "DebugPrintGame()" in line and "PlayerID=" in line:
            nm = RE_PLAYER_NAME.search(line)
            if nm:
                pid, name = int(nm.group(1)), nm.group(2).strip()
                self.player_names[pid] = name
                if self.local_pid == pid:
                    self.local_name = name
            return

        # 2. Choice blocks (Turn 0 Hero Select, Timewarp Tavern, Discover, Triple Reward)
        if "DebugPrintEntityChoices()" in line:
            hm = RE_CHOICE_HDR.search(line)
            if hm:
                cid, pname, ctype = int(hm.group(1)), hm.group(2).strip(), hm.group(3)
                if pname and pname != "GameEntity":
                    self.local_name = pname
                self._parsing_choice = {
                    "id": cid,
                    "type": ctype,
                    "source_card": "",
                    "kind": "hero_select" if ctype == "MULLIGAN" else "discover",
                    "entities": [],
                }
                self.active_choice = self._parsing_choice
                return
            if self._parsing_choice is not None:
                sm = RE_CHOICE_SRC.search(line)
                if sm:
                    sinfo = parse_entity_token(sm.group(1))
                    sc = sinfo.get("cardId", "")
                    self._parsing_choice["source_card"] = sc
                    if sc == "BG34_BlackMarket":
                        self._parsing_choice["kind"] = "timewarp"
                    return
                em = RE_CHOICE_ENT.search(line)
                if em:
                    einfo = parse_entity_token(em.group(1))
                    card_id = einfo.get("cardId", "")
                    p_str = einfo.get("player", "")
                    if p_str:
                        try:
                            p_val = int(p_str)
                            if p_val > 0 and self.local_pid is None:
                                self.local_pid = p_val
                        except Exception:
                            pass
                    eid = einfo.get("id")
                    name = einfo.get("entityName", "")
                    if isinstance(eid, int):
                        ent = self._ensure_entity(eid)
                        if card_id:
                            ent["cardId"] = card_id
                        if name:
                            ent["name"] = name
                        if einfo.get("zone"):
                            ent["tags"]["ZONE"] = einfo["zone"]
                        if p_str:
                            ent["tags"]["CONTROLLER"] = p_str
                        if self._parsing_choice["kind"] == "hero_select":
                            ent["tags"]["CARDTYPE"] = "HERO"
                    if card_id:
                        item = {
                            "id": eid,
                            "cardId": card_id,
                            "name_zh": self._cname_by_id(card_id, name),
                        }
                        self._parsing_choice["entities"].append(item)
                        if self._parsing_choice["kind"] == "hero_select":
                            self.hero_options = list(self._parsing_choice["entities"])
                    return
            return

        dm = RE_CHOICE_DONE.search(line)
        if dm:
            done_id = int(dm.group(1) or dm.group(2))
            if self.active_choice and self.active_choice["id"] == done_id:
                if self.active_choice["kind"] == "hero_select":
                    self.hero_options = []
                self.active_choice = None
                self._parsing_choice = None
            return

        # 3. Also catch GameEntity TURN from GameState stream (fires immediately at turn start!)
        if "GameState.DebugPrintPower()" in line:
            if "CREATE_GAME" in line:
                # Reset only if a new game truly starts
                self.reset_game()
                return
            if "Entity=GameEntity" in line and "tag=TURN" in line:
                tm = RE_INLINE_TAG.search(line)
                if tm:
                    try:
                        self.game_turn = max(self.game_turn, int(tm.group(2)))
                    except Exception:
                        pass
            return

        if "PowerTaskList.DebugPrintPower()" not in line:
            return
        m_body = RE_POWER_LINE.search(line)
        if not m_body:
            return
        body = m_body.group(1)

        if "CREATE_GAME" in body:
            self.reset_game()
            return

        if body.startswith("BLOCK_START BlockType=PLAY "):
            self.current_eid = None
            pm = RE_BLOCK_PLAY.search(body)
            if pm and not self.in_combat:
                pinfo = parse_entity_token(pm.group(1))
                peid = pinfo.get("id")
                pzone = pinfo.get("zone", "")
                pplayer = pinfo.get("player", "")
                if (
                    isinstance(peid, int)
                    and pzone == "PLAY"
                    and self.local_pid is not None
                    and pplayer == str(self.local_pid)
                ):
                    ent_p = self.entities.get(peid)
                    if ent_p and ent_p["tags"].get("CARDTYPE") == "MINION":
                        self.activate_used_eids.add(peid)
            return

        if body.startswith("BLOCK_START BlockType=ATTACK"):
            self.current_eid = None
            if self.in_combat and not self.combat_frozen:
                am = RE_BLOCK_ATTACK.search(body)
                first_atk = None
                if am:
                    ainfo = parse_entity_token(am.group(1))
                    ap_str = ainfo.get("player")
                    aeid = ainfo.get("id")
                    apid = None
                    if ap_str:
                        try:
                            apid = int(ap_str)
                        except Exception:
                            apid = None
                    if apid is None and isinstance(aeid, int) and aeid in self.entities:
                        apid = self._stat(self.entities[aeid], "CONTROLLER", 0) or None
                    if apid is not None:
                        if self.local_pid is not None and apid == self.local_pid:
                            first_atk = 0
                        elif self.bob_pid is not None and apid == self.bob_pid:
                            first_atk = 1
                self._freeze_and_sim_combat(first_atk)
            return

        if body.startswith("tag="):
            tm = RE_INLINE_TAG.search(body)
            if tm and self.current_eid is not None:
                ent = self._ensure_entity(self.current_eid)
                k, v = tm.group(1), tm.group(2)
                ent["tags"][k] = v
                self._on_tag(ent, k, v)
            return

        if (
            body.startswith("FULL_ENTITY - Creating ")
            or body.startswith("FULL_ENTITY - Updating ")
            or body.startswith("SHOW_ENTITY - Updating ")
        ):
            id_m = re.search(r"ID=(\d+)|id=(\d+)", body)
            cid_m = re.search(r"CardID=(\S+)|cardId=(\S+)", body)
            if id_m:
                eid = int(id_m.group(1) or id_m.group(2))
                ent = self._ensure_entity(eid)
                bm = re.search(r"(\[[^\]]+\])", body)
                if bm:
                    binfo = parse_entity_token(bm.group(1))
                    if binfo.get("entityName"):
                        ent["name"] = binfo["entityName"]
                    is_full_update = body.startswith("FULL_ENTITY - ")
                    if binfo.get("zone") and (is_full_update or "ZONE" not in ent["tags"]):
                        ent["tags"]["ZONE"] = binfo["zone"]
                    if binfo.get("zonePos") and (is_full_update or "ZONE_POSITION" not in ent["tags"]):
                        ent["tags"]["ZONE_POSITION"] = binfo["zonePos"]
                    if binfo.get("player") and (is_full_update or "CONTROLLER" not in ent["tags"]):
                        ent["tags"]["CONTROLLER"] = binfo["player"]
                if cid_m:
                    cid = cid_m.group(1) or cid_m.group(2)
                    if cid and cid != "None":
                        ent["cardId"] = cid
                self.current_eid = eid
                self.events_seen += 1
                # Detect combat start: opponent's Hero spawned under bob_pid!
                # Guard against T0 6/8 preview hero spawns before Turn 1/2.
                if (
                    body.startswith("FULL_ENTITY - Updating ")
                    and self.bob_pid is not None
                    and self._stat(ent, "CONTROLLER") == self.bob_pid
                    and ent["tags"].get("ZONE") == "PLAY"
                    and self.game_turn >= 2
                    and self.current_step != "BEGIN_MULLIGAN"
                    and is_hero_card(ent)
                ):
                    self.in_combat = True
                    self.combat_frozen = False
                    self.combat_opp_eid = eid
                    self.combat_opp_name = self._cname(ent)
                    self.combat_opp_tier = max(1, self._stat(ent, "PLAYER_TECH_LEVEL", 1))
                    hp_m = self._stat(ent, "HEALTH", 30)
                    dm_m = self._stat(ent, "DAMAGE", 0)
                    self.combat_opp_hp = max(1, hp_m - dm_m)
                    self.combat_opp_armor = max(0, self._stat(ent, "ARMOR", 0))
                    # Clear previous opponent's BG_TTN_401pe counter on reused bob_pid!
                    self.astral_counts.pop(self.bob_pid, None)
                    self.combat_snapshot = None
                    self.combat_pre_snapshot = None
                    self.combat_result = {
                        "active": True,
                        "status": "pending_start",
                        "opp_hero_zh": self.combat_opp_name,
                        "opp_tier": self.combat_opp_tier,
                        "my_count": 0,
                        "opp_count": 0,
                    }
                    self._sim_seq += 1
            return

        if body.startswith("HIDE_ENTITY "):
            hm = re.search(r"Entity=(\[[^\]]+\]|\S+)", body)
            if hm:
                hinfo = parse_entity_token(hm.group(1))
                heid = hinfo.get("id")
                if isinstance(heid, int) and heid in self.entities:
                    self.entities[heid]["tags"]["ZONE"] = "SETASIDE"
            return

        if body.startswith("TAG_CHANGE "):
            self.current_eid = None
            em = RE_ENTITY_HEADER.search(body)
            tm = RE_INLINE_TAG.search(body)
            if not (em and tm):
                return
            info = parse_entity_token(em.group(1))
            k, v = tm.group(1), tm.group(2)
            eid = info.get("id")
            if isinstance(eid, int):
                ent = self._ensure_entity(eid)
                if info.get("cardId") and not ent["cardId"]:
                    ent["cardId"] = info["cardId"]
                if info.get("entityName") and not ent["name"]:
                    ent["name"] = info["entityName"]
                # IMPORTANT: Hearthstone stamps stale [zone=PLAY zonePos=X] headers on
                # follow-up TAG_CHANGE lines even AFTER tag=ZONE value=REMOVEDFROMGAME!
                # Only seed ZONE / ZONE_POSITION / CONTROLLER from header if unseen.
                if info.get("zone") and "ZONE" not in ent["tags"]:
                    ent["tags"]["ZONE"] = info["zone"]
                if info.get("zonePos") and "ZONE_POSITION" not in ent["tags"]:
                    ent["tags"]["ZONE_POSITION"] = info["zonePos"]
                if info.get("player") and "CONTROLLER" not in ent["tags"]:
                    ent["tags"]["CONTROLLER"] = info["player"]
                ent["tags"][k] = v
                self._on_tag(ent, k, v)
            else:
                raw = info.get("raw", "")
                if raw == "GameEntity" and k == "STATE" and v == "COMPLETE":
                    self.game_complete = True
                    self._finalize_pending_round()
                    if self.in_combat and self.combat_result and self.combat_result.get("status") == "done":
                        done_c = dict(self.combat_result)
                        done_c["active"] = False
                        self.last_combat = done_c
                    self.in_combat = False
                    self.combat_frozen = False
                elif raw == "GameEntity" and k == "TURN":
                    try:
                        self.game_turn = max(self.game_turn, int(v))
                    except Exception:
                        pass
                elif raw == "GameEntity" and k == "STEP":
                    self.current_step = v
                    # Capture pre-start board right at MAIN_START during combat (before Start-of-Combat triggers!)
                    if self.record_replays and v == "MAIN_START" and self.in_combat and self.combat_pre_snapshot is None:
                        self._capture_pre_start_snapshot()
                    # NOTE: In long overflow-Undead combats (e.g. T28 15K/13K), Blizzard's server
                    # emits STEP=MAIN_ACTION *inside* combat before the first ATTACK! Only end combat
                    # at actual end-of-phase/turn steps.
                    if v in ("MAIN_END", "MAIN_CLEANUP", "MAIN_NEXT", "MAIN_READY", "FINAL_WRAPUP", "FINAL_GAMEOVER"):
                        if v in ("MAIN_CLEANUP", "MAIN_NEXT", "MAIN_READY", "FINAL_WRAPUP", "FINAL_GAMEOVER"):
                            # Damage/armor/leaderboard tags finish syncing after MAIN_END!
                            self._finalize_pending_round()
                        if self.in_combat:
                            if self.combat_result and self.combat_result.get("status") == "done":
                                done_c = dict(self.combat_result)
                                done_c["active"] = False
                                self.last_combat = done_c
                            self.in_combat = False
                            self.combat_frozen = False
                            self.combat_opp_eid = None
                            self.combat_result = None
                        if v == "MAIN_READY":
                            self.activate_used_eids.clear()
                elif raw and self.local_name and raw == self.local_name:
                    self._apply_player_stat_tag(k, v)
                elif raw and "#" in raw and self.local_name is None:
                    self.local_name = raw
                    self._apply_player_stat_tag(k, v)
            self.events_seen += 1

    def _apply_player_stat_tag(self, k: str, v: str):
        try:
            iv = int(v)
        except Exception:
            return
        if k == "TURN" and iv > 0:
            self.turn = max(self.turn, iv)
        elif k == "RESOURCES" and 0 <= iv <= 30:
            self.resources = iv
        elif k == "RESOURCES_USED" and 0 <= iv <= 30:
            self.resources_used = iv
        elif k == "TEMP_RESOURCES" and 0 <= iv <= 30:
            self.temp_resources = iv

    def _on_tag(self, ent: dict, k: str, v: str):
        try:
            pid = int(ent["tags"].get("CONTROLLER", 0))
            iv = int(v)
        except Exception:
            return
        if ent["tags"].get("CARDTYPE") == "PLAYER":
            if self.local_pid is not None and pid == self.local_pid:
                self._apply_player_stat_tag(k, v)
        # Track Astral Automaton scaling counter (BG_TTN_401pe TAG_SCRIPT_DATA_NUM_1) per player!
        if ent.get("cardId") == "BG_TTN_401pe" and k in ("TAG_SCRIPT_DATA_NUM_1", "CONTROLLER"):
            c_pid = self._stat(ent, "CONTROLLER", 0)
            n_val = self._stat(ent, "TAG_SCRIPT_DATA_NUM_1", -1)
            if c_pid > 0 and n_val >= 0:
                self.astral_counts[c_pid] = max(self.astral_counts.get(c_pid, 0), n_val)
        if self.in_combat and self.combat_opp_eid is not None and ent["id"] == self.combat_opp_eid:
            if k == "PLAYER_TECH_LEVEL" and iv >= 1:
                self.combat_opp_tier = iv
            elif k in ("HEALTH", "DAMAGE"):
                hp_m = self._stat(ent, "HEALTH", 30)
                dm_m = self._stat(ent, "DAMAGE", 0)
                self.combat_opp_hp = max(1, hp_m - dm_m)
            elif k == "ARMOR" and iv >= 0:
                self.combat_opp_armor = iv
            if self.combat_result is not None and self.combat_result.get("status") == "pending_start":
                self.combat_result["opp_tier"] = self.combat_opp_tier

    def _find_local_hero(self):
        all_local = [
            e for e in self.entities.values()
            if is_hero_card(e) and (self.local_pid is None or self._stat(e, "CONTROLLER") == self.local_pid)
        ]
        if self.local_pid is not None and all_local:
            # Prefer real played hero (PLAY/GRAVEYARD) over SETASIDE preview/copy entities
            # (fixes final placement=#1 from SETASIDE copy vs real #2 on GRAVEYARD entity!)
            play_cands = [h for h in all_local if h["tags"].get("ZONE") == "PLAY"]
            if play_cands:
                return max(play_cands, key=lambda h: (self._stat(h, "PLAYER_TECH_LEVEL"), -h["id"]))
            gy_cands = [h for h in all_local if h["tags"].get("ZONE") == "GRAVEYARD" and self._stat(h, "PLAYER_TECH_LEVEL") >= 1]
            if gy_cands:
                return max(gy_cands, key=lambda h: (self._stat(h, "PLAYER_TECH_LEVEL"), -h["id"]))
            return max(all_local, key=lambda h: (self._stat(h, "PLAYER_TECH_LEVEL"), -h["id"]))
        hero_play = [
            e for e in self.entities.values()
            if is_hero_card(e) and e["tags"].get("ZONE") == "PLAY"
        ]
        if hero_play:
            return max(hero_play, key=lambda h: (self._stat(h, "PLAYER_TECH_LEVEL"), -h["id"]))
        return None

    def _find_hero_power_card(self, pid: int) -> str:
        if not pid:
            return ""
        hp_ents = [
            e for e in self.entities.values()
            if e["tags"].get("CARDTYPE") == "HERO_POWER"
            and e["tags"].get("ZONE") == "PLAY"
            and self._stat(e, "CONTROLLER") == pid
        ]
        if not hp_ents:
            return ""
        return max(hp_ents, key=lambda x: x["id"]).get("cardId", "")

    def _build_hand_list(self, pid: int) -> list:
        hand = []
        if not pid:
            return hand
        for e in self.entities.values():
            cid = e.get("cardId", "")
            if (
                e["tags"].get("ZONE") == "HAND"
                and cid
                and "HERO" not in cid
                and not cid.startswith("TB_Bacon")
                and self._stat(e, "CONTROLLER") == pid
            ):
                ct_h = e["tags"].get("CARDTYPE", "")
                is_sp = "SPELL" in ct_h
                hand.append({
                    "cardId": cid,
                    "baseId": base_card_id(cid),
                    "name_zh": self._cname(e),
                    "type": "spell" if is_sp else "minion",
                    "atk": self._stat(e, "ATK", 0),
                    "hp": max(0, self._stat(e, "HEALTH", 0) - self._stat(e, "DAMAGE", 0)),
                    "cost": self._stat(e, "COST", 1 if is_sp else 3),
                    "tier": self._stat(e, "TECH_LEVEL", self.card_tiers.get(cid, 0)),
                    "golden": cid.endswith("_G") or self._stat(e, "PREMIUM", 0) == 1,
                    "keywords": [t for t in COMBAT_KW_TAGS if self._stat(e, t, 0) >= 1],
                })
        return hand

    def _capture_pre_start_snapshot(self):
        pid = self.local_pid or 0
        bob_pid = self.bob_pid or 0
        if not pid or not bob_pid or bob_pid == pid:
            return
        my_b = self._slot_cards(pid, ("MINION",))
        opp_b = self._slot_cards(bob_pid, ("MINION",))
        if my_b or opp_b:
            self.combat_pre_snapshot = {
                "my_board": my_b,
                "opp_board": opp_b,
                "my_astral_count": int(self.astral_counts.get(pid, 0)),
                "opp_astral_count": int(self.astral_counts.get(bob_pid, 0)),
            }

    def _finalize_pending_round(self):
        if not self.record_replays or self._pending_round is None:
            self._pending_round = None
            self._pending_opp_eid = None
            return
        rd = self._pending_round
        opp_eid = self._pending_opp_eid
        self._pending_round = None
        self._pending_opp_eid = None
        local_hero = self._find_local_hero()
        my_after_hp = max(0, self._stat(local_hero, "HEALTH", 30) - self._stat(local_hero, "DAMAGE", 0)) if local_hero else rd["my_hp"]
        my_after_armor = max(0, self._stat(local_hero, "ARMOR", 0)) if local_hero else rd["my_armor"]
        opp_ent = self.entities.get(opp_eid) if opp_eid is not None else None
        opp_after_hp = max(0, self._stat(opp_ent, "HEALTH", 30) - self._stat(opp_ent, "DAMAGE", 0)) if opp_ent else rd["opp_hp"]
        opp_after_armor = max(0, self._stat(opp_ent, "ARMOR", 0)) if opp_ent else rd["opp_armor"]
        my_lost = max(0, (rd["my_hp"] + rd["my_armor"]) - (my_after_hp + my_after_armor))
        # Trust the combat opponent entity directly first; only consult SETASIDE leaderboard entity
        # if BOTH my_lost and opp_lost look like 0 (prevents stale leaderboard armor deltas from
        # turning a real loss into a fake win, e.g. Chromie R05 T6!).
        opp_lost = max(0, (rd["opp_hp"] + rd["opp_armor"]) - (opp_after_hp + opp_after_armor))
        if my_lost == 0 and opp_lost == 0:
            opp_base = base_card_id(rd.get("opp_hero_card_id", ""))
            if opp_base and self.bob_pid is not None:
                lb_cands = [
                    e for e in self.entities.values()
                    if is_hero_card(e)
                    and self._stat(e, "CONTROLLER") == self.bob_pid
                    and e["tags"].get("ZONE") == "SETASIDE"
                    and base_card_id(e.get("cardId", "")) == opp_base
                ]
                if lb_cands:
                    lb = lb_cands[0]
                    lb_hp = max(0, self._stat(lb, "HEALTH", 30) - self._stat(lb, "DAMAGE", 0))
                    lb_ar = max(0, self._stat(lb, "ARMOR", 0))
                    lb_lost = max(0, (rd["opp_hp"] + rd["opp_armor"]) - (lb_hp + lb_ar))
                    if 0 < lb_lost <= 45:
                        opp_after_hp, opp_after_armor = lb_hp, lb_ar
                        opp_lost = lb_lost
        # In Battlegrounds only ONE hero can take combat damage per round.
        # If an opponent's combat copy clears ARMOR to 0 during cleanup (e.g. Chromie R05 T6),
        # ignore fake opp armor loss when my_hero actually took real HP/armor damage!
        opp_dmg_after = self._stat(opp_ent, "DAMAGE", 0) if opp_ent else 0
        opp_dmg_before = max(0, 30 - rd["opp_hp"])
        if my_lost > 0 and opp_lost > 0 and opp_dmg_after <= opp_dmg_before:
            opp_lost = 0
        if opp_lost > 0 and my_lost == 0:
            outcome, dmg = "win", opp_lost
        elif my_lost > 0 and opp_lost == 0:
            outcome, dmg = "loss", my_lost
        elif my_lost == 0 and opp_lost == 0:
            outcome, dmg = "tie", 0
        else:
            outcome, dmg = ("win", opp_lost) if opp_lost > my_lost else ("loss", my_lost)
        rd["actual_outcome"] = outcome
        rd["actual_dmg"] = int(dmg)
        rd["my_after_eff_hp"] = int(my_after_hp + my_after_armor)
        rd["opp_after_eff_hp"] = int(opp_after_hp + opp_after_armor)
        self.replay_rounds.append(rd)

    def _freeze_and_sim_combat(self, first_atk):
        """Freeze both boards right before the first attack & launch async Monte Carlo sim."""
        pid = self.local_pid or 0
        bob_pid = self.bob_pid or 0
        my_board = self._slot_cards(pid, ("MINION",)) if pid else []
        opp_board = self._slot_cards(bob_pid, ("MINION",)) if (bob_pid and bob_pid != pid) else []
        if not my_board and not opp_board:
            return
        self.combat_frozen = True
        local_hero = self._find_local_hero()
        my_tier = max(1, self._stat(local_hero, "PLAYER_TECH_LEVEL", 1)) if local_hero else 1
        my_hp = max(1, self._stat(local_hero, "HEALTH", 30) - self._stat(local_hero, "DAMAGE", 0)) if local_hero else 30
        my_armor = max(0, self._stat(local_hero, "ARMOR", 0)) if local_hero else 0
        turn = max(self.turn, (self.game_turn + 1) // 2, 1)
        my_hp_card = self._find_hero_power_card(pid)
        opp_hp_card = self._find_hero_power_card(bob_pid)
        snap = {
            "turn": turn,
            "my_board": my_board,
            "opp_board": opp_board,
            "my_tier": my_tier,
            "opp_tier": max(1, self.combat_opp_tier),
            "my_hp": my_hp,
            "my_armor": my_armor,
            "opp_hp": max(1, self.combat_opp_hp),
            "opp_armor": max(0, self.combat_opp_armor),
            "first_attacker": first_atk,
            "opp_hero_zh": self.combat_opp_name or "对手",
            "my_hero_power": my_hp_card,
            "opp_hero_power": opp_hp_card,
            "my_astral_count": int(self.astral_counts.get(pid, 0)),
            "opp_astral_count": int(self.astral_counts.get(bob_pid, 0)),
        }
        self.combat_snapshot = snap
        if self.record_replays:
            opp_ent = self.entities.get(self.combat_opp_eid) if self.combat_opp_eid is not None else None
            pre = self.combat_pre_snapshot or {}
            self._pending_opp_eid = self.combat_opp_eid
            self._pending_round = dict(snap, **{
                "round_idx": len(self.replay_rounds) + 1,
                "my_hero_zh": self._cname(local_hero) if local_hero else "我方",
                "my_hero_card_id": local_hero.get("cardId", "") if local_hero else "",
                "opp_hero_card_id": opp_ent.get("cardId", "") if opp_ent else "",
                "my_hand": self._build_hand_list(pid),
                "pre_my_board": pre.get("my_board") or my_board,
                "pre_opp_board": pre.get("opp_board") or opp_board,
                "pre_my_astral": int(pre.get("my_astral_count", snap["my_astral_count"])),
                "pre_opp_astral": int(pre.get("opp_astral_count", snap["opp_astral_count"])),
                "actual_outcome": "unknown",
                "actual_dmg": 0,
            })
        self._sim_seq += 1
        seq = self._sim_seq
        base = {
            "active": True,
            "status": "computing",
            "turn": turn,
            "opp_hero_zh": snap["opp_hero_zh"],
            "opp_tier": snap["opp_tier"],
            "my_count": len(my_board),
            "opp_count": len(opp_board),
            "first_attacker": first_atk,
        }
        self.combat_result = base
        if self.combat_sim is None:
            return

        def _worker():
            try:
                res = self.combat_sim.simulate(snap, n=1000)
                with self.lock:
                    if seq == self._sim_seq:
                        merged = dict(base)
                        merged.update(res)
                        merged["active"] = self.in_combat
                        self.combat_result = merged
                        self.last_combat = dict(merged, active=False)
            except Exception as e:
                print("combat_sim err:", e)
                with self.lock:
                    if seq == self._sim_seq:
                        err_r = dict(base)
                        err_r["status"] = "error"
                        err_r["error"] = str(e)
                        self.combat_result = err_r

        threading.Thread(target=_worker, daemon=True).start()

    def _cname_by_id(self, cid: str, fallback: str = "") -> str:
        if cid in self.card_names:
            return self.card_names[cid]
        bc = base_card_id(cid)
        if bc in self.card_names:
            return self.card_names[bc]
        return fallback or cid or "未知卡牌"

    def _cname(self, ent: dict) -> str:
        return self._cname_by_id(ent.get("cardId", ""), ent.get("name", ""))

    def _stat(self, ent: dict, key: str, default: int = 0) -> int:
        try:
            return int(ent["tags"].get(key, default))
        except Exception:
            return default

    def _slot_cards(self, pid: int, allowed_types: tuple) -> list:
        """Return deduplicated cards currently in PLAY slots 1..7 for controller `pid`."""
        slot_map = {}
        for e in self.entities.values():
            cid = e.get("cardId", "")
            ct = e["tags"].get("CARDTYPE", "")
            if (
                e["tags"].get("ZONE") == "PLAY"
                and cid
                and ct in allowed_types
                and "HERO" not in cid
                and not cid.startswith("TB_Bacon")
                and not e["tags"].get("ATTACHED")
                and self._stat(e, "CONTROLLER") == pid
            ):
                if ct == "MINION" and self._stat(e, "DAMAGE", 0) >= max(1, self._stat(e, "HEALTH", 1)):
                    continue
                zpos = self._stat(e, "ZONE_POSITION", 0)
                if 1 <= zpos <= 7:
                    prev = slot_map.get(zpos)
                    if prev is None or e["id"] > prev["id"]:
                        slot_map[zpos] = e
        out = []
        for pos in sorted(slot_map.keys()):
            e = slot_map[pos]
            cid = e.get("cardId", "")
            ct = e["tags"].get("CARDTYPE", "MINION")
            atk = self._stat(e, "ATK", 0)
            hp = max(0, self._stat(e, "HEALTH", 0) - self._stat(e, "DAMAGE", 0))
            cost = self._stat(e, "COST", 1 if ct == "BATTLEGROUND_SPELL" else 3)
            kws = [t for t in COMBAT_KW_TAGS if self._stat(e, t, 0) >= 1]
            out.append({
                "slot": pos,
                "id": e["id"],
                "cardId": cid,
                "baseId": base_card_id(cid),
                "name_zh": self._cname(e),
                "type": "spell" if ct == "BATTLEGROUND_SPELL" else "minion",
                "atk": atk,
                "hp": hp,
                "cost": cost,
                "tier": self._stat(e, "TECH_LEVEL", self.card_tiers.get(cid, 0)),
                "frozen": self._stat(e, "FROZEN", 0) == 1,
                "golden": cid.endswith("_G") or self._stat(e, "PREMIUM", 0) == 1,
                "keywords": kws,
                "activate_used": e["id"] in self.activate_used_eids,
                "has_activate_power": self._stat(e, "HAS_ACTIVATE_POWER", -1),
            })
        return out

    def copilot_payload(self) -> dict:
        with self.lock:
            if not self.log_path or self.events_seen == 0:
                return {
                    "live": True,
                    "connected": False,
                    "done": False,
                    "placement": 0,
                    "turn": 0,
                    "alive": 8,
                    "tier": 1,
                    "health": 30,
                    "armor": 0,
                    "gold": 0,
                    "max_gold": 10,
                    "chronum": 0,
                    "upgrade_price": 0,
                    "upgrade_prob": 0.0,
                    "exp_pl": 4.5,
                    "ckpt": "Power.log",
                    "params_m": 0,
                    "mood": "peek",
                    "tag": "真炉石只读 · 等待对局日志",
                    "alert": False,
                    "bubble": "打开炉石开一把酒馆战棋，猫猫会自动同步～",
                    "summary": f"监听目录：{LOG_ROOT}",
                    "shop": [],
                    "board": [],
                    "hand": [],
                    "combat": None,
                    "in_combat": False,
                    "in_hero_select": False,
                    "hero_card_id": "",
                    "hero_options": [],
                    "hp_disabled": False,
                    "top3": [{"id": -1, "label": "等待炉石战棋对局开始…", "prob": 0.0}],
                }

            # Local hero (exclude hero powers, buddies, PH, KelThuzad)
            local_hero = self._find_local_hero()

            pid = self._stat(local_hero, "CONTROLLER") if local_hero else (self.local_pid or 0)
            bob_pid = self.bob_pid or 0
            tier = max(1, self._stat(local_hero, "PLAYER_TECH_LEVEL", 1)) if local_hero else 1
            hp_max = self._stat(local_hero, "HEALTH", 30) if local_hero else 30
            dmg = self._stat(local_hero, "DAMAGE", 0) if local_hero else 0
            hp = max(0, hp_max - dmg)
            armor = self._stat(local_hero, "ARMOR", 0) if local_hero else 0
            in_hero_select = (
                self.active_choice is not None
                and self.active_choice["kind"] == "hero_select"
            ) or (local_hero is None and bool(self.hero_options))
            hero_name = "选英雄中" if in_hero_select else (self._cname(local_hero) if local_hero else "对局中")

            # Live Board & Tavern Shop (cleared during combat!) & Hand
            board = self._slot_cards(pid, ("MINION",)) if pid else []
            shop = (
                []
                if self.in_combat
                else (self._slot_cards(bob_pid, ("MINION", "BATTLEGROUND_SPELL")) if (bob_pid and bob_pid != pid) else [])
            )
            hand = self._build_hand_list(pid)

            # Mark Activate-disabled minions (already clicked this turn, HAS_ACTIVATE_POWER=0,
            # or discard-from-hand Activates with empty hand like 无面通灵师 / 蹒跚的暗影魔)
            for m in board:
                b_id = m.get("baseId", "")
                if (
                    m.get("activate_used")
                    or m.get("has_activate_power") == 0
                    or (b_id in ("BG37_512", "BG37_052") and not hand)
                ):
                    m["activate_disabled"] = True
                else:
                    m["activate_disabled"] = False

            # Alive count: deduplicate dead heroes by base cardId!
            # (All 7 opponent heroes share controller == bob_pid, so tracking PIDs capped dead count at 1.)
            dead_hero_bases = set()
            for e in self.entities.values():
                if is_hero_card(e):
                    z = e["tags"].get("ZONE", "")
                    hp_e = self._stat(e, "HEALTH", 0)
                    dm_e = self._stat(e, "DAMAGE", 0)
                    tl_e = self._stat(e, "PLAYER_TECH_LEVEL", 0)
                    if tl_e >= 1 and (z == "GRAVEYARD" or (hp_e > 0 and dm_e >= hp_e)):
                        bid = base_card_id(e.get("cardId", ""))
                        if bid:
                            dead_hero_bases.add(bid)
            alive = max(1, 8 - len(dead_hero_bases))

            # Exact live upgrade cost from TB_BaconShopTechUp0*_Button
            upgrade_price = 0
            if tier < 6:
                btn_cands = [
                    e for e in self.entities.values()
                    if "TB_BaconShopTechUp" in e.get("cardId", "")
                    and e["tags"].get("ZONE") == "PLAY"
                    and (pid == 0 or self._stat(e, "CONTROLLER") == pid)
                ]
                if btn_cands:
                    b_ent = max(btn_cands, key=lambda x: x["id"])
                    upgrade_price = max(0, self._stat(b_ent, "COST", 0))

            turn = max(self.turn, (self.game_turn + 1) // 2, 1)
            max_gold = self.resources if self.resources > 0 else min(10, turn + 2)
            gold = max(0, self.resources - self.resources_used + self.temp_resources) if self.resources > 0 else max_gold

            is_dead = (not in_hero_select) and local_hero is not None and (
                local_hero["tags"].get("ZONE") == "GRAVEYARD" or hp <= 0
            )
            is_done = is_dead or self.game_complete
            my_place = self._stat(local_hero, "PLAYER_LEADERBOARD_PLACE", 0) if (is_done and local_hero) else 0

            # Check local hero power availability (fixes Zerek/once-per-game 92% spam!)
            hp_disabled = False
            if pid:
                hp_ents = [
                    e for e in self.entities.values()
                    if e["tags"].get("CARDTYPE") == "HERO_POWER"
                    and e["tags"].get("ZONE") == "PLAY"
                    and self._stat(e, "CONTROLLER") == pid
                ]
                if hp_ents:
                    hpe = max(hp_ents, key=lambda x: x["id"])
                    hp_cost = self._stat(hpe, "COST", 0)
                    if (
                        self._stat(hpe, "HERO_POWER_DISABLED", 0) >= 1
                        or self._stat(hpe, "EXHAUSTED", 0) >= 1
                        or hp_cost > gold
                    ):
                        hp_disabled = True
                    # Once-per-turn reset doesn't un-disable permanent HERO_POWER_DISABLED

            # Smart tactical tips from LIVE choice + shop + board + hand!
            own_counts = Counter(x["baseId"] for x in board if x["baseId"])
            own_counts.update(x["baseId"] for x in hand if x["type"] == "minion" and x["baseId"])
            pairs = [self.card_names.get(k, k) for k, v in own_counts.items() if v >= 2]
            shop_triples = [
                s["name_zh"] for s in shop
                if s["type"] == "minion" and own_counts.get(s["baseId"], 0) >= 2
            ]
            shop_pairs = [
                s["name_zh"] for s in shop
                if s["type"] == "minion" and own_counts.get(s["baseId"], 0) == 1
            ]
            has_wrath = any(x["baseId"] == "BGS_004" for x in board)
            shop_has_rewinder = any(x["baseId"] == "BG26_174" or "灵魂回溯者" in x["name_zh"] for x in shop)
            shop_has_apple = any(x["baseId"] == "BG28_966" for x in shop)
            hand_has_apple = any(x["baseId"] == "BG28_966" for x in hand)

            tips = []
            alert = False
            mood = "peek"
            prefix = "实时" if self.is_active_name else "日志回放"
            tag = f"{prefix} · {hero_name}"

            if in_hero_select:
                opts = (self.active_choice or {}).get("entities") or self.hero_options
                names = [o["name_zh"] for o in opts[:4]]
                tag = f"{prefix} · 开局选英雄"
                mood = "idea"
                if names:
                    tips.append({"id": -1, "label": f"可选：{' / '.join(names[:2])}", "prob": 0.95})
                    if len(names) > 2:
                        tips.append({"id": -1, "label": f"以及：{' / '.join(names[2:4])}", "prob": 0.90})
            elif is_done:
                if my_place > 0:
                    pl_txt = f"第 {my_place} / 8 名"
                elif not is_dead and alive <= 1:
                    pl_txt = "第 1 / 8 名"
                    my_place = 1
                else:
                    pl_txt = "对局已结束"
                mood = "party" if my_place == 1 else ("heart" if 0 < my_place <= 4 else "crying")
                tag = f"对局结束 · {pl_txt}"
                tips.append({"id": -1, "label": f"本局 {hero_name} {pl_txt}！", "prob": 1.0})
            elif self.in_combat and self.combat_result is not None:
                cr = self.combat_result
                opp_nm = cr.get("opp_hero_zh") or "对手"
                opp_t = cr.get("opp_tier") or 1
                tag = f"⚔ 战斗 · vs {opp_nm} ({opp_t}本)"
                if cr.get("status") == "done":
                    w = cr["win"] * 100
                    ti = cr["tie"] * 100
                    lo = cr["loss"] * 100
                    ll = cr.get("lethal_loss", 0.0) * 100
                    lw = cr.get("lethal_win", 0.0) * 100
                    if ll >= 20:
                        mood, alert = "crying", True
                    elif w >= 75:
                        mood = "party"
                    elif w >= 55:
                        mood = "sunglasses"
                    elif w >= 38:
                        mood = "thinking"
                    else:
                        mood, alert = "hiss", True
                    tips.append({"id": -1, "label": f"胜{w:.0f}% · 平{ti:.0f}% · 负{lo:.0f}%", "prob": cr["win"]})
                    dmg_line = f"期望打 {cr['avg_dealt']:.1f} · 承伤 {cr['avg_taken']:.1f}"
                    if ll > 0.1 or lw > 0.1:
                        dmg_line += f" · 致死我{ll:.0f}%/敌{lw:.0f}%"
                    tips.append({"id": -1, "label": dmg_line, "prob": max(0.05, cr["loss"])})
                else:
                    mood = "thinking"
                    tips.append({"id": -1, "label": f"正在模拟 vs {opp_nm} 战斗胜率…", "prob": 0.50})
            elif self.active_choice and self.active_choice["kind"] == "timewarp":
                alert = True
                mood = "idea"
                tag = f"🌀 T{turn} 时空扭曲酒馆"
                tw_names = [o["name_zh"] for o in self.active_choice["entities"][:3]]
                for i, nm in enumerate(tw_names):
                    tips.append({"id": -1, "label": f"时空选项：{nm}", "prob": 0.9 - i * 0.1})
            else:
                if shop_triples:
                    alert = True
                    mood = "party"
                    tips.append({"id": -1, "label": f"商店刷出三连：{shop_triples[0]}！", "prob": 0.96})
                if has_wrath and shop_has_rewinder:
                    alert = True
                    mood = "idea"
                    tips.append({"id": -1, "label": "商店有「灵魂回溯者」！配小绿无伤起飞", "prob": 0.94})
                if hand_has_apple or shop_has_apple:
                    alert = True
                    mood = "hiss"
                    tips.append({"id": -1, "label": "「意外之果」打完记得看情况冻结哦", "prob": 0.85})
                if shop_pairs:
                    tips.append({"id": -1, "label": f"商店可凑对子：{'、'.join(dict.fromkeys(shop_pairs))}", "prob": 0.78})
                if pairs:
                    tips.append({"id": -1, "label": f"已有对子：{'、'.join(pairs[:2])}（等三连）", "prob": 0.72})
                if hp + armor >= 30 and tier < min(6, (turn // 2) + 1) and turn >= 4:
                    tips.append({"id": -1, "label": f"血量健康({hp}+{armor})，可考虑升 {tier+1} 本", "prob": 0.68})
                elif hp + armor <= 15:
                    alert = True
                    mood = "hiss"
                    tips.append({"id": -1, "label": f"血量偏低({hp}+{armor})，先稳战力保前四！", "prob": 0.88})
                if not tips:
                    tips.append({"id": -1, "label": f"场面 {len(board)} 只｜商店 {len(shop)} 张｜手牌 {len(hand)}", "prob": 0.60})

            tips.append({"id": -1, "label": f"商店：{len(shop)}张｜场面：{len(board)}只｜手牌：{len(hand)}", "prob": 0.30})
            bubble = tips[0]["label"]
            summary = (
                f"{prefix}｜{hero_name}｜T{turn}｜{tier}本｜"
                f"血量 {hp}{'+'+str(armor) if armor else ''}｜存活 {alive} 人｜"
                f"商店 {len(shop)} / 场面 {len(board)} / 手牌 {len(hand)}"
            )
            if board:
                summary += f"\n阵型：{'、'.join(x['name_zh'] for x in board[:4])}"

            combat_out = self.combat_result if (self.in_combat and self.combat_result) else self.last_combat
            return {
                "live": True,
                "connected": True,
                "done": is_done,
                "placement": my_place,
                "turn": turn,
                "alive": alive,
                "tier": tier,
                "health": hp,
                "armor": armor,
                "gold": gold,
                "max_gold": max_gold,
                "chronum": 2 if (self.active_choice and self.active_choice["kind"] == "timewarp") else 0,
                "upgrade_price": upgrade_price,
                "upgrade_prob": 0.68 if (hp + armor >= 30 and tier < 5 and turn >= 4 and not is_done) else 0.20,
                "exp_pl": 4.5,
                "ckpt": "Power.log",
                "params_m": 0,
                "mood": mood,
                "tag": tag,
                "alert": alert,
                "bubble": bubble,
                "summary": summary,
                "shop": shop,
                "board": board,
                "hand": hand,
                "combat": combat_out,
                "in_combat": self.in_combat,
                "in_hero_select": in_hero_select,
                "hero_card_id": local_hero.get("cardId", "") if local_hero else "",
                "hero_options": list((self.active_choice or {}).get("entities") or self.hero_options) if in_hero_select else [],
                "hp_disabled": hp_disabled,
                "top3": tips[:3],
            }
