"""Post-match Sherlock ("事后福尔摩斯") Battlegrounds replay & what-if analyzer.

100% read-only & local:
- Parses any Season 15 Hearthstone `Power.log` / `Power_old.log` into a turn-by-turn
  combat timeline (reusing `HSLogTracker` so zero duplicated log-parsing code!).
- Caches parsed timelines as compact JSON under `replays/`.
- Lets you jump to any round, drag/reorder minions, swap in bench/hand minions or
  ANY minion from the 4,284-card Season 15 catalog, tweak ATK/HP/keywords/golden,
  switch first attacker / pre-vs-post Start-of-Combat snapshot, and re-simulate
  instantly via the local Rust `CombatSimulator`.
- Includes an automatic positioning optimizer (`optimize_positioning`):
  exact `N!` exhaustive search for <= 5 minions, smart heuristic + local-swap
  search refined at `n=1000` for 6–7 minions (~0.5–1.5s total!).
"""

import hashlib
import itertools
import json
import random
import threading
import time
from datetime import datetime
from pathlib import Path

from hs_log_reader import CARDS_JSON, LOG_ROOT, HSLogTracker, find_last_create_game_offset

ROOT = Path(__file__).resolve().parent
REPLAY_DIR = ROOT / "replays"
REPLAY_DIR.mkdir(parents=True, exist_ok=True)


def _load_minion_catalog_ui():
    items = []
    if not CARDS_JSON.exists():
        return items
    try:
        raw = json.loads(CARDS_JSON.read_text(encoding="utf-8"))
        for c in raw.get("cards", []):
            cid = c.get("id", "")
            if c.get("kind") != "minion" or not cid or cid.endswith("_G"):
                continue
            name_zh = c.get("name_zh") or c.get("name") or cid
            name_en = c.get("name") or name_zh
            items.append({
                "baseId": cid,
                "name_zh": name_zh,
                "name_en": name_en,
                "tier": max(1, min(6, int(c.get("tier") or 1))),
                "atk": int(c.get("atk") or 1),
                "hp": int(c.get("hp") or 1),
                "races": list(c.get("races") or []),
                "keywords": list(c.get("keywords") or []),
                "text_zh": (c.get("text_zh") or c.get("text") or "")[:90],
            })
        items.sort(key=lambda x: (x["tier"], x["name_zh"]))
    except Exception:
        pass
    return items


def _board_sig(board: list) -> tuple:
    return tuple(
        (
            m.get("baseId") or m.get("cardId") or "",
            int(m.get("atk") or 0),
            int(m.get("hp") or 0),
            bool(m.get("golden", False)),
            tuple(sorted(m.get("keywords") or [])),
        )
        for m in board
    )


def _score_result(r: dict) -> tuple:
    # Primary: Win + 0.5*Tie; secondary: minimize lethal loss; tertiary: avg HP swing
    ev = float(r.get("win", 0.0)) + 0.5 * float(r.get("tie", 0.0))
    ll = float(r.get("lethal_loss", 0.0))
    lw = float(r.get("lethal_win", 0.0))
    swing = float(r.get("avg_dealt", 0.0)) - float(r.get("avg_taken", 0.0))
    return (round(ev, 4), round(-ll, 4), round(swing, 2), round(lw, 4))


TECH_CARD_IDS = [
    ("BG23_318", "火车王", "Leeroy", "亡语：消灭击杀者", "Deathrattle: Destroy the minion that killed this"),
    ("BG22_402", "螳螂妖", "Mantid Queen", "烈毒 · 开战随机增益", "Venomous · Start of Combat random buffs"),
    ("BG25_016", "辛多雷(卸嘲讽)", "Sin'dorei", "圣盾风怒 · 进击去嘲讽/复生/坚韧", "Divine Shield, Windfury · Strips Taunt/Reborn"),
    ("BG_DAL_775", "炸弹人", "Tunnel Blaster", "嘲讽 · 亡语全场打3", "Taunt · Deathrattle: Deal 3 to all minions"),
]


