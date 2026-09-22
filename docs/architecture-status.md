# Wovra 架构现状审查（代码级）

> [!IMPORTANT]
> **文档状态：现状** — 代码级现状审查：现行机制/死代码/待办（本文档体系的地图）

> 依据 2026-09-22 对 `src/wovra/` 全量代码的静态审查（pyflakes + 调用链追踪 + 工作树 diff 核对）
> 整理。分三节：**现状**（现行 V4 机制）、**淘汰**（已删除或仍残留但不走的旧机制/死代码）、
> **待办**（已拍板未实现 / 已知缺陷）。
>
> 状态口径：**"生产路径" = 现行运行时**；脚本/测试仍在调用不算"活"。
> 本版已按新 HEAD（`ec595c8`，对照组删除（三）（四）已提交）更新。

---

## 0. 仓库状态快照（先看这个）

- **HEAD = `ec595c8`**（对照组删除（四）：手尾清理），`main` 与 `origin/main` 一致。
- 对照组删除进展（2026-09-22 已提交）：
  - `d09fde0` 删对照组（一）：baseline 对照模式整块拿掉；
  - `62f5c91` 删对照组（三）：`WOVRA_V4` / `WOVRA_ACTIVE_VIEW` 两个开关、`_assemble_view_messages`
    整段、旧"已整理＝紧凑视图"那一支、`_file_map_lines`、settings/.env.example 条目、前端三态文案、
    `tests/conftest.py` 的 `_legacy_paths_by_default`，60 余条测被删机制的用例删除；
  - `ec595c8` 删对照组（四）：4 处 `if True:  # 对照组已删` 占位收干净、旧 org 批处理尾部删除、
    `organize_backlog` 旧循环删除、`_org_worker` else 支塌成只跑 v4。
- **工作树现在只剩本文档编辑**（src/tests 已随上述提交清干净）。
- `webui/vendor/github.min.css` 是别的会话的产物，未跟踪，勿提交。

---

## 1. 现状：现行 V4 机制（生产路径真正在跑的东西）

### 1.1 装配（`agent/assembly.py`）

- **取消重组**：所有 agent 看同一份共享历史（段落档 + 近期原文 + 尾部信封），不再按域重切。
  `_assemble_messages_impl` 里视图分化分支已删干净（`62f5c91`）。
- `_assemble_messages(deliver, full_material)`：主装配；`deliver=False` 不取件（维护/诊断用），
  `full_material=True` 不做主 agent 路由裁剪（维护/预览用）。
- **主 agent 路由裁剪**（`router_only`）：Main 的闭合轮按段落渲染，不背别人工作的原文。
- **身份卡/职责表/执行者索引**：只在 `_split_happened()`（注册表有子 agent 或有域树）时注入。
- **传话（thread）**：`_thread_lines` 轮内冻结的收件箱投递，送达即清（破坏性，只在真正发送时取件）。
- **fork 基线**（`_fork_baseline`）：`forked_at > 0` 的子 agent 装配 = 自己 fork 后未折的轮全量
  ＋ 其余轮段落；判据 `seq >= forked_at` 且 `active_view` 匹配（2026-09-20 已订正反向笔误）。

### 1.2 维护管线（`agent/maintenance.py`）

- **水位闸门**（`_maybe_organize_batch`）：`last_context_estimate >= 水位` 且过宽限/冷却 → 攒批结算。
- **轮闭合结算**（`close_round` 顺序）：`_settle_round_notes_of_round`（每轮一段话）→
  `_fill_spawned_agent_duties` → `_backfill_stage_anchors` → `_maybe_organize_batch` →
  `_settle_after_maintenance`（产物即时生效）→ `_advance_fold_line`（折档）→
  `_maybe_fall_back_to_public`（子 agent 到水位回落）→ `_refresh_view_observations`（观测量重算）。
- **分域**（`_maybe_split_v4` → `_split_rounds`）：批次 = 已闭合未分析轮；**分不分由 `_split_go` 代码判**
  （某线装配体量 ≥ 水位 ＋ 活性文件按同轮共现 ≥2 簇）；输入只有**活性文件**；模型只画树
  （`_split_live_prompt`）；产物走 `_land_domains_incremental`（增量演进：按名字就地更新，不退休旧条目）。
- **折档**（`_advance_fold_line`）：`_fold_plan` 纯函数选轮，折到 `水位 × WOVRA_FOLD_TARGET` 以下。
- **回落**（`_maybe_fall_back_to_public`）：子 agent `ctx_cur >= 水位` → `forked_at` 推到当前轮，
  重建为"当前公共上下文 + 自己职责"；公共线 ≥40% 水位时先折一次早期内容。
