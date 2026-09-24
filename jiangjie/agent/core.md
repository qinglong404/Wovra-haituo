# `src/wovra/agent/core.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 按行号逐行解释 Agent 核心（2426 行），含自定义函数摊开
>
> **行号基准**：2026-09-22 工作区版本（`core.py` 2426 行）。行内行号会随并行改动漂移，
> **以函数名与节号为准**。
>
> **这一文件的角色**：Agent 的**构造与运行核心**——工具注册、轮生命周期（开轮/路由/执行/闭合）、
> run 循环、用量记账。它是四段 mixin 的骨架（`core` + `assembly` + `maintenance` + `ledger`，
> 由 `__init__.py` 组装为同一个 Agent 类）。**装配在 assembly.py、维护在 maintenance.py、
> 工具方法在 ledger.py——本文件是"调度中心"**。
>
> 配套：`jiangjie/README.md`（总纲，本篇是 C1）、`jiangjie/task.md`（已读，Task 数据）、
> `jiangjie/agent/assembly.md`（已读，装配）、`jiangjie/agent/note.md`（已读，每轮一段话）。

---

## 目录

| 节 | 行号 | 内容 |
|---|---|---|
| §1 | 1–61 | import 与模块 docstring |
| §2 | 63–127 | 限流识别 / 签名提示 / 参数同类判定 |
| §3 | 129–154 | `_EnvSetting` 描述符 |
| §4 | 156–371 | `_CoreMixin.__init__`（构造：全部字段） |
| §5 | 372–467 | 全局绑定 / 记账 / 注册 / 阶段 tools |
| §6 | 469–523 | 开轮（`_open_or_reuse_round`） |
| §7 | 524–692 | 路由（文件提示/规则建议/起手/渐近归属） |
| §8 | 693–841 | 文件权限与归属 |
| §9 | 843–916 | 文件地图（停用）/ 会合交棒 / 注册表查找 |
| §10 | 917–1106 | 观测刷新 / 路由提示 / 转交落地 |
| §11 | 1108–1200 | 事件记录 / 直播 / 维护快照 |
| §12 | 1201–1383 | 状态队列 / 并集合并 / 落盘 / `close_round` |
| §13 | 1385–1503 | 异常收尾 / `run` / 用户插话投递 / `resume` |
| §14 | 1504–1682 | 步数分段 / 工作主循环（`_work_loop`） |
| §15 | 1683–1820 | 工具调用（标注/调用/看图预算） |
| §16 | 1821–2005 | 工具执行（观察/结果/批次/取消） |
| §17 | 2007–2266 | 流式请求（取消/重试/聚合/用量） |
| §18 | 2268–2426 | 用量记账 |
| §19 | — | 附录：字段速查 |
| §20 | — | 附录：函数索引 |

---

# §1 import 与模块 docstring（1–61）

```python
"""Agent 核心：构造/注册、Round 生命周期、run 循环、工具分发、用量记账。

工具方法（todo/notify/consult/submit 守卫）在 ledger.py；上下文装配在
assembly.py；水位维护管线在 maintenance.py——四者由 __init__.py 组装为
同一个 Agent 类（mixin）。方法体里的跨模块调用走 self，与拆分前一致。
"""                                                            # 1–6
```

**四段 mixin 的分工**（这是整个 agent 包的骨架）：

| mixin | 文件 | 职责 |
|---|---|---|
| `_CoreMixin` | **core.py** | 构造/注册/轮生命周期/run 循环/工具分发/用量记账 |
| `_AssemblyMixin` | assembly.py | 上下文装配 |
| `_MaintenanceMixin` | maintenance.py | 水位维护管线 |
| （ledger） | ledger.py | 工具方法（todo/notify/consult/submit 守卫） |

```python
import copy                                                         # 7
import inspect                                                      # 8
import json                                                         # 9
from pathlib import Path                                            # 10
import queue                                                        # 11
import threading                                                    # 12
import time                                                         # 13
from concurrent.futures import ThreadPoolExecutor                    # 14
from typing import Any, Callable, Optional                          # 15
from .. import blocks as blocks_module                              # 16
from .. import observed as observed_module                          # 17
from .. import registry as registry_module                          # 18
from .. import tools as tools_module                                # 19
from .. import tokens as tokens                                     # 20
from .. import truncate as truncate                                 # 21
from ..llm import LLM, LLMStreamError, cached_tokens_of, reasoning_of  # 22
from ..llm import APIError as _llm_APIError                         # 23
from ..task import Task, sanitize_surrogates                        # 24
from .. import views as views_module                                # 25
from .support import (                                              # 26
    MODE_MANAGED, _MAINTENANCE_PURPOSES,                            # 27–28
    context_limit as _env_context_limit,                            # 29
    fold_keep_rounds as _env_fold_keep_rounds,                      # 30
    image_view_hard as _env_image_views_max,                        # 31
    image_view_soft as _env_image_views,                            # 32
    max_turns as _env_max_turns,                                    # 33
    note_batch_max as _env_note_batch_max,                          # 34
    note_timeout as _env_note_timeout,                              # 35
    org_cooldown_rounds as _env_org_cooldown,                       # 36
    org_grace_rounds as _env_org_grace,                             # 37
    org_maint_timeout as _env_org_maint_timeout,                    # 38
    org_watermark as _env_org_watermark,                            # 39
    _READ_ONLY_TOOLS, _VISION_TOOLS, _VISION_REFUSED,               # 40–42
    _action_word, _runtime_reminder, _sanitize_json_strings,        # 43–45
    _schema_of, image_budget_refusal, image_converge_note,          # 46–48
)                                                                   # 49
from .prompts import (                                              # 50
    _CONSULT_SCHEMA, _JOIN_WITH_SCHEMA, _LIST_AGENTS_SCHEMA,        # 51–53
    _NOTIFY_SCHEMA, _ORG_DOMAINS_SCHEMA,                            # 54–55
    _RESPONSIBILITY_SCHEMA,                                         # 56
    _ROUND_NOTE_SCHEMA, _ROUTE_TO_SCHEMA, _TODO_SCHEMA,             # 57–59
)                                                                   # 60
```

**import 的三个来源**：
- **`support`（26–49）**：运行常量与工具——注意"环境参数"都带 `_env_` 前缀别名（它们是 `_EnvSetting`
  的 getter 函数，见 §3）。
- **`prompts`（50–60）**：各工具的 JSON schema（`submit_round_notes`/`submit_domains`/`todo`/
  `notify`/`consult`/`list_agents`/`route_to`/`update_responsibility`/`join_with`）。

---

# §2 限流识别 / 签名提示 / 参数同类判定（63–127）

## 2.1 `_THROTTLE_MARKERS` / `_is_throttle_error`（63–77）

```python
_THROTTLE_MARKERS = (                                               # 63
    "system protection", "rate limit", "too many requests", "slow down",
    "requests burst", "429", "tpm limit", "rpm limit",
)                                                                   # 66

def _is_throttle_error(error: BaseException) -> bool:               # 69
    """端点限流/突发保护类错误（**可安全退避重试**：连接期失败无副作用）。

    实测文案（火山/方舟）："System protection triggered by request burst.
    Please slow down traffic growth..."——2026-09-09 一批整理整批死在这上面。
    """
    text = str(error).lower()                                       # 76
    return any(m in text for m in _THROTTLE_MARKERS)                 # 77
```

**限流识别**（§17 的退避重试用）：端点限流/突发保护类错误**可安全退避重试**（连接期失败无副作用）。
实测文案是火山方舟的 "System protection triggered by request burst..."——2026-09-09 一批整理整批死在这上面（没有任何重试）。

## 2.2 `_signature_hint`（80–105）——TypeError 时给"正确用法"

```python
def _signature_hint(fn, parsed: dict, error: TypeError) -> str:     # 80
    """TypeError 时补一句"正确用法"（TOOLING_REVIEW.md §4.4）。

    参数名不统一（文件类是 `path`，遍历类是 `directory`/`pattern`）是现实，
    但错误信息不该只说"unexpected keyword argument"就完事——把签名与最接近
    的正确参数名一并给出来，省掉一轮"翻文档/试参数"。
    """
    try:                                                            # 88
        signature = inspect.signature(fn)                           # 89
    except (TypeError, ValueError):                                 # 90
        return ""                                                   # 91
    accepted = [name for name in signature.parameters               # 92
                if signature.parameters[name].kind in (             # 93
                    inspect.Parameter.POSITIONAL_OR_KEYWORD,        # 94
                    inspect.Parameter.KEYWORD_ONLY)]                # 95
    bad = [key for key in parsed if key not in accepted]            # 96
    usage = f"{fn.__name__}({', '.join(accepted)})"                 # 97
    hint = f"\n  正确参数名：{usage}"                                # 98
    for key in bad:                                                 # 99
        near = [name for name in accepted if _same_kind_of_arg(key, name)]  # 100
        if near:                                                    # 101
            hint += f"\n  你给的 `{key}` 应该写成 `{near[0]}`。"       # 102
        else:                                                       # 103
            hint += f"\n  没有 `{key}` 这个参数——请按上面的名单换一个。"   # 104
    return hint                                                     # 105
```

**为什么需要**（83–86 注释）：参数名不统一（文件类是 `path`，遍历类是 `directory`/`pattern`）是现实，
但错误信息不该只说 "unexpected keyword argument" 就完事——把签名与最接近的正确参数名一并给出来，
省掉一轮"翻文档/试参数"。

## 2.3 `_same_kind_of_arg`（108–126）——参数名"强同类"

```python
def _same_kind_of_arg(given: str, accepted: str) -> bool:           # 108
    """两个参数名是否**强同类**（file/path、dir/directory、regex/pattern…）。

    只认两种强信号：一个名字完整包含另一个（`dir` ⊂ `directory`），或
    公共前缀 ≥4 个字符。**故意不认 3 个字符的前缀**——实测 `path` 与
    `pattern` 前三个字母都是 "pat"，据此建议"`path` 应写成 `pattern`"是
    错的（正确的那个是 `directory`），错误建议比不给建议更坏。
    """
    given, accepted = given.lower(), accepted.lower()               # 116
    if given == accepted:                                           # 117
        return True                                                 # 118
    if len(given) >= 3 and (given in accepted or accepted in given):  # 119
        return True                                                 # 120
    shared = 0                                                      # 121
    for a, b in zip(given, accepted):                               # 122
        if a != b:                                                  # 123
            break                                                   # 124
        shared += 1                                                 # 125
    return shared >= 4                                              # 126
```

**只认两种强信号**：一个名字完整包含另一个（`dir` ⊂ `directory`），或公共前缀 ≥4 个字符。
**故意不认 3 字符前缀**（112–114）：`path` 与 `pattern` 前三个字母都是 "pat"，据此建议是错的
（正确的那个是 `directory`）——**错误建议比不给建议更坏**。

---

# §3 `_EnvSetting` 描述符（129–154）

```python
class _EnvSetting:                                                  # 129
    """跟着环境走的实例属性：**没被显式赋过值**时每次读取都现读环境变量。

    配置面板改的是环境（写 `.env` + 同步进程环境）——用这个描述符包住那批
    原先是"import/构造期快照"的参数，改完不必重启进程：下一次读取就拿到新值。
    显式赋过值（测试 monkeypatch、探针、构造参数）的实例照旧以赋的值为准。
    """

    def __init__(self, name: str, getter):                          # 138
        self._name = name                                           # 139
        self._getter = getter                                       # 140

    def __get__(self, obj, objtype=None):                           # 142
        if obj is None:                                             # 143
            return self                                             # 144
        if self._name in obj.__dict__:                              # 145
            return obj.__dict__[self._name]                         # 146
        return self._getter()                                       # 147

    def __set__(self, obj, value) -> None:                          # 149
        obj.__dict__[self._name] = value                            # 150

    def __delete__(self, obj) -> None:                              # 152
        obj.__dict__.pop(self._name, None)                          # 153
```

**这是"配置改完下一轮生效"的实现**（描述符协议）：
- **没显式赋值** → `__get__` 现读环境变量（145–147）；
- **显式赋过值**（测试 monkeypatch、构造参数）→ `obj.__dict__` 里有 → 用它（145–146），环境顶不掉。

**配套的 9 个实例属性**（§4.1 会讲）都是它：`max_turns`/`context_limit`/`_org_watermark`/
`_org_grace`/`_org_cooldown`/`_org_maint_timeout`/`_note_timeout`/`_note_batch_max`/`_fold_keep`。

---

# §4 `_CoreMixin.__init__`（156–371）——构造

## 4.1 九个 `_EnvSetting` 属性（156–168）

```python
class _CoreMixin:                                                   # 156
    max_turns = _EnvSetting("max_turns", _env_max_turns)            # 160
    context_limit = _EnvSetting("context_limit", _env_context_limit)  # 161
    _org_watermark = _EnvSetting("org_watermark", _env_org_watermark)  # 162
    _org_grace = _EnvSetting("org_grace", _env_org_grace)           # 163
    _org_cooldown = _EnvSetting("org_cooldown", _env_org_cooldown)  # 164
    _org_maint_timeout = _EnvSetting("org_maint_timeout", _env_org_maint_timeout)  # 165
    _note_timeout = _EnvSetting("note_timeout", _env_note_timeout)  # 166
    _note_batch_max = _EnvSetting("note_batch_max", _env_note_batch_max)  # 167
    _fold_keep = _EnvSetting("fold_keep", _env_fold_keep_rounds)    # 168
```

**9 个环境驱动参数**（每个都是 §3 的描述符）。**"进程启动期读一次的那批参数"**（157 注释）——实例没被
显式赋值时每次读取都现读环境。

