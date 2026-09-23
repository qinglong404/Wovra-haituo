# Wovra 架构现状审查（代码级）

> [!IMPORTANT]
> **文档状态：现状** — 代码级现状审查：现行机制/仍残留/待办（本文档体系的地图）

> 依据 2026-09-22 对 `src/wovra/` 全量代码的静态审查（pyflakes + 调用链追踪 + 工作树 diff 核对）
> 整理。分三节：**现状**（现行 V4 机制）、**淘汰**（已删除的旧机制/死代码，留档）、
> **待办**（已拍板未实现 / 已知缺陷 / 仍残留待清）。
>
> 状态口径：**"生产路径" = 现行运行时**；脚本/测试仍在调用不算"活"。
> 本版已按 HEAD `53065a9` 更新：**死代码三步清理（`b48745e`）与删旧整理出口（`53065a9`）已提交**，
> 旧清单里的"仍残留"整节已随之清空，现只剩字段级与展示层的残渣（见 §2.4）。

---

## 0. 仓库状态快照（先看这个）

- **HEAD = `5a7b2bf`**（webui 子进程环境修复；2026-09-23 第二轮共 22 个提交，外部协作者
  XX1mc1XX 做，每批配 worklog 一节），`main` 与 `origin/main` 一致。
- 提交链（2026-09-23 第二批，按时间；worklog §241–§259）：
  - `9bdfe50` tiktoken 加载不再无限阻塞 ＋ 结算补第二跳 ＋ 同名落地前收口（§241/§242）；
  - `5f33e46` 工具调用护栏：重复调用 ＋ 连续失败提示（§243）；
  - `ff035c7` 护栏补两处技术债；修 Windows mtime 精度导致的 flaky；文档对账（§243 补记）；
  - `df67245` Windows 侧清账：钩子理由被吞、探针吞链接、4 个测试编码/转义（§244）；
  - `b7d966d` scripts/ 里同一个编码坑的另一半：补 encoding（§245）；
  - `1c25ec4` 运行限制护栏：单段 wall-clock ＋ 输入预算（§246）；
  - `8e174a4` 三个工具的首段补关键约束（**前缀缓存全量失效一次**，§247）；
  - `f03d25c` CLI 交互模式的 prompt 与 tools 不同步（§248）；
  - `e34c955` / `a7dd1b2` / `ac1b528` 第二轮评审（并发 / 错误恢复 / 数据完整性）实修（§249–§251）；
  - `931c0f3` 权限守卫改 thread-local；`f52a02c` `_persist_rounds` 跨实例锁（§252/§253）；
  - `5de31ed` 文件写入改原子写；`7a78f4e` 给模型看的文本标省略；`3e78284` 两处"不该改"的留痕（§254–§256）；
  - `9a7fe7d` serve 会话锁等维护跑完再放（§257）；
  - **`86417fa` 测试套件首次全绿**（env 泄漏掩盖 13 例顺序依赖，§258）；
  - `5a7b2bf` webui 子进程环境（§259）。
- 提交链（2026-09-23 第一批，按时间；历史留档）：
  - `37d1134` 及之前一批：文档按 7 条口径对账（折叠时机 / 整理判据 / 回落范围，worklog §233–§240）。
- 提交链（2026-09-22，按时间；历史留档）：
  - `d09fde0` 删对照组（一）：baseline 对照模式整块拿掉；
  - `62f5c91` 删对照组（三）：`WOVRA_V4` / `WOVRA_ACTIVE_VIEW` 两个开关、`_assemble_view_messages`
    整段、旧"已整理＝紧凑视图"那一支、settings/.env.example 条目、前端三态文案、
    `tests/conftest.py` 的 `_legacy_paths_by_default`，60 余条测被删机制的用例删除；
  - `ec595c8` 删对照组（四）：4 处 `if True:  # 对照组已删` 占位收干净、旧 org 批处理尾部删除、
    `organize_backlog` 旧循环删除、`_org_worker` else 支塌成只跑 v4；
  - `f76f3e8` / `5e71370` / `96189fa`：文档体系分类整理、作证脚本固化、死代码审查清单；
  - **`b48745e` 死代码三步清理（§226）**：修好已被删坏的常驻仪器 `scripts/maint_health.py`，
    按文档的三步（D/A/B 批）删净旧 org/分裂残骸，6 条 xfail 改写，新增 `scripts/unreachable_scan.py`；
  - **`53065a9` 删旧整理出口（§227）**：`submit_organization` 工具与 schema、守卫方法、
    `_org_failure_evidence` 删除；格式纪律（`_FORMAT_DISCIPLINE`）接回现行分域调用。
