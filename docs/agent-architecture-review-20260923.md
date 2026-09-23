# Wovra Agent 架构评审（2026-09-23）

> [!IMPORTANT]
> **文档状态：外部评审** — 由新加入的协作者（XX1mc1XX）用 AI Agent 架构专家框架做的独立评审。
> 行号基于 2026-09-23 的 HEAD。**不是**项目既有文档体系的一部分，供讨论用。

评审框架取自业界 Agent 架构的八条已知陷阱（Sharp Edges），按严重度排序：

| 严重度 | 陷阱 |
|---|---|
| CRITICAL | agent 循环无迭代上限 |
| HIGH | 工具描述含糊或不完整 |
| HIGH | 工具错误未暴露给 agent |
| MEDIUM | 什么都往记忆里塞 |
| MEDIUM | 工具太多（20+） |
| MEDIUM | 一个 agent 够用却用多个 |
| MEDIUM | agent 内部无日志/不可追踪 |
| MEDIUM | 对 LLM 输出做脆弱解析 |

---

## 0. 总评

**Wovra 在「记忆架构」这一维度上明显领先业界标准**——不是勉强达标，是把这一维做到了业界建议的反面教材都不成立的程度：

- 零截断（[AGENTS.md](../AGENTS.md) §1 口径：「不要截断丢失文本」），超限走落盘 spill + 可取回；
- 三层记忆职责清晰，且**分辨率损失只来自整理、不来自装配**（[assembly.py:209-212](../src/wovra/agent/assembly.py#L209-L212)）；
- 前缀缓存纪律当成硬线（[AGENTS.md](../AGENTS.md) §2），tools 数组恒定有明确理由；
- fail-safe：没产物就按原文进（[assembly.py:536](../src/wovra/agent/assembly.py#L536)）。

八条陷阱里，第 4 条（什么都往记忆里塞）、第 7 条（无日志不可追踪）**Wovra 不仅达标，还超出**——账本、worklog、常驻仪器、取证脚本，是很多生产级 agent 系统都没有的观测能力。

**但第 1 条（CRITICAL）完全没做，第 2 条（HIGH）有系统性缺陷。** 下面逐条给证据。

---

## 1. 循环终止条件：四项防线缺失（CRITICAL）

主循环 [core.py:1521](../src/wovra/agent/core.py#L1521)，条件 `while steps_used - base < self.max_turns`（[core.py:1555](../src/wovra/agent/core.py#L1555)）。

退出路径共 5 条，都核实过：

| 路径 | 位置 |
|---|---|
| 出最终回答 → `close_round` | [core.py:1668-1672](../src/wovra/agent/core.py#L1668-L1672) |
| 步数用尽 → 抛 `RuntimeError` | [core.py:1677-1681](../src/wovra/agent/core.py#L1677-L1681) |
| 空响应（`finish_reason=="length"` 或 `empty_streak>2`） | [core.py:1648-1653](../src/wovra/agent/core.py#L1648-L1653) |
| 用户取消 | [core.py:1567-1568](../src/wovra/agent/core.py#L1567-L1568) |
| 工具批次后会合 | [core.py:1620](../src/wovra/agent/core.py#L1620) |

对照业界要求的五项：

| 要求 | 状态 | 证据 |
|---|---|---|
| max_iterations | **有，但按「段」计数** | `WOVRA_MAX_TURNS=200`；`_start_step_segment` 把 `steps_base` 置为当前累计步数（[core.py:1504-1519](../src/wovra/agent/core.py#L1504-L1519)）→ **每段重新给 200 步，无跨段总上限，可无限续** |
| 每轮 max_tokens | 有 | `WOVRA_MAX_TOKENS`，[llm.py:293](../src/wovra/llm.py#L293) |
| 运行超时（wall-clock） | **无** | 循环本身无总时长上限 |
| 成本上限（美元/token 预算） | **无** | 全库无预算上限；`economics.py` 是分域收益公式，不是运行预算 |
| 工具失败熔断 | **🟡 已实施（提示式）** | `_watch_tool_calls` 按 `status.failed`（error ∪ deny）计**连续**失败，到线在结果里加提示（worklog §243）。**只提示、不阻断**——重复调用有合法场景（轮询后台任务、重读文件） |
| 重复动作检测 | **🟡 已实施（提示式）** | 同上：同一工具 ＋ 归一化后同样的参数到线提示，且**只在恰好到线那一次**出现（与看图软线同款，不反复烧 token）。只提示、不阻断 |

一个常见误认：`WOVRA_AGENT_TIMEOUT=60` **不是 agent 运行超时**——它只管 web_automate(TinyFish) 的单次 HTTP 请求（[settings.py:84](../src/wovra/settings.py#L84)、[tools/web.py:1156](../src/wovra/tools/web.py#L1156)）。同理 `WOVRA_READ_TIMEOUT` 是相邻分块静默间隔而非总时长（[llm.py:304-308](../src/wovra/llm.py#L304-L308)）。

**现有防线的实际效果**：200 步/段 + 路由 3 跳（`WOVRA_ROUTE_HOPS`，[ledger.py:428-434](../src/wovra/agent/ledger.py#L428-L434)）+ 看图预算，只能**拖慢**烧钱速度，**不能封顶**。用户手动 `/c` 可无限续段。

> 这一条与项目的核心命题直接冲突：Wovra 的全部成本论证建立在「成本 = 步数 × 增量 + 固定小底座」之上（worklog 里有这个公式）。既然步数是唯一乘数，那**步数没有全局闸门**就是这套成本模型最大的单点风险。

---

## 2. 工具描述生成：首段截断 + 参数无说明（HIGH）

33 个工具（基础 23 + managed 10，[prompts.py:310-341](../src/wovra/agent/prompts.py#L310-L341)、[core.py:346-370](../src/wovra/agent/core.py#L346-L370)）。分域前只广告 27 个（[core.py:429-430](../src/wovra/agent/core.py#L429-L430)）。

**「只取首段」是刻意设计，不是疏漏**（我最初判成生成器缺陷，被项目自己的测试纠正）：

- description 由 `_schema_of` 自动生成，**只取 docstring 首段**（空行切分）——[support.py:249-251](../src/wovra/agent/support.py#L249-L251)
- [test_safety.py:588](../tests/test_tools/test_safety.py#L588) 的 `test_tool_descriptions_first_paragraphs_are_frozen` 锁住首段逐字不变；上方还有 `_TOOL_SURFACE_BASELINE`，并注明「本次改动使前缀缓存全量失效一次」
- 注释写明理由：`glob_files` 的 `include_hidden` 细节在第二段，模型是通过**参数表**得知该开关，**不是靠描述**
- 首段确实承载了关键约束：`read_file` 201 字（含「20,000 行」通读引导）、`run_command` 168 字（含「60 秒」「常驻服务」）——测试正是锁这几条

**真正的缺口是少数工具的文案质量，不是机制**：
- 自动生成的参数只有 `{"type": …}`，**无参数 description**——[support.py:244](../src/wovra/agent/support.py#L244)
- 手工写的 10 个（todo / route_to / notify / consult…）参数带 description，是**例外**（[prompts.py:55](../src/wovra/agent/prompts.py#L55)、[164](../src/wovra/agent/prompts.py#L164)、[353](../src/wovra/agent/prompts.py#L353)、[427](../src/wovra/agent/prompts.py#L427)…）

具体损失（逐字核实）：

| 工具 | 模型实际看到的 description | 丢掉了什么 |
|---|---|---|
| `write_file` | 18 字：「创建或整体覆盖项目内的一个文本文件。」 | 丢掉「覆盖是全量、局部改走 edit_file、防呆 force」（[files.py:824-830](../src/wovra/tools/files.py#L824-L830)） |
| `search_files` | 26 字 | 丢掉目录/递归/模式等用法 |
| `ask_user` | 26 字 | 丢掉「choices 用 `|` 分隔」（[interaction.py:67](../src/wovra/tools/interaction.py#L67)） |

`write_file` 首段只有 18 字，「覆盖是全量、局部改走 edit_file」这条**只影响模型行为、又没有对应参数承载**的约束就送不到模型眼前（不像 `glob_files` 有参数表兜着）。这是**文案质量问题**，不是机制缺陷；且改它要付一次前缀缓存全量失效，值不值由项目定。

**错误暴露做得对**（这条是加分项）：JSON 错、未知工具、TypeError、其它异常全部 `return` 给模型，循环不中断（[core.py:1738](../src/wovra/agent/core.py#L1738)、[1744](../src/wovra/agent/core.py#L1744)、[1768](../src/wovra/agent/core.py#L1768)、[1770](../src/wovra/agent/core.py#L1770)），注释明确写着「错误回传给模型而不是中断循环」。

**但恢复提示只给 TypeError**（`_signature_hint` 列出正确参数名，[core.py:80-105](../src/wovra/agent/core.py#L80-L105)），其余异常只给 `{error!r}`。后果：`edit_file` 精心写的「未找到/多处匹配」提示是 `raise ValueError`（[files.py:1005](../src/wovra/tools/files.py#L1005)、[1013](../src/wovra/tools/files.py#L1013)），经 `!r` 变成转义的 `ValueError('…\n…')`，可读性掉档。

**工具层自己会静默跳过**：`search_files` 读不了或超 8MB 的文件直接 `continue`（[files.py:329-334](../src/wovra/tools/files.py#L329-L334)），**模型不知道有文件被跳过了**——这是「静默失败」，与上面刻意做对的错误回传相矛盾。

**工具数量**：33 个（分域前 27）超出业界建议的 5-10，但项目已经用「按轮冻结」（[core.py:452-467](../src/wovra/agent/core.py#L452-L467)、[481](../src/wovra/agent/core.py#L481)）和前缀缓存理由解释了为什么不能按任务裁剪。这个取舍是**有意识的**，不算缺陷——但 33 个工具配 18 字的描述，就是双重负担了。

---

## 3. system_prompt 与 tools 不同步（CLI 交互模式）

**stage 机制是有的**，问题只在 CLI 不更新它：

- `_system_prompt(mode, stage)` 已按分域前/后出两套文案——[cli/prompt.py:36](../src/wovra/cli/prompt.py#L36)
- stage 在**构造时**按 `task.registry` 算（有非 Main 条目就是 `post`）——[cli/prompt.py:302-309](../src/wovra/cli/prompt.py#L302-L309)
- system_prompt 在 Agent 构造时写死一次（[core.py:305](../src/wovra/agent/core.py#L305)）
- CLI 交互模式整个会话只 build 一次 agent（在 `while True` 之前，[interactive.py:193](../src/wovra/cli/interactive.py#L193) vs [209](../src/wovra/cli/interactive.py#L209)）
- serve 入口每轮重建 agent（[serve.py:422](../src/wovra/serve.py#L422)），**故无此问题**

后果：CLI 会话中途分域后，tools 多出 6 个、装配已注入职责表（[assembly.py:259-282](../src/wovra/agent/assembly.py#L259-L282)），但 system_prompt 停在 `pre` 那套，仍写着「这一摊活现在只有你一个 agent…没有职责表要看」（[cli/prompt.py:179](../src/wovra/cli/prompt.py#L179)）——**自相矛盾**。

**为什么没顺手修**：修它要么给 Agent 加 prompt 工厂（接口改动，波及 core/serve/cli 与全部测试），要么在轮闭合处重建；而 system_prompt 在最前面，**改它就是整段前缀失效**——按 AGENTS §2「只有整理生效才允许破坏前缀」，这是项目自己的硬线决策，应由 qinglong404 拍板，不是外部协作者能单方面定的。

---

## 4. 输出解析：整体健康，三处不对称

**主体走 function calling**（[note.py:298-301](../src/wovra/agent/note.py#L298-L301)、[maintenance.py:2800-2805](../src/wovra/agent/maintenance.py#L2800-L2805)），这是正确选择。

但全仓库**无 `tool_choice` / `strict:true` / `response_format`**（grep 零命中）——schema 是声明式的，没有服务端强制。也就是说「模型必须调这个工具」靠的是提示词，不是 API 约束。

三处具体问题：

| # | 问题 | 位置 | 说明 |
|---|---|---|---|
| 1 | 唯一未用 tool 的正文 JSON 截取 | [core.py:1713-1720](../src/wovra/agent/core.py#L1713-L1720)、[maintenance.py:3329-3343](../src/wovra/agent/maintenance.py#L3329-L3343) | 组织分类走 `tools=None`，靠 `find("{")`/`rfind("}")` 截取。最典型的脆弱解析（好在只影响块分类标签） |
| 2 | 解析失败处理**不对称** | 分域：[maintenance.py:1540-1589](../src/wovra/agent/maintenance.py#L1540-L1589) 带诊断重发一次；**note.py 无重试**，整批产物直接丢弃（[note.py:301-309](../src/wovra/agent/note.py#L301-L309)） | 同一类失败，两条路径两种待遇 |
| 3 | 域名字重复**无硬校验** | [registry.py:294-309](../src/wovra/registry.py#L294-L309)、[prompts.py:48](../src/wovra/agent/prompts.py#L48) | 靠提示词让模型自避；重叠有校验，重名没有 |

**做对的地方**：客户端软校验逐条丢弃 + defect 留痕（[note.py:305-334](../src/wovra/agent/note.py#L305-L334)）；账本结案用子串匹配但配了三重拒绝（歧义/未命中/越权）且留痕不崩（[note.py:411-426](../src/wovra/agent/note.py#L411-L426)）；截断产物只诊断不落地（口径「错误分域不如不分域」，[maintenance.py:121-123](../src/wovra/agent/maintenance.py#L121-L123)）。这些都是成熟的失败处理。

---

## 5. 多 agent：形态已正确收缩，但经济判据是装饰

**结论：形态不算过度设计，经济判据是纯装饰。**

**形态**：多 agent 被真实失败**逼退**了，证据链完整——

- Minecraft A/B 实验：B 组（组织制）等效输入 **4.6×**、现金 **2.4×**、观感 0 vs 1（噪音级）；用户四条反驳成立；**组织层冻结 V1.2**（[org-experiment-minecraft.md](org-experiment-minecraft.md) §2、§6、§0.4）
- D 组单 agent 新栈实测通过，现金 = B 的 **54%**（同上 §2 尾）
- 多 agent 必要性门槛**被官方推翻**：不再等「单 Agent 溺死」，承认分裂是整理副产品、本质是「单 Agent 分流」（[next-stage-intent.md](next-stage-intent.md) §5.2 现状更正）
- 现行 V4 已退化成单运行时内的职责分流，**共用同一份共享历史**（[assembly.py:106-108](../src/wovra/agent/assembly.py#L106-L108)），没有并发协调开销

这是**正确的收缩**——从「多 agent 并行」退到「单 agent + 职责分流 + 上下文隔离」，正好绕开了业界那条「多 agent 是失败点」的警告。

**但 `economics.py` 是过度设计残留**：

| 事实 | 证据 |
|---|---|
| 公式真实存在：`(B−B′)×N_future−C_split`，`benefit>0` 才判「值得分」 | [economics.py:36-58](../src/wovra/economics.py#L36-L58)，测试 [test_split_lifecycle.py:20-53](../tests/test_split_lifecycle.py#L20-L53) |
| **模块自述「只算与记，不自动分」** | [economics.py:9-12](../src/wovra/economics.py#L9-L12) |
| 唯一生产调用点在分域**落地之后**，只写 history 留痕 | [maintenance.py:3062](../src/wovra/agent/maintenance.py#L3062) → [3131-3171](../src/wovra/agent/maintenance.py#L3131-L3171) |
| 生命周期动作按「注册表里有没有这名字」判 split/no split，**完全不读 benefit** | [split_lifecycle.py:74](../src/wovra/split_lifecycle.py#L74)、[79](../src/wovra/split_lifecycle.py#L79) |
| 真正决定分不分的是几何判据：某线体量 ≥ 水位 **且** 活性文件同轮共现 ≥2 簇 | [maintenance.py:728-795](../src/wovra/agent/maintenance.py#L728-L795)（`_split_go`） |

公式、测试、留痕俱全，**却拦不住任何一次分裂**——benefit 为负时分裂早已落地，只补一行「不分」记录。读代码的人会误以为分裂有经济闸门。

**记忆架构对照**：

| 层 | Wovra 实现 | 位置 |
|---|---|---|
| 工作记忆 | 当前轮 events 全量 | [assembly.py:98](../src/wovra/agent/assembly.py#L98) |
| 情景记忆 | 段落档（每轮一段话） | [assembly.py:200](../src/wovra/agent/assembly.py#L200) |
| 语义记忆 | 账本 TaskState | [assembly.py:120-122](../src/wovra/agent/assembly.py#L120-L122) |

缺口两处：
1. **无「任务间清空工作记忆」**——共享历史是全局的，隔离只落在文件归属上；
2. **语义账本靠 `STATE_LIST_CAP` 淘汰，不是相关性过滤**——对照业界「按相关性过滤」，这里还是容量制。

**Checkpoint recovery 存在**：`pending_org` 随 rounds 持久化、重启后补生效（[maintenance.py:2922-2926](../src/wovra/agent/maintenance.py#L2922-L2926)），`load()` 加载期自愈（[task.py:744-879](../src/wovra/task.py#L744-L879)）。这一条业界标准 Wovra 是达标的。

---

## 6. 附带发现：两处文档漂移

1. **[architecture-status.md:196-197](architecture-status.md#L196-L197) 已过时**。文档说「注册表重名缺陷（`maintenance.py:2181`…）**未批准修**」，实际**已修**：`merge_same_name_entries`（[registry.py:570](../src/wovra/registry.py#L570)）在加载期调用（[task.py:836](../src/wovra/task.py#L836)，2026-09-20）。文档里的行号也全部过时。
   - 残留（真实存在）：merge **只在加载期跑**，运行中产生的同名要等下次重载才收口；且 `_registry_entry_for` 取**第一个**（[core.py:910-914](../src/wovra/agent/core.py#L910-L914)）而 `by_name` 字典推导取**最后一个**（[maintenance.py:2114](../src/wovra/agent/maintenance.py#L2114)）——同名窗口内「路由取首、落地取尾」，身份分裂。影响面覆盖 [core.py:744](../src/wovra/agent/core.py#L744)/[792](../src/wovra/agent/core.py#L792)/[895](../src/wovra/agent/core.py#L895)/[984](../src/wovra/agent/core.py#L984)/[1455](../src/wovra/agent/core.py#L1455)/[1470](../src/wovra/agent/core.py#L1470)、[assembly.py:431](../src/wovra/agent/assembly.py#L431)/[500](../src/wovra/agent/assembly.py#L500)。
2. **回落判据用观测值**（[architecture-status.md](architecture-status.md) §3.3 自己记着这条）：`_maybe_fall_back_to_public` 用 `entry["ctx_cur"]` 判体量，而观测值由 `_refresh_view_observations` 在轮闭合时重算，可能高估/低估。这条比经济判据更该动——它直接影响上下文体量决策。

---

## 7. 可切入的创作方向（含处置结果，2026-09-23）

按「收益 ÷ 改动量」排序。**外部协作者（XX1mc1XX）已按项目纪律实施 ⑤⑥ 并跑通全套测试；①②③④ 留在下面等 qinglong404 拍板**——它们要么触及硬线、要么是品味决策。

| # | 方向 | 对应缺口 | 状态 | 说明 |
|---|---|---|---|---|
| 1 | **步数/成本熔断** | §1 CRITICAL | **🟡 部分实施** | 与价格/时长无关的两项（重复动作检测、工具失败熔断）已落地（worklog §243）；剩下**成本上限与 wall-clock 超时**依赖模型价格与任务性质，默认值拍不准，仍待拍板 |
| 2 | **`write_file` 等首段文案** | §2 | **待拍板** | 不是生成器缺陷（首段制是刻意的）。只需给信息量不足的首段补一两句，但**要付一次前缀缓存全量失效** + 更新 `_TOOL_SURFACE_BASELINE` |
| 3 | **system_prompt 与 tools 同步** | §3 | **待拍板** | stage 机制已存在，缺的是 CLI 侧的更新时机。动 Agent 接口 + 破前缀，见 §3 末 |
| 4 | **economics 收口** | §5 | **待拍板** | 二选一：把 `benefit ≤ 0` 接进 `_split_go` 当真闸门，或删除并留档。现状「像有闸门其实没有」比没有更糟 |
| 5 | **note 补一次带诊断重发** | §4 | **✅ 已实施** | 复用 `_repair_messages`，与 org/split 对称；重发输入一字不动骑满前缀缓存。新增 3 条测试 |
| 6 | **同名校验收口** | §6 | **✅ 已实施** | `_land_domains_incremental` 入口调 `merge_same_name_entries` + 更新分支同步 `by_name` 键。新增 1 条测试 |

**建议顺序**（剩余项）：#1（补 CRITICAL 缺口，价值最高）→ #3 → #2 → #4。

---

## 8. 规划闸门的架构评审（对照 Plan-and-Execute 模式）

项目有一份成熟的意图存档（[preflight-planning-intent.md](preflight-planning-intent.md)）：开放话题／
模糊意图／巨大体量时，先做一轮**只读规划**，把方案交给用户审批，**范围确认后**才动手。
它明确**不落盘步骤清单**、**不做成模式**、**不新建管线**（长在 `TaskState.escalations` 上）。

对照业界 Plan-and-Execute 模式，这份设计**在三个点上比标准模式更严**：

| Plan-and-Execute 要素 | 项目的取舍 | 评价 |
|---|---|---|
| 计划作为工件落盘 | **显式不落盘为权威**（§4.2） | 反向但论证充分——「方法死时目标陪葬」正是平铺清单的原罪 |
| Replanning | 「每轮从当前状态重算」（§4.2 方法路径层） | 比"定期重规划"更彻底 |
| 模式开关 | **不做成模式**，做成内容（§4.4） | 与「机制只做时机、语义归模型」一致 |

**一处可补的判据**：§6 检验清单第 2 条说"触发条件不能只用零 LLM 事实估的话，宁可让模型在
规划轮里自报"——但这样**闸门本身也成了模型判断**，就存在**漏判**（该拦没拦）。文档 §6.5 只
问了"低 stake 是否被误拦"（误拦率），**没问漏判率**。两类错误的代价不对称：误拦是白花一次
确认（可逆），漏判是干到一半才发现方向错（可能要回滚）。建议把「漏判率」也纳入观测。

**一处已有数据可直接回答的开放问题**：§7 问「规划轮是否要独立的只读工具集（像 org/split 那样
收窄）？前者更硬、后者更省一次调用——待现场」。

**这个问题项目已经量过了**，只是读数在别处（[support.py](../src/wovra/agent/support.py) 的
`maint_tools` 注释）：

> 收窄的代价是真的——org 首跳 `prompt=215,940/cached=896`（**命中 0.4%**）、
> split 首跳 `290,142/896`（0.3%）；每次维护都按全量未命中计费（1 元/M 而非命中价
> 0.02 元/M），**约 0.6 元/批**。

也就是说「独立只读工具集」的真实代价不是"省一次调用"那一档——**它是每次规划都按全量未命中
计费**（tools 数组一差分叉，前缀缓存整段作废，见 [AGENTS.md](../AGENTS.md) §2 硬线）。
反过来，在工作对话里声明只读则完全骑在缓存上。

同一处注释还记了收窄的**收益不成立**：维护调用根本不执行工具，漂移的唯一后果是"这批没产物"，
且有带诊断重发兜底。规划轮的执行侧同样**不该真跑工具**（它是只读规划，不是执行）——那条论证
大概率可以原样搬过来。

**建议**：把这段实测数据接进 `preflight-planning-intent.md` §7，让"待现场"变成"已有读数"。
但最终取舍仍归作者——**0.6 元/批买"只读更硬"这个性质，值不值是产品判断**。

---

## 附：评审方法

- 四个维度并行深挖，各自只报读代码核实过的事实（file:line 为准）；
- 项目自带文档（architecture-status / next-stage-intent / org-experiment-minecraft）作为交叉验证；
- 所有「已知线索」都当作待验证假设，核实后修正了两处（重名缺陷已修、经济判据不是闸门）。