## 4.2 签名（170–187）

```python
    def __init__(
        self,
        llm: Optional[LLM] = None,                                  # 172
        system_prompt: str = "",                                    # 173
        tools: tuple = (),                                          # 174
        max_turns: Optional[int] = None,                            # 175
        task: Optional[Task] = None,                                # 176
        context_mode: str = MODE_MANAGED,                           # 177
        context_limit: Optional[int] = None,                        # 178
        async_organization: bool = False,                           # 179
        org_watermark: Optional[int] = None,                        # 180
        org_grace_rounds: Optional[int] = None,                     # 181
        org_cooldown_rounds: Optional[int] = None,                  # 182
        org_maint_timeout: Optional[float] = None,                  # 183
        on_tool_call: Optional[Callable[[str, str], None]] = None,  # 184
        on_tool_result: Optional[Callable[[str, str], None]] = None,  # 185
        on_progress: Optional[Callable[[str], None]] = None,        # 186
    ) -> None:                                                      # 187
```

**构造参数分组**：
- **LLM 与提示**：`llm`/`system_prompt`；
- **工具**：`tools`（传给子 agent 的纯模块函数）；
- **环境参数**（显式传才冻结）：`max_turns`/`context_limit`/`org_*`；
- **模式**：`context_mode`（managed）/`async_organization`；
- **回调**：`on_tool_call`/`on_tool_result`/`on_progress`。

## 4.3 构造体（188–371）——按顺序逐字段

### LLM / 视觉（188–203）

```python
        self.llm = llm or LLM(                                      # 190
            provider_id=str(getattr(task, "provider", "") or ""),   # 191
            model=str(getattr(task, "model", "") or "") or None,    # 192
            reasoning=str(getattr(task, "reasoning", "") or ""),    # 193
        )                                                           # 194
        self._vision_ok = True                                      # 199
        if max_turns is not None:                                   # 202
            self.max_turns = max_turns                              # 203
```

- 190–194：没显式传 llm 时**按会话选择构造**——task.json 里记着渠道商/模型/思考强度，切会话即切。
- 199：`_vision_ok` 初始 True，**第一次图像请求被端点拒就翻 False**（"能力记忆"）。

### 回调 / 任务 / 模式（204–215）

```python
        self.on_progress = on_progress                              # 205
        self.on_event: Optional[Callable[[dict], None]] = None      # 209
        self.task = task                                            # 210
        self.context_mode = context_mode                            # 211
        if context_limit is not None:                               # 212
            self.context_limit = context_limit                      # 213
        self.async_organization = async_organization                # 215
```

- `on_progress` 是"状态一句话"，`on_event` 是"**事件本身**"（前端按时间顺序画工具卡）。

### 维护参数（216–233）

```python
        if org_watermark is not None:                               # 219
            self._org_watermark = org_watermark                     # 220
        if org_grace_rounds is not None:                            # 228
            self._org_grace = org_grace_rounds                      # 229
        if org_cooldown_rounds is not None:                         # 230
            self._org_cooldown = org_cooldown_rounds                # 231
        if org_maint_timeout is not None:                           # 232
            self._org_maint_timeout = org_maint_timeout             # 233
```

**显式传入才冻结**（216 注释：否则现读环境，配置面板改完下一轮生效）。宽限/冷却的语义在 221–227 注释。

### 运行时状态（236–271）

```python
        self._org_inflight: set[int] = set()                        # 238
        self._pending_route: str = ""                               # 243
        self._view_lock = threading.RLock()                         # 248
        self._maint_deferred = False                                # 257
        self._org_generation = 0                                    # 263
        self.on_tool_call = on_tool_call                            # 266
        self.on_tool_result = on_tool_result                        # 267
        self._status_feed: list[str] = []                           # 271
```

| 字段 | 行 | 含义 |
|---|---|---|
| `_org_inflight` | 238 | 已入队/整理中的轮 seq（避免重复收编） |
| `_pending_route` | 243 | route_to 登记的待办落点（工具批次后换视图） |
| `_view_lock` | 248 | 视图/产物生效与"开新轮"的互斥锁（§50） |
| `_maint_deferred` | 257 | 维护快照推迟标记（防御性路径） |
| `_org_generation` | 263 | 整理代次（折叠判定用） |
| `_status_feed` | 271 | 后台状态队列（主线程安全时机打印） |

### 工具注册 / 轮数据（273–335）

```python
        self._bind_globals()                                        # 273
        self.tools: dict[str, Callable] = {}                        # 275
        self._tool_fns = tuple(tools)                               # 279
        self._schemas: list[dict] = []                              # 280
        self._round_schemas: Optional[list[dict]] = None            # 282
        self._observed_this_round: set[tuple[str, bool]] = set()    # 284
        for fn in tools:                                            # 285
            self.register(fn)                                       # 286
        self.turn_count = 0                                         # 288
        self.rounds: list[dict] = [dict(r) for r in (task.rounds if task else [])]  # 289
        self._org_generation = max(...)                             # 295–302
        self.current_round: Optional[dict] = None                   # 303
        self.messages: list[dict] = []                              # 304
        self.system_prompt = system_prompt                          # 305
```

**几个关键**：
- 279：传给子 agent 的工具集是**纯模块函数**——`expand_history` 与组织工具由各 Agent 自己注册、
  绑定各自的 Task（不能从父级继承，否则子 agent 的 expand_history 会读到父任务的历史）。
- 289：`rounds` 从 task.rounds **拷一份**（dict 拷贝）——运行时改这份，落盘时写回 task。
- 295–302：**代次计数就地恢复**——从磁盘上的最大值续起（从 0 重来会与旧批次撞号）。

### 异步队列 / 记账（307–343）

```python
        self._org_queue: queue.Queue = queue.Queue()                # 308
        self._org_thread: Optional[threading.Thread] = None         # 309
        self._save_lock = threading.Lock()                          # 310
        self._maint_usage = {                                       # 313
            "organization": {...}, "compaction": {...},             # 314–315
            "split": {...}, "note": {...},                          # 316–317
        }                                                           # 318
        self._maint_lock = threading.Lock()                         # 319
        self.last_maint: dict = {}                                  # 320
        self.last_context_estimate = 0                              # 322
        self._degrade_warned = False                                # 324
        self._last_finish_reason: Optional[str] = None              # 327
        self.cancel_check: Optional[Callable[[], bool]] = None      # 330
        self._tools_running = False                                 # 332
        self._last_thinking = ""                                    # 335
        self.last_stats = self._fresh_stats()                       # 339
        self._stats_drained: Optional[dict] = None                  # 342
        self._stats_round: Optional[int] = None                     # 343
```

**注意几个容易混的字段**：
- `_maint_usage`（313）：**维护账本**（整理/压缩/分域/结算）——异步、跨轮边界，单独累计，不与干活成本混账。
- `last_context_estimate`（322）：最近一次装配体量（水位触发用）。
- `_last_finish_reason`（327）：最近一次流式调用的 finish_reason（流被掐断时 usage 也缺失，这是唯一诊断线索）。
- `cancel_check`（330）：⏹ 协作式取消（serve 注入的闭包）。
- `_stats_drained`/`_stats_round`（342–343）：落账增量的基线（§18）。

### 工具注册（345–371）

```python
        if self.context_mode == MODE_MANAGED:
            self.register(self.expand_history)                      # 346
            self.register(self.submit_round_notes, schema=_ROUND_NOTE_SCHEMA)  # 349
            self.register(self.submit_domains, schema=_ORG_DOMAINS_SCHEMA)  # 353
            self.register(self.todo, schema=_TODO_SCHEMA)           # 355
            self.register(self.notify, schema=_NOTIFY_SCHEMA)       # 357
            self.register(self.consult, schema=_CONSULT_SCHEMA)     # 358
            self.register(self.list_agents, schema=_LIST_AGENTS_SCHEMA)  # 360
            self.register(self.route_to, schema=_ROUTE_TO_SCHEMA)   # 365
            self.register(self.update_responsibility, schema=_RESPONSIBILITY_SCHEMA)  # 367–368
            self.register(self.join_with, schema=_JOIN_WITH_SCHEMA)  # 370
```

**10 个常驻工具**（tools 数组恒定纪律）：

| 工具 | 注册处 | 用途 |
|---|---|---|
| `expand_history` | 346 | 取回历史细节 |
| `submit_round_notes` | 349 | 每轮一段话出口（工作期误调由守卫拒绝） |
| `submit_domains` | 353 | 分域提交（常驻，tools 恒定） |
| `todo` | 355 | 阶段/工作项计划账本 |
| `notify` | 357 | 单向通知 |
| `consult` | 358 | 双向咨询 |
| `list_agents` | 360 | 拉职责表 |
| `route_to` | 365 | 回合内转交（主 agent 本职动作） |
| `update_responsibility` | 367–368 | 自己改自己的职责/文件清单 |
| `join_with` | 370 | 会合（排进本轮参与者队列） |

---

# §5 全局绑定 / 记账 / 注册 / 阶段 tools（372–467）

## 5.1 `_bind_globals`（372–385）

```python
    def _bind_globals(self) -> None:                                # 372
        """把进程级全局绑定对准本会话（审计记录器、后台任务归属）。"""
        tools_module.set_audit_recorder(                            # 377
            lambda detail: self.task.record("file_change", detail) if self.task else None  # 378
        )                                                           # 379
        tools_module.set_current_session(self.task.id if self.task else None)  # 385
```

**在 Agent 构造时对准本会话**：审计记录器（工具改动 → `task.record("file_change", …)`）与后台任务归属。
**文件权限守卫不在构造时粘性绑定**（381–384）：每次工具调用用 `guard_scope` 临时绑定（§15.3）。

## 5.2 `_fresh_stats`（387–415）——记账结构

```python
    def _fresh_stats(self) -> dict:                                 # 387
        return {
            "seconds": 0.0, "turn": self.turn_count,                # 389–390
            "llm_calls": 0, "tool_calls": 0,                        # 391–392
            "prompt_tokens": 0, "completion_tokens": 0,             # 393–394
            "reasoning_tokens": 0, "total_tokens": 0,               # 395–396
            "cached_tokens": 0, "cache_miss_tokens": 0,             # 397–398
            "ttft_seconds": 0.0, "ttft_max": 0.0,                   # 401–402
            "mode": self.context_mode,                              # 403
            "by_agent": {},                                         # 408
            "purpose": {                                            # 409
                "working": {...}, "organization": {...}, "compaction": {...},  # 410–412
            },                                                      # 413
            "prompt_breakdown": dict.fromkeys(tokens.CATEGORIES, 0),  # 414
        }                                                           # 415
```

**每轮一套的记账结构**（`_work_loop` 进入新轮时 `_fresh_stats()`）。
**按调用方分账**（404–407）：一次调用落一次账，键是那一刻的执行方（视图名/Main）；轮的总消费 = 各调用方之和。

## 5.3 `register`（417–426）——工具注册

```python
    def register(self, fn: Callable, schema: Optional[dict] = None) -> None:  # 417
        """把一个 Python 函数注册为模型可调用的工具。

        schema 缺省由函数签名自动生成；传入则整体覆盖（提交类工具的嵌套产出
        契约用手工 schema，_schema_of 只会生成扁平结构）。
        """
        if fn.__name__ in self.tools:                               # 423
            raise ValueError(f"工具重复注册: {fn.__name__}")          # 424
        self.tools[fn.__name__] = fn                                # 425
        self._schemas.append(schema or _schema_of(fn))              # 426
```

**工具注册**：`self.tools[name] = fn`（方法表）+ `_schemas.append(schema)`（序列化）。
**schema 缺省自动生成**（`_schema_of`）；提交类工具用手工 schema（嵌套产出契约）。

## 5.4 `_has_sub_agents` / `_stage_schemas` / `_compute_stage_schemas`（428–467）

```python
    _IDENTITY_TOOLS = ("route_to", "consult", "join_with", "notify",
                       "list_agents", "update_responsibility")      # 429–430

    def _has_sub_agents(self) -> bool:                              # 432
        """分域落过地没有：注册表里出现过非 Main 的条目。"""
        if self.task is None:                                       # 434
            return False                                            # 435
        return any(                                                 # 436
            isinstance(e, dict) and str(e.get("id") or "") not in ("", "Main")  # 437
            for e in (self.task.registry or [])                     # 438
        )                                                           # 439

    def _stage_schemas(self) -> list[dict]:                         # 441
        """本轮用的 tools 数组：**按轮冻结**（AGENTS §2：tools 序列化在一轮内不许变）。"""
        if self._round_schemas is not None:                         # 448
            return self._round_schemas                              # 449
        return self._compute_stage_schemas()                        # 450

    def _compute_stage_schemas(self) -> list[dict]:                 # 452
        """按阶段给 tools 数组：**分域前不广告身份类工具**（2026-09-17 用户口径）。"""
        if self._has_sub_agents():                                  # 462
            return list(self._schemas)                              # 463
        return [                                                    # 464
            s for s in self._schemas                                # 465
            if str((s.get("function") or {}).get("name") or "") not in self._IDENTITY_TOOLS  # 466
        ]                                                           # 467
```

**这是"tools 数组恒定"的实现**：
- `_stage_schemas`（441）：本轮用的 tools 数组，**按轮冻结**（`_round_schemas` 在开轮时设、闭合时解冻）。
- `_compute_stage_schemas`（452）：**分域前不广告身份类工具**（`_IDENTITY_TOOLS` 6 个）——分域前没有别的
  agent 可转/可问，广告它们只会让模型想"我是谁、该转给谁"。
