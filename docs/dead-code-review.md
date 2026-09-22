# Wovra 死代码与修改建议（已执行）

> [!IMPORTANT]
> **文档状态：淘汰（已执行完毕）** — 本清单的三步清理已按现状做完（worklog §226），
> 留作方法记录：审查口径、误判点（`_round_index_lines` 其实活着；A4/A5 按文自己的定义
> 属于 B）与"只做静态审查会漏掉仪器已坏"的教训。**不要照它再删一遍。**

> 本文基于 HEAD `5e71370`（对照组删除（三）（四）已提交）的静态审查：
> 逐个函数用"定义点 + 全仓调用点（含 tests/scripts）+ 生产可达性"三重核对，
> 不再有"只数出现次数"的误报。所有位置行号是**当前 HEAD** 的行号。
>
> 分类口径：
> - **A 可安全删**（生产与工具都不引用，删了不碰测试）；
> - **B 需连带测试/脚本一起改**（生产死、但 tests/scripts 还在用）；
> - **C 建议保留**（活代码或工具在用，误删会炸）；
> - **D 小修**（pyflakes 未用变量/重复定义，顺手清）。

---

## A. 可安全删（生产 + 测试 + 脚本均不引用）

| # | 位置（HEAD 行号） | 东西 | 依据 |
|---|---|---|---|
| A1 | `agent/assembly.py:1420` | `_file_map_lines` | 唯一引用是 `scripts/maint_health.py:193`（instrument）；src 生产无调用。对照组删除（三）已把 `file_map` 恒置 `[]`，此函数纯死 |
| A2 | `agent/assembly.py:646/677` | `_view_round_head` / `_view_round_detail` | 只被已删的 `_assemble_view_messages` 用；src 无调用点（grep 干净） |
| A3 | `agent/assembly.py:1310/1371` | `_render_compact` / `_render_collapsed` | 调用点已在 `62f5c91` 删掉；**唯一引用是 `scripts/maint_health.py:93-157`（monkeypatch 替换它做测量）**——即工具只在"换上自己的桩"时引用，从不真调。删函数时把 maint_health 里那几处 monkeypatch 一起删 |
| A4 | `agent/maintenance.py:3984/4054/4080` | `_split_hard_data` / `_chat_block_share` / `_split_coverage_lines` | src 无调用点（旧分裂 else 分支已删） |
| A5 | `agent/maintenance.py:3255` | `_split_view_watermarks` | src 无调用点；**脚本** `diag_view_watermarks.py` / `diag_view_material_copy.py` 还在用（一次性取证脚本，按纪律不删脚本，只删函数，脚本留下会 NameError——需一并标 dead 或留桩） |

> A1-A5 全是旧 org / 旧分裂链的残骸，`62f5c91` 把调用点删了但没删函数体。

---

## B. 需连带测试/脚本一起改（生产死，但 tests/scripts 还在调）

> 这一批是 §223/§224 明确留的"第 4 条"：6 条 xfail + 这堆函数的测试要按 V4 判据改写后，函数才能删。
> **千万别像 §224 的坑那样：只看 src 调用点就删，测试会红（曾连带删掉 `_HISTORY_SNIPPET`）。**

| # | 位置 | 东西 | 谁还在用 | 建议改法 |
|---|---|---|---|---|
| B1 | `agent/maintenance.py:3576` | `_parallel_maintenance` | src 无调用点；测试/脚本：`org_test_28.py`、`split_test.py`、`acceptance_long_session.py` | 先改测试，再连 A 批一起删 |
| B2 | `agent/maintenance.py:3707` | `_organize_rounds`（含 3640 内部调用、`_ORG_*` schema、`_ORG_REPAIR_HINT`） | 同上 + `test_v4_mode.py:60`（monkeypatch 桩） | 改测试 → 删 |
| B3 | `agent/maintenance.py:4111` | `_unorganized_rounds` | src 无调用；`scripts/requeue_split_batch.py` 注释引用 | 删 |
| B4 | `agent/assembly.py:785` + `maintenance.py:3731` | `_milestone_map_lines` | 只在 `_organize_rounds`（B2，死链）内调；测试 `test_ledger.py:289-306` | 随 B2 一起删，改测试 |
| B5 | `agent/maintenance.py:3862` | `_block_map_lines` | 只在 `_organize_rounds`（B2，死链）内调；`org_test_28.py` | 随 B2 一起删 |
| B6 | `agent/maintenance.py:3255`（A5）连带 | 6 条 xfail（`test_maintenance.py` 等） | 测活口径但夹具是旧 org 形状 | 按 V4 判据重写夹具，这是独立一批（§223 已记） |

