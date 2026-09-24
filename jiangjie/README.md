# Wovra 代码逐行解读 · 总纲

> [!IMPORTANT]
> **文档状态：全部完成** — 全项目非测试代码逐行解读的总索引与阅读顺序指南
>
> 这套文档把 `src/wovra/` 下**每一个非测试源文件**逐行拆解，按**阅读顺序**排列。
> 每个文件的解读独立成篇，放在与 `src/wovra/` 镜像的目录里：
>
> ```
> jiangjie/
>   README.md            ← 你正在看的：总纲（阅读顺序 + 状态表）
>   agent/               ← 运行时核心（装配/轮/维护/账本/提示词）
>   tools/               ← 工具箱（安全/文件/网络/眼睛/后台…）
>   cli/                 ← 终端入口
>   blocks/              ← 块结构（V4 下已边缘化）
>   *.md                 ← 顶层模块（task/registry/views/serve/llm…）
> ```

**怎么用这套文档**：按下面的"阅读顺序"一节一篇篇读。每篇都用同一模板（见 §3），
核心文件逐行展开，工具文件以接口+关键行为主。读的时候配合真实代码
（`src/wovra/...`）对照，行号会漂移时以函数名定位。

---

## 1. 全项目地图（先看这个）

源码共 **26,812 行 / 53 个文件**（不含测试）。按"运行时依赖方向"分成八层：

```text
第 0 层  数据底座        task.py（持久任务/账本/计划） · registry.py（agent 注册表/域树）
   │
第 1 层  装配            agent/assembly.py ✅已完成 · agent/note.py（每轮一段话）
   │
第 2 层  轮生命周期      agent/core.py（开轮/路由/执行/闭合） · agent/ledger.py（todo/通信）
   │
第 3 层  维护            agent/maintenance.py（结算/分域/折叠/回落，3.3K 行最大）
   │
第 4 层  支撑            agent/prompts.py · agent/support.py · routing.py · views.py
   │
第 5 层  模型/配置       llm.py · providers.py · settings.py · tokens.py · envfile.py
   │
第 6 层  服务/前端       serve.py · ui.py · observed.py · attachments.py
   │
第 7 层  工具/入口       tools/*（12 文件） · cli/*（5 文件） · blocks/*（5 文件）
                        · lifecycle · truncate · pathmatch · economics · split_lifecycle
```

**为什么这个顺序**：每一层只依赖下层，读懂下层再看上层就不用在代码里跳来跳去。
例如 `core.py` 的 `close_round` 调 `maintenance` 的结算/折叠——不懂第 3 层就没法
理解第 2 层为什么那样收尾。

---

## 2. 阅读顺序（推荐逐篇读）

> **每篇标记**：✅ 已完成 · 🔄 进行中 · ⬜ 待写

### 阶段 A · 数据底座（先懂"一个任务长什么样"）

| 顺序 | 文件 | 解读 | 状态 | 一句话 |
|---|---|---|---|---|
| A1 | `src/wovra/task.py`（1089 行） | `jiangjie/task.md` | ✅ | 持久任务树、账本、计划；`TaskState.render` |
| A2 | `src/wovra/registry.py`（874 行） | `jiangjie/registry.md` | ✅ | agent 注册表、ID 体系 v2、域树落地 |

### 阶段 B · 装配（"模型这一轮看到什么"）

| 顺序 | 文件 | 解读 | 状态 | 一句话 |
|---|---|---|---|---|
| B1 | `src/wovra/agent/assembly.py`（1168 行） | `jiangjie/agent/assembly.md` | ✅ | 共享历史 → 段落/原文 → 信封 → 发给模型 |
| B2 | `src/wovra/agent/note.py`（537 行） | `jiangjie/agent/note.md` | ✅ | 每轮一段话：写/渲染/解析/折叠两级形态 |

### 阶段 C · 轮生命周期（"一轮怎么跑完"）