- **观测刷新**（`_refresh_view_observations`）：折档/落地/回落等材料变了但 agent 本人没跑的边界，
  把各 agent `ctx_cur` 重算成"它现在会看到多少"（纯函数、零 LLM、不动 `last_context_estimate`）。

### 1.3 账本 / 路由 / 注册表

- 账本（`task_state`：拍板/已知问题/约束）**全体共享**；todo/计划按 agent 分（`plans_index`），
  别人只读。
- 路由（`routing.py`）：`_rule_view` 规则建议 → 轮上写 `active_view`；`_settle_views` 渐近归属补判；
  `_route_hint_lines` 给 Main 的转交提示；`identity_card`/`responsibility_lines` 多 agent 时注入。
  （`active_view_enabled` 开关已删，路由不再有"关掉退回单体"的旁路。）
- 注册表：**ID 体系 v2**（`AGENT_ID_SCHEME=2`）：Main + 顶层 A/B/C…，子域 A-1、A-1-1；
  `migrate_agent_ids` 加载期迁移老数据（scheme<2）。

### 1.4 前端（`webui/index.html` + `serve.py`）

- 项目页画布树（`splitTreeHtml`）：按 ID 层级画倒树，框色 = 归属 agent，`↑R{n}` 生长轨迹；
  只读投影 `task.json`。
- `VIEWSIZES`：V4 两态（`shared` 共享上下文 / `forked` 各家一份），旧链路第三态文案已删（`62f5c91`）。

---

## 2. 淘汰：已删干净 vs 仍残留

> 对照组删除（三）（四）已把大头清掉。以下分：**已删除**（历史留档）、**仍残留**（生产不再走、
> 但代码/调用点还在，等测试改写后一起删）。

### 2.1 已删除（对照组删除（三）（四），git 历史可查）

| 东西 | 位置 | 提交 |
|---|---|---|
| `v4_enabled()` 本体 + 14 个调用点 | `support.py` / `assembly.py` / `core.py` / `maintenance.py` / `serve.py` | `62f5c91` |
| `WOVRA_ACTIVE_VIEW` / `active_view_enabled()` + 3 个调用点 | `routing.py` / `core.py` / `assembly.py` | `62f5c91` |
| `_assemble_view_messages` 整段（按域视图装配） | `assembly.py`（原 512-689） | `62f5c91` |
| 旧"已整理＝紧凑视图/降档"那一支 | `assembly.py` | `62f5c91` |
| `_file_map_lines` | `assembly.py` | `62f5c91` |
| `settings.py` 的 `WOVRA_V4` 条目、`.env.example` 说明行 | 配置 | `62f5c91` |
| 前端"旧链路"三态文案 | `webui/index.html` | `62f5c91` |
| `tests/conftest.py` 的 `_legacy_paths_by_default` | 测试 | `62f5c91` |
| 4 处 `if True:  # 对照组已删` 占位 + 不可达的旧 org 批处理尾部 | `maintenance.py` | `ec595c8` |
| `organize_backlog` 旧循环、`_org_worker` else 支 | `maintenance.py` | `ec595c8` |

### 2.2 仍残留（生产不再走；测试/脚本还在调 → 等第 4 条测试改写后一起删）

> 坑（§224）：一度按"无 src 调用点"批量删 12 个旧 org 函数，结果测试还在调、且连带删了类常量
> → 21 条转红，已补回。**死代码判据必须看全仓（含 tests）**。

| 代码 | 生产死因 | 谁还在用 |
|---|---|---|
| `_organize_rounds`（`maintenance.py:3707`） | 只被 `_parallel_maintenance` 调，后者生产无调用点 | `tests/test_agent/test_v4_mode.py:60`（monkeypatch）、`scripts/org_test_28.py`、`split_test.py`、`acceptance_long_session.py` |
| `_parallel_maintenance`（3576） | 生产无调用点 | 同上 |
| `_unorganized_rounds`（4111） | 生产无调用点 | `scripts/requeue_split_batch.py`（注释提及） |
| `_milestone_map_lines`（`assembly.py:785`） | 只被 `_organize_rounds` 调 | `tests/test_agent/test_ledger.py` |
| `_block_map_lines`（3862） | 只被旧分裂输入分支调 | `scripts/org_test_28.py` |
| `_split_hard_data`（3984） | 同上 | `tests/test_agent/test_maintenance.py`、`scripts/split_rehearsal.py` |
| `_split_view_watermarks`（3255） | 同上 | `tests`、`scripts/diag_view_watermarks.py`、`diag_view_material_copy.py` |
| `_chat_block_share`（4054） | 同上 | `tests/test_agent/test_maintenance.py` |
| `_split_coverage_lines`（4080） | 同上 | `tests/test_agent/test_maintenance.py` |
| `_render_compact` / `_render_collapsed`（`assembly.py:1310/1371`） | 调用点已删（`62f5c91`）；定义仍在 | 无（只剩定义） |
| `serve.py:1815` / `1861` 的 `agent._assemble_view_messages(...)` | **悬空引用**：`_assemble_view_messages` 定义已删，这两处在 `_v4_on()` 恒真分支之后，永不执行（若翻转开关会 NameError） | 无 |