---

## C. 建议保留（看着像死、其实是活的）

| 位置 | 东西 | 为什么是活的 |
|---|---|---|
| `agent/maintenance.py:2389` | `_maybe_fall_back_to_public` | `core.py:1397` 在 `close_round` 调（回落机制，2026-09-21 刚接线修好） |
| `agent/maintenance.py:1482` | `flush_organization` | `cli/interactive.py:270` 调（run 模式收尾） |
| `agent/core.py:1002/1050/1193/1229` | `_touch_view_context` / `_route_hint_lines` / `_maint_snapshot` / `drain_status` | 分别在装配/路由/维护/CLI 活路径调 |
| `agent/support.py:58` | `compress_threshold` | 窗口保底折叠仍用（不是 org 水位） |
| `agent/assembly.py:1420` 之外的 blocks 链 | `segment_round_by_file` 等 | 文件生命周期账本还在用（V4 只是不喂模型，不是不用） |
| `serve.py:126` `round_open_times` | `Iterable` 未 import | 有 `from __future__ import annotations`，运行时注解不求值——**不是 bug 但该补 import 或改 `list`**（放 D） |

---

## D. 小修（pyflakes 未用 / 重复定义，顺手清，零风险）

| # | 位置 | 问题 | 改法 |
|---|---|---|---|
| D1 | `agent/assembly.py:16/20` | `from . import note as note_module` **重复 import**（并行会话合并残留） | 删第 20 行 |
| D2 | `agent/maintenance.py:429/456` | `_note_failed` **定义两次**（内容相同，第二个覆盖第一个） | 删一个 |
| D3 | `agent/serve.py:126` | `Iterable` 未定义（注解悬空） | 从 `typing` import，或改成 `list[dict]` |
| D4 | `agent/serve.py:1167` | `keys` 赋值后未用（对照组删除后只剩一条路，`got=None` 那行把 keys 覆盖了） | 删 `keys` 两行 |
| D5 | `agent/serve.py:266` / `core.py:1611/1615/1681` / `maintenance.py:1656` / `assembly.py:174` / `split_lifecycle.py:125` / `ui.py:172/211` / `cli/render.py:147-164` / `cli/session.py:66` | 局部变量/`nonlocal`/`global` 赋值未用 | 逐个删 |
| D6 | `serve.py:1815` 与 `1861` | **悬空引用**：`agent._assemble_view_messages(...)` 的函数定义已在 `62f5c91` 删除；这两处只会在 `_v4_on()` 恒真分支之后执行（永不走到），但**若有人翻转开关就是 NameError** | 删掉两行 + 所在 else 支 |

---

## 建议的删除顺序（三步，每步全绿再走下一步）

**第 1 步（低风险，可立即做）**：D 批全部（重复 import、重复函数、未用变量、serve 悬空引用）——纯机械，删完跑测试即可。

**第 2 步（中风险）**：A 批（`_file_map_lines`、`_view_round_head/detail`、`_render_compact/collapsed`、`_split_hard_data/_chat_block_share/_split_coverage_lines`）＋ 连带 `scripts/maint_health.py` 的 monkeypatch 引用调整。删前再 grep 一次全仓（含 tests/scripts）。

**第 3 步（高风险，等测试改写）**：B 批（`_parallel_maintenance` → `_organize_rounds` → `_milestone_map_lines`/`_block_map_lines`/`_unorganized_rounds`）＋ 6 条 xfail 改写。这一批 = §223/§224 记的"第 4 条"，工作量最大、最容易碰测试。

> 每步执行：`git stash` 前先 `git status` 干净；删完跑 `.venv/bin/python -m pytest -q`（proxies 清空）；
> 前端若改到 `webui/` 跑 `scripts/webui_syntax_check.py`。worklog 每步追加一节。

---

## 附：审查方法（可复现）

- `scripts/dead_code_scan.py`：AST 找"定义后出现次数极低"的函数候选（本项目刚固化）；
- `pyflakes`（临时装 /tmp）：未用 import / 局部变量；
- 每个候选再手动 grep **全仓（src + tests + scripts + webui）** 核实调用点；
- 调用链追踪确认生产可达性（`_v4_on()` 恒真、`_org_worker` 只收 v4、`if True` 已清）。
