# Wovra 代码阅读理解指南

> [!IMPORTANT]
> **文档状态：现状** — 通读 `src/wovra/` 的导航图：每块代码"是什么、为什么、怎么读、多深"
>
> 面向读者：想真正读懂 Wovra 代码的人。本文按**运行主线**组织，而不是按文件——因为机制
> 横跨多个文件，顺着文件读会反复跳。每节标注 **深读**（机制核心，建议逐行）或 **浅读**
> （支撑/外围，知道接口即可）。
>
> 基于 HEAD `37d1134`（2026-09-22 晚）。行号是当时的，函数名长期有效。
> 配套：`docs/architecture-status.md`（代码级现状/死代码）、`docs/organization-split-explained.md`（机制通俗版）、
> `docs/context-management-v4-intent.md`（V4 设计依据）。

---

## 0. 先建立骨架：一次请求的全旅程

读代码前先在心里放一条主线——**用户发一句话之后，系统里依次发生什么**：

```
你发一句话
   │
   ▼ ① cli/prompt.py 或 serve.py 构造 Agent，调用 core.run()
   ▼ ② core.py::run → _open_or_reuse_round（开/续轮）
   ▼ ③ core.py::_deliver_user_input → assembly._assemble_messages（装配上下文）
   ▼ ④ llm.chat()（唯一模型出口）→ 流式返回 → 工具调用逐个执行（tools/）
   ▼ ⑤ 干完 → core.py::close_round（轮闭合结算链，见 §3）
   ▼ ⑥ maintenance：水位到了 → 结算/分域/折叠/回落（见 §4）
   ▼ ⑦ 结果落盘 task.json ← 前端 serve.py 只读投影
```

**四条主线，对应四个文件**（这是整个代码库的骨架）：

| 主线 | 文件 | 一句话 | 深度 |
|---|---|---|---|
| 装配（这轮模型看到什么） | `agent/assembly.py` | 共享历史 → 段落/原文 → 尾部信封 → 发给模型 | **深读** |
| 轮生命周期（一轮怎么跑完） | `agent/core.py` | 开轮 → 路由 → 执行 → 闭合 → 结算链 | **深读** |
| 维护（水位到了干什么） | `agent/maintenance.py` | 每轮一段话、分域、折叠、回落 | **深读** |
| 数据（task.json 长什么样） | `task.py` + `registry.py` + `views.py` | 持久状态、agent 注册表、域树 | 浅读（结构）+ 深读（registry） |

外围：`tools/`（工具箱，浅读）、`serve.py` + `webui/`（前端，浅读）、`llm.py`（模型出口，浅读）、
`blocks/`（块结构，V4 下已边缘化，跳过）、`cli/`（终端入口，浅读）、`scripts/`（仪器，按需）。

---

## 1. 装配：模型这一轮看到什么（深读 `agent/assembly.py`）

**读法**：从 `_assemble_messages`（51 行）进入，它只做两件事——调 `_assemble_messages_impl` 拿到消息、
记 `last_context_estimate` 和 per-agent 观测。核心在 `_assemble_messages_impl`（90 行）。

**装配的产物结构**（从前往后）：

```text
[system]           系统提示词（人设 + 工具说明）
[历史]             已闭合轮：
                     ├─ 折过的轮 → 段落（note 渲染，一行一段话）
                     ├─ 未折的轮 → 原文（事件按协议重放）
                     └─ Main 专属：router_only 裁剪（闭合轮一律段落，不背原文）
[当前轮]           本轮 user 输入 + 工具结果流
[尾部信封]         账本/todo、全局职责表、执行者索引、传话（thread）、身份卡
```

**五个关键分支/机制**（每读一个就记一个"为什么"）：

1. **router_only**（约 188 行）：主 agent 的闭合轮**一律按段落渲染**，不进原文。
   为什么：Main 只做路由，不该背子 agent 工作的原文（用户："活都是 A 在干，其就路由一下"）。