| 顺序 | 文件 | 解读 | 状态 | 一句话 |
|---|---|---|---|---|
| C1 | `src/wovra/agent/core.py`（2426 行） | `jiangjie/agent/core.md` | ✅ | 开轮/路由/文件归属/执行/`close_round` 十步结算链 |
| C2 | `src/wovra/agent/ledger.py`（710 行） | `jiangjie/agent/ledger.md` | ✅ | todo（阶段/工作项）、notify/consult、提交守卫 |

### 阶段 D · 维护（"水位到了干什么"）

| 顺序 | 文件 | 解读 | 状态 | 一句话 |
|---|---|---|---|---|
| D1 | `src/wovra/agent/maintenance.py`（3343 行） | `jiangjie/agent/maintenance.md` | ✅ | 结算/分域（画树）/折叠（40%线+50轮）/回落 |

### 阶段 E · 支撑

| 顺序 | 文件 | 解读 | 状态 | 一句话 |
|---|---|---|---|---|
| E1 | `src/wovra/agent/prompts.py`（589 行） | `jiangjie/agent/prompts.md` | ✅ | 模型可见提示词与工具 schema（纯数据） |
| E2 | `src/wovra/agent/support.py`（265 行） | `jiangjie/agent/support.md` | ✅ | 运行常量、`_EnvSetting`、`_runtime_reminder` |
| E3 | `src/wovra/routing.py`（293 行） | `jiangjie/routing.md` | ✅ | 路由规则、身份卡、职责表 |
| E4 | `src/wovra/views.py`（1380 行） | `jiangjie/views.md` | ✅ | 域树材料、执行者索引、账本派生 |

### 阶段 F · 模型 / 配置

| 顺序 | 文件 | 解读 | 状态 | 一句话 |
|---|---|---|---|---|
| F1 | `src/wovra/llm.py`（354 行） | `jiangjie/llm.md` | ✅ | 模型出口：chat/stream/reasoning/缓存对账 |
| F2 | `src/wovra/providers.py`（443 行） | `jiangjie/providers.md` | ✅ | 渠道商档案：端点/模型/能力/effort_map |
| F3 | `src/wovra/settings.py`（268 行） | `jiangjie/settings.md` | ✅ | 运行参数登记表 |
| F4 | `src/wovra/tokens.py`（168 行） | `jiangjie/tokens.md` | ✅ | token 估算 |
| F5 | `src/wovra/envfile.py`（116 行） | `jiangjie/envfile.md` | ✅ | .env 原子读写 |

### 阶段 G · 服务 / 前端

| 顺序 | 文件 | 解读 | 状态 | 一句话 |
|---|---|---|---|---|
| G1 | `src/wovra/serve.py`（2478 行） | `jiangjie/serve.md` | ✅ | HTTP API + 静态前端；只读投影 |
| G2 | `src/wovra/ui.py`（768 行） | `jiangjie/ui.md` | ✅ | 终端渲染 |
| G3 | `src/wovra/observed.py`（261 行） | `jiangjie/observed.md` | ✅ | 观察快照 + "文件变了"通知 |
| G4 | `src/wovra/attachments.py`（191 行） | `jiangjie/attachments.md` | ✅ | 附件落盘与注入 |

### 阶段 H · 工具 / 入口 / 杂项（浅读为主）

| 顺序 | 文件 | 解读 | 状态 | 一句话 |
|---|---|---|---|---|
| H1–H12 | `tools/safety` `files` `web` `eyes` `documents` `shell` `background` `interaction` `limits` `permissions` `status` `abort` | `jiangjie/tools/*.md` | ✅ | 工具箱（接口 + 关键行） |
| H13–H17 | `cli/main` `session` `prompt` `render` `interactive` | `jiangjie/cli/*.md` | ✅ | 终端入口 |
| H18–H22 | `blocks/common` `segment` `labels` `digest` `migrate` | `jiangjie/blocks/*.md` | ✅ | V4 下已边缘化 |
| H23+ | `lifecycle` `truncate` `pathmatch` `economics` `split_lifecycle` `__init__` `__main__` | 对应 md | ✅ | 杂项 |

