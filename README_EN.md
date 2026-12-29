# 🔍 HS-BG Sherlock

[中文](README.md) | **English**

> **100% read-only local `Power.log` parser + ultra-fast Rust Monte Carlo combat replay & "what-if" lab** for *Hearthstone Battlegrounds* (Season 15 · Patch 37.2.2 · Timewarped Tavern).

Stop arguing in your head after a tough loss — load any local `Power.log`, jump back to **any combat round**, drag minions around, swap in tech cards, tweak stats/keywords/hero powers, re-simulate win/tie/loss odds in **milliseconds**, and literally **watch how that 3% miracle win happened** in a frame-by-frame SVG-arrow replay theater!

---

## ✨ Features

- **🛡️ 100% Read-Only & TOS-Safe**
  - Only reads Hearthstone's plain-text `Power.log` / `Power_old.log` files.
  - **No memory reading, no DLL injection, no network tampering, no disconnect/skip hacks, no automated input.**
- **📜 Full Match Timeline Parsing**
  - Backward-scans for the latest `CREATE_GAME` (parses even `80+ MB` logs in **~1.5–2 seconds** and caches locally).
  - Reconstructs both boards, ATK/HP, golden status, keywords, hand cards, Astral Automaton summon counters, first attacker, and actual round outcomes/damage.
- **🧪 Live What-If Sandbox**
  - Drag-and-drop (or `◀ / ▶` buttons) to reorder minions; click any minion to edit **ATK / HP / Golden / Keywords** (`Taunt`, `Divine Shield`, `Windfury`, `Reborn`, `Venomous`, `Poisonous`, `Stealth`, `Cleave`).
  - **⚡ Force First Attacker**: `Orig | Force My First | Force Opp First | 50/50` — wired natively in Rust so it works **even with Start-of-Combat hero powers**.
  - **⚡ Combat Hero Power Switcher**: `Illidan · Wingmen`, `Tamsin · Fragrant Phylactery`, `Onyxia · Broodmother`, `Greybough · Sprout It Out`, `Evil Twin · Highest ATK Copy`, `Evil Twin · Highest HP Copy`.
  - **🧰 Classic Tech Cards (1-click into hand)**: **Leeroy (`BG23_318`)**, **Mantid Queen (`BG22_402`)**, **Sin'dorei Straight Shot (`BG25_016`)**, **Tunnel Blaster (`BG_DAL_775`)**.
  - **📚 4,284-Card Season 15 Catalog**: Search by English or Chinese name and add any minion to either side.
- **✨ Positioning Optimizer & 🃏 Hand-Swap Evaluator**
  - Exact `N!` exhaustive search for `≤ 5` minions; smart strategic + swap + move + random search refined at `1,000` rollouts for `6–7` minions (typically `< 1s`).
  - Tests every minion in your current hand (including tech cards) across every board slot and ranks the **Top 8 swaps** by ΔWin%.
- **🎬 Frame-by-Frame SVG-Arrow Miracle Replay Theater**
  - Deterministic Rust Monte Carlo finds the exact trial matching your chosen outcome (**even a rare 0.1%–3% miracle win!**) and exports every attack arrow `(attacker → defender)` and post-attack board state with zero overhead on normal sims.
  - Play/pause, step forward/backward, scrubber slider, and 3 playback speeds.
- **🌐 Built-in `中文 / EN` Switcher & 🖼️ Card Art**
  - One-click bilingual UI toggle in the top bar (switches UI labels, keywords, hero powers, tech cards, and official card/hero names!).
  - Full-bleed card portraits loaded directly from public [HearthstoneJSON](https://hearthstonejson.com/) CDN (with automatic text-card fallback if offline).
- **📸 Screenshot Reference Dock & 📤 2× PNG Comparison Card Export**
  - Paste (`Ctrl+V`) or drag in a screenshot side-by-side to manually reconstruct famous boards (zero API quota).
  - Export a crisp **1600×960 PNG comparison card** (copy to clipboard or download) to share in Discord/Reddit.

---

## 🚀 Quick Start

### 1. Prerequisites
- **Python 3.10+** (standard library only — **no PyTorch or GPU needed!**)
- **Rust toolchain** (`cargo`; on Windows, MSVC Build Tools) to compile `AutoTavern/crates/taverngym-py`

### 2. Build the Rust Simulation Extension (once)

**Windows (PowerShell / CMD):**
```bat
call "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
cd AutoTavern
cargo build --release --offline --manifest-path crates\taverngym-py\Cargo.toml --lib
copy /Y target\release\_core.dll python\taverngym\_core.pyd
```
*(On macOS / Linux, copy the compiled `lib_core.so` / `lib_core.dylib` to `python/taverngym/_core.so`.)*

### 3. Run HS-BG Sherlock
Double-click `start_sherlock.bat` (Windows) or run:
```bash
python sherlock_server.py
```
Custom Hearthstone `Logs` path:
```bash
python sherlock_server.py --logs "D:\Path\To\Hearthstone\Logs"
# or set HS_LOG_ROOT env var
```
Open `http://127.0.0.1:8765/` and click **`EN`** in the top-right corner to switch to English!

> Make sure Hearthstone is writing `Power.log` (standard trackers like HDT/Firestone enable this automatically, or enable `[Power]` in `log.config`).

---

## ⚠️ Honest Limitations

- Unofficial community open-source project; not affiliated with Blizzard Entertainment.
- Certain brand-new cards, hidden magnetized/enchantment deathrattles, or unlogged pre-combat states (e.g., Tavish's unrevealed *Locked and Loaded* target) may cause occasional divergence from the real combat. Both **Actual Result** and **Simulated Baseline** are always shown side by side.
- Card artwork is fetched live from public HearthstoneJSON CDN; no Blizzard assets or personal logs are bundled in this repo.
- Currently targets **Patch 37.2.2 (Season 15: Timewarped Tavern)**.

---

## 🙏 Credits

- Built on top of the awesome **[AutoTavern / TavernGym](https://github.com/MCG-NJU/AutoTavern)** Rust engine (MIT License), extended with:
  - Accurate `BG_TTN_401` (Astral Automaton) and `BG37_018` (Prototype Construct) combat scripts
  - `simulate_combat_forced_first` (forced first attacker even with Start-of-Combat triggers)
  - `want_outcome` on `DebugCmd::CombatPreview` (zero-overhead deterministic replay-frame capture for any chosen outcome)
- Card artwork & official card metadata via **[HearthstoneJSON](https://hearthstonejson.com/)**.

---

## 📄 License

Released under the [MIT License](LICENSE) (preserving upstream attribution to *The AutoTavern Authors*). PRs, issues, and feedback are very welcome!