- **只影响"广告"**（459–460）：工具方法仍注册着，直接调用照旧可用。

---

# §6 开轮（469–523）

## 6.1 `_open_or_reuse_round`（469–483）

```python
    def _open_or_reuse_round(self, user_input: str) -> bool:        # 469
        """开启新 Round，或续上未闭合的开放 Round（V2 闭合规则）。

        上一轮若因中断/异常/无回复而未闭合（end_state=open），
        本轮输入并入同一个 Round——直到 AI 产出最终回答才算完整一轮。
        返回是否开启了新 Round：开启时要把上一轮暂存的整理产物生效
        （_promote_org_results），续轮则不动——本轮装配必须保持原样。
        """
        with self._view_lock:                                       # 480
            self._round_schemas = self._compute_stage_schemas()   # 轮内冻结  # 481
            self._observed_this_round = set()                       # 482
            return self._open_or_reuse_round_locked(user_input)    # 483
```

**开轮入口**：持 `_view_lock`（与后台维护线程的"产物即时生效"互斥），冻结 tools 数组（481），
清空观察快照（482）。

## 6.2 `_open_or_reuse_round_locked`（485–522）

```python
    def _open_or_reuse_round_locked(self, user_input: str) -> bool:  # 485
        last = self.rounds[-1] if self.rounds else None             # 486
        if last is not None and last.get("end_state") in ("", "open"):  # 487
            self.current_round = last                               # 488
            self.messages = [e["message"] for e in last["events"]]  # 490
            return False                                            # 491
        seq = len(self.rounds) + 1                                  # 492
        self.current_round = {                                      # 493
            "seq": seq,                                             # 494
            "user_input": {"original": user_input, "normalized": ""},  # 495
            "events": [],                                           # 496
            "refined_index": {},                                    # 497
            "end_state": "open",                                    # 498
            "org_state": "",                                        # 499
            "active_view": "",                                      # 507
            "route_hint": {},                                       # 508
            "route_hops": 0,                                        # 511
            "image_views": 0,                                       # 514
        }                                                           # 515
        self.rounds.append(self.current_round)                      # 516
        self.messages = []                                          # 517
        self._route_view(user_input)                                # 521
        return True                                                 # 522
```

**两个分支**：
- **续开放轮**（487–491）：`end_state` 是 `""`/`open` → 并入同一个 Round，协议消息从事件 Full 重建。
- **开新轮**（492–522）：新建轮 dict（10 个字段），路由暂判一次（521）。

**新轮字段**（494–514）——轮 dict 的骨架：
| 字段 | 含义 |
|---|---|
| `seq` | 轮号 |
| `user_input` | `{original, normalized}` |
| `events` | 事件列表 |
| `refined_index` | 整理产物的精细化索引（`{}`，promote 时并入） |
| `end_state` | `"open"` |
| `org_state` | 整理状态（`""`/`pending`/`done`/`failed`） |
| `active_view` | 本轮归谁（恒 Main 起手，路由建议在 `route_hint`） |
| `route_hint` | 规则建议 |
| `route_hops` | 本回合已转交次数（`\c` 续跑不重置上限） |
| `image_views` | 本回合已看图次数 |

---

# §7 路由（524–692）

## 7.1 `_view_file_hints`（524–541）——文件命中判据

```python
    def _view_file_hints(self) -> dict[str, list[str]]:             # 524
        """域 → 该域真实出现过的文件（路由的文件名命中判据；机械、带缓存）。"""
        key = (len(self.rounds), len((self.task.registry if self.task else None) or []))  # 534
        cache = getattr(self, "_hints_cache", None)                 # 535
        if cache is not None and cache[0] == key:                   # 536
            return cache[1]                                         # 537
        domains = views_module.latest_domains(self.rounds)          # 538
        hints = views_module.files_by_domain(self.rounds, domains) if domains else {}  # 539
        self._hints_cache = (key, hints)                            # 540
        return hints                                                # 541
```

**惰性缓存**（530–531 注释）：按 `(轮数, 注册表条目数)` 失效——轮内多次调用只算一次，分块现场重算有成本。

## 7.2 `_rule_view`（543–565）——规则建议（纯函数）

```python
    def _rule_view(self, user_input, target=None, *, explicit="") -> dict:  # 543–545
        """规则路由的**建议**（纯函数、零 LLM）：显式转交 → 文件命中 → 粘滞 → 主 agent。

        见 `routing.route`。2026-09-12 改版后它不再是"直接落地"的判定，
        而是喂给主 agent 的起点建议（`route_hint`）——判断权归主 agent 的模型。
        """
        return routing_module.route(                                 # 559
            user_input,                                              # 560
            self.task.registry,                                      # 561
            sticky=self._sticky_view_before(target or self.current_round or {}),  # 562
            explicit=explicit,                                       # 563
            file_hints=self._view_file_hints(),                      # 564
        )                                                            # 565
```

**规则路由的建议**（零 LLM）：显式转交 → 文件命中 → 粘滞 → 主 agent。**改版后不是"直接落地"**，
而是喂给主 agent 的起点建议（`route_hint`）——判断权归主 agent 的模型。

## 7.3 `_route_view`（567–612）——起手视图

```python
    def _route_view(self, user_input, round_=None, *, record=True) -> str:  # 567–569
        """给某一轮定**起手视图**——2026-09-12 用户口径：**每轮恒由主 agent 起手**。

        固定流程（用户原话：「分域后，每次输入，都是主agent先触发，然后路由
        原话给对应agent，然后子agent进行回复。每轮都是这个流程」）：
        用户输入 → 主 agent（Main）收到 → 用 route_to 把原话转给对应域
                 → 子 agent 在本回合内直接回答
        """
        target = round_ if round_ is not None else self.current_round  # 589
        if target is None:                                          # 590
            return views_module.MAIN_AGENT_ID                       # 591
        if self.task is None:                                       # 592
            target["active_view"] = views_module.MAIN_AGENT_ID      # 593
            target["route_hint"] = {}                               # 594
            return views_module.MAIN_AGENT_ID                       # 595
        result = self._rule_view(user_input, target)                # 596
        target["active_view"] = views_module.MAIN_AGENT_ID          # 597
        if result["view"] == views_module.MAIN_AGENT_ID:            # 598
            target["route_hint"] = {}                               # 599
        else:                                                       # 600
            target["route_hint"] = {                                # 601
                "view": str(result["view"]),                        # 602
                "reason": str(result.get("reason") or ""),          # 603
                "matched": list(result.get("matched") or []),       # 604
            }                                                       # 605
            if record:                                              # 606
                self.task.record("route", f"R{target.get('seq')} 起手 …")  # 607–611
        return views_module.MAIN_AGENT_ID                           # 612
```

**核心口径（570–587 注释）**：**每轮恒由主 agent 起手**——规则路由（文件命中/粘滞）**不再直接落子域**，
只作为 `route_hint` 塞进主 agent 的运行时信封。**没有任何例外**：原来的"显式转交"（`switch_view`）已删——
agent 不能决定下一轮归谁。

## 7.4 `_sticky_view_before`（614–632）

```python
    def _sticky_view_before(self, target: dict) -> str:             # 614
        """target 之前最近一个已归域的轮（粘滞判据；时序号为准）。"""
        seq = int(target.get("seq") or 0)                           # 617
        sticky = ""                                                 # 620
        for r in self.rounds:                                       # 621
            if r is target:                                         # 622
                continue                                            # 623
            if int(r.get("seq") or 0) >= seq:                       # 625
                continue                                            # 626
            view = str(r.get("active_view") or "")                  # 629
            if view:                                                # 630
                sticky = view                                       # 631
        return sticky                                               # 632
```

**粘滞判据**：target 之前最近一个已归域的轮（时序号为准，倒序遍历取最后一个非空）。

## 7.5 `_settle_and_route` / `_settle_views`（634–691）——渐近归属

```python
    def _settle_and_route(self, user_input: str) -> int:            # 634
        """产物生效之后：先给未归域的轮补判（渐近归属），再判本轮。"""
        settled = self._settle_views()                              # 642
        self._route_view(user_input, self.current_round)            # 643
        return settled                                              # 644

    def _settle_views(self) -> int:                                 # 646
        """渐近归属：分域产物生效后，给尚未归域的轮补判视图（只归位、不重做活）。"""
        if self.task is None:                                       # 659
            return 0                                                # 660
        if not views_module.latest_domains(self.rounds):            # 661
            return 0                                                # 662
        changed: list[str] = []                                     # 663
        for r in self.rounds:                                       # 664
            if r is self.current_round:                             # 665
                continue                                            # 666
            if str(r.get("active_view") or "") not in ("", views_module.MAIN_AGENT_ID):  # 667
                continue  # 已归域：不推翻                             # 668
            text = str((r.get("user_input") or {}).get("original") or "")  # 669
            after = str(self._rule_view(text, r, explicit=...)["view"])  # 676–680
            if after != before:                                     # 681
                r["active_view"] = after                            # 682
                changed.append(f"R{r.get('seq')}→{after}")          # 683
        if changed:                                                 # 684
            self.task.record("route", "渐近归属：产物生效后补判 …")     # 685–689
            self._persist_rounds()                                  # 690
        return len(changed)                                         # 691
```

**为什么需要（649–652 注释）**：整理/分域在后台跑时用户可能又发了几轮输入，它们到达时活跃域树还是空的，
路由只能判给主 agent。产物一生效就必须**按同一套路由逻辑补判**——把属于某域的上下文归过去。

**补判是纯函数、零 LLM、不改任何消息字节**（654–657）：只写轮上的 `active_view` 标记。已归域的不反复推翻
（667–668）；判定结果不变时不写盘（反复 promote 无抖动）。

---

# §8 文件权限与归属（693–841）

## 8.1 `_file_guard_object` / `_rel_path`（693–716）

```python
    def _file_guard_object(self):                                   # 693
        """工具层调用的权限守卫对象（`__call__` 查权限，`claim` 记新文件归属）。"""
        agent = self                                                # 695
        class _Guard:                                               # 697
            def __call__(self, op: str, path: str):                 # 698
                return agent._file_permission(op, path)             # 699
            def claim(self, op: str, path: str) -> None:            # 701
                agent._claim_new_file(path)                         # 702
        return _Guard()                                             # 704

    @staticmethod
    def _rel_path(path: str) -> str:                                # 706
        """把模型给的路径归一到**工作区相对 POSIX 串**。"""
        raw = str(path or "").strip()                               # 709
        try:                                                        # 712
            target = tools_module.safety._safe_path_lexical(raw)    # 713
            return target.relative_to(tools_module.safety.workspace_root()).as_posix()  # 714
        except Exception:  # noqa: BLE001                            # 715
            return raw.replace("\\", "/").strip("/")                # 716
```

- `_file_guard_object`：给工具层 `permissions.guard_scope` 用的守卫对象（`__call__` 查权限、`claim` 记新文件归属）。
- `_rel_path`：路径归一为工作区相对 POSIX 串（清单里存的就是这个形态）。

## 8.2 `_file_permission`（718–777）——工具层硬权限

```python
    def _file_permission(self, op: str, path: str) -> Optional[str]:  # 718
        """**工具层硬权限**（用户口径：干不干看有没有改写删权，不看"该不该"）。

        P1 自己的文件（清单内）：读/写/改/删
        P2 别人的文件：只读
        P4 分域之前（注册表里只有主 agent）：主 agent 全权
        P5 分域之后：主 agent 权限与子 agent 相同
        P6 公共文件（无主活性文件）：全权——谁**第一次写/改**就归谁
        F5 新文件：谁创建谁拥有（放行，创建成功后由 claim 落册）
        """
        registry = [e for e in (self.task.registry or []) if isinstance(e, dict)]  # 737
        subs = [e for e in registry
                if str(e.get("id") or "") != registry_module.MAIN_AGENT_ID]  # 738–739
        if not subs:                                                # 740
            return None                       # P4：分域前主 agent 全权  # 741
        rel = self._rel_path(path)                                  # 742
        view = self._active_view()                                  # 743
        mine = self._registry_entry_for(view)                       # 744
        if mine is not None and registry_module.file_owned_by(mine, rel):  # 745
            return None                       # P1：自己的文件，全权  # 746
        public = list(getattr(self.task, "public_files", None) or [])  # 747
        if registry_module.is_public_file(public, rel):             # 748
            return None                       # P6：公共文件，谁都能先动手  # 749
        owner = registry_module.owner_of_file(registry, rel, public)  # 750
        if op == "read":                                            # 751
            if str(view or "") == registry_module.MAIN_AGENT_ID and owner is not None:  # 755
                return (f"权限拒绝：{path} 是 {owner} 的活——**读也算它的活**…")  # 756–760
            return None                       # P2：别人的文件只读   # 761
        if owner is not None:                                       # 762
            return (f"权限拒绝：{path} 不属于 {who}（属 {owner}）…")   # 764–768
        try:                                                        # 769
            exists = tools_module.safety._safe_path_lexical(path).exists()  # 770
        except Exception:                                           # 771
            exists = False                                          # 772
        if not exists:                                              # 773
            return None                       # F5：新文件，谁创建谁拥有  # 774
        return None        # 无主已存在文件 = 公共/待认领：放行          # 777
```

**权限矩阵**（721–728 注释）：