2. **折叠的轮 = 段落**（约 200 行）：`note_state=="done"` 且 `folded` → `note_module.user_slot + render_note`。
   两档折叠：一级（原文→段落，结算时就生效）、二级（段落→只留用户输入，`folded=="users"`）。
3. **fork 基线** `_fork_baseline`（486 行）：已激活（`forked_at>0`）的子 agent 不看共享全量，
   而是**自己的轮全量 + 别人的轮段落**。判据 `seq >= forked_at` 且 `active_view` 匹配。
4. **尾部信封** `_tail_envelope`（360 行）：高频变化状态（职责表/todo/传话）放尾部——
   改它只作废信封（1-2K tok），不连累历史（缓存前缀纪律的布局体现）。
5. **传话** `_thread_lines`（403 行）：收件箱投递，**送达即清**（破坏性，只有真正发送时才取件）。

**浅读部分**：`expand_history`（879 行）及 `_expand_*` 家族——按块/轮/事件取回原文的工具，
读接口即可（模型调它拿细节）。`_estimate_messages`（746 行）——token 估算，机械函数。

---

## 2. 轮生命周期：一轮怎么跑完（深读 `agent/core.py`）

**读法**：从 `run()`（1405 行）进入 → `_open_or_reuse_round`（469 行）→ 循环（装配→模型→工具）
→ `close_round`（1311 行）。工具注册在 `__init__`（170 行）到 `register`（417 行）一带。

**开轮**（`_open_or_reuse_round_locked`，485 行）：
- 上一轮还开着 → 复用（新输入并入）；
- 否则新开一轮，写 `user_input`，调用 `_settle_and_route`（634 行）做归属判定。

**路由**（`_rule_view` 543 / `_route_view` 567）：
- 规则建议（文件名/职责命中）→ 写轮上 `active_view` + `route_hint`；
- **恒由 Main 起手**，建议 ≠ 强制（`active_view` 只是标记，谁干由模型转交决定）；
- `_settle_views`（646 行）：分域产物生效后给"没赶上分域"的旧轮补判归属（零 LLM）。

**文件归属**（`_file_guard_object` 693 / `_claim_new_file` 779 / `_file_permission` 718）：
- 写/改文件时按"最深 path 前缀"找归属 agent，无权则拒（`permissions.py` 是执行层，这里是判据层）；
- `_guess_file_note`（821 行）：新文件从首行猜一句话描述。

**轮闭合** `close_round`（1311 行）——这是全库最重要的收尾函数，**顺序即契约**：

```text
① 块切分（segment_round_by_file，落盘）
② _settle_round_notes_of_round   每轮一段话（本轮结算，异常 → _note_failed 留痕）
③ _fill_spawned_agent_duties     新建 agent 没自报职责 → 用本轮段落兜底
④ _backfill_stage_anchors        阶段锚点回填
⑤ just_closed = current_round    留住"刚闭合的轮"（回落判"谁满了"用）
⑥ _maybe_organize_batch          水位到了 → 结算/分域入队
⑦ _settle_after_maintenance      产物即时生效
⑧ _advance_fold_line             折叠（40% 水位线）
⑨ _maybe_fall_back_to_public     子 agent 满了 → 回落
⑩ _refresh_view_observations     各 agent 观测量重算（界面数字不再慢一拍）
```

**浅读**：`_record_event`（1108 行）/`_live_event`（1142 行）——事件落盘与直播流；
`_persist_rounds`（1300 行）——原子写 + 并集合并（多写者不互相覆盖）；`resume`（1483 行）——续跑。

---

## 3. 维护：水位到了干什么（深读 `agent/maintenance.py`）

**读法**：这是最大的文件（3.3K 行），但机制只有四件事，按序读：

### 3.1 每轮一段话（note，§3.1 起点 `_settle_round_notes` 472 行）

