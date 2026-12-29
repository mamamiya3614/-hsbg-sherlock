"""Fast local Hearthstone Battlegrounds combat win-rate simulator (HDT-style).

100% read-only & local: reuses the Rust `taverngym` engine's built-in
`DebugCmd::CombatPreview` (Monte Carlo rollouts with exact damage cap, armor,
Ice Block, post-start-of-combat snapshot, and lethal-rate tracking).
Zero Rust rebuild required, zero external network or API quota!
"""

import json
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
AUTOTAVERN_PY = ROOT / "AutoTavern" / "python"
if str(AUTOTAVERN_PY) not in sys.path:
    sys.path.insert(0, str(AUTOTAVERN_PY))

import taverngym  # noqa: E402
from config_372 import CONFIG_37_2  # noqa: E402

CARDS_JSON = ROOT / "AutoTavern" / "crates" / "taverngym" / "data" / "cards.json"

SUPPORTED_KW = {
    "TAUNT",
    "DIVINE_SHIELD",
    "WINDFURY",
    "REBORN",
    "VENOMOUS",
    "POISONOUS",
    "STEALTH",
    "MEGA_WINDFURY",
    "CLEAVE",
    "IMMUNE",
    "IMMUNE_ATTACKING",
    "RESILIENT",
}


COMBAT_HERO_POWERS = [
    {"id": "", "name_zh": "无技能（默认）", "name_en": "No Power (Default)", "tip": "不附加额外战斗技能", "tip_en": "No extra combat hero power"},
    {"id": "TB_BaconShop_HP_069", "name_zh": "伊利丹 · 左膀右臂", "name_en": "Illidan · Wingmen", "tip": "开战：最左与最右随从+2/+1并立即攻击", "tip_en": "Start of Combat: Left/right-most minions gain +2/+1 and attack immediately"},
    {"id": "BG20_HERO_282p", "name_zh": "塔姆辛 · 芳香护命匣", "name_en": "Tamsin · Fragrant Phylactery", "tip": "开战：最低攻随从获亡语，将身材给其他随从", "tip_en": "Start of Combat: Lowest-ATK minion gets DR giving its stats to others"},
    {"id": "BG22_HERO_305p", "name_zh": "奥妮克希亚 · 雏龙护主", "name_en": "Onyxia · Broodmother", "tip": "复仇(4)：召唤雏龙立即攻击并+1/+1", "tip_en": "Avenge (4): Summon a Whelp that attacks immediately (+1/+1 per trigger)"},
    {"id": "TB_BaconShop_HP_107", "name_zh": "格雷布 · 老树新芽", "name_en": "Greybough · Sprout It Out", "tip": "战斗中召唤的随从获得+1/+2和嘲讽", "tip_en": "Give minions you summon in combat +1/+2 and Taunt"},
    {"id": "CUSTOM_EVIL_TWIN_ATK", "name_zh": "邪恶双子 · 最高攻击复制", "name_en": "Evil Twin · Highest ATK Copy", "tip": "开战：若场上有空位(<7)，召唤攻击力最高随从的完全复制", "tip_en": "Start of Combat: If you have space (<7), summon an exact copy of highest-ATK minion"},
    {"id": "CUSTOM_EVIL_TWIN_HP", "name_zh": "邪恶双子 · 最高生命复制", "name_en": "Evil Twin · Highest HP Copy", "tip": "开战：若场上有空位(<7)，召唤生命值最高随从的完全复制", "tip_en": "Start of Combat: If you have space (<7), summon an exact copy of highest-HP minion"},
]
NATIVE_COMBAT_HPS = {x["id"] for x in COMBAT_HERO_POWERS if x["id"] and not x["id"].startswith("CUSTOM_")}
SOC_OVERRIDE_HPS = {"TB_BaconShop_HP_069", "BG20_HERO_282p"}