### 2.3 死 import / 未用变量（pyflakes 核实，非 `__init__.py` 再导出）

- `serve.py:126` `round_open_times(rounds: Iterable[dict])` —— `Iterable` 未定义（有 `from __future__ import annotations`，运行时不炸但注解悬空）。
- `serve.py:435/437` `_execute_turn` 里 `MODE_MANAGED`、`_build_agent` 两个 import 未用。
- `serve.py:266` `account` 未用；`split_lifecycle.py:31/125`；`ui.py:172/211`；`cli/session.py:66`；`cli/render.py:147/155/164`；`blocks/digest.py:15`。

---

## 3. 待办（已拍板未实现 / 已知缺陷）

### 3.1 对照组删除的最后一截（§223/§224 遗留）

1. **6 条 xfail 改写**：测的是**活口径**（结算边界/提前落实/快照闸门）但夹具是旧 org 形状，
   要按 V4 判据重写（连带 note/分域脚本一起换夹具）——§223/§224 都标了"留独立一批"；
2. **12 个旧 org/分裂函数删除**：等上面测试改写做完，`_organize_rounds`/`_parallel_maintenance`/
   `_unorganized_rounds`/`_milestone_map_lines`/`_block_map_lines`/`_split_hard_data`/
   `_split_view_watermarks`/`_chat_block_share`/`_split_coverage_lines`/`_render_compact`/
   `_render_collapsed` 及 `_ORG_*` 常量一起删（删前 grep 全仓含 tests/scripts）；
3. **serve.py 悬空引用**：1815/1861 两处 `agent._assemble_view_messages(...)` 删掉（或整支 else 收掉）。

### 3.2 已拍板未实现（用户口径）

- **分裂只增不改**：split 产物只 ADD 节点、绝不重写；删 rename/merge（`_merge_same_name_domains`（3063）、
  `_merge_never_apart_domains`（2934）仍在 `_split_rounds` 2275/2289 被调）和分裂提示里的"重述整棵树"；
  `parent` 保持稳定。
- **注册表重名缺陷**（`maintenance.py` ~2607 附近）：`_land_domains_incremental` 改名时 `by_name`
  不更新 → A/B 同名；`_registry_entry_for`（`core.py:929`）按名字只取第一个匹配。**未批准修。**
- **规划闸门**（`docs/preflight-planning-intent.md`）：开放话题先规划、审批后再动手——未实现。
- **独立任务评估 / 重度场景验证**：README Roadmap 里的未勾选项。

### 3.3 需要决策的语义问题

- `_maybe_fall_back_to_public` 的回落判据用 `entry["ctx_cur"]`（观测值），而观测值由
  `_refresh_view_observations` 在轮闭合时重算——"回落是否应该按真实装配体量而非观测值"仍值得确认。
- `wovra views` CLI（`cli/main.py:81`）仍在展示按域重组视图——V4 下运行时已不按域重组，
  该命令展示的是"没人再看到的那一份"。是否保留/改写展示口径待定。

---

## 4. 审查方法（可复现）

- `pyflakes`（临时装到 `/tmp`）扫未用 import/变量；
- AST 脚本（`/tmp/dead_scan.py`）找"定义后全仓无引用"的函数/方法，再逐一 grep 核实
  （排除 `__init__.py` 再导出、HTTP handler 名、CLI 入口等惯例引用）；
- 调用链追踪：`_v4_on()` / `v4_enabled()` / `if True:`（对照组塌开关残留）的每个分支，
  逐条确认生产可达性；
- 工作树 diff（`git diff`）与 HEAD 对照，确认"已提交 vs 未提交"边界。

> 上述脚本为一次性取证，未纳入 `scripts/`；如需固化可把 `/tmp/dead_scan.py` 移入。