---

## 3. 每篇解读的统一模板

所有文件解读都用同一个骨架（保证你在任何一篇里都能快速定位）：

```markdown
# `src/wovra/<路径>` 逐行详解
> [!IMPORTANT] 文档状态 · 行号基准（会漂移，以函数名/节号为准）

## 目录            ← 本篇覆盖哪些节
## 0. 这一文件的角色 ← 一句话：它解决什么、被谁调、调谁
## 1..N 按逻辑分段    ← 行号范围 → 代码原文 → 逐行解释（含"为什么"）
## 附录 A 函数索引    ← 本篇所有函数 + 摊开处
## 附录 B 字段速查    ← self.xxx / 局部变量 / 关键常量
## 附录 C 已知问题    ← 死代码 / 坑 / 待办
```

**深浅分级**（同一模板，深度不同）：

| 级别 | 适用 | 粒度 |
|---|---|---|
| 🔴 深读 | core / maintenance / assembly / task / registry / note | 逐行展开 + 每个自定义函数摊开 |
| 🟡 中读 | ledger / routing / views / serve / llm / providers | 接口 + 关键分支逐行，机械函数列签名 |
| 🟢 浅读 | tools/* / cli/* / blocks/* / 杂项 | docstring + 关键行，不逐行 |

---

## 4. 状态追踪表（随批次更新）

| 批次 | 文件数 | 内容 | 状态 |
|---|---|---|---|
| 0 | 1 | `agent/assembly.md` | ✅ 已完成 |
| 1 | 3 | `task` `registry` `note` | ✅ 已完成 |
| 2 | 3 | `core` `ledger` `routing` | ✅ 已完成 |
| 3 | 1 | `maintenance`（拆多篇） | ✅ 已完成 |
| 4 | 4 | `views` `serve` `ui` `observed` | ✅ 已完成 |
| 5 | 6 | `llm` `providers` `settings` `tokens` `envfile` `attachments` | ✅ 已完成 |
| 6 | 12 | `tools/*` | ✅ 已完成 |
| 7 | 10 | `cli/*` + `blocks/*` | ✅ 已完成 |
| 8 | 7 | 杂项（lifecycle/truncate/pathmatch/economics/split_lifecycle/__init__/__main__） | ✅ 已完成 |

---

## 5. 行号基准与漂移约定

- 每篇文档头部标注它基于哪个工作区版本；**行内行号会随并行改动漂移**，一律**以函数名与节号为准**。
- 行号格式：`§N` = 篇内节号；`文件:行号` = 跨文件引用；`（N–M）` = 行号范围。
- 代码块里的 `# N` 是**该行在源文件的行号**（写文档时对齐过，漂移后以函数名为准）。

---

## 完成情况（2026-09-24 审计后）

**53 个非测试源文件全部有逐行解读**（49 个文档：48 个独立 + 5 个 `__init__.py` 合并为
`__init_packages.md`）。文档总量约 1.4 万行 / 66 万字符。函数与类定义行号已逐一核对
（424/424 命中，±1 行内）；行内代码块标注经逐篇 agent 全量核对后订正（2026-09-24 审计）。

| 深度 | 文件 | 文档 |
|---|---|---|
| 🔴 深读（逐行） | assembly / task / registry / note / core / ledger / routing / maintenance / views / serve | 10 |
| 🟡 中读（接口+关键行为） | llm / providers / settings / observed / ui / prompts / cli/prompt | 7 |
| 🟢 浅读（接口速查） | tools 12 / cli 4 / blocks 5 / 杂项 7 / __init__ 6 | 32 |

**读法**：从本文件的「§2 阅读顺序」按阶段 A→H 一篇篇读。核心文件（🔴）逐行展开，工具层（🟢）
看接口即可。行号会随并行改动漂移，一律以函数名/节号为准。