- 工作树只剩 `webui/vendor/github.min.css` 未跟踪（别的会话的产物，**勿提交**）。

> 教训留档：`dead-code-review.md`（静态审查）漏掉了"常驻仪器已经跑不起来"——对照组删除（三）
> 拿掉 `routing.ACTIVE_VIEW_ENV` 后，`scripts/maint_health.py` 一条命令就是 `AttributeError`。
> **静态审查看不到"工具已坏"，跑一次仪器才看得到。**


---

## 1. 现状：现行 V4 机制（生产路径真正在跑的东西）

### 1.1 装配（`agent/assembly.py`）

- **取消重组**：所有 agent 看同一份共享历史（段落档 + 近期原文 + 尾部信封），不再按域重切。
  `_assemble_messages_impl` 里视图分化分支已删干净（`62f5c91`）。
- `_assemble_messages(deliver, full_material)`：主装配；`deliver=False` 不取件（维护/诊断用），
  `full_material=True` 不做主 agent 路由裁剪（维护/预览用）。
- **公共线 = 段落档**：已闭合轮只要写成了段落就按段落渲染（`full_material=True` 的维护/预览除外，
  那里必须给原文）；"干活的那个 agent 自己那条线"走 `_fork_baseline`（自己的轮全量）。
- **身份卡/职责表/执行者索引**：只在 `_split_happened()`（注册表有子 agent 或有域树）时注入。
- **传话（thread）**：`_thread_lines` 轮内冻结的收件箱投递，送达即清（破坏性，只在真正发送时取件）。
- **fork 基线**（`_fork_baseline`）：`forked_at > 0` 的子 agent 装配 = 自己 fork 后未折的轮全量
  ＋ 其余轮段落；判据 `seq >= forked_at` 且 `active_view` 匹配（2026-09-20 已订正反向笔误）。

### 1.2 维护管线（`agent/maintenance.py`）

- **水位闸门**（`_maybe_organize_batch`）：`last_context_estimate >= 水位` 且过宽限 → 攒批结算；
  装配尾悬空时不取快照，置 `_maint_deferred` 并留痕"水位检查推迟"（结果落盘后补做）。
- **轮闭合结算**（`close_round` 顺序）：`_settle_round_notes_of_round`（每轮一段话）→
  `_fill_spawned_agent_duties` → `_backfill_stage_anchors` → `_maybe_organize_batch` →
  `_settle_after_maintenance`（产物即时生效）→ `_advance_fold_line`（折档）→
  `_maybe_fall_back_to_public`（子 agent 到水位回落）→ `_refresh_view_observations`（观测量重算）。
- **分域**（`_maybe_split_v4` → `_split_rounds`）：批次 = 已闭合未分析轮；**分不分由 `_split_go` 代码判**
  （某线装配体量 ≥ 水位 ＋ 活性文件按同轮共现 ≥2 簇）；输入只有**活性文件**；模型只画树
  （`_split_live_prompt`：材料 → `[格式纪律]` → `[分域结构指令]`）；产物走 `_land_domains_incremental`
  （增量演进：按名字就地更新，不退休旧条目）。
- **折叠**（`_advance_fold_line`）：公共线内容到 **40% 水位**就折——**只保留最近 N 轮**
  （`WOVRA_FOLD_KEEP_ROUNDS`，默认 50），更早的轮降成"只留用户输入"（`folded == "users"`，
  细节要时 `expand_history` 展开）；`_fold_window_plan` 纯函数选轮，只在轮闭合处推进。
  换档不设冷却（只有水位说话）。
- **回落**（`_maybe_fall_back_to_public`）：子 agent `ctx_cur >= 水位` → **先触发一次分域判定**
  （`over_hint` 带"替换前量到的体量"，否则替换后判据看不见那条线），再把 `forked_at` 推到下一轮
  （闭合那一刻替换掉到当前轮为止的全文），
  重建为"当前公共上下文 + 自己职责"；公共线 ≥40% 水位时先折一次早期内容。
- **观测刷新**（`_refresh_view_observations`）：折档/落地/回落等材料变了但 agent 本人没跑的边界，
  把各 agent `ctx_cur` 重算成"它现在会看到多少"（纯函数、零 LLM、不动 `last_context_estimate`）。
- **常驻 tools 数组**（2026-09-22 §227 后）：分域前 4 个（`expand_history` / `submit_round_notes` /
  `submit_domains` / `todo`），分域落地那一刻加上 6 个身份类（notify / consult / list_agents /
  route_to / update_responsibility / join_with）。`.py` 侧的提交工具都常驻注册，
  保证同一阶段内 tools 序列化恒定（AGENTS §2 硬线）。