- 触发：`_maybe_organize_batch`（287 行）——`last_context_estimate ≥ 水位` 且过宽限（3 轮）/冷却（3 轮）；
- 分域前：攒批结算（一批轮一次调用）；分域后：每轮每 agent 各一段（`_note_per_round` 428 行判定）；
- 产物形态在 `agent/note.py`（深读 20 分钟就够）：`user_slot`（用户原文）→ `render_note`（一句话）
  → `parse_notes`（把模型输出解析回轮）→ `est_note_tokens`/`est_user_only_tokens`（折叠用）。
- 异步：`_org_queue.put(("v4", batch, snapshot))` → `_org_worker`（990 行）后台跑 → 跑完
  `_catch_up_after_maintenance`（1036 行）补齐维护期间聊过的新轮。

### 3.2 分域（§3.2 起点 `_maybe_split_v4` 797 行 → `_split_rounds` 1453 行）

- **分不分由代码判**：`_split_go`（728 行）——某条线装配体量 ≥ 水位 **且** 活性文件按同轮共现
  能分成 ≥2 簇；都不满足 → 记"不分"（不付 LLM 钱）；
- 要分 → 让模型画结构树（输入只有活性文件，`_split_live_prompt` 54 行）；
- 落地：`_land_domains_incremental`（2097 行）——**按名字匹配既有条目就地更新**（名字即身份），
  新名字发新 id，不退休旧条目（树只长不改）；
- 硬校验：`_resolve_file_refs`（1950 行）归一文件引用、`_validate_block_refs`（2027 行）查块 ID、
  `_skip_incomplete_split`（1077 行）覆盖不全整批拒收。

### 3.3 折叠（§3.3 起点 `_advance_fold_line` 932 行）

- 触发：**公共线内容 ≥ 40% 水位**（`0.4 * watermark`，不是"到满水位"）；
- 规则：**只保留最近 `keep` 轮**（默认 50，`_fold_keep_rounds` 892 行），更早的、有产物的轮降成
  "只留用户输入"（`folded="users"`，二级形态）；
- 纯函数规划：`_fold_window_plan`（899 行）→ 只改 `folded` 标记，不重写历史字节（前缀纪律）。

### 3.4 回落（§3.4 起点 `_maybe_fall_back_to_public` 2245 行）

- 触发：已激活子 agent 的 `ctx_cur ≥ 水位`；
- 动作：把它的 `forked_at` 推到当前轮 → 重建为"当前公共上下文 + 自己的职责"；
- 公共线 ≥ 40% 水位时**先折叠一次**给它留余量；
- **2026-09-22 口径**（§239/§240）：回落前先判"要不要分域"（A 到水位 = 分域判定 + 替换两件事）。

**浅读**：`_publish_product_early`（1130 行，提前落地）、`_prepare_settle_views`（1265 行）/
`_apply_staged_views`（1359 行，预备区机制）、`organize_backlog`（379 行，run 模式收尾）。

---

## 4. 数据层：task.json 与 agent 注册表

### 4.1 持久任务（浅读 `task.py`，看结构即可）

- `Task`（456 行）：一个会话 = 一个 Task；字段 = rounds / registry / task_state / plans / meta；
- `TaskState`（279 行）：拍板/已知问题/约束的账本，`apply_patch` 由结算产物驱动；
- **落盘纪律**：`_write_atomic`（99 行）+ `_replace_with_retry`（83 行），`tasks/` 对工具层禁写；
- 读时注意：`rounds` 是"轮列表"，每轮 = `{seq, user_input, events, end_state, active_view,
  note, note_state, folded, split_state, ...}`——**字段即机制**，看一个机制先去轮上找它的字段。

### 4.2 注册表（深读 `registry.py`，这是 agent 体系的真相来源）

- **ID 体系 v2**（`top_id` 46 行 / `migrate_legacy_id` 61 行）：Main + 顶层 A/B/C…（Excel 式），
  子域 A-1、A-1-1；父 = 去掉最后一个 `-N`；
