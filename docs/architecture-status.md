# Wovra 架构现状审查（代码级）
> [!IMPORTANT]
> **文档状态：现状** — 代码级现状审查：现行机制/死代码/待办（本文档体系的地图）


> 依据 2026-09-22 对 `src/wovra/` 全量代码的静态审查（pyflakes + 调用链追踪 + 工作树 diff 核对）
> 整理。分三节：**现状**（现行 V4 机制）、**淘汰**（代码仍在但生产不再走的旧机制/死代码）、
> **待办**（已拍板未实现 / 已知缺陷）。全部为只读考察结论，未改动代码。
>
> 状态口径：**"生产路径" = `WOVRA_V4=1` 现行运行时**；脚本/测试仍在调用不算"活"。

---

## 0. 仓库状态快照（先看这个）

- **HEAD = `ef5599a`**（worklog §222），`main` 与 `origin/main` 一致。
- **工作树有 6 个文件未提交改动** = §222 的"WOVRA_V4 塌开关"内容（`git stash pop` 过，未重新 stash）：
  `src/wovra/agent/{assembly,core,maintenance,support}.py`、`src/wovra/serve.py`、`tests/test_agent/test_maintenance.py`。
  改动内容：`v4_enabled()` 恒真化（删函数本体 + 14 个调用点塌成现行分支）、`serve._v4_on()` 恒真、
  `test_maintenance.py` 删 31 条测旧机制的用例（−989 行）。**未提交，去向待定。**
- `just_closed`（回落接线修复）**已在 HEAD**（`core.py:1385-1399`），不是未提交状态。
- `webui/vendor/github.min.css` 是别的会话的产物，未跟踪，勿提交。

---

## 1. 现状：现行 V4 机制（生产路径真正在跑的东西）

### 1.1 装配（`agent/assembly.py`）

- **取消重组**：所有 agent 看同一份共享历史（段落档 + 近期原文 + 尾部信封），不再按域重切。
  `_assemble_messages_impl` 里视图分化分支已死（HEAD 里仍被 `v4_enabled()` 挡着；工作树里已删）。
- `_assemble_messages(deliver, full_material)`：主装配；`deliver=False` 不取件（维护/诊断用），
  `full_material=True` 不做主 agent 路由裁剪（维护/预览用）。
- **主 agent 路由裁剪**（`router_only`）：Main 的闭合轮按段落渲染，不背别人工作的原文。
- **身份卡/职责表/执行者索引**：只在 `_split_happened()`（注册表有子 agent 或有域树）时注入。
- **传话（thread）**：`_thread_lines` 轮内冻结的收件箱投递，送达即清（破坏性，只在真正发送时取件）。
- **fork 基线**（`_fork_baseline`）：`forked_at > 0` 的子 agent 装配 = 自己 fork 后未折的轮全量
  ＋ 其余轮段落；判据 `seq >= forked_at` 且 `active_view` 匹配（2026-09-20 已订正反向笔误）。
- `_render_compact/_render_collapsed` 仍处理**历史遗留的 `org_state=="done"` 轮**（V3 时代整理的），
  是兼容旧数据的活代码，不是死代码。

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
- 注册表：**ID 体系 v2**（`AGENT_ID_SCHEME=2`）：Main + 顶层 A/B/C…，子域 A-1、A-1-1；
  `migrate_agent_ids` 加载期迁移老数据（scheme<2）。

### 1.4 前端（`webui/index.html` + `serve.py`）

- 项目页画布树（`splitTreeHtml`）：按 ID 层级画倒树，框色 = 归属 agent，`↑R{n}` 生长轨迹；
  只读投影 `task.json`。
- `VIEWSIZES`：V4 两态（`shared` 共享上下文 / `forked` 各家一份），旧链路第三态（按域重组）服务端不再给。

---

## 2. 淘汰：代码仍在、生产不再走（死代码 / 旧机制残留）

> 删之前先看这一节：这些都是**"塌开关/删对照组后没删干净"或"被 V4 取代"的残留**，
> 已核实生产路径不可达。分三类：① 恒假分支（塌开关的壳）；② 整条死管线；③ 死函数/死 import。

### 2.1 恒假分支（塌开关后没清的壳）

| 位置 | 内容 | 状态 |
|---|---|---|
| `serve.py:1151` 之后（1153–1200） | "按域视图枚举"（含 1171 `_assemble_view_messages`） | `_v4_on()` 恒真 → 永不执行 |
| `serve.py:1566` | `if not _v4_on(): return "raw"` | 恒假 |
| `serve.py:1809/1855` 的 else 分支（1818-1826、1864-1869） | 按域视图回退（`_assemble_view_messages`） | 恒假 |
| `maintenance.py:1095` `_org_worker` else | 旧二元组走 `_parallel_maintenance` | 生产只入队 v4 三元组 → 永不触发 |
| `core.py:869-891` | `_inject_file_map_if_changed`：`return False` **之后的整段**（874-891） | 不可达（文件地图机制停用） |

### 2.2 整条死管线（org 整理）