### 1.3 账本 / 路由 / 注册表

- 账本（`task_state`：拍板/已知问题/约束）**全体共享**；todo/计划按 agent 分（`plans_index`），
  别人只读。
- 路由：`routing.py` 是**纯函数层**（`resolve_agent` / `match_domains` / `route`）；而
  `_rule_view`（规则建议 → 轮上写 `active_view`）、`_settle_views`（渐近归属补判）、
  `_route_hint_lines`（给 Main 的转交提示）是 **Agent 的方法**，在 `core.py`；
  `identity_card` / `responsibility_lines` 多 agent 时注入。
  **订正**（2026-09-23 第三轮评审查出）：原文把后三者归给了 `routing.py`，那里只有前三个纯函数。
  （`active_view_enabled` 开关已删，路由不再有"关掉退回单体"的旁路。）
- 注册表：**ID 体系 v2**（`AGENT_ID_SCHEME=2`）：Main + 顶层 A/B/C…，子域 A-1、A-1-1；
  `migrate_agent_ids` 加载期迁移老数据（scheme<2）。

### 1.4 前端（`webui/index.html` + `serve.py`）

- 项目页画布树（`splitTreeHtml`）：按 ID 层级画倒树，框色 = 归属 agent，`↑R{n}` 生长轨迹；
  只读投影 `task.json`。
- `VIEWSIZES`：V4 两态（`shared` 共享上下文 / `forked` 各家一份），旧链路第三态文案已删（`62f5c91`）。

---

## 2. 旧机制与死代码：已删 vs 仍残留

> 三批删除已全部落地：对照组（`62f5c91`/`ec595c8`）、死代码三步清理（`b48745e`）、
> 旧整理出口（`53065a9`）。下面分**已删除**（留档）与**仍残留**（当前真实存在的东西）。

### 2.1 已删除（对照组：（一）（三）（四），git 历史可查）

| 东西 | 位置 | 提交 |
|---|---|---|
| `v4_enabled()` 本体 + 14 个调用点 | `support.py` / `assembly.py` / `core.py` / `maintenance.py` / `serve.py` | `62f5c91` |
| `WOVRA_ACTIVE_VIEW` / `active_view_enabled()` + 3 个调用点 | `routing.py` / `core.py` / `assembly.py` | `62f5c91` |
| `_assemble_view_messages` 整段（按域视图装配） | `assembly.py`（原 512-689） | `62f5c91` |
| 旧"已整理＝紧凑视图/降档"那一支 | `assembly.py` | `62f5c91` |
| `settings.py` 的 `WOVRA_V4` 条目、`.env.example` 说明行 | 配置 | `62f5c91` |
| 前端"旧链路"三态文案 | `webui/index.html` | `62f5c91` |
| `tests/conftest.py` 的 `_legacy_paths_by_default` | 测试 | `62f5c91` |
| 4 处 `if True:  # 对照组已删` 占位 + 不可达的旧 org 批处理尾部 | `maintenance.py` | `ec595c8` |
| `organize_backlog` 旧循环、`_org_worker` else 支 | `maintenance.py` | `ec595c8` |

### 2.2 已删除（死代码三步清理，`b48745e`；详见 worklog §226）

**D 批（机械）**：`assembly` 重复 import `note_module`、`maintenance._note_failed` 定义两次、
`serve._v4_on()` 与其死支（含悬挂的 `_assemble_view_messages` 调用、`pending_views` 尾部 90 行
不可达代码）、`ui`/`core`/`cli.render`/`cli.session`/`routing`/`split_lifecycle`/`tools.eyes`
的未用变量与未用 import、serve `pending_views` 里悬空的 `Iterable` 注解。

**A 批**：`_view_round_head` / `_view_round_detail` / `_block_user_text`、`_file_map_lines`、
`_render_compact` / `_render_collapsed`、`_split_hard_data` / `_chat_block_share` /
`_split_coverage_lines` / `_split_view_watermarks`、`views.folded_block_lines`、
装配里恒空的 `file_map` 分支。

> 订正：上一版本文档把 `_file_map_lines` 记成 `62f5c91` 删的——实际它一直活到 `b48745e`。