class SherlockReplayService:
    def __init__(self, combat_sim):
        self.combat_sim = combat_sim
        self._lock = threading.Lock()
        self._catalog = _load_minion_catalog_ui()
        self._by_id = {it["baseId"]: it for it in self._catalog}
        self._parsed_cache = {}  # id -> replay dict

    def get_hero_powers(self) -> list:
        from combat_sim import COMBAT_HERO_POWERS
        return list(COMBAT_HERO_POWERS)

    def get_names_en(self) -> dict:
        if not CARDS_JSON.exists():
            return {}
        try:
            raw = json.loads(CARDS_JSON.read_text(encoding="utf-8"))
            out = {}
            for c in raw.get("cards", []):
                cid = c.get("id", "")
                if cid and c.get("name"):
                    out[cid] = c["name"]
            return out
        except Exception:
            return {}

    def get_tech_cards(self) -> list:
        out = []
        for cid, short_label, short_en, tip, tip_en in TECH_CARD_IDS:
            it = self._by_id.get(cid)
            if it:
                out.append({
                    **it,
                    "short_label": short_label,
                    "short_label_en": short_en,
                    "tip": tip,
                    "tip_en": tip_en,
                    "cardId": cid,
                    "type": "minion",
                    "golden": False,
                })
        return out

    def list_catalog(self, query: str = "", tier: int = 0, limit: int = 60) -> list:
        q = (query or "").strip().lower()
        out = []
        for it in self._catalog:
            if tier and it["tier"] != tier:
                continue
            if q:
                hay = f"{it['name_zh']} {it.get('name_en','')} {it['baseId']} {' '.join(it['races'])}".lower()
                if q not in hay:
                    continue
            out.append(it)
            if len(out) >= limit:
                break
        return out

    def list_sources(self) -> list:
        sources = []
        seen = set()
        if LOG_ROOT.exists():
            dirs = sorted(
                [d for d in LOG_ROOT.iterdir() if d.is_dir() and d.name.startswith("Hearthstone_")],
                key=lambda d: d.stat().st_mtime,
                reverse=True,
            )
            for d in dirs[:18]:
                for fname in ("Power.log", "Power_old.log"):
                    p = d / fname
                    if p.exists() and p.stat().st_size > 200_000:
                        st = p.stat()
                        sid = hashlib.md5(f"{p}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:12]
                        label_dt = datetime.fromtimestamp(st.st_mtime).strftime("%m-%d %H:%M")
                        # Check if already cached on disk
                        cache_p = REPLAY_DIR / f"log_{sid}.json"
                        meta = {}
                        if cache_p.exists():
                            try:
                                c = json.loads(cache_p.read_text(encoding="utf-8"))
                                meta = {
                                    "hero_zh": c.get("hero_zh", ""),
                                    "rounds": len(c.get("rounds") or []),
                                    "placement": c.get("placement", 0),
                                    "cached": True,
                                }
                            except Exception:
                                pass
                        sources.append({
                            "id": sid,
                            "kind": "power_log",
                            "path": str(p),
                            "name": f"{d.name.replace('Hearthstone_', '')} ({fname})",
                            "time": label_dt,
                            "size_mb": round(st.st_size / 1e6, 1),
                            **meta,
                        })
                        seen.add(sid)
        # Also include standalone saved replays
        for f in sorted(REPLAY_DIR.glob("saved_*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
            try:
                c = json.loads(f.read_text(encoding="utf-8"))
                sid = f.stem
                if sid in seen:
                    continue
                sources.append({
                    "id": sid,
                    "kind": "saved",
                    "path": str(f),
                    "name": c.get("title") or f.stem,
                    "time": c.get("saved_at", ""),
                    "size_mb": round(f.stat().st_size / 1024, 1),
                    "hero_zh": c.get("hero_zh", ""),
                    "rounds": len(c.get("rounds") or []),
                    "placement": c.get("placement", 0),
                    "cached": True,
                })
            except Exception:
                pass
        return sources

    def load_replay(self, source_id: str, force_reparse: bool = False, sim_n: int = 400) -> dict:
        with self._lock:
            if not force_reparse and source_id in self._parsed_cache:
                return self._parsed_cache[source_id]

        # Saved replay JSON
        if source_id.startswith("saved_"):
            fp = REPLAY_DIR / f"{source_id}.json"
            if not fp.exists():
                raise FileNotFoundError(f"Saved replay not found: {source_id}")
            data = json.loads(fp.read_text(encoding="utf-8"))
            with self._lock:
                self._parsed_cache[source_id] = data
            return data

        # Cached parsed Power.log replay
        cache_p = REPLAY_DIR / f"log_{source_id}.json"
        if not force_reparse and cache_p.exists():
            data = json.loads(cache_p.read_text(encoding="utf-8"))
            with self._lock:
                self._parsed_cache[source_id] = data
            return data

        # Find source path
        src = next((s for s in self.list_sources() if s["id"] == source_id), None)
        if src is None:
            raise FileNotFoundError(f"Log source not found: {source_id}")
        p = Path(src["path"])
        data = self.parse_power_log(p, source_id=source_id, sim_n=sim_n)
        try:
            cache_p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
        with self._lock:
            self._parsed_cache[source_id] = data
        return data

    def parse_power_log(self, log_path: Path, source_id: str = "", sim_n: int = 400) -> dict:
        """Parse a full Hearthstone Power.log (from its last CREATE_GAME) into a Sherlock timeline."""
        t0 = time.perf_counter()
        tracker = HSLogTracker(combat_sim=None, record_replays=True)
        tracker.log_path = log_path
        tracker.is_active_name = (log_path.name == "Power.log")
        offset = find_last_create_game_offset(log_path)
        with log_path.open("r", encoding="utf-8", errors="replace") as f:
            f.seek(offset)
            text = f.read()
        for line in text.splitlines():
            tracker._process_line(line)
        # If game ended mid-combat without MAIN_END, flush last round
        if tracker._pending_round is not None:
            tracker._finalize_pending_round()

        local_hero = tracker._find_local_hero()
        hero_zh = tracker._cname(local_hero) if local_hero else "未知英雄"
        my_place = tracker._stat(local_hero, "PLAYER_LEADERBOARD_PLACE", 0) if local_hero else 0
        rounds = tracker.replay_rounds

        # Pre-compute fast baseline win-rate for each round via CombatSimulator
        if self.combat_sim is not None and sim_n > 0:
            for rd in rounds:
                try:
                    rd["baseline_sim"] = self.combat_sim.simulate(rd, n=sim_n)
                except Exception as exc:
                    rd["baseline_sim"] = {"status": "error", "error": str(exc)}

        parse_ms = int((time.perf_counter() - t0) * 1000)
        return {
            "id": source_id or hashlib.md5(str(log_path).encode()).hexdigest()[:12],
            "title": f"{hero_zh} · {log_path.parent.name.replace('Hearthstone_', '')}",
            "log_path": str(log_path),
            "hero_zh": hero_zh,
            "placement": int(my_place),
            "total_rounds": len(rounds),
            "parse_ms": parse_ms,
            "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "rounds": rounds,
        }

    def save_custom_snapshot(self, payload: dict) -> dict:
        sid = "saved_" + datetime.now().strftime("%Y%m%d_%H%M%S")
        data = {
            "id": sid,
            "title": (payload.get("title") or f"自定义复盘 {sid}").strip(),
            "hero_zh": payload.get("hero_zh") or "自定义",
            "placement": int(payload.get("placement") or 0),
            "total_rounds": len(payload.get("rounds") or []),
            "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "rounds": payload.get("rounds") or [],
        }
        (REPLAY_DIR / f"{sid}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return {"id": sid, "title": data["title"]}

    def simulate_what_if(self, snap: dict, n: int = 1000) -> dict:
        if self.combat_sim is None:
            return {"status": "error", "error": "CombatSimulator 未就绪"}
        n = max(100, min(5000, int(n or 1000)))
        clean = dict(snap)
        if clean.get("use_random_first"):
            clean["first_attacker"] = None
        return self.combat_sim.simulate(clean, n=n)

    def replay_outcome(self, snap: dict, outcome: str = "win", n: int = 2000) -> dict:
        if self.combat_sim is None:
            return {"status": "error", "error": "CombatSimulator 未就绪"}
        clean = dict(snap)
        if clean.get("use_random_first"):
            clean["first_attacker"] = None
        return self.combat_sim.replay_outcome(clean, outcome=outcome, n=int(n or 2000))

    def optimize_positioning(self, snap: dict, n_fast: int = 160, n_final: int = 1000, max_candidates: int = 240) -> dict:
        """Find the best permutation of `my_board` against `opp_board`."""
        if self.combat_sim is None:
            return {"status": "error", "error": "CombatSimulator 未就绪"}
        t0 = time.perf_counter()
        base_board = list(snap.get("my_board") or [])
        k = len(base_board)
        if k <= 1:
            r = self.simulate_what_if(snap, n=n_final)
            return {
                "status": "done",
                "mode": "trivial",
                "tested_count": 1,
                "elapsed_ms": int((time.perf_counter() - t0) * 1000),
                "baseline": r,
                "best_board": base_board,
                "best_result": r,
                "delta_win": 0.0,
                "top5": [{"board": base_board, "result": r, "order": list(range(k))}],
            }

        base_snap = dict(snap)
        if base_snap.get("use_random_first"):
            base_snap["first_attacker"] = None
        baseline_res = self.combat_sim.simulate(base_snap, n=n_final)

        seen_sigs = {_board_sig(base_board)}
        candidates = [(list(range(k)), base_board)]

        def _try_add(perm_idx):
            b = [base_board[i] for i in perm_idx]
            sg = _board_sig(b)
            if sg not in seen_sigs:
                seen_sigs.add(sg)
                candidates.append((list(perm_idx), b))
                return True
            return False

        if k <= 5:
            mode = f"exhaustive_{k}!"
            for perm in itertools.permutations(range(k)):
                _try_add(perm)
        else:
            mode = f"smart_search_{k}"
            # 1. Domain-smart strategic orders
            def _key_atk_desc(i):
                return -(int(base_board[i].get("atk") or 0))
            def _key_hp_desc(i):
                return -(int(base_board[i].get("hp") or 0))
            def _key_taunt_last(i):
                kw = base_board[i].get("keywords") or []
                return (1 if "TAUNT" in kw else 0, -(int(base_board[i].get("atk") or 0)))
            def _key_taunt_first(i):
                kw = base_board[i].get("keywords") or []
                return (0 if "TAUNT" in kw else 1, -(int(base_board[i].get("hp") or 0)))
            def _key_ds_venom_first(i):
                kw = base_board[i].get("keywords") or []
                pri = 0 if ("CLEAVE" in kw) else (1 if ("VENOMOUS" in kw or "POISONOUS" in kw) else (2 if "DIVINE_SHIELD" in kw else (4 if "TAUNT" in kw else 3)))
                return (pri, -(int(base_board[i].get("atk") or 0)))
            def _key_reborn_first(i):
                kw = base_board[i].get("keywords") or []
                return (0 if "REBORN" in kw else 1, -(int(base_board[i].get("atk") or 0)))
            for fn in (_key_atk_desc, _key_hp_desc, _key_taunt_last, _key_taunt_first, _key_ds_venom_first, _key_reborn_first):
                _try_add(sorted(range(k), key=fn))
            _try_add(list(reversed(range(k))))
            # 2. All single pairwise swaps & single-unit moves
            for i in range(k):
                for j in range(i + 1, k):
                    p = list(range(k))
                    p[i], p[j] = p[j], p[i]
                    _try_add(p)
            for i in range(k):
                for j in range(k):
                    if i == j:
                        continue
                    p = list(range(k))
                    x = p.pop(i)
                    p.insert(j, x)
                    _try_add(p)
            # 3. Cyclic shifts
            for s in range(1, k):
                _try_add([((i + s) % k) for i in range(k)])
            # 4. Random exploration up to max_candidates
            rng = random.Random(20261229 + k * 97 + int(snap.get("turn") or 1))
            tries = 0
            while len(candidates) < max_candidates and tries < max_candidates * 4:
                tries += 1
                p = list(range(k))
                rng.shuffle(p)
                _try_add(p)

        # Stage 1: Fast screening
        screened = []
        for perm, b in candidates:
            cs = dict(base_snap, my_board=b)
            res = self.combat_sim.simulate(cs, n=n_fast)
            screened.append((perm, b, res))
        screened.sort(key=lambda x: _score_result(x[2]), reverse=True)

        # Stage 2: High-precision refinement on top 8 (+ baseline)
        top_pool = screened[:8]
        refined = []
        seen_ref = set()
        for perm, b, _ in top_pool:
            sg = _board_sig(b)
            if sg in seen_ref:
                continue
            seen_ref.add(sg)
            cs = dict(base_snap, my_board=b)
            r_hi = self.combat_sim.simulate(cs, n=n_final)
            refined.append({"order": perm, "board": b, "result": r_hi})
        # Make sure baseline is always comparable
        base_sg = _board_sig(base_board)
        if base_sg not in seen_ref:
            refined.append({"order": list(range(k)), "board": base_board, "result": baseline_res})
        refined.sort(key=lambda x: _score_result(x["result"]), reverse=True)

        best = refined[0]
        base_ev = float(baseline_res.get("win", 0.0)) + 0.5 * float(baseline_res.get("tie", 0.0))
        best_ev = float(best["result"].get("win", 0.0)) + 0.5 * float(best["result"].get("tie", 0.0))
        return {
            "status": "done",
            "mode": mode,
            "tested_count": len(candidates),
            "elapsed_ms": int((time.perf_counter() - t0) * 1000),
            "baseline": baseline_res,
            "best_board": best["board"],
            "best_order": best["order"],
            "best_result": best["result"],
            "delta_win": float(best["result"].get("win", 0.0)) - float(baseline_res.get("win", 0.0)),
            "delta_ev": float(best_ev - base_ev),
            "top5": refined[:5],
        }

    def eval_hand_swaps(self, snap: dict, hand_minions: list, n_fast: int = 160, n_final: int = 1000) -> dict:
        """Evaluate swapping each hand minion (incl. tech cards) onto the board or filling an empty slot."""
        if self.combat_sim is None:
            return {"status": "error", "error": "CombatSimulator 未就绪"}
        t0 = time.perf_counter()
        base_board = list(snap.get("my_board") or [])
        base_snap = dict(snap)
        if base_snap.get("use_random_first"):
            base_snap["first_attacker"] = None
        baseline_res = self.combat_sim.simulate(base_snap, n=n_final)
        base_ev = float(baseline_res.get("win", 0.0)) + 0.5 * float(baseline_res.get("tie", 0.0))

        # Deduplicate identical hand minions so repeated copies don't waste search slots
        uniq_hand = []
        seen_h = set()
        for h in (hand_minions or []):
            if h.get("type") == "spell":
                continue
            hk = (
                h.get("baseId") or h.get("cardId") or "",
                int(h.get("atk") or 0),
                int(h.get("hp") or 0),
                bool(h.get("golden", False)),
                tuple(sorted(h.get("keywords") or [])),
            )
            if hk not in seen_h and hk[0]:
                seen_h.add(hk)
                uniq_hand.append(h)

        if not uniq_hand:
            return {
                "status": "done",
                "tested_count": 0,
                "elapsed_ms": int((time.perf_counter() - t0) * 1000),
                "baseline": baseline_res,
                "top8": [],
            }

        seen_sigs = {_board_sig(base_board)}
        cands = []  # (desc, hand_card_name, replaced_name, slot, new_board)

        for h in uniq_hand:
            h_nm = h.get("name_zh") or h.get("baseId")
            h_unit = {
                "cardId": h.get("cardId") or h.get("baseId"),
                "baseId": h.get("baseId") or h.get("cardId"),
                "name_zh": h_nm,
                "type": "minion",
                "atk": max(0, int(h.get("atk") or 0)),
                "hp": max(1, int(h.get("hp") or 1)),
                "tier": max(1, min(6, int(h.get("tier") or 1))),
                "golden": bool(h.get("golden", False)),
                "keywords": list(h.get("keywords") or []),
            }
            # Option A: Empty board slot -> insert at front, middle, or back
            if len(base_board) < 7:
                ins_positions = sorted({0, len(base_board) // 2, len(base_board)})
                for pos in ins_positions:
                    nb = list(base_board)
                    nb.insert(pos, dict(h_unit))
                    sg = _board_sig(nb)
                    if sg not in seen_sigs:
                        seen_sigs.add(sg)
                        cands.append((f"新增「{h_nm}」→ 站位 #{pos+1}", h_nm, "", pos, nb))
            # Option B: Replace each existing minion slot 0..len-1
            for i, old_m in enumerate(base_board):
                nb = list(base_board)
                nb[i] = dict(h_unit)
                sg = _board_sig(nb)
                if sg not in seen_sigs:
                    seen_sigs.add(sg)
                    o_nm = old_m.get("name_zh") or old_m.get("baseId")
                    cands.append((f"「{h_nm}」替换 #{i+1}「{o_nm}」", h_nm, o_nm, i, nb))

        # Stage 1: Fast screening
        screened = []
        for desc, h_nm, o_nm, slot, nb in cands:
            r = self.combat_sim.simulate(dict(base_snap, my_board=nb), n=n_fast)
            screened.append((desc, h_nm, o_nm, slot, nb, r))
        screened.sort(key=lambda x: _score_result(x[5]), reverse=True)

        # Stage 2: High-precision refinement on Top 8
        top8 = []
        for desc, h_nm, o_nm, slot, nb, _ in screened[:8]:
            r_hi = self.combat_sim.simulate(dict(base_snap, my_board=nb), n=n_final)
            ev_hi = float(r_hi.get("win", 0.0)) + 0.5 * float(r_hi.get("tie", 0.0))
            top8.append({
                "desc": desc,
                "hand_name": h_nm,
                "replaced_name": o_nm,
                "slot": slot,
                "board": nb,
                "result": r_hi,
                "delta_win": float(r_hi.get("win", 0.0)) - float(baseline_res.get("win", 0.0)),
                "delta_ev": float(ev_hi - base_ev),
            })
        top8.sort(key=lambda x: _score_result(x["result"]), reverse=True)
        return {
            "status": "done",
            "tested_count": len(cands),
            "elapsed_ms": int((time.perf_counter() - t0) * 1000),
            "baseline": baseline_res,
            "top8": top8,
        }