| 编号 | 规则 |
|---|---|
| P1 | 自己的文件（清单内）：读/写/改/删 |
| P2 | 别人的文件：只读 |
| P4 | 分域前（只有主 agent）：主 agent 全权 |
| P5 | 分域后：主 agent 权限与子 agent 相同 |
| P6 | 公共文件：全权——谁第一次写/改就归谁 |
| F5 | 新文件：谁创建谁拥有（放行，创建成功后由 claim 落册） |

**2026-09-20 统一口径**（729–733）：**无主 = 公共 = 待认领**——已存在的无主文件不再按旧口径"拒绝并
叫人"，而是与公共文件同权放行，写成功后由 `_claim_new_file` 认领给动手者。

**"分域后主 agent 连读也不干"**（752–760）：读也算别人的活（主人手里往往已经有那份内容）。

## 8.3 `_claim_new_file` / `_guess_file_note`（779–841）

```python
    def _claim_new_file(self, path: str) -> None:                   # 779
        """F5/P6：新文件归属创建者；**公共文件被首次写/改时也归动手的那个 agent**。"""
        entry = self._registry_entry_for(self._active_view())       # 792
        rel = self._rel_path(path)                                  # 793
        public = list(getattr(self.task, "public_files", None) or [])  # 796
        from_public = registry_module.is_public_file(public, rel)   # 797
        files = entry.setdefault("files", [])                       # 798
        if rel in files and not from_public:                        # 799
            return                                                  # 800
        if rel not in files:                                        # 801
            files.append(rel)                                       # 802
        if from_public:                                             # 803
            self.task.public_files = [p for p in public if not registry_module.is_public_file([p], rel)]  # 804–806
        note = self._guess_file_note(rel)                           # 807
        if note:                                                    # 808
            entry.setdefault("file_notes", {})[rel] = note          # 809
        self.task.record("ownership", f"[归属] {rel} 由 {entry.get('name')} …")  # 812–817
        self.task.save()                                            # 818
```

**F5/P6 落地**：新文件归创建者；公共文件被首次写/改时归动手的 agent（并从 `public_files` 摘掉——摘掉
那一刻权限判定自然变成"别人的文件只读"）。顺带机械生一条**占位的一句话描述**（零 LLM，`_guess_file_note`
取首行/标题前 30 字）。

---

# §9 文件地图（停用）/ 会合交棒 / 注册表查找（843–916）

## 9.1 `_inject_file_map_if_changed`（843–867）——**已停用**

```python
    def _inject_file_map_if_changed(self) -> bool:                  # 843
        """**变了才注入**文件地图（2026-09-12 用户口径）。…"""
        if self.task is None or self.current_round is None:         # 863
            return False                                            # 864
        # 这份地图（追加进历史那条）与"段落 ＋ 尾部职责表"重复，且它一变就是一次历史
        # 追加（前缀变化）——**停用**（对照组删除后，这里只剩这一条口径）。
        return False                                                # 867
```

**已停用**（865–866）：文件地图与"段落 + 尾部职责表"重复，且它一变就是一次历史追加（前缀变化）——
停用。**867 行 `return False` 之后的代码已不可达**（旧实现留在 docstring 里）。

## 9.2 `_relay_to_next_participant`（869–903）——会合交棒

```python
    def _relay_to_next_participant(self, answer: str) -> bool:      # 869
        """会合交棒：本轮还有排队的参与者就把接力棒交给下一个（返回 True）。

        只在 `join_with` 排过队时生效（`round["participants"]` 非空）——没排过队
        的轮走原来那条路（干活 → 收轮），逐字节不变。交棒复用 `route_to` 的落地
        机制（登记 `_pending_route`，由批次边界换视图）。
        """
        r = self.current_round or {}                                # 877
        queue = list(r.get("participants") or [])                   # 878
        if not queue:                                               # 879
            return False                                            # 880
        nxt = queue.pop(0)                                          # 881
        target = str((nxt or {}).get("agent") or "")                # 882
        r["participants"] = queue                                   # 883
        if not target:                                              # 884
            return self._relay_to_next_participant(answer)          # 885
        me = self._active_view()                                    # 886
        if self.task is not None:                                   # 887
            self.task.chat.append({                                 # 888
                "round": r.get("seq"), "from": str(me or ""), "to": target,  # 889
                "text": f"[我已干完我这部分] {answer.strip()[:2000]}",  # 890
                "kind": "handoff",                                  # 891
            })                                                      # 892
        self._pending_route = target                                # 893
        self._apply_pending_route()                                 # 894
        ent = self._registry_entry_for(target)                      # 895
        if ent is not None:                                         # 896
            ent.setdefault("inbox", []).append({                    # 897
                "from": str(me or ""),                              # 898
                "message": "[会合] 轮到你了：接着干你那部分…",           # 899
            })                                                      # 900
        return True                                                 # 903
```

**会合交棒**（`join_with` 的配套）：本轮还有排队的参与者 → 交棒给下一个（串行）。**没排过队的轮走原路**
（879–880）。我的回答落进对齐线程（`task.chat`），接手方据此知道"上一手干了什么"。

## 9.3 `_registry_entry_for`（905–915）

```python
    def _registry_entry_for(self, view: str) -> Optional[dict]:     # 905
        """按视图名或 ID 取注册表条目（`active_view` 两种形态都可能出现）。"""
        want = str(view or "").strip()                              # 907
        if not want or self.task is None:                           # 908
            return None                                             # 909
        for entry in self.task.registry or []:                      # 910
            if not isinstance(entry, dict):                         # 911
                continue                                            # 912
            if want in (str(entry.get("id") or ""), str(entry.get("name") or "")):  # 913
                return entry                                        # 914
        return None                                                 # 915
```

**按视图名或 ID 取注册表条目**——**两种形态都可能出现**（`active_view` 的 ID/名字混用问题在这里被兜住）。
**注意**：同名同 id 时可能取错条目（已知隐患，见附录）。

---

# §10 观测刷新 / 路由提示 / 转交落地（917–1106）

## 10.1 `_agent_window` / `_refresh_view_observations`（917–976）

```python
    def _agent_window(self) -> int:                                 # 917
        """该 agent 的上下文窗口（3a）：模型上下文上限（WOVRA_CONTEXT_LIMIT，默认 1M）。"""
        return int(self.context_limit)                              # 921

    def _refresh_view_observations(self) -> int:                    # 923
        """把各 agent 的 `ctx_cur` 重算成**"它现在会看到多少"**（纯函数、零 LLM）。

        为什么需要（2026-09-21 用户："…上下文窗口现在还是 11% 的量"）：`ctx_cur` 原先
        **只在它自己真装配时**更新——材料在它脚下变了（折档、分域落地、改名、回落）它却
        不知道，界面上就一直挂着旧数。实测：折档 + 改名之后 A 的真实上下文是 7.8K，
        界面还写着 113.6K（11%），**不整页刷新永远不更新**。
        """
        if self.task is None:                                       # 941
            return 0                                                # 942
        saved = self.last_context_estimate                          # 943
        try:                                                        # 944
            shared_tok = self._estimate_messages(self._assemble_messages(deliver=False))  # 948
            updated = 0                                             # 951
            for entry in (self.task.registry or []):                # 952
                eid = str(entry.get("id") or "")                    # 955
                if eid == registry_module.MAIN_AGENT_ID:            # 956
                    tok = shared_tok                                # 957
                elif int(entry.get("forked_at") or 0) > 0:          # 958
                    base = self._fork_baseline(str(entry.get("name") or ""), rounds)  # 961
                    tok = self._estimate_messages(base) if base else shared_tok  # 964
                else:                                               # 965
                    continue                    # 未激活：留 0，显示侧说"未激活"  # 966
                if int(entry.get("ctx_cur") or 0) != int(tok):      # 967
                    entry["ctx_cur"] = int(tok)                     # 968
                    updated += 1                                    # 969
                if int(tok) > int(entry.get("ctx_peak") or 0):      # 970
                    entry["ctx_peak"] = int(tok)                    # 971
            return updated                                          # 974
        finally:                                                    # 975
            self.last_context_estimate = saved                      # 976
```

**"上下文窗口显示延迟"的修复**（926–930）：`ctx_cur` 原先只在它自己真装配时更新，材料在它脚下变了
（折档/分域/改名/回落）它却不知道。**这里重算成"它现在会看到多少"**（纯函数、零 LLM）。

**口径**（932–935）：
- 主 agent → 共享那条线（不 fork）；
- 已激活（`forked_at > 0`）→ fork 基线；
- **未激活不动**（留 0）→ 显示侧说"未激活（零成本待命）"。

**不动 `last_context_estimate`**（938–939/975–976）：水位判定用"本轮真实装配体量"，不能被这趟巡检带偏。

## 10.2 `_touch_view_context`（978–996）

```python
    def _touch_view_context(self, view: str, size: int) -> None:    # 978
        """记下某视图这次装配的体量（3a：每个 agent 自己的上下文与占比）。"""
        entry = self._registry_entry_for(view)                      # 984
        if entry is None:                                           # 985
            return                                                  # 986
        size = int(size or 0)                                       # 987
        entry["ctx_cur"] = size                                     # 991
        if size > int(entry.get("ctx_peak") or 0):                  # 992
            entry["ctx_peak"] = size                                # 993
        entry["window"] = self._agent_window()                      # 996
```

**每次装配都调**（980–982）：只更新最新值与峰值，不落盘（轮闭合时 `save()` 一并带走）。

## 10.3 `_prev_landing` / `_route_hint_lines`（1005–1055）

```python
    def _prev_landing(self) -> str:                                 # 1005
        """上一轮的**落点**（谁在答）——给主 agent 判断"这条是不是续说"用的事实。"""
        cur = (self.current_round or {}).get("seq")                 # 1014
        prev: Optional[dict] = None                                 # 1015
        for r in (self.rounds or []):                               # 1016
            if cur is not None and r.get("seq") == cur:             # 1019
                break                      # 到本轮为止，`prev` 就是上一条  # 1020
            prev = r                                                # 1021
        if prev is None:                                            # 1022
            return ""                                               # 1023
        return str(prev.get("active_view") or "").strip()           # 1024

    def _route_hint_lines(self) -> list[str]:                       # 1026
        """主 agent 起手时的**路由依据**：上一轮落点（事实）+ 规则层建议（非命令）。"""
        lines: list[str] = []                                       # 1033
        prev = self._prev_landing()                                 # 1034
        if prev and prev != views_module.MAIN_AGENT_ID:             # 1035
            lines.append(f"[上一轮落点]（事实）上一轮是 {prev} 在答。…")   # 1036–1042
        hint = (self.current_round or {}).get("route_hint") or {}   # 1043
        view = str(hint.get("view") or "")                          # 1044
        if view and view != views_module.MAIN_AGENT_ID:             # 1045
            lines += ["[路由建议]（规则层按文件域/粘滞给的起点，**不是命令**）", …]  # 1047–1054
        return lines                                                # 1055
```

**路由依据两段**（1029–1031）：**事实**（上一轮谁在答，Runtime 机械给）+ **建议**（规则层起点，判断权在模型）。

## 10.4 `_apply_pending_route`（1057–1106）——转交落地

```python
    def _apply_pending_route(self) -> bool:                         # 1057
        """把 `route_to` 登记的转交落到本轮 `active_view` 上（回合内换视图）。"""
        target = str(self._pending_route or "")                     # 1069
        self._pending_route = ""                                    # 1070
        if not target or self.current_round is None:                # 1071
            return False                                            # 1072
        before = str(self.current_round.get("active_view") or "") or views_module.MAIN_AGENT_ID  # 1075
        if target == before:                                        # 1076
            return False                                            # 1077
        self.current_round["active_view"] = target                  # 1078
        forked_id = registry_module.mark_forked(                    # 1081
            self.task.registry if self.task is not None else None,  # 1082
            target, int(self.current_round.get("seq") or 0),        # 1083
        )                                                           # 1084
        if forked_id and self.task is not None:                     # 1085
            self.task.record("route", f"首次激活＝fork：{forked_id} …")  # 1086–1090
        self.current_round["route_hops"] = int(self.current_round.get("route_hops") or 0) + 1  # 1091–1093
        self.task.record("route", f"R… 回合内转交：{before} → {target}…")  # 1097–1102
        self._persist_rounds()                                      # 1105
        return True                                                 # 1106
```

**`route_to` 转交落地**：只在工具批次跑完后调用（1060–1061：批次执行期间换装配会让同批后续工具按错乱的
上下文理解文件）。**首次激活 = fork**（1079–1084）：`mark_forked` 记下轮号。跳数记在轮上（1091–1093，
`\c` 续跑不重置上限）。

---

# §11 事件记录 / 直播 / 维护快照（1108–1200）

## 11.1 `_record_event`（1108–1140）——事件登记（唯一入口）

```python
    def _record_event(self, type: str, message: dict, tool_name: str = "",
                      thinking: str = "") -> dict:                  # 1108–1109
        """把一条协议消息登记为 Event（生成 ID 与 Truncated 索引行）。

        **同时也是直播的事件源**（2026-09-13 大改，worklog §92）：落盘事件后把它的
        **直播副本**推给 `on_event`。…所有事件都从这里落账（唯一入口）。
        """
        if self.current_round is None:                              # 1123
            self.messages.append(message)                           # 1124
            return {"id": "", "message": message}                   # 1125
        seq = len(self.current_round["events"]) + 1                 # 1126
        event_id = f"R{self.current_round['seq']}-E{seq:02d}"       # 1127
        event = truncate.make_event(event_id, type, message, tool_name=tool_name)  # 1128
        if thinking:                                                # 1129
            event["thinking"] = thinking                            # 1132
        self.current_round["events"].append(event)                  # 1133
        self.messages.append(event["message"])                      # 1134
        if self.on_event is not None:                               # 1135
            try:                                                    # 1136
                self.on_event(self._live_event(event))              # 1137
            except Exception:                                       # 1138
                pass                                                # 1139
        return event                                                # 1140
```