**B 批**：`_organize_rounds`、`_parallel_maintenance`、`_org_fallback_base`、`_block_map_lines`、
`_milestone_map_lines`、`_unorganized_rounds`、`_org_repair_messages`、`_extract_org_state`、
`_ORG_SUBMIT_TOOL` / `_ORG_REPAIR_HINT`、`prompts._ORG_META_INFO` / `_ORG_TAG_INSTRUCTIONS` /
`_SPLIT_INSTRUCTIONS` / `_ORG_FORMAT_DISCIPLINE`。

**顺手（扫描扫出来的）**：`_publish_product_early` 里 `continue` 之后 36 行不可达的旧两级替换路、
`core._inject_file_map_if_changed` 里 `return False` 之后 18 行不可达——新增仪器
`scripts/unreachable_scan.py`（AST 扫"终止句之后同块还有语句"）钉住，现报 0 处。

**本批漏掉、由复核补上的一处**：`maintenance.py` 的 `_split_rounds`（V4 活路径）里
`base_messages or self._org_fallback_base(rounds)` —— 被删函数的调用点没删。生产不炸（该调用点
总传非空快照，`or` 不求值右边），直调/未来改动才会炸；pyflakes 与未达扫描都看不见这类。
修法：`list(base_messages or [])`；为此固化 `scripts/dangling_ref_scan.py`（见 §4），现报 0 处。
6 条 xfail 全部按 V4 夹具改写（结算 ＋ 分域的真实水位路径），套件里不再有 xfail。
旧流水线脚本 7 个（`acceptance_long_session` / `split_rehearsal` / `org_test_28` / `split_test` /
`diag_view_watermarks` / `diag_view_material_copy` / `diag_view_assembly_buckets`）按"脚本不删"
保留，文件头挂退役说明（重跑会 NameError，当前口径用 `scripts/maint_health.py`）。

### 2.3 已删除（旧整理出口，`53065a9`；详见 worklog §227）

| 东西 | 位置 |
|---|---|
| `submit_organization` 工具（注册 ＋ 守卫方法） | `core.py` / `ledger.py` |
| `_ORG_SUBMIT_SCHEMA`（176 行手工 schema） | `prompts.py` |
| `_org_failure_evidence`（org 专用失败现场留痕，无调用点） | `maintenance.py` |

同时把 2026-09-11「护栏前移」的格式纪律接回**现行**分域调用：`prompts._FORMAT_DISCIPLINE`，
拼接点在 `_split_live_prompt`（材料 → 纪律 → 指令，提交句收尾）；结算路不夹带。

### 2.4 仍残留（当前真实存在；生产不走或只作历史数据兼容）

| 东西 | 位置 | 状态与理由 |
|---|---|---|
| 残留轮字段：`org_state` / `org_generation` / `block_summaries` / `merged_anchor` / `merged_skip` / `user_input.normalized` / `user_input.key_constraints` | 各轮 dict | **没人写、仍有人读**（老会话数据的兼容读路径）：`org_state`（`_maybe_organize_batch` 的冷却闸门、`serve` 展示）、`org_generation`（`views` 代次）、其余由 `views` / `ui` / `expand_history` / `serve` 的材料层展示读。`_stage_org_state`（唯一写入方）已随 2.5 删除，故新会话不会再产这些键 |
| `views.py` 的**视图物化**那一半（`build_views` / `human_report` / `slice_state` / `view_blocks_by_round`） | `views.py` | 运行时装配不用（V4 取消重组），但 CLI `wovra views` 与仪器 `maint_health` 仍在用；同一模块的 `executor_index_lines` / `agent_ledger` / `stage_plan` / `coverage_gap` / `files_by_domain` / `event_owners` / `round_account` / `ownership` 是**生产活代码**（`latest_domains` 在 `registry.py`） |
| **文件地图**那条链：`views.file_map_lines` ＋ `Task.file_map_sig` ＋ `core._inject_file_map_if_changed`（现为 `return False` 空壳，轮开启时仍被调一次） | `views.py` / `task.py` / `core.py` | V4 决定不注入文件地图（内容由"段落 ＋ 尾部职责表"覆盖，且它一变就作废一次前缀）。生产没有调用点，只剩 `tests/test_agent/test_alignment.py` 三个用例在测。**删它等于把这条已停用的机制整段摘掉（含那条"为什么停用"的注释），要不要做待拍板** |
| 旧流水线脚本 7 个 | `scripts/` | 已挂退役横幅，按"脚本不删"纪律保留 |
| `blocks/` 包 | `blocks/` | 仍服务文件生命周期账本（`segment_round_by_file` → `FileLedger`）；不喂模型（V4 取消块地图） |

### 2.5 已删除（§229 之后的残渣批，cleanup 第二轮）