def _load_minion_catalog():
    """Return (valid_minion_ids: set, fallback_by_tier: dict[int, str], card_to_base: dict)."""
    valid = set()
    fallbacks = {}
    gold_to_base = {}
    try:
        raw = json.loads(CARDS_JSON.read_text(encoding="utf-8"))
        for c in raw.get("cards", []):
            cid = c.get("id", "")
            if not cid:
                continue
            if cid.endswith("_G"):
                gold_to_base[cid] = cid[:-2]
            if c.get("kind") == "minion" and not cid.endswith("_G"):
                valid.add(cid)
                t = max(1, min(6, int(c.get("tier") or 1)))
                # Prefer simple keywordless tokens/vanillas for fallback
                txt = (c.get("text") or "").strip()
                if not txt and t not in fallbacks:
                    fallbacks[t] = cid
        for c in raw.get("cards", []):
            cid = c.get("id", "")
            if c.get("kind") == "minion" and not cid.endswith("_G"):
                t = max(1, min(6, int(c.get("tier") or 1)))
                if t not in fallbacks:
                    fallbacks[t] = cid
    except Exception:
        pass
    # Guaranteed safe fallback
    default_fb = next(iter(fallbacks.values()), "BG21_000")
    for t in range(1, 7):
        fallbacks.setdefault(t, default_fb)
    return valid, fallbacks, gold_to_base


