# `src/wovra/cli/prompt.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 🟢 浅读级：接口 + 关键行为，不逐行
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：系统提示词组装、Agent 构造（_build_agent）

## 目录

| 函数 | 行号 | 签名 | 一句话 |
|---|---|---|---|
| `_system_prompt` | 36 | `_system_prompt(mode, stage)` | 系统提示词。`stage="pre"` ＝ **还没分域**（注册表里只有 Main）——按用户口径， |
| `_workspace_instructions` | 232 | `_workspace_instructions()` | 工作区指令包（zcode-borrowings.md 1.3）：读 AGENTS.md 追加进系统提示词。 |
| `_build_agent` | 259 | `_build_agent(task, mode, async_organization)` | 为任务构造一个带默认工具集的 Agent（展示回调在 _run_turn 注入）。 |

## 逐函数解读

### `_system_prompt(mode, stage)`（36）

系统提示词。`stage="pre"` ＝ **还没分域**（注册表里只有 Main）——按用户口径，

### `_workspace_instructions()`（232）

工作区指令包（zcode-borrowings.md 1.3）：读 AGENTS.md 追加进系统提示词。

### `_build_agent(task, mode, async_organization)`（259）

为任务构造一个带默认工具集的 Agent（展示回调在 _run_turn 注入）。

---

> 本文档由自动提取生成（函数签名 + 首行 docstring + 行号）。详细语义以源码注释为准。

---

## 关键函数详解

### `_build_agent`（259）——Agent 构造入口

```python
def _build_agent(task: Task, mode: str = MODE_MANAGED, async_organization: bool = False) -> Agent:  # 259
```

**这是"每轮新建一个 agent"的实现点**（serve 每轮调它，CLI run/chat 也调它）：

1. **绑定工作区**：仅当 `Path(task.workspace).is_dir()` 才 `safety.bind_workspace(task.workspace)`（289–290）——
   目录不可用则不绑 + 审计留痕 + 记 `_workspace_bind_failed`（291–300），serve 开工前据此拒绝开工
   （serve.py 514–518，2026-09-18 用户报障：宁可越界报错也不落启动目录）；
   （`Task.load` 不再改进程级工作区，见 `task.md` §10.2 末尾『最后一件重要的事（873–878）』）；
2. **构造 Agent**：`Agent(system_prompt=_system_prompt(...), tools=[...], task=task,
   context_mode=mode, async_organization=...)`（301–345）——`Agent.__init__` 形参
   （core.py 170–187）没有 `mode`；会话的 provider/model/reasoning 在 `Agent.__init__` 里
   构造 `LLM(provider_id=..., model=..., reasoning=...)` 时选定（core.py 190–194，
   `llm.set_session` 生产路径无调用，仅测试用）；
3. **系统提示词**：`_system_prompt(mode, stage)` 组装（人设 + 工具说明 + 分域前/后口径）。

**`_system_prompt`（36）**——系统提示词主体：
- 人设（你是谁/工具清单）；
- **分域前**：只广告通用工具（无身份类）；**分域后**：+ 身份卡/职责表/路由纪律
  （`stage` 参数：`"pre"`/`"post"`）；
- **运行时信封声明**：`<runtime-reminder>` 是运行时在说话，不是用户。

**`_workspace_instructions`（232）**——工作区纪律（只改工作区内、越界要授权、tasks/ 只读等）。