| 代码 | 生产死因 | 谁还在用 |
|---|---|---|
| `_organize_rounds`（`maintenance.py:1709`） | 只被 `_parallel_maintenance` 调，后者生产不可达 | 测试、`scripts/org_test_28.py`、`split_test.py`、`acceptance_long_session.py` |
| `_parallel_maintenance`（3539） | 调用点全在 `if True:` 死分支后（433/489）或 `_org_worker` else（1095） | 同上 |
| `_run_maint_pipeline`（3540） | 只被 `_parallel_maintenance` 调 | 无 |
| `_maybe_organize_batch` 的 404–439 段 | `if True:` 块内必 return，后面旧 org 路不可达 | — |
| `organize_backlog` 的 473–501 段 | 同上 | — |
| `_unorganized_rounds`（308） | 只被上面两段死区调 | 无 |
| `_milestone_map_lines`（`assembly.py:966`） | 只被 `_organize_rounds` 调 | 测试 |
| `_ORG_*` 常量 / `submit_organization` schema / `_ORG_REPAIR_HINT` | 只被 `_organize_rounds` 用 | 无 |

### 2.3 按域视图装配链（V4 取消重组）

| 代码 | 生产死因 | 谁还在用 |
|---|---|---|
| `_assemble_view_messages`（`assembly.py:512-689`） | 生产调用点只剩 serve 恒假分支 | `scripts/diag_view_assembly_buckets.py`、`maint_health.py:491`、测试 |
| `_view_round_head/_view_round_detail`（827/858） | 只被 `_assemble_view_messages` 用 | 测试 |
| `views.view_blocks_by_round`（511）`folded_block_lines`（482） | 只被视图装配链用 | 测试 |
| `_file_map_lines`（`assembly.py:1345`） | 工作树已把 `file_map` 恒置 `[]` | `scripts/maint_health.py:193` |
| `views.file_map_lines`（905） | 只在 `core.py` 死区（2.1 末行）与测试里用 | 测试 |

### 2.4 旧分裂输入分支（`_split_rounds` 的 else）

| 代码 | 生产死因 |
|---|---|
| `_split_rounds` 2031–2053 段 | `if True:`（2020）恒真，else 不可达 |
| `_split_hard_data` / `_chat_block_share` / `_split_view_watermarks` / `_block_map_lines` / `_split_coverage_lines` | 只在上面的 else 死分支里调（`_split_view_watermarks` 脚本还在用） |

### 2.5 死 import / 未用变量（pyflakes 核实，非 `__init__.py` 再导出）

- `serve.py:126` `round_open_times(rounds: Iterable[dict])` —— `Iterable` 未定义（有 `from __future__ import annotations`，运行时不炸但注解悬空）。
- `serve.py:435/437` `_execute_turn` 里 `MODE_MANAGED`、`_build_agent` 两个 import 未用。
- `serve.py:266` `account` 未用；`split_lifecycle.py:31/125`；`ui.py:172/211`；`cli/session.py:66`；`cli/render.py:147/155/164`；`blocks/digest.py:15`。

### 2.6 前端死展示分支

- `webui/index.html` 3936–3998 的三态分支第三态（"重组上下文 · 子 agent 视图"）：服务端 V4 恒给 shared/forked，该文案永不出现。

---

## 3. 待办（已拍板未实现 / 已知缺陷）

### 3.1 未提交的工作树改动（§222 塌开关）

- 6 文件改动在磁盘未提交。两条路：**直接提交**（它就是"对照组删除"的一部分），或先按 §220 清单
  继续删干净再一起提交。§220 原文待删清单：
  1. `WOVRA_V4` / `v4_enabled()` 开关（14 调用点）＋ `tests/conftest.py` 的 `_legacy_paths_by_default`——**工作树已做**（未提交）；
  2. `WOVRA_ACTIVE_VIEW` / `routing.active_view_enabled()` ＋ 视图分化装配 `_assemble_view_messages`（连同 `tests/test_agent/test_view_assembly.py`）；
  3. 旧 org 整理流水线：`_organize_rounds`／org 提交 schema（`_ORG_*`）／`_split_rounds` 非 V4 半／`_render_compact`（**注意**：`_render_compact` 对历史 `org_state=="done"` 轮仍是活代码，删前确认没有旧会话数据依赖）／`_render_collapsed`；
  4. staged view（`_prepare_settle_views` / `_apply_staged_views`）——**当前仍在 V4 运行**（归属判定可提前落、轮边界一次性生效），删它要连同改 `_publish_product_early`/`_settle_after_maintenance` 的调用；
  5. 前端 `VIEWSIZES` 旧链路三态分支、`.env.example` 里 `WOVRA_V4`/`WOVRA_ACTIVE_VIEW` 两个开关、`settings.py:108` 的 `WOVRA_V4` Spec。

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
  `_refresh_view_observations` 在轮闭合时重算——两者是否同源已在 §228 修过，但"回落是否应该
  按真实装配体量而非观测值"仍值得确认。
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