class CombatSimulator:
    def __init__(self, default_n: int = 500):
        self.default_n = int(default_n)
        self.lock = threading.Lock()
        self.valid_minions, self.fallbacks, self.gold_to_base = _load_minion_catalog()
        # Load cardId -> integer cid index + English names for replay UI
        self.id_to_cid = {}
        self.id_to_en = {}
        try:
            raw = json.loads(CARDS_JSON.read_text(encoding="utf-8"))
            for idx, c in enumerate(raw.get("cards", [])):
                cid = c.get("id", "")
                if cid:
                    self.id_to_cid[cid] = idx
                    self.id_to_en[cid] = c.get("name") or cid
        except Exception:
            pass
        # Keep one clean initialized Game template (after hero select -> seat 0 & 1 ready)
        self._base_game = self._make_base_game()
        self._cache = {}  # sig -> result dict

    def _make_base_game(self):
        cfg_json = json.dumps(CONFIG_37_2)
        g = taverngym.Game(seed=424242, config_json=cfg_json)
        # Step all 8 seats past hero select so players[0] & players[1] exist in Recruit phase
        for p in range(8):
            while g.needs_action(p):
                g.bot_play(p)
        return g

    def _resolve_card(self, raw_id: str, tier: int, golden: bool):
        cid = raw_id or ""
        is_gold = bool(golden or cid.endswith("_G"))
        if cid.endswith("_G"):
            cid = cid[:-2]
        if cid in self.valid_minions:
            return cid, is_gold, False
        # Unknown minion (e.g. brand-new token): substitute vanilla of matching tier with exact stats+kw
        fb = self.fallbacks.get(max(1, min(6, int(tier or 1))), next(iter(self.fallbacks.values())))
        return fb, is_gold, True

    def _apply_board(self, g, seat: int, board: list, tier: int, health: int, armor: int):
        g.debug(json.dumps({
            "cmd": "set_player",
            "p": seat,
            "health": max(1, int(health or 30)),
            "armor": max(0, int(armor or 0)),
            "tier": max(1, min(6, int(tier or 1))),
        }))
        g.debug(json.dumps({"cmd": "clear_zone", "p": seat, "zone": "board"}))
        unknown = 0
        for idx, m in enumerate(board[:7]):
            cid, is_gold, is_unk = self._resolve_card(
                m.get("baseId") or m.get("cardId") or "",
                m.get("tier") or 1,
                bool(m.get("golden", False)),
            )
            if is_unk:
                unknown += 1
            atk = max(0, int(m.get("atk") or 0))
            hp = max(1, int(m.get("hp") or 1))
            g.debug(json.dumps({
                "cmd": "add_minion",
                "p": seat,
                "zone": "board",
                "card": cid,
                "pos": idx,
                "golden": is_gold,
                "atk": atk,
                "hp": hp,
            }))
            kws = [k for k in (m.get("keywords") or []) if k in SUPPORTED_KW]
            g.debug(json.dumps({
                "cmd": "edit_minion",
                "p": seat,
                "zone": "board",
                "index": idx,
                "atk": atk,
                "hp": hp,
                "keywords": kws,
            }))
        return unknown

    def _run_preview(self, snap: dict, n: int, details: bool = True, want_outcome=None):
        """Prepare a game clone from `snap` and execute Rust DebugCmd::CombatPreview."""
        my_board = list(snap.get("my_board") or [])
        opp_board = list(snap.get("opp_board") or [])
        turn = max(1, int(snap.get("turn") or 1))
        my_tier = max(1, min(6, int(snap.get("my_tier") or 1)))
        opp_tier = max(1, min(6, int(snap.get("opp_tier") or 1)))
        my_hp = max(1, int(snap.get("my_hp") or 30))
        my_armor = max(0, int(snap.get("my_armor") or 0))
        opp_hp = max(1, int(snap.get("opp_hp") or 30))
        opp_armor = max(0, int(snap.get("opp_armor") or 0))
        first_atk = snap.get("first_attacker")
        if first_atk not in (0, 1):
            first_atk = None
        my_hp_card = snap.get("my_hero_power") or ""
        opp_hp_card = snap.get("opp_hero_power") or ""
        my_hp_ovr = bool(snap.get("my_hp_override", False))
        opp_hp_ovr = bool(snap.get("opp_hp_override", False))
        my_astral = max(0, int(snap.get("my_astral_count") or 0))
        opp_astral = max(0, int(snap.get("opp_astral_count") or 0))

        notes = []
        for side_lbl, hp_card, b_list, is_my in (
            ("我方", my_hp_card, my_board, True),
            ("敌方", opp_hp_card, opp_board, False),
        ):
            if hp_card in ("CUSTOM_EVIL_TWIN_ATK", "CUSTOM_EVIL_TWIN_HP") and b_list:
                if len(b_list) < 7:
                    key_fn = (lambda m: int(m.get("atk") or 0)) if hp_card == "CUSTOM_EVIL_TWIN_ATK" else (lambda m: int(m.get("hp") or 0))
                    src_m = max(b_list, key=key_fn)
                    twin = dict(src_m, keywords=list(src_m.get("keywords") or []))
                    b_list.append(twin)
                    if (twin.get("baseId") or "") == "BG_TTN_401":
                        if is_my:
                            my_astral += 1
                        else:
                            opp_astral += 1
                    stat_nm = "最高攻" if hp_card == "CUSTOM_EVIL_TWIN_ATK" else "最高血"
                    notes.append(f"{side_lbl}邪恶双子({stat_nm})已复制「{twin.get('name_zh') or twin.get('baseId')}」({twin.get('atk')}/{twin.get('hp')})")
                else:
                    notes.append(f"{side_lbl}邪恶双子:满场(7/7)无空位未复制")

        with self.lock:
            g = self._base_game.copy()
        g.debug(json.dumps({"cmd": "set_turn", "turn": turn}))
        unk_a = self._apply_board(g, 0, my_board, my_tier, my_hp, my_armor)
        unk_b = self._apply_board(g, 1, opp_board, opp_tier, opp_hp, opp_armor)

        force_pre_start = (
            (my_hp_ovr and my_hp_card in SOC_OVERRIDE_HPS)
            or (opp_hp_ovr and opp_hp_card in SOC_OVERRIDE_HPS)
            or bool(snap.get("force_pre_start", False))
        )
        effective_after_start = (first_atk is not None) and (not force_pre_start)

        need_state_patch = (
            (my_astral > 0 or opp_astral > 0)
            or (my_hp_ovr and my_hp_card == "")
            or (opp_hp_ovr and opp_hp_card == "")
            or (
                effective_after_start and any(
                    (m.get("baseId") or "") == "BG37_018" for b in (my_board, opp_board) for m in b
                )
            )
        )
        tamsin_seats = []
        clear_hp_seats = []
        astral_by_seat = {0: my_astral, 1: opp_astral}
        for seat, hp_card, hp_ovr, board_s in (
            (0, my_hp_card, my_hp_ovr, my_board),
            (1, opp_hp_card, opp_hp_ovr, opp_board),
        ):
            if hp_card in NATIVE_COMBAT_HPS:
                if hp_card == "BG20_HERO_282p" and board_s:
                    if not force_pre_start:
                        tamsin_seats.append(seat)
                        need_state_patch = True
                    else:
                        try:
                            g.debug(json.dumps({"cmd": "set_hero_power", "p": seat, "slot": 0, "card": hp_card}))
                        except Exception:
                            pass
                elif hp_card in ("BG22_HERO_305p", "TB_BaconShop_HP_107") or hp_ovr:
                    try:
                        g.debug(json.dumps({"cmd": "set_hero_power", "p": seat, "slot": 0, "card": hp_card}))
                    except Exception:
                        pass
            elif hp_card == "BG22_HERO_000p_Alt":
                notes.append("子弹上膛待发射(未公开)")
            elif hp_ovr and hp_card == "":
                clear_hp_seats.append(seat)

        if need_state_patch:
            t_cid = self.id_to_cid.get("BG20_HERO_282p")
            aa_cids = {
                c for cid_s in ("BG_TTN_401", "BG_TTN_401_G")
                if (c := self.id_to_cid.get(cid_s)) is not None
            }
            construct_cids = {
                c for cid_s in ("BG37_018", "BG37_018_G")
                if (c := self.id_to_cid.get(cid_s)) is not None
            }
            st = json.loads(g.state_json())
            for seat in clear_hp_seats:
                st["players"][seat]["hero_powers"] = []
            for seat in tamsin_seats:
                b_list = st["players"][seat].get("board") or []
                if b_list and t_cid is not None:
                    low_m = min(b_list, key=lambda x: x.get("atk", 0))
                    gdr = low_m.setdefault("gained_dr", [])
                    if t_cid not in gdr:
                        gdr.append(t_cid)
            for seat, astral_n in astral_by_seat.items():
                b_list = st["players"][seat].get("board") or []
                if astral_n > 0:
                    st["players"][seat].setdefault("stats", {})["astral_summoned"] = astral_n
                    other = max(0, astral_n - 1)
                    for m_obj in b_list:
                        if m_obj.get("card") in aa_cids:
                            g_mult = 2 if m_obj.get("golden") else 1
                            m_obj["pbonus_atk"] = 3 * g_mult * other
                            m_obj["pbonus_hp"] = 2 * g_mult * other
                if effective_after_start and len(b_list) < 7:
                    for m_obj in b_list:
                        if m_obj.get("card") in construct_cids:
                            m_obj["counter"] = 1
            g = taverngym.Game.from_json(json.dumps(st))

        cmd = {
            "cmd": "combat_preview",
            "a": 0,
            "b": 1,
            "n": n,
            "details": details,
            "after_start": effective_after_start,
        }
        # Rust now supports forced first_attacker in BOTH post-start AND pre-start modes!
        if first_atk is not None:
            cmd["first_attacker"] = int(first_atk)
        if want_outcome is not None:
            cmd["want_outcome"] = int(want_outcome)

        raw = json.loads(g.debug(json.dumps(cmd)))
        return raw, unk_a + unk_b, notes, first_atk

    def replay_outcome(self, snap: dict, outcome: str = "win", n: int = 2000) -> dict:
        """Find & return frame-by-frame attack-arrow replay for a specific outcome (win/loss/tie)."""
        out_map = {"win": 0, "loss": 1, "tie": 2}
        wo = out_map.get(outcome, 0)
        n = max(100, min(5000, int(n or 2000)))
        t0 = time.perf_counter()
        raw, unk, notes, first_atk = self._run_preview(snap, n=n, details=False, want_outcome=wo)
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        matched = raw.get("matched_trial")
        sample = raw.get("sample")
        if matched is None or not sample or not isinstance(sample, dict):
            return {
                "status": "not_found",
                "outcome": outcome,
                "found": False,
                "n": int(raw.get("n") or n),
                "win": float(raw.get("win_a") or 0.0),
                "tie": float(raw.get("tie") or 0.0),
                "loss": float(raw.get("win_b") or 0.0),
                "elapsed_ms": elapsed_ms,
                "notes": notes,
                "frames": [],
            }
        # Normalize frame minions into clean UI dicts
        ui_frames = []
        for fr in (sample.get("frames") or []):
            boards_ui = []
            for side_b in (fr.get("boards") or [[], []]):
                arr = []
                for m in side_b:
                    cid = m.get("card_id") or m.get("id") or ""
                    bid = cid[:-2] if isinstance(cid, str) and cid.endswith("_G") else str(cid)
                    arr.append({
                        "eid": int(m.get("eid") or 0),
                        "baseId": bid,
                        "name_zh": m.get("name_zh") or m.get("name") or bid,
                        "name_en": self.id_to_en.get(bid) or m.get("name") or bid,
                        "atk": int(m.get("atk") or 0),
                        "hp": int(m.get("hp") or 0),
                        "tier": int(m.get("tier") or 1),
                        "golden": bool(m.get("golden", False)),
                        "keywords": list(m.get("keywords") or []),
                    })
                boards_ui.append(arr)
            ui_frames.append({
                "log": list(fr.get("log") or []),
                "attacks": list(fr.get("attacks") or []),
                "boards": boards_ui,
            })
        return {
            "status": "done",
            "outcome": outcome,
            "found": True,
            "matched_trial": int(matched),
            "winner": int(sample.get("winner", wo)),
            "damage": int(sample.get("damage", 0)),
            "truncated": bool(sample.get("truncated", False)),
            "n": int(raw.get("n") or n),
            "win": float(raw.get("win_a") or 0.0),
            "tie": float(raw.get("tie") or 0.0),
            "loss": float(raw.get("win_b") or 0.0),
            "elapsed_ms": elapsed_ms,
            "unknown_cards": int(unk),
            "first_attacker": first_atk,
            "notes": notes,
            "frames": ui_frames,
        }

    def simulate(self, snap: dict, n: int = None) -> dict:
        """Simulate `n` combats for a frozen snapshot dict.

        Expected `snap` keys:
          turn, my_board, opp_board, my_tier, opp_tier,
          my_hp, my_armor, opp_hp, opp_armor, first_attacker (0 | 1 | None)
        """
        n = int(n or self.default_n)
        my_board = snap.get("my_board") or []
        opp_board = snap.get("opp_board") or []
        turn = max(1, int(snap.get("turn") or 1))
        my_tier = max(1, min(6, int(snap.get("my_tier") or 1)))
        opp_tier = max(1, min(6, int(snap.get("opp_tier") or 1)))
        my_hp = max(1, int(snap.get("my_hp") or 30))
        my_armor = max(0, int(snap.get("my_armor") or 0))
        opp_hp = max(1, int(snap.get("opp_hp") or 30))
        opp_armor = max(0, int(snap.get("opp_armor") or 0))
        first_atk = snap.get("first_attacker")
        if first_atk not in (0, 1):
            first_atk = None
        my_hp_card = snap.get("my_hero_power") or ""
        opp_hp_card = snap.get("opp_hero_power") or ""
        my_hp_ovr = bool(snap.get("my_hp_override", False))
        opp_hp_ovr = bool(snap.get("opp_hp_override", False))
        my_astral = max(0, int(snap.get("my_astral_count") or 0))
        opp_astral = max(0, int(snap.get("opp_astral_count") or 0))

        sig = json.dumps({
            "t": turn,
            "mt": my_tier, "ot": opp_tier,
            "mh": my_hp, "ma": my_armor,
            "oh": opp_hp, "oa": opp_armor,
            "fa": first_atk,
            "fps": bool(snap.get("force_pre_start", False)),
            "mhp": my_hp_card, "ohp": opp_hp_card,
            "mho": my_hp_ovr, "oho": opp_hp_ovr,
            "mas": my_astral, "oas": opp_astral,
            "mb": [(m.get("baseId"), m.get("atk"), m.get("hp"), m.get("golden"), sorted(m.get("keywords") or [])) for m in my_board],
            "ob": [(m.get("baseId"), m.get("atk"), m.get("hp"), m.get("golden"), sorted(m.get("keywords") or [])) for m in opp_board],
            "n": n,
        }, sort_keys=True)
        with self.lock:
            if sig in self._cache:
                return dict(self._cache[sig])

        t0 = time.perf_counter()
        raw, unk_tot, notes, first_atk = self._run_preview(snap, n=n, details=True, want_outcome=None)
        trials = raw.get("trials") or []
        nt = max(1, len(trials))
        dealt = [t["damage_dealt"] for t in trials if t.get("winner") == 0]
        taken = [t["damage_taken"] for t in trials if t.get("winner") == 1]
        lethal_win = sum(1 for t in trials if t.get("lethal_win")) / nt
        lethal_loss = sum(1 for t in trials if t.get("lethal_loss")) / nt

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        res = {
            "status": "done",
            "n": int(raw.get("n") or nt),
            "win": float(raw.get("win_a") or 0.0),
            "tie": float(raw.get("tie") or 0.0),
            "loss": float(raw.get("win_b") or 0.0),
            "avg_dealt": float(sum(dealt) / len(dealt)) if dealt else 0.0,
            "avg_taken": float(sum(taken) / len(taken)) if taken else 0.0,
            "lethal_win": float(lethal_win),
            "lethal_loss": float(lethal_loss),
            "elapsed_ms": elapsed_ms,
            "unknown_cards": int(unk_tot),
            "first_attacker": first_atk,
            "notes": notes,
            "approximated": bool(unk_tot > 0 or any("未公开" in x for x in notes)),
        }
        with self.lock:
            if len(self._cache) > 64:
                self._cache.clear()
            self._cache[sig] = res
        return dict(res)