- `build_entries`（312 行）：域树 → 注册表条目（含文件归属、职责）；
- `land`/`merge_into`（825/845 行）：落地与合并；
- `owner_of_file`（223 行）：文件 → 归属 agent（最深 path 前缀）；
- `mark_forked`（157 行）：激活标记（`forked_at` 写入）；
- `migrate_agent_ids`（468 行）：老数据（scheme<2）加载期迁移。
- **注意已知缺陷**（worklog 未修）：改名时 `by_name` 索引不更新 → 可能重名。

### 4.3 域树与视图（浅读 `views.py`，V4 下只剩工具性功能）

V4 取消按域重组后，`views.py` 的"视图物化"那一半（`view_for_domain`/`build_views`/`human_report`）
**只被 `wovra views` 命令和体检仪器用**；仍在运行时起作用的：`event_owners`（568 行，执行者索引）、
`round_step_segments`（601 行，步数分段）、`executor_index_lines`（633 行，执行者索引行）、
`files_by_domain`（1051 行，文件归属展示）。其余按需读。

---

## 5. 外围层（全部浅读，知道接口即可）

### 5.1 工具箱 `tools/`（按名字猜用途 + 读 docstring）

| 文件 | 内容 | 备注 |
|---|---|---|
| `safety.py` (1.4K) | 工作区边界、命令越界判定、确认门、禁写区 | 最大最重，但**读接口**即可 |
| `files.py` | 读/写/改/删/移/搜索/检查点 | 被模型直接调用 |
| `web.py` | web_search / web_fetch / web_automate | 多供应商 + 本地兜底 |
| `eyes.py` | screenshot / view_image / page_text | 图片上限、未注入提示 |
| `background.py` | 后台任务 | |
| `interaction.py` | ask_user、时间、hooks | |
| `limits.py` | 输出上限 + 超限落盘 | |
| `permissions.py` | 按 agent 归属限写 | 判据在 core，这里是执行 |
| `status.py` | 成败判定的唯一权威 | 全部工具共用 |
| `documents.py` | docx/xlsx/pptx/pdf/csv 解析 | 纯 stdlib |

### 5.2 模型出口 `llm.py`（浅读）

唯一模型调用漏斗：`chat()`（310 行）→ `_ensure_client` → 供应商 SDK。**深读点只有两个**：
`reasoning_body`（246 行，thinking/reasoning_effort 切换）和 `cached_tokens_of`（81 行，缓存命中对账）。

### 5.3 前端 `serve.py` + `webui/index.html`（浅读）

- `serve.py`：纯只读 HTTP API（GET：sessions/meta/views/view-sizes/pending-views/context/plan/tree/
  rounds/jobs/live/usage + POST：sessions/settings/providers + DELETE）+ 静态文件；
  核心口径：**task.json 是唯一事实源，前端是只读投影**；`_shared_views_payload`（约 1151 行）是
  "各 agent 看到什么"的 API 面。
- `webui/index.html`（单文件 5K 行）：零构建。深读点：`splitTreeHtml`（分域生长树画布）、
  `ensureViewSizes`（上下文占用条 + fork 签名）、`applyPlanCtx`（fork 态切换）。

### 5.4 配置与供应商 `settings.py` / `providers.py` / `envfile.py`（浅读）

一个登记表（env 键/类型/默认值/中文标签）+ 供应商档案（providers.json：端点/模型/能力）+ .env 原子读写。

### 5.5 CLI `cli/`（浅读）

`main.py`（子命令分发）→ `session.py`（会话锁/任务解析）→ `prompt.py`（Agent 构造）→
`interactive.py`（chat 循环）→ `render.py`（流式渲染）。**深读点**：`prompt.py` 的 Agent 构造
（`_build_agent`，它把 system prompt、工具、维护开关拼起来）。

### 5.6 `blocks/`（V4 下跳过）

块结构曾是 V3 的核心，V4 只用于文件生命周期账本（`segment_round_by_file`）。**不用读**，除非要
理解历史会话数据里 `blocks` 字段。

---

## 6. 建议的阅读顺序（两小时版）