**所有事件都从这里落账（唯一入口）**——生成事件 ID（`R{n}-E{seq:02d}`）、落盘、推直播副本。
**`thinking` 必须在推直播副本之前挂上**（1118–1121 修复）：否则直播事件永远不带思考。

## 11.2 `_live_event`（1142–1167）——直播副本

```python
    def _live_event(self, event: dict) -> dict:                     # 1142
        """事件的**直播副本**（形状与 `/rounds/{seq}` 给前端的完全一致）。"""
        msg = event.get("message") or {}                            # 1153
        content = str(msg.get("content") or "")                     # 1154
        cap = 8000                                                  # 1155
        if len(content) > cap:                                      # 1156
            content = content[:cap] + f"\n…（直播只显示前 {cap} 字…）"  # 1157
        return {                                                    # 1158
            "id": event.get("id"), "type": event.get("type"),       # 1159
            "agent": self._active_view(),                           # 1160
            "time": event.get("timestamp", ""),                     # 1161
            "thinking": event.get("thinking", ""),                  # 1162
            "status": event.get("status", ""),                      # 1163
            "role": msg.get("role"), "content": content,            # 1164
            "tool_calls": msg.get("tool_calls"),                    # 1165
            "tool_call_id": msg.get("tool_call_id"),                # 1166
        }                                                           # 1167
```

**直播副本**：形状与 `/rounds/{seq}` 给前端的一致（前端共用同一"事件→条目"映射）。**长正文按 8000 字截断**
（截的是副本，落盘那条完整）。

## 11.3 `_maint_snapshot`（1169–1199）——维护输入快照

```python
    def _maint_snapshot(self) -> Optional[list[dict]]:              # 1169
        """维护调用的输入快照；装配协议不完整时返回 None（不取快照）。…"""
        msgs = self._assemble_full_messages()                       # 1187
        pending: set[str] = set()                                   # 1188
        for m in msgs:                                              # 1189
            role = m.get("role")                                    # 1190
            if role == "tool":                                      # 1191
                pending.discard(m.get("tool_call_id"))              # 1192
            elif role == "assistant":                               # 1193
                for call in m.get("tool_calls") or []:              # 1194
                    if call.get("id"):                              # 1195
                        pending.add(call["id"])                     # 1196
            elif role == "user" and pending:                        # 1197
                return None  # user 消息打断了未被回复的 tool_calls  # 1198
        return None if pending else msgs                            # 1199
```

**维护调用的输入快照**：协议不完整（悬空 tool_calls）时返回 None——追加的 user 消息会是非法序列，
严格端点 400。**快照取全量材料，不取当前视图**（`_assemble_full_messages`）。

---

# §12 状态队列 / 并集合并 / 落盘 / `close_round`（1201–1383）

## 12.1 `_emit_status` / `drain_status`（1201–1210）

```python
    def _emit_status(self, text: str) -> None:                      # 1201
        """后台线程往状态队列里投递一条消息（线程安全：list.append 原子）。"""
        self._status_feed.append(text)                              # 1203

    def drain_status(self) -> list[str]:                            # 1205
        """主线程取走全部待打印的后台状态（打印时机由主线程决定）。"""
        out = []                                                    # 1207
        while self._status_feed:                                    # 1208
            out.append(self._status_feed.pop(0))                    # 1209
        return out                                                  # 1210
```

**后台状态队列**：后台线程绝不直接 print（会打碎输入行、patch_stdout 吞 ANSI），投进队列由主线程在安全时机打印。

## 12.2 `_rebase_if_stale`（1212–1298）——并集合并

```python
    def _rebase_if_stale(self) -> bool:                             # 1212
        """盘上被别人写过就先重读、**并集合并**，再落盘（worklog §86）。

        为什么需要（用户 2026-09-13 质疑"整理、分域不是异步吗？怎么会卡我"）：
        serve 是**每轮新建一个 agent**，所以 `async_organization=True` 之后，
        后台维护线程（旧 agent）与下一轮的 agent 会**同时写同一份 `task.json`**，
        而两边写的都是**整份文件**——后写的会把先写的盖掉。…
        """
        path = task_module.TASKS_ROOT / str(self.task.id) / "task.json"  # 1237
        st = path.stat()                                            # 1239
        now = (st.st_mtime_ns, st.st_size)                          # 1240
        if now == getattr(self.task, "_saved_sig", None):            # 1243
            return False                     # 盘上还是我那一版：不用动  # 1244
        fresh = task_module.Task.load(str(self.task.id))             # 1246
        disk = {r.get("seq"): r for r in (fresh.rounds or []) if isinstance(r, dict)}  # 1249–1250
        mine = {r.get("seq"): r for r in self.rounds if isinstance(r, dict)}  # 1251
        for seq, r in disk.items():                                 # 1252
            if seq not in mine:                                     # 1253
                self.rounds.append(r)        # 别人的轮：并进来（不丢）  # 1254
        for _seq, r in mine.items():                                # 1255
            d = disk.get(_seq)                                      # 1256
            if d is None or d is r:                                 # 1257
                continue                                            # 1258
            for key, value in d.items():                            # 1259
                if key not in r or r.get(key) in (None, "", [], {}):  # 1262
                    r[key] = value                                  # 1263
        ids = {str(e.get("id")) for e in (self.task.registry or []) if isinstance(e, dict)}  # 1268–1269
        for e in (fresh.registry or []):                            # 1270
            if isinstance(e, dict) and str(e.get("id")) not in ids:  # 1271
                self.task.registry.append(e)     # 别人的新条目：并进来  # 1272
        seen = {(str(e.get("time")), str(e.get("kind")), str(e.get("detail")))  # 1280
                for e in (self.task.history or [])}                  # 1281
        extra = [e for e in (fresh.history or [])                   # 1282
                 if (…) not in seen]                                # 1284
        if extra:                                                   # 1286
            self.task.history.extend(extra)                         # 1287
        return True                                                 # 1298
```

**这是"多写者不互相覆盖"的核心**（1215–1232 注释）：serve 每轮新建一个 agent，后台维护线程（旧 agent）
与下一轮的 agent 同时写同一份 `task.json`，两边写的都是整份文件。**判据是一次 stat**（`_saved_sig` 与盘上
当前签名比）——只有真被改过才重读整份文件。

**合并口径**（1225–1229）：轮按 `seq` 并集（别人的并进来，我有的以我为准）；注册表按 `id` 并集；
history 按 `(time,kind,detail)` 去重取并集。**这是"两边都重读再写"才能成立的口径**——谁最后写，
写下去的都是双方数据的并集。

## 12.3 `_persist_rounds`（1300–1309）

```python
    def _persist_rounds(self) -> None:                              # 1300
        if self.task is not None:                                   # 1301
            with self._save_lock:                                   # 1302
                self._rebase_if_stale()                             # 1307
                self.task.rounds = self.rounds                      # 1308
                self.task.save()                                    # 1309
```

**落盘入口**：持 `_save_lock` → 先 `_rebase_if_stale`（并集合并）→ 写回 task.rounds → save。

## 12.4 `close_round`（1311–1383）——**最重要的收尾函数**

```python
    def close_round(self) -> None:                                  # 1311
        """闭合当前 Round（仅最终回答路径调用）；managed 模式做水位检查。…"""
        if self.current_round is None:                              # 1325
            return                                                  # 1326
        self.current_round["end_state"] = "completed"               # 1327
        self.current_round["blocks"] = blocks_module.segment_round_by_file(self.current_round)  # 1338–1340
        try:                                                        # 1343
            self._settle_round_notes_of_round(self.current_round)   # 1344
        except Exception as error:                                  # 1345
            self._note_failed(self.current_round, f"结算异常：…")      # 1346–1348
        try:                                                        # 1350
            self._fill_spawned_agent_duties(self.current_round)     # 1351
        except Exception:                                           # 1352
            pass                                                    # 1353
        self._backfill_stage_anchors()                              # 1355
        just_closed = self.current_round                            # 1361
        self.current_round = None                                   # 1362
        self._persist_rounds()                                      # 1363
        if self.context_mode == MODE_MANAGED and self.task is not None:  # 1364
            self._maybe_organize_batch()                            # 1365
            self._settle_after_maintenance()                        # 1368
            self._advance_fold_line()                               # 1370
            try:                                                    # 1372
                self._maybe_fall_back_to_public(just_closed)        # 1373
            except Exception:                                       # 1374
                pass                                                # 1375
            try:                                                    # 1379
                self._refresh_view_observations()                   # 1380
            except Exception:                                       # 1381
                pass                                                # 1382
        self._round_schemas = None          # 轮闭合：解冻            # 1383
```

**轮闭合是"产物生效点"**（1317–1323 注释）。收尾顺序（**顺序即契约**）：

```text
① end_state = "completed"                    (1327)
② 块切分（segment_round_by_file，v3 落盘）     (1338–1340)
③ _settle_round_notes_of_round              每轮一段话（本轮结算，异常→_note_failed）  (1343–1348)
④ _fill_spawned_agent_duties                新建 agent 职责兜底      (1350–1353)
⑤ _backfill_stage_anchors                   阶段锚点回填             (1355)
⑥ just_closed = current_round               留住"刚闭合的轮"        (1361)
⑦ current_round = None / _persist_rounds     置空 + 落盘            (1362–1363)
⑧ _maybe_organize_batch                     水位到了 → 结算/分域入队  (1365)
⑨ _settle_after_maintenance                 产物即时生效             (1368)
⑩ _advance_fold_line                        折叠（40% 水位线）       (1370)
⑪ _maybe_fall_back_to_public(just_closed)    子 agent 满了 → 回落     (1373)
⑫ _refresh_view_observations                各 agent 观测量重算      (1380)
⑬ _round_schemas = None                     解冻（下一轮重新冻结）    (1383)
```

**⑥ 的 `just_closed` 是关键修复**（1356–1360）：此前写的是 `closed[-1]`，而 `closed` 在本函数里**从未定义**
——NameError 被 `except Exception: pass` 吞掉，于是**回落机制一直是死的**（实测会话 20260918-165925-fe2e72：
A 观测 113,625、水位 100,000，该回落却没落）。

---

# §13 异常收尾 / `run` / 用户插话投递 / `resume`（1385–1503）

## 13.1 `finalize_round`（1385–1403）——异常/中断收尾

```python
    def finalize_round(self, end_state: str = "open") -> None:      # 1385
        """异常/中断路径：给当前轮定一个**终态**并落盘（不整理）。…"""
        if self.current_round is None:                              # 1398
            return                                                  # 1399
        self.current_round["end_state"] = str(end_state or "open")  # 1400
        self._usage_record_and_drain(closed=False)                  # 1401
        self._persist_rounds()                                      # 1402
        self.current_round = None                                   # 1403
```

**异常/中断路径**（不整理，只定终态 + 落盘）。`end_state`：`"open"`（可续跑）/`"failed"`（异常终态，
2026-09-20 修——否则轮永远停在 open，"运行中"永久点亮）。

## 13.2 `run`（1405–1437）——处理一条用户输入

```python
    def run(self, user_input, on_thinking=None, on_answer_delta=None) -> str:  # 1405–1410
        new_round = self._open_or_reuse_round(user_input)           # 1412
        if new_round:                                               # 1413
            self._promote_org_results()                             # 1417
            self._settle_and_route(user_input)                      # 1422
        else:                                                       # 1423
            self._start_step_segment()                              # 1425
        self.turn_count = self.current_round["seq"]                 # 1428
        self._record_event("user", {"role": "user", "content": user_input})  # 1429
        if self.task is not None:                                   # 1430
            self.task.record("user_input", user_input)              # 1431
            self._deliver_user_input(user_input)                    # 1432
            self._inject_file_map_if_changed()                      # 1435
            self._persist_rounds()                                  # 1436
        return self._work_loop(on_thinking, on_answer_delta)        # 1437
```

**处理一条用户输入**：开/续轮 → 新轮则 promote 产物 + 补判归属（1417/1422）；续轮则开始新步数段（1425）→
记录用户事件 → 投递插话 → 注入文件地图（已停用）→ 工作循环。

## 13.3 `_deliver_user_input`（1439–1481）——用户插话投递

```python
    def _deliver_user_input(self, user_input: str) -> None:         # 1439
        """用户插话**像群聊**（2026-09-12 用户口径）：默认广播给正在干活的，
        `@X` 则只给被 @ 的（其他人不受影响、继续干自己的）。"""
        mentions = _re.findall(r"@([0-9A-Za-z_\-\u4e00-\u9fff]+)", text)  # 1452
        targets: list[str] = []                                     # 1453
        for token in mentions:                                      # 1454
            ent = self._registry_entry_for(token)                   # 1455
            if ent is not None:                                     # 1456
                name = str(ent.get("name") or ent.get("id"))        # 1457
                if name not in targets:                             # 1458
                    targets.append(name)                            # 1459
        if not targets:                                             # 1461
            # 没 @ → 广播给本轮参与者（含还排着队的）
            cur = str(r.get("active_view") or "") or views_module.MAIN_AGENT_ID  # 1463
            targets = [cur] + [str(p.get("agent") or "") for p in (r.get("participants") or [])]  # 1464–1465
        for name in targets:                                        # 1469
            ent = self._registry_entry_for(name)                    # 1470
            ent.setdefault("inbox", []).append({                    # 1473
                "from": "用户（插话）", "message": text.strip()[:2000],  # 1474–1475
            })                                                      # 1476
            self.task.chat.append({...})                            # 1477–1480
        self.task.save()                                            # 1481
```