| 东西 | 位置 | 依据 |
|---|---|---|
| `_stage_org_state`（旧 org 产物键的唯一写入方） | `maintenance.py` | 全仓 grep 无调用点。删除后 `_promote_org_results` 里对应分支**保留**（`if pending.get(...)` 守卫，只对老会话数据生效） |
| `WOVRA_MAINT_NARROW_TOOLS` 开关（env ＋ `settings.py` 条目 ＋ `.env.example` 行） | `support.py` / `settings.py` / `.env.example` | 用户口径"只有这一个版本、不要对照组"——它自述就是"对照实验/回滚用"。`maint_tools` 随之简化为"返回工作数组的副本"（提交工具名参数一并去掉） |
| `views.stage_boundaries` | `views.py` | 全仓零引用（`stage_plan` 的薄封装，调用点早已消失） |

---

## 3. 待办（已拍板未实现 / 已知缺陷 / 待决策）

### 3.1 可继续清理的残渣（需拍板）

1. §2.4 的**文件地图那条链**（`views.file_map_lines` ＋ `Task.file_map_sig` ＋
   `_inject_file_map_if_changed` 空壳 ＋ 3 个用例）：机制已停用，生产无调用点；
2. `wovra views` 的展示口径（见 3.3）。

### 3.2 已拍板未实现（用户口径）

- **分裂只增不改**：split 产物只 ADD 节点、绝不重写；删 rename/merge（`_merge_same_name_domains`、
  `_merge_never_apart_domains` 仍在 `_split_rounds` 里被调）和分裂提示里的"重述整棵树"；
  `parent` 保持稳定。
- **注册表重名缺陷**——**已修**（本条原写"未批准修"，实际 2026-09-20 起已落地，
  原文引的行号也已过时）。三处：
  * 加载期：`registry.merge_same_name_entries` 由 `Task.load` 调用（2026-09-20）；
  * 运行中：`_land_domains_incremental` 入口也调一次合并，且更新分支里既有条目
    改名后同步 `by_name` 的键（worklog §242）；
  * 合并本身**排除主 agent**（否则模型产出同名域且文件更多时，被删的是主条目，
    路由/账本/执行者索引全断；worklog §242）。
  仍存的**口径差**：`_registry_entry_for` 同名取**第一个**、本批 `by_name` 字典推导取
  **最后一个**——合并之后注册表内不再有同名，这条差只在"同名窗口内"才有意义。
- **规划闸门**（`docs/preflight-planning-intent.md`）：开放话题先规划、审批后再动手——未实现。
- **独立任务评估 / 重度场景验证**：README Roadmap 里的未勾选项。

### 3.3 需要决策的语义问题

- `_maybe_fall_back_to_public` 的回落判据用 `entry["ctx_cur"]`（观测值），而观测值由
  `_refresh_view_observations` 在轮闭合时重算——"回落是否应该按真实装配体量而非观测值"仍值得确认。
- `wovra views` CLI（`cli/main.py:81`）展示的是按域重组的视图材料——V4 下运行时已不按域重组，
  它给的"本视图历史"是**没人再看到的那一份**（摘要里的块数/命中轮/归属仍是有用的事实）。
  保留、改写展示口径、还是退役待定。

---

## 4. 审查方法（可复现）

- `scripts/dead_code_scan.py`：AST 找"定义后全仓引用极少"的函数候选（已固化，纳版本库）；
- `scripts/unreachable_scan.py`：AST 找"`continue`/`break`/`return`/`raise` 之后同块还有语句"
  的不可达代码（`b48745e` 新增，当前 0 处）；
- `scripts/dangling_ref_scan.py`：AST 找 `self.NAME` / `cls.NAME` 里**全仓找不到定义**的
  悬空引用（删函数留调用点那类；带外部基类的类整段跳过）；
- `pyflakes`（临时装到 `/tmp`）扫未用 import/变量：**本项目未固化**，要跑就现装一个隔离 venv，
  别动项目 venv（`uv venv /tmp/lintpy && uv pip install --python /tmp/lintpy/bin/python pyflakes`）；
- `scripts/maint_health.py`：常驻仪器，跑真实会话看装配/触发/整理判定（**改完先跑它**——静态审查
  看不出"工具已经坏了"，`b48745e` 之前它就因为少了一个 env 名而彻底跑不起来）；
- 调用链追踪：每个候选逐一 grep 全仓（含 tests/scripts/webui）核实，排除 `__init__.py` 再导出、
  HTTP handler 名、CLI 入口等惯例引用；删除后跑全套（`uv run --no-sync python -m pytest -q`）。