1. **30 分钟**：读本文 §0 骨架 + `docs/organization-split-explained.md`（通俗版全景）；
2. **30 分钟**：深读 `core.py::close_round`（§2 的顺序链）——它是所有机制的汇合点；
3. **30 分钟**：深读 `maintenance.py` 的四个机制（note → 分域 → 折叠 → 回落），每个都从
   `_maybe_*` 入口进；
4. **20 分钟**：深读 `assembly.py::_assemble_messages_impl` + `_fork_baseline`；
5. **10 分钟**：扫 `registry.py::build_entries` + `task.py::Task` 字段表，建立数据模型。

**读代码时随身带的三个问题**（这是本项目最深的三个设计约束）：

1. **这条路径会不会打断缓存前缀？**（AGENTS.md §2：只有 promotion 可以断前缀，轮中不许改历史字节）
   ——看到"追加/尾部/冻结/标记位"就是对的，看到"原地改写/重排/重写"就要警觉；
2. **tools 数组序列化变没变？**（恒定数组纪律）——看到"根据状态增删工具"就要警觉；
3. **这个字段是给谁看的？**（轮字段 = 机制真相；观测字段 = 界面投影；history 行 = 留痕）

---

## 7. 每块代码的"为什么"速查

| 机制 | 一句话为什么 |
|---|---|
| 取消按域重组 | 树与上下文不一致的整类 bug 从源头消失（V4） |
| 每轮一段话 | 把"全过程"降成"每轮干了什么"；分域后一轮一整理 |
| 分域只画活性文件树 | 分不分由代码判（满了 + 分得开），模型不背判据 |
| 增量演进落地 | 名字即身份：树只长不改，反复分域不换人 |
| 折叠保留近 50 轮 | 用户口径（2026-09-22）：公共线 40% 触发 + 近 50 轮窗口 |
| fork 基线 | 子 agent 激活前共享公共上下文（零成本待命），激活后各看各的 |
| 回落 | 子 agent 满了 = 重建为"公共上下文 + 自己的职责"，不自己折 |
| 观测刷新 | 材料变了但 agent 本人没跑 → 界面数字要重算（不再"慢一拍"） |
| tools 数组恒定 | 服务端把工具定义算进缓存前缀，一差分叉即全丢 |
| 禁写 `tasks/` | 会话数据是真相来源，工具层对它拒写放读且不可授权 |

---

## 8. 陷阱与易错点

- **别用"出现次数"判断死代码**：`self._foo()` 是属性访问，pyflakes 看不见；删函数必须
  grep 全仓（含 tests/scripts），且注意 `x or self._foo(...)` 的短路（`_org_fallback_base` 教训）；
- **`serve.py` 的 `_v4_on()` 恒真**：它 True 分支之后的 else 是死代码（历史上挂着已删函数的调用）；
- **`ctx_cur` 是观测值不是装配值**：界面显示用，水位判定用 `last_context_estimate`（真实装配）；
- **`active_view` 只是标记**：写它不等于"谁在干"，干不干由模型按职责表转交决定；
- **worklog 有两轮编号**（§1-§228 与 9-22 从 §208 重计）：以标题日期区分，不按号唯一；
- **`wovra views` 展示的是"没人再看到的那一份"**：V4 不按域重组，该命令只用于排查历史。

---

## 附：一张图（模块依赖）

```text
cli/ ──► core.py ──► assembly.py ──► llm.py ──► 供应商
  │        │  │           │
  │        │  └─── maintenance.py ──► note.py（每轮一段话）
  │        │         │  ├─ _split_rounds → registry.py（落地）
  │        │         │  ├─ _advance_fold_line → note.py（折叠）
  │        │         │  └─ _maybe_fall_back_to_public（回落）
  │        │         └─ tools/（模型可调的工具箱）
  │        └── task.py（持久化 task.json）◄── 唯一事实源
  │
serve.py ─► 只读投影 ─► webui/index.html
```