**用户插话像群聊**：`@X` 只给被 @ 的（其他人继续干自己的）；没 @ 广播给本轮参与者。写进收件箱
（装配时以 `[传话]` 出现）与公开线程 `task.chat`。

## 13.4 `resume`（1483–1502）——续跑

```python
    def resume(self, on_thinking=None, on_answer_delta=None) -> str:  # 1483–1487
        """续上最近一个开放 Round（\\继续 命令）：不注入任何新的用户消息。…"""
        last = self.rounds[-1] if self.rounds else None             # 1494
        if last is None or last.get("end_state") not in ("", "open"):  # 1495
            raise RuntimeError("没有可继续的开放轮次")                # 1496
        self.current_round = last                                   # 1497
        self.messages = [e["message"] for e in last["events"]]      # 1499
        self.turn_count = last["seq"]                               # 1500
        self._start_step_segment()                                  # 1501
        return self._work_loop(on_thinking, on_answer_delta)        # 1502
```

**续上开放轮**（不注入新消息）：步数超限/Ctrl+C 中断后轮保持开放但没有新信息——再发"继续"只会塞噪音
用户消息。直接重建协议消息进工作循环。

---

# §14 步数分段 / 工作主循环（1504–1682）

## 14.1 `_start_step_segment`（1504–1519）——步数分段

```python
    def _start_step_segment(self) -> None:                          # 1504
        """进入本轮的**新一段**工作：把步数预算的起点记在当前累计步数上。

        一个轮可以跨多段（步数用尽 → 续跑／新输入并入），**每段各有一份 `max_turns`
        预算**；`steps_used` 仍按轮累计。…用户口径（2026-09-18）："点续跑 200 步重新计数"。
        """
        if self.current_round is None:                              # 1515
            return                                                  # 1516
        self.current_round["steps_base"] = int(self.current_round.get("steps_used") or 0)  # 1517–1519
```

**步数分段**：一个轮可以跨多段（步数用尽 → 续跑/新输入并入），**每段各有一份 `max_turns` 预算**；
`steps_used` 仍按轮累计。**用户口径（2026-09-18）"点续跑 200 步重新计数"**——此前预算属于轮，轮上记满
200 之后 `\c` 一次都进不去循环。

## 14.2 `_work_loop`（1521–1682）——**工具调用主循环**

```python
    def _work_loop(self, on_thinking=None, on_answer_delta=None) -> str:  # 1521–1525
        """单轮的工具调用主循环：run 与 resume 共用。…"""
        seq = (self.current_round or {}).get("seq")                 # 1537
        if getattr(self, "_stats_round", None) != seq:              # 1538
            self.last_stats = self._fresh_stats()                   # 1539
            self._stats_drained = None      # 新轮的增量基线归零      # 1540
            self._stats_round = seq                                 # 1541
        empty_streak = 0                                            # 1543
        self._stream_cbs = {"thinking": on_thinking, "answer": on_answer_delta}  # 1546
        steps_used = (self.current_round or {}).get("steps_used", 0)  # 1552
        base = int((self.current_round or {}).get("steps_base") or 0)  # 1553
        while steps_used - base < self.max_turns:                   # 1555
            steps_used += 1                                         # 1556
            self.current_round["steps_used"] = steps_used           # 1558
            self.last_stats["by_agent"].setdefault(self._active_view(), {...})["steps"] += 1  # 1562–1566
            if self.cancel_check is not None and self.cancel_check():  # 1567
                raise KeyboardInterrupt   # ⏹ 与 Ctrl+C 同语义：轮保持开放  # 1568
            messages = self._assemble_messages()                    # 1571
            try:                                                    # 1572
                content, ordered, _usage = self._stream_call(messages, tools=…, purpose="working", …)  # 1573–1580
            except LLMStreamError as error:                         # 1581
                self.task.record("empty_stream", f"stream_error: {error}")  # 1586
                content, ordered = "", []                           # 1587
            if ordered:                                             # 1589
                empty_streak = 0                                    # 1590
                self._record_event("tool_call", {...}, thinking=self._last_thinking)  # 1591–1609
                self.last_stats["tool_calls"] += len(ordered)       # 1614
                self._run_tool_batch(ordered)                       # 1615
                self._apply_pending_route()                         # 1619
                continue                                            # 1620
            # 模型不再请求工具 → 产出最终回答 → Round 闭合。
            answer = content                                        # 1623
            if not answer.strip():                                  # 1624
                # 流被端点/代理中途掐断：空串不是最终回答。
                empty_streak += 1                                   # 1630
                if empty_streak == 1:                               # 1638
                    self._record_event("runtime_note", _runtime_reminder("…请大幅压缩思考…"))  # 1639–1647
                if self._last_finish_reason == "length" or empty_streak > 2:  # 1648
                    raise RuntimeError(f"流式响应异常结束（finish_reason={fr}…）")  # 1650–1653
                continue                                            # 1656
            self._record_event("final_answer", {"role": "assistant", "content": answer}, thinking=…)  # 1657–1659
            if self._relay_to_next_participant(answer):             # 1666
                continue                                            # 1667
            self.close_round()                                      # 1668
            self._usage_record_and_drain(closed=True)               # 1670
            return answer                                           # 1672
        raise RuntimeError(f"本段已工作 {steps_used - base} 步（达到上限…）")  # 1677–1681
```

**这是 run 与 resume 共用的工具调用主循环**。每一步：

```text
① 步数+1，记入 by_agent[当前视图].steps      (1556–1566)
② 检查取消（⏹ = KeyboardInterrupt）          (1567)
③ 装配上下文（_assemble_messages）           (1571)
④ 流式调用（_stream_call，§17）              (1573)
⑤ 有工具调用 → 记录 → 执行批次 → 换视图 → continue  (1589–1620)
⑥ 无工具 → 最终回答 → 会合交棒/闭合          (1623–1672)
```

**空响应护栏**（1624–1656）：流被端点/代理中途掐断时只有思考没有正文——空串不是最终回答。`empty_streak==1`
时记一条 steering 提示（"请大幅压缩思考，不要重做完整规划"）；`length` 或连续 3 次空 → 抛错（轮保持开放）。

**账本按轮不按段**（1528–1535）：`last_stats` 只在进入新轮时清零（1538–1541），同一轮再次进入就接着累——
否则同一轮后续段（`\c` 续跑、会合交棒）会把前一段的分账连同 token 一起丢掉。

**步数按轮累计、预算按段重新计数**（1548–1553）：`steps_used` 记在 round 上（持久化），`base` 来自
`_start_step_segment`。

---

# §15 工具调用（1683–1820）

## 15.1 `label_blocks`（1683–1731）——块语义标注（⚠ 遗产）

```python
    def label_blocks(self, rounds: Optional[list[dict]] = None) -> dict:  # 1683
        """机制二（上下文分化运行时）：低频批量语义标注——零截断的块摘要
        输入 + 一次 LLM 调用，产出每块路由式摘要与大类归类。…"""
        rounds = rounds if rounds is not None else self.rounds       # 1691
        digests = []                                                # 1692
        for r in rounds:                                            # 1693
            for b in r.get("blocks") or []:                         # 1694
                digests.append(blocks_module.block_digest(r, b))    # 1695
        if not digests:                                             # 1696
            return {"categories": [], "labels": {}}                 # 1697
        prompt = ("你是工作块标注器。…")                              # 1698–1711
        state: Optional[dict] = None                                # 1712
        for _ in range(2):  # 解析失败重试一次                          # 1713
            content, _ordered, _usage = self._stream_call(          # 1714
                [{"role": "user", "content": prompt}],              # 1715
                tools=None, purpose="organization",                  # 1716–1717
                extra_body={"thinking": {"type": "disabled"}},      # 1718
            )                                                       # 1719
            state = self._parse_state_json(content)                 # 1720
            if isinstance(state, dict) and state.get("blocks"):     # 1721
                break                                               # 1722
        ...
        return {"categories": categories, "labels": labels}         # 1731
```

**机制二的离线形态**（V4 下已边缘化）：`scripts/label_blocks.py` 离线检查用。**只被脚本调用**。

## 15.2 `_invoke_tool`（1733–1789）——工具调用核心

```python
    def _invoke_tool(self, name: str, arguments: str) -> str:       # 1733
        """解析参数并执行工具，返回结果文本（不含展示与落盘）。"""
        try:                                                        # 1735
            parsed = json.loads(arguments or "{}")                  # 1736
        except json.JSONDecodeError as error:                       # 1737
            return f"工具参数不是合法 JSON: {error}"                   # 1738
        parsed = _sanitize_json_strings(parsed)                     # 1741
        fn = self.tools.get(name)                                   # 1742
        if fn is None:                                              # 1743
            return f"未知工具: {name}，可用工具: {list(self.tools)}"   # 1744
        tools_module.safety.bind_agent(self._active_view())         # 1746
        blocked = tools_module.run_pre_hook(name, parsed)           # 1749
        if blocked:                                                 # 1750
            return blocked                                          # 1751
        if name in _VISION_REFUSED and self._image_view_count() >= _env_image_views_max():  # 1754
            return image_budget_refusal(self._image_view_count(), _env_image_views_max())  # 1755
        try:                                                        # 1756
            with tools_module.permissions.guard_scope(self._file_guard_object()), \
                    tools_module.abort.abort_scope(self.cancel_check):  # 1761–1762
                result = fn(**parsed)                               # 1763
        except TypeError as error:                                  # 1764
            return f"工具执行出错: {error!r}{_signature_hint(fn, parsed, error)}"  # 1768
        except Exception as error:  # noqa: BLE001                   # 1769
            return f"工具执行出错: {error!r}"                         # 1770
        if not isinstance(result, str):                             # 1771
            result = json.dumps(result, ensure_ascii=False, default=str)  # 1772
        feedback = tools_module.run_post_hook(name, parsed, result)  # 1773
        if feedback:                                                # 1774
            result = f"{result}\n[hooks 反馈] {feedback}"            # 1775
        result = sanitize_surrogates(result)                        # 1776
        if name in _VISION_TOOLS:               # 记账 + 软线收敛提示 + 硬线撤标记  # 1777
            ...
        return result                                               # 1789
```

**工具调用核心**（逐步）：
1. 解析 JSON + 清洗代理字符（1735–1741）；
2. 查工具表（1742–1744）；
3. 绑定当前 agent（1746）+ 前置 hook（1749–1751）；
4. 看图预算硬上限（1754–1755）；
5. **权限守卫按调用作用域生效**（1757–1762）：`guard_scope` 临时绑定"此刻是谁在干活"，出栈即还原——
   粘性绑定会在 Agent 收工后继续拦别人；`abort_scope` 让取消信号能打断工具；
6. 执行（1763），TypeError 给签名提示（1764–1768），其他异常回传给模型（1769–1770）；
7. 后置 hook + 清洗（1773–1776）；
8. 视觉工具记账（1777–1788）。

## 15.3 `_image_view_count` / `_count_image_view`（1791–1819）——看图预算

```python
    def _image_view_count(self) -> int:                             # 1791
        return int((self.current_round or {}).get("image_views") or 0)  # 1793

    def _count_image_view(self, result: str, path: str = "") -> str:  # 1795
        """看图计数，并在**恰好**到软线时把"该收敛了"写进结果。…"""
        count = self._image_view_count() + 1                        # 1804
        repeat = False                                              # 1805
        if self.current_round is not None:                          # 1806
            self.current_round["image_views"] = count               # 1807
            seen = self.current_round.setdefault("image_paths", [])  # 1808
            repeat = bool(path) and path in seen                    # 1809
            if path and not repeat:                                 # 1810
                seen.append(path)                                   # 1811
        if repeat:                                                  # 1813
            note = ("\n（这张图本回合已请求过…再请求一次不会更快看到…）")   # 1814–1815
        result += note                                              # 1816
        if count == _env_image_views() and count < _env_image_views_max():  # 1817
            return f"{result}\n{image_converge_note(count, _env_image_views_max())}"  # 1818
        return result                                               # 1819
```

**看图预算**（GAIA §2）：到硬上限拒绝执行（§15.2），到软线提示"该收敛了"。**同一张图重复请求时补一句**
（延迟投递——图上一次请求里已排进队列）。

---

# §16 工具执行（1821–2005）

## 16.1 `_execute` / `_observe_tool_effect`（1821–1874）

```python
    def _execute(self, call_id: str, name: str, arguments: str) -> None:  # 1821
        """执行单个工具调用，并把结果作为 tool 消息追加到当前 Round。"""
        if self.on_tool_call:                                       # 1823
            self.on_tool_call(name, arguments)                      # 1824
        self._finish_tool_result(call_id, name, arguments, self._invoke_tool(name, arguments))  # 1825–1827

    _READ_TOOLS = ("read_file", "search_files", "page_text")        # 1830
    _WRITE_TOOLS = ("write_file", "edit_file", "replace_lines", "restore_file")  # 1831

    def _observe_tool_effect(self, name: str, arguments: str, result: str) -> None:  # 1833
        """把"这次工具让 agent 看到了/改了哪个文件"记进观察快照（零 LLM，§3.7）。…"""
        if name not in self._READ_TOOLS + self._WRITE_TOOLS:        # 1838
            return                                                  # 1839
        rel = str(parsed.get("path") or parsed.get("directory") or "").strip()  # 1849
        if not rel or parsed.get("directory"):                      # 1850
            return                      # 目录级搜索不进观察            # 1851
        key = (rel, name in self._WRITE_TOOLS)                      # 1855
        if key in self._observed_this_round:                        # 1856
            return                                                  # 1857
        self._observed_this_round.add(key)                          # 1858
        ...
        if name in self._WRITE_TOOLS:                               # 1866
            observed_module.record(workspace, view, rel, content, by="edit")  # 1869
            observed_module.note_write(...)                         # 1870–1872
        else:                                                       # 1873
            observed_module.record(workspace, view, rel, content, by="read")  # 1874
```