if __name__ == "__main__":
    sim = CombatSimulator(default_n=600)
    sample = {
        "turn": 8,
        "my_tier": 4,
        "opp_tier": 4,
        "my_hp": 25,
        "my_armor": 5,
        "opp_hp": 22,
        "opp_armor": 0,
        "first_attacker": 0,
        "my_board": [
            {"baseId": "BG21_015", "atk": 32, "hp": 28, "tier": 4, "golden": False, "keywords": ["DIVINE_SHIELD"]},
            {"baseId": "BGS_004", "atk": 24, "hp": 30, "tier": 1, "golden": True, "keywords": ["TAUNT"]},
            {"baseId": "BG26_174", "atk": 18, "hp": 22, "tier": 2, "golden": False, "keywords": ["REBORN"]},
        ],
        "opp_board": [
            {"baseId": "BG31_149", "atk": 20, "hp": 18, "tier": 1, "golden": False, "keywords": ["DIVINE_SHIELD", "WINDFURY"]},
            {"baseId": "BG29_300", "atk": 26, "hp": 34, "tier": 2, "golden": False, "keywords": ["TAUNT"]},
            {"baseId": "BG32_330", "atk": 14, "hp": 12, "tier": 1, "golden": False, "keywords": ["VENOMOUS"]},
        ],
    }
    out = sim.simulate(sample, n=600)
    print("BENCH:", json.dumps(out, ensure_ascii=False, indent=2))
