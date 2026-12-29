# 🔍 HS-BG Sherlock（事后福尔摩斯）

**中文** | [English](README_EN.md)

> **100% 只读本地 `Power.log` + Rust 极速蒙特卡洛战斗模拟器** 的《炉石传说：酒馆战棋》复盘与假设推演工作台（第 15 赛季 · Patch 37.2.2 · 时空扭曲酒馆）。

告别打完之后的「脑补复盘」和「虚空对线」——载入你本地的任意一局 `Power.log`，点回任意回合，拖动站位、塞入对策卡、修改身材关键词、切换战斗技能，**毫秒级重算真实胜率**，还能用 **逐帧 SVG 发光箭头剧场** 亲眼看完 **那 3% 的奇迹胜利是怎么一撞一撞打出来的**！

---

## ✨ 核心功能

- **🛡️ 100% 只读 · 零风险**
  - 只读取炉石本地生成的纯文本 `Power.log` / `Power_old.log`，**绝不注入游戏进程、不读取内存、不修改网络、不模拟键鼠输入**，不含任何「拔线」功能。
- **📜 全回合时间轴一键解析**
  - 倒序扫描 `CREATE_GAME` 定位最后一场对局（哪怕 `80+ MB` 大日志也能 **~1.5–2 秒** 解析完全部回合，并本地缓存秒开）。
  - 自动还原每轮敌我阵型、攻血、金卡、关键词、手牌、星元自动机计数、先手方及实际胜负扣血。
- **🧪 实时 What-If 假设推演**
  - 鼠标拖拽或 `◀ / ▶` 调站位，点击任意随从自由修改 **攻击力 / 生命值 / 金色 / 关键词（嘲讽、圣盾、风怒、复生、烈毒、剧毒、潜行、顺劈）**。
  - **⚡ 必定先手快捷切换**：`原局 | 我方必定先手 | 敌方必定先手 | 🎲 随机`（底层 Rust 已打通，**连战前技能也能强制指定先手**）。
  - **⚡ 换技能下拉框**：内置经过战斗实测生效的技能（`伊利丹 · 左膀右臂`、`塔姆辛 · 芳香护命匣`、`奥妮克希亚 · 雏龙护主`、`格雷布 · 老树新芽`、`邪恶双子 · 最高攻击复制`、`邪恶双子 · 最高生命复制`）。
  - **🧰 四大经典对策卡快捷按钮**：一键把 **火车王 (`BG23_318`) / 螳螂妖 (`BG22_402`) / 辛多雷直射手 (`BG25_016`) / 坑道爆破师 (`BG_DAL_775`)** 塞进手牌！
  - **📚 4,284 张全卡库搜索**：可搜任意第 15 赛季随从加到敌我两边。
- **✨ 一键穷举最优站位 & 🃏 测全手牌替补价值**
  - `≤ 5` 只做精确 `N!` 全排列；`6–7` 只做策略序 + 单步交换 + 移动 + 随机初筛，再用 `1,000` 次精算排序（通常 `< 1 秒`）。
  - 把真实手牌 + 对策卡逐一替换场上每个位置，直接给出 **Top 8 最佳替补方案** 与 `Δ胜率`。
- **🎬 逐帧发光箭头奇迹剧场**
  - 确定性蒙特卡洛模拟定位指定结果（哪怕 **`0.1%–3%` 小概率奇迹胜利** 也能瞬间抓住），导出全部逐帧棋盘与 `(attacker, defender)` 箭头，支持自动播放 / 暂停 / 单步 / 进度条拖放 / 三档倍速。
- **📸 截图对照重建 & 📤 高清 PNG 对比长图导出**
  - 支持 `Ctrl+V` 粘贴或拖入截图固定在上方作对照快速摆盘（零 API 额度）。
  - 一键渲染 **1600×960 高清实证对比卡**（支持一键复制图片发群 / 下载 PNG）。
- **🖼️ 原版立绘自动加载**
  - 通过公开的 [HearthstoneJSON](https://hearthstonejson.com/) CDN 加载 `256x` 随从原画（带优雅裁边与加载失败回退纯文字卡，右上角可随时开关）。

---

## 🚀 快速开始

### 1. 环境准备
- Python **3.10+**（纯标准库即可运行 Web 服务，**无需 PyTorch / GPU**）
- Rust 工具链（`cargo` + Windows 上需 MSVC Build Tools）用于编译 `AutoTavern/crates/taverngym-py`

### 2. 编译 Rust 战斗引擎（仅需一次）

**Windows（PowerShell / CMD）**：
```bat
REM 1) 初始化 MSVC 环境（路径按你的 VS Build Tools 版本调整）
call "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"

REM 2) 编译 release 扩展库
cd AutoTavern
cargo build --release --offline --manifest-path crates\taverngym-py\Cargo.toml --lib

REM 3) 复制生成物到 python 包目录
copy /Y target\release\_core.dll python\taverngym\_core.pyd
```

*(macOS / Linux 将 `_core.dll` / `lib_core.so` 或 `lib_core.dylib` 复制为 `python/taverngym/_core.so`。)*

### 3. 启动「事后福尔摩斯」
双击 `start_sherlock.bat`，或者命令行运行：
```bash
python sherlock_server.py
```
如果炉石安装在自定义目录，可通过参数或环境变量指定 `Logs` 目录：
```bash
python sherlock_server.py --logs "D:\Path\To\Hearthstone\Logs"
# 或
set HS_LOG_ROOT=D:\Path\To\Hearthstone\Logs
```
服务启动后自动打开浏览器：`http://127.0.0.1:8765/`

> **提示**：确保炉石客户端已开启 `Power.log` 日志输出（常见炉石插件如 HDT / Firestone 默认都会开启，或在 `log.config` 中启用 `[Power]`）。

---

## ⚠️ 诚实说明与已知边界

- 本工具为 **非官方社区开源项目**，与暴雪娱乐（Blizzard Entertainment）无任何隶属关系。
- 个别极少数新卡、隐藏磁力/亡语附魔或未在 `Power.log` 中公开的战前信息（如塔维什「子弹上膛」内容），可能导致模拟器结果与实际单局存在偏差；页面上始终并排展示 **「实际结果」** 与 **「模拟基线」**。
- 卡图资源实时从公开 CDN 读取，仓库内**不包含**任何暴雪客户端解包素材或个人对局日志。
- 本仓库针对 **Patch 37.2.2（第 15 赛季：时空扭曲酒馆）**，后续版本更新需要同步更新 `AutoTavern/crates/taverngym/data/cards.json` 与相应卡牌脚本。

---

## 🙏 致谢

- 底层 Rust 战斗与规则模拟引擎基于 **[AutoTavern / TavernGym](https://github.com/MCG-NJU/AutoTavern)**（MIT License）并扩展了：
  - `BG_TTN_401`（星元自动机）与 `BG37_018`（原型构筑机）精确战斗逻辑
  - `simulate_combat_forced_first`（战前模式强制指定先手）
  - `DebugCmd::CombatPreview` 的 `want_outcome`（零额外开销抓取指定胜/平/负单局逐帧回放）
- 卡牌原画立绘来自 **[HearthstoneJSON](https://hearthstonejson.com/)** 公开服务。

---

## 📄 开源协议

基于 [MIT License](LICENSE) 开源（保留上游 `The AutoTavern Authors` 版权声明）。欢迎 Star、Issue 和 PR，一起让酒馆战棋复盘再也没有虚空对线！🔍✨