**观察快照**（§3.7 "文件变更"通知的写侧）：`_READ_TOOLS`/`_WRITE_TOOLS` 记"agent 看到了/改了哪个文件"。
**轮内每个文件只记一次**（`_observed_this_round`）。

## 16.2 `_finish_tool_result`（1876–1899）

```python
    def _finish_tool_result(self, call_id: str, name: str, arguments: str, result: str) -> None:  # 1876–1877
        if self.on_tool_result:                                     # 1878
            self.on_tool_result(name, result)                       # 1879
        self._observe_tool_effect(name, arguments, result)          # 1880
        event = self._record_event("tool_result", {"role": "tool", "tool_call_id": call_id, "content": result}, tool_name=name)  # 1882–1885
        if self.task is not None:                                   # 1888
            self.task.record("tool_call", f"{name}({arguments})")   # 1889
            self.task.record("tool_result", f"{name} -> {result_for_context[:500]}")  # 1890
            self._persist_rounds()                                  # 1891
        if self._maint_deferred:                                    # 1897
            self._maint_deferred = False                            # 1898
            self._maybe_organize_batch()                            # 1899
```

**工具结果收尾**：观察 → 事件落盘 → 任务历史 → 落盘。**补做被推迟的水位检查**（1893–1899）：轮若在工具
方法体内被闭合，当时快照协议不全，检查被置为 deferred——现在结果落盘、装配合法，正是补取时机。

## 16.3 `_run_tool_batch` / `_run_tool_batch_inner`（1901–1926）

```python
    def _run_tool_batch(self, ordered: list[dict]) -> None:         # 1901
        """执行一批工具调用。

        纯只读批次（互不依赖）并发执行、按序记录——独立读取串行只是白等；
        含变更类调用时保持顺序执行（写与写之间存在顺序依赖，并行写同一文件是竞态）。
        """
        self._tools_running = True                                  # 1907
        try:                                                        # 1908
            self._run_tool_batch_inner(ordered)                     # 1909
        finally:                                                    # 1910
            self._tools_running = False                             # 1911

    def _run_tool_batch_inner(self, ordered: list[dict]) -> None:   # 1913
        if len(ordered) > 1 and all(tc["name"] in _READ_ONLY_TOOLS for tc in ordered):  # 1915
            with ThreadPoolExecutor(max_workers=min(4, len(ordered))) as pool:  # 1919
                results = list(pool.map(...))                       # 1920–1921
            for tc, result in zip(ordered, results):                # 1922
                self._finish_tool_result(...)                       # 1923
            return                                                  # 1924
        for tc in ordered:                                          # 1925
            self._execute(tc["id"], tc["name"], tc["arguments"])    # 1926
```

**批次执行策略**：**纯只读批次并发执行**（互不依赖，串行白等）、**含变更类顺序执行**（写与写之间存在
顺序依赖，并行写同一文件是竞态）。

## 16.4 `_is_image_rejection` / `_strip_images`（1928–1964）

```python
    @staticmethod
    def _is_image_rejection(error: BaseException) -> bool:          # 1928
        """服务端是不是在抱怨图片（400）——**文案常写成"格式不支持"**。…"""
        text = str(error)                                           # 1937
        return ("unsupported image" in text                         # 1938
                or ("image" in text.lower() and "invalid_request_error" in text))  # 1939

    @staticmethod
    def _strip_images(messages: list[dict]) -> Optional[list[dict]]:  # 1941
        """把带图的消息换成纯文本说明（图片被拒时降级重发用）；本来没图返回 None。…"""
        found = False                                               # 1947
        out: list[dict] = []                                        # 1948
        for message in messages:                                    # 1949
            content = message.get("content")                        # 1950
            if isinstance(content, list) and any(...image_url...):  # 1951–1953
                found = True                                        # 1954
                kept = [p for p in content if not (...image_url...)]  # 1955–1956
                kept.append({"type": "text", "text": ("（本消息里的图片被服务端拒绝…）")})  # 1957–1960
                out.append({**message, "content": kept})            # 1961
            else:                                                   # 1962
                out.append(message)                                 # 1963
        return out if found else None                               # 1964
```

**图片拒绝识别**（1928–1939）：文案常写"格式不支持"，真实原因是**每边超过 8192px**（8192 接受、8193 拒绝）——
别被文案骗了去查格式。
**`_strip_images`**（1941–1964）：图片被拒时降级重发（不原地改，污染后续装配）。

## 16.5 `_cancel_requested` / `_await_cancellable`（1966–2005）

```python
    def _cancel_requested(self) -> bool:                            # 1966
        """用户是否按了 ⏹（`cancel_check` 是 serve 注入的闭包）。"""
        return bool(self.cancel_check is not None and self.cancel_check())  # 1969

    def _await_cancellable(self, fn, *, poll: float = 0.25):        # 1973–1974
        """跑一个**可能长时间阻塞**的调用（建连/等响应头），期间**允许取消**。

        为什么需要（2026-09-21 用户报"断网后点终止，一直卡『终止中…』"）：
        `cancel_check` 原先只在"收到分片之后"检查，而断网时请求会一直吊在
        socket 上（TCP 半开时连 `ReadTimeout` 都不一定按 180s 抛），取消信号
        永远没人读——界面就永久停在"终止中…"。
        """
        if self.cancel_check is None:                               # 1984
            return fn()                     # 没有取消通道 → 直接调用  # 1985
        box: dict = {}                                              # 1986
        def run() -> None:                                          # 1988
            try:                                                    # 1989
                box["v"] = fn()                                     # 1990
            except BaseException as error:                          # 1991
                box["e"] = error                                    # 1992
        worker = threading.Thread(target=run, daemon=True, ...)     # 1994–1995
        worker.start()                                              # 1996
        while True:                                                 # 1997
            worker.join(timeout=poll)                               # 1998
            if not worker.is_alive():                               # 1999
                break                                               # 2000
            if self._cancel_requested():                            # 2001
                raise KeyboardInterrupt                             # 2002
        if "e" in box:                                              # 2003
            raise box["e"]                                          # 2004
        return box.get("v")                                         # 2005
```

**可取消的阻塞调用**（断网终止修复）：阻塞调用放后台线程，主线程按 `poll` 轮询——**取消一到就抛
KeyboardInterrupt**（轮保持开放）；后台线程 daemon，被丢弃也不阻塞退出。

---

# §17 流式请求（2007–2266）

## 17.1 `_cancellable_chunks`（2007–2044）——可取消的流分片

```python
    def _cancellable_chunks(self, stream):                          # 2007
        """把流分片经**一个**读取线程转交主线程，使读流也能被取消。…"""
        if self.cancel_check is None:                               # 2015
            return iter(stream)             # 没有取消通道 → 原样直读  # 2016
        out: "queue.Queue" = queue.Queue(maxsize=64)                # 2017
        def pump() -> None:                                         # 2019
            try:                                                    # 2020
                for item in stream:                                 # 2021
                    out.put(("c", item))                            # 2022
            except BaseException as error:                          # 2023
                out.put(("e", error))                               # 2024
            finally:                                                # 2025
                out.put(("z", None))                                # 2026
        def gen():                                                  # 2028
            threading.Thread(target=pump, daemon=True, ...).start()  # 2029–2030
            while True:                                             # 2031
                try:                                                # 2032
                    kind, payload = out.get(timeout=0.25)           # 2033
                except queue.Empty:                                 # 2034
                    if self._cancel_requested():                    # 2035
                        raise KeyboardInterrupt                     # 2036
                    continue                                        # 2037
                if kind == "z":                                     # 2038
                    return                                          # 2039
                if kind == "e":                                     # 2040
                    raise payload                                   # 2041
                yield payload                                       # 2042
        return gen()                                                # 2044
```

**读流也能被取消**：只起**一个**读取线程跑完整条流（一个流几百片，不能每片起线程），分片经 `queue` 转交；
主线程按短超时取，取不到就回头查取消信号。

## 17.2 `_stream_request`（2046–2075）——图片被拒时去图重发

```python
    def _stream_request(self, messages, tools, extra_body=None):    # 2046–2048
        """发起一次流式请求；**图片被服务端拒**时去掉图片重发一次。…"""
        try:                                                        # 2056
            return self.llm.chat(messages, tools=tools, stream=True, extra_body=extra_body)  # 2057–2058
        except Exception as error:                                  # 2059
            stripped = (self._strip_images(messages) if self._is_image_rejection(error) else None)  # 2060–2061
            if stripped is None:                                    # 2062
                raise                                               # 2063
            self._vision_ok = False                                 # 2068
            self._emit_status("该模型不支持图像输入——已跳过图片继续本轮（改用文本路）")  # 2069
            self.task.record("image_skipped", f"服务端拒绝图片…")       # 2071–2074
            return self.llm.chat(stripped, tools=tools, stream=True)  # 2075
```

**图片被拒兜底**（2050–2054）：图片是每步重建注入的，只要轮里有一张服务端不收的图，这一轮之后的每次请求
都会 400——一次截图就能把整轮永久锁死。**一次被拒就记成能力事实**（`_vision_ok = False`），此后装配不再
注入图片。

## 17.3 `_stream_call`（2077–2266）——流式补全核心

```python
    def _stream_call(self, messages, tools=None, purpose="working", extra_body=None, ...):  # 2077–2086
        """发一次流式补全，聚合分片，返回 (内容, 工具调用列表, usage)。…"""
        if purpose == "working":                                    # 2094
            self.last_stats["llm_calls"] += 1                       # 2095
        delay = 15.0                                                # 2106
        retries = 0                                                 # 2107
        waited = 0.0                                                # 2108
        for _throttle_try in range(4):                              # 2109
            attempt_start = time.monotonic()                        # 2110
            try:                                                    # 2111
                stream = self._await_cancellable(lambda: self._stream_request(messages, tools, extra_body))  # 2114–2116
                break                                               # 2133
            except Exception as _error:                             # 2134
                if _throttle_try >= 3 or not _is_throttle_error(_error):  # 2135
                    raise                                           # 2136
                self._emit_status(f"端点限流…{int(delay)}s 后自动重试")   # 2137–2139
                time.sleep(delay)                                   # 2140
                waited += delay                                     # 2141
                retries += 1                                        # 2142
                delay *= 2                                          # 2143
        content_parts: list[str] = []                               # 2144
        thinking_parts: list[str] = []                              # 2145
        self._last_thinking = ""                                    # 2146
        tool_calls_acc: dict[int, dict] = {}                        # 2147
        chunk_iter = self._cancellable_chunks(stream)               # 2151
        while True:                                                 # 2152
            try:                                                    # 2153
                chunk = next(chunk_iter)                            # 2154
            except StopIteration:                                   # 2155
                break                                               # 2156
            except KeyboardInterrupt:                               # 2157
                raise                       # 用户 ⏹：轮保持开放       # 2158
            except _llm_APIError as error:                          # 2159
                self._last_finish_reason = "stream_error"           # 2165
                raise LLMStreamError(str(error)) from error         # 2166
            if getattr(chunk, "usage", None):                       # 2167
                usage = chunk.usage                                 # 2168
            delta = choice.delta                                    # 2174
            thinking = reasoning_of(delta)                          # 2180
            if thinking:                                            # 2181
                thinking_parts.append(thinking)                     # 2183
                if on_thinking:                                     # 2184
                    on_thinking(thinking)                           # 2185
            if delta.content:                                       # 2187
                content_parts.append(sanitize_surrogates(delta.content))  # 2188–2189
                if on_answer_delta:                                 # 2190
                    on_answer_delta(text)                           # 2191
            for fragment in delta.tool_calls or []:                 # 2193
                index = fragment.index or 0                         # 2194
                if index not in tool_calls_acc:                     # 2195
                    tool_calls_acc[index] = {"id": "", "name": "", "arguments": ""}  # 2196
                acc = tool_calls_acc[index]                         # 2197
                if fragment.id:                                     # 2198
                    acc["id"] = fragment.id                         # 2199
                if fragment.function and fragment.function.name:    # 2200
                    acc["name"] = fragment.function.name            # 2201
                    if on_progress:                                 # 2204
                        on_progress(f"正在{_action_word(acc['name'])}…")  # 2205
                if fragment.function and fragment.function.arguments:  # 2206
                    acc["arguments"] += fragment.function.arguments  # 2207
            if first_token_at is None and (thinking or delta.content or (delta.tool_calls or [])):  # 2209–2211
                first_token_at = time.monotonic()                   # 2214
        elapsed = time.monotonic() - attempt_start                  # 2216
        ttft = (first_token_at - attempt_start) if has_first else 0.0  # 2223
        self._last_finish_reason = finish_reason                    # 2224
        self._last_thinking = "".join(thinking_parts)               # 2225
        if usage is not None:                                       # 2226
            self._accumulate_usage(usage, purpose)                  # 2227
            if self.task is not None:                               # 2232
                self.task.record("llm_call", f"[{purpose}] prompt=… cached=… ttft=… dur=…")  # 2242–2249
        if purpose in _MAINTENANCE_PURPOSES:                        # 2250
            with self._maint_lock:                                  # 2253
                self._maint_usage[purpose]["seconds"] += elapsed + waited  # 2254
        else:                                                       # 2255
            self.last_stats["seconds"] += elapsed + waited          # 2258
            if has_first:                                           # 2259
                self.last_stats["ttft_seconds"] += ttft             # 2260
                self.last_stats["ttft_max"] = max(..., ttft)        # 2261
        ordered = [tool_calls_acc[i] for i in sorted(tool_calls_acc)]  # 2265
        return "".join(content_parts), ordered, usage               # 2266
```

**流式补全核心**（返回 `(内容, 工具调用列表, usage)`）：
- **限流退避重试**（2096–2143）：15s/30s/60s 退避（连接期错误无副作用）；**计时按尝试**（`attempt_start`
  在每次尝试内部，退避 sleep 不计进 TTFT）。
- **extra_body 降级**（2119–2132）：部分端点不支持关闭思考的 thinking 开关 → 降级重发（提示一次/会话）。
- **分片聚合**（2152–2214）：思考/正文/工具调用分段聚合（`tool_calls_acc` 按 index 拼）。
- **TTFT**（2209–2214）：prefill + 排队时间（基座的延迟面孔），与总耗时分开记。
- **逐调用用量落账**（2228–2249）：每次调用自带 prompt/cached/miss/ttft 对账数据。

---

# §18 用量记账（2268–2426）

## 18.1 `drain_maintenance_usage`（2268–2279）

```python
    def drain_maintenance_usage(self) -> dict:                      # 2268
        """取走并清零维护账本（整理/压缩的累计用量），线程安全。…"""
        with self._maint_lock:                                      # 2273
            snapshot = {k: dict(v) for k, v in self._maint_usage.items()}  # 2274
            for v in self._maint_usage.values():                    # 2275
                for key in v:                                       # 2276
                    v[key] = 0                                      # 2277
        self.last_maint = snapshot                                  # 2278
        return snapshot                                             # 2279
```

**取走并清零维护账本**：快照交给调用方记账，同时存入 `last_maint` 供展示层。

## 18.2 `_usage_record_and_drain`（2281–2336）——轮成本落账

```python
    def _usage_record_and_drain(self, closed: bool) -> None:        # 2281
        """把本轮成本写入任务历史并清空维护账本。…"""
        maint = self.drain_maintenance_usage()                      # 2289
        stats = self.last_stats                                     # 2290
        prev = self._stats_drained or {}                            # 2296
        prompt = grew("prompt_tokens")                              # 2306
        cached = grew("cached_tokens")                              # 2307
        ...
        self.task.record("usage", f"[{self.context_mode}] round={…} steps={…} …")  # 2320–2334
        self._stats_drained = copy.deepcopy(stats)                  # 2336
```

**轮成本落账**：**落账写"增量"**（2291–2295）——`last_stats` 是轮内累计（不许清零），同一轮可能落多次账
（中断一次、续跑收尾再一次），减去上次落账时的快照，行与行不重叠。

## 18.3 `_usage_round_seq` / `_by_agent_segment`（2338–2380）

```python
    def _usage_round_seq(self) -> int:                              # 2338
        """本条落账行属于哪一轮（**写进行里**，消费方按号归属）。…"""
        seq = (self.current_round or {}).get("seq")                 # 2349
        if seq:                                                     # 2350
            return int(seq)                                         # 2351
        return int(self.turn_count or 0)                            # 2352

    def _by_agent_segment(self, prev: Optional[dict] = None) -> str:  # 2354
        """落账行尾的**按调用方分账**段（零 LLM；这一段谁都没花就不加尾巴）。…"""
        buckets = (self.last_stats or {}).get("by_agent") or {}     # 2364
        prev_by = (prev.get("by_agent") if isinstance(prev, dict) else None) or {}  # 2367
        keys = ("steps", "prompt", "cached", "miss", "completion")  # 2368
        parts: list[str] = []                                       # 2369
        for name, b in buckets.items():                             # 2370
            p = prev_by.get(name) or {}                             # 2371
            d = {k: int(b.get(k, 0) or 0) - int(p.get(k, 0) or 0) for k in keys}  # 2372
            if not any(d.values()):                                 # 2373
                continue                 # 这一段它没花钱：不写空段    # 2374
            parts.append(f"[{name} steps=… prompt=… …]")             # 2375–2379
        return (" by=" + " ".join(parts)) if parts else ""          # 2380
```

- `_usage_round_seq`：轮号**写进行里**（消费方按号归属，不靠事后推断——旧检查点轮的 `steps_used` 与实际
  步数不符会让整条链错位一格）。
- `_by_agent_segment`：按调用方分账段（`by=[Main steps=12 prompt=…] [A …]`）。**`prev` 是整份 stats
  快照**，分账要从它的 `by_agent` 里取（2365–2367 注释：直接 `prev.get(name)` 拿到 None，于是每行都写
  全量、行与行重复计）。

## 18.4 `_accumulate_usage`（2382–2426）

```python
    def _accumulate_usage(self, usage, purpose: str) -> None:       # 2382
        """把一次调用的 usage 记进账本。…"""
        details = getattr(usage, "completion_tokens_details", None)  # 2389
        reasoning_tokens = getattr(details, "reasoning_tokens", None)  # 2390
        cached, _miss = cached_tokens_of(usage)                     # 2391
        if purpose in _MAINTENANCE_PURPOSES:                        # 2393
            with self._maint_lock:                                  # 2394
                bucket = self._maint_usage[purpose]                 # 2395
                bucket["prompt"] += usage.prompt_tokens or 0        # 2396
                ...
            return                                                  # 2399
        self.last_stats["prompt_tokens"] += usage.prompt_tokens or 0  # 2401
        ...
        bucket = self.last_stats["by_agent"].setdefault(self._active_view(), {...})  # 2418–2421
        bucket["calls"] += 1                                        # 2422
        ...
```

**一次调用的 usage 记账**：维护类（organization/compaction/split/note）记入独立维护账本（跨轮边界）；
working 记入本轮 `last_stats`。**按调用方分账**（2417–2426）：谁在花记谁，消费发生时即记。

---

# §19 【附录 A】字段速查

## 19.1 `_EnvSetting` 环境参数（§3，显式传才冻结）

| 字段 | 行 | 含义 |
|---|---|---|
| `max_turns` | 160 | 每段步数上限 |
| `context_limit` | 161 | 模型窗口 |
| `_org_watermark` | 162 | 整理水位 |
| `_org_grace` | 163 | 宽限轮数 |
| `_org_cooldown` | 164 | 冷却轮数 |
| `_org_maint_timeout` | 165 | 维护超时 |
| `_note_timeout` | 166 | 结算超时 |
| `_note_batch_max` | 167 | 单批轮数上限 |
| `_fold_keep` | 168 | 折叠保留轮数 |

## 19.2 `__init__` 实例字段（§4）

| 字段 | 行 | 含义 |
|---|---|---|
| `self.llm` | 190 | 模型客户端 |
| `self._vision_ok` | 199 | 视觉能力记忆 |
| `self.on_event` | 209 | 事件级直播回调 |
| `self.task` | 210 | 持久任务 |
| `self._org_inflight` | 238 | 入队/整理中的轮 seq |
| `self._pending_route` | 243 | 转交待办落点 |
| `self._view_lock` | 248 | 视图/开轮互斥锁 |
| `self._maint_deferred` | 257 | 维护推迟标记 |
| `self._org_generation` | 263 | 整理代次 |
| `self.tools` | 275 | 工具方法表 |
| `self._round_schemas` | 282 | 本轮冻结 tools |
| `self.rounds` | 289 | 轮列表 |
| `self.current_round` | 303 | 当前轮（None=没在跑） |
| `self.messages` | 304 | 当前轮协议消息 |
| `self._org_queue` | 308 | 异步维护队列 |
| `self._maint_usage` | 313 | 维护账本 |
| `self.last_context_estimate` | 322 | 最近装配体量（水位） |
| `self.cancel_check` | 330 | ⏹ 取消闭包 |
| `self._tools_running` | 332 | 工具批次执行中 |
| `self.last_stats` | 339 | 本轮记账 |
| `self._stats_drained` | 342 | 落账增量基线 |

---

# §20 【附录 B】函数索引

| 函数 | 定义处 | 摊开节 | 一句话 |
|---|---|---|---|
| `_is_throttle_error` | 69 | §2.1 | 限流识别 |
| `_signature_hint` | 80 | §2.2 | TypeError 签名提示 |
| `_same_kind_of_arg` | 108 | §2.3 | 参数强同类 |
| `_EnvSetting` | 129 | §3 | 环境描述符 |
| `_CoreMixin.__init__` | 170 | §4 | 构造 |
| `_bind_globals` | 372 | §5.1 | 全局绑定 |
| `_fresh_stats` | 387 | §5.2 | 记账结构 |
| `register` | 417 | §5.3 | 工具注册 |
| `_has_sub_agents` | 432 | §5.4 | 分域落地没有 |
| `_stage_schemas` | 441 | §5.4 | 本轮 tools（冻结） |
| `_compute_stage_schemas` | 452 | §5.4 | 按阶段 tools |
| `_open_or_reuse_round` | 469 | §6.1 | 开/续轮 |
| `_open_or_reuse_round_locked` | 485 | §6.2 | 开/续轮实体 |
| `_view_file_hints` | 524 | §7.1 | 文件命中判据 |
| `_rule_view` | 543 | §7.2 | 规则建议 |
| `_route_view` | 567 | §7.3 | 起手视图 |
| `_sticky_view_before` | 614 | §7.4 | 粘滞判据 |
| `_settle_and_route` | 634 | §7.5 | 补判+判本轮 |
| `_settle_views` | 646 | §7.5 | 渐近归属 |
| `_file_guard_object` | 693 | §8.1 | 权限守卫对象 |
| `_rel_path` | 706 | §8.1 | 路径归一 |
| `_file_permission` | 718 | §8.2 | 工具层硬权限 |
| `_claim_new_file` | 779 | §8.3 | 新文件归属 |
| `_guess_file_note` | 820 | §8.3 | 占位描述 |
| `_inject_file_map_if_changed` | 843 | §9.1 | 文件地图（已停用） |
| `_relay_to_next_participant` | 869 | §9.2 | 会合交棒 |
| `_registry_entry_for` | 905 | §9.3 | 注册表查找 |
| `_agent_window` | 917 | §10.1 | 上下文窗口 |
| `_refresh_view_observations` | 923 | §10.1 | 观测重算 |
| `_touch_view_context` | 978 | §10.2 | 记观测 |
| `_prev_landing` | 1005 | §10.3 | 上一轮落点 |
| `_route_hint_lines` | 1026 | §10.3 | 路由依据 |
| `_apply_pending_route` | 1057 | §10.4 | 转交落地 |
| `_record_event` | 1108 | §11.1 | 事件登记 |
| `_live_event` | 1142 | §11.2 | 直播副本 |
| `_maint_snapshot` | 1169 | §11.3 | 维护快照 |
| `_emit_status` | 1201 | §12.1 | 后台状态投递 |
| `drain_status` | 1205 | §12.1 | 取后台状态 |
| `_rebase_if_stale` | 1212 | §12.2 | 并集合并 |
| `_persist_rounds` | 1300 | §12.3 | 落盘入口 |
| `close_round` | 1311 | §12.4 | **轮闭合十步链** |
| `finalize_round` | 1385 | §13.1 | 异常收尾 |
| `run` | 1405 | §13.2 | 处理用户输入 |
| `_deliver_user_input` | 1439 | §13.3 | 用户插话投递 |
| `resume` | 1483 | §13.4 | 续跑 |
| `_start_step_segment` | 1504 | §14.1 | 步数分段 |
| `_work_loop` | 1521 | §14.2 | **工具主循环** |
| `label_blocks` | 1683 | §15.1 | 块标注（遗产） |
| `_invoke_tool` | 1733 | §15.2 | 工具调用核心 |
| `_image_view_count` | 1791 | §15.3 | 看图计数 |
| `_count_image_view` | 1795 | §15.3 | 看图预算 |
| `_execute` | 1821 | §16.1 | 单工具执行 |
| `_observe_tool_effect` | 1833 | §16.1 | 观察快照 |
| `_finish_tool_result` | 1876 | §16.2 | 工具结果收尾 |
| `_run_tool_batch` | 1901 | §16.3 | 批次执行 |
| `_run_tool_batch_inner` | 1913 | §16.3 | 批次实体 |
| `_is_image_rejection` | 1928 | §16.4 | 图片拒绝识别 |
| `_strip_images` | 1941 | §16.4 | 去图重发 |
| `_cancel_requested` | 1966 | §16.5 | 取消检查 |
| `_await_cancellable` | 1973 | §16.5 | 可取消阻塞调用 |
| `_cancellable_chunks` | 2007 | §17.1 | 可取消流分片 |
| `_stream_request` | 2046 | §17.2 | 流式请求（去图兜底） |
| `_stream_call` | 2077 | §17.3 | **流式补全核心** |
| `drain_maintenance_usage` | 2268 | §18.1 | 取维护账本 |
| `_usage_record_and_drain` | 2281 | §18.2 | 轮成本落账 |
| `_usage_round_seq` | 2338 | §18.3 | 轮号写进行里 |
| `_by_agent_segment` | 2354 | §18.3 | 按调用方分账 |
| `_accumulate_usage` | 2382 | §18.4 | 单次 usage 记账 |
