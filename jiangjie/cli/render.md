# `src/wovra/cli/render.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 🟢 浅读级：接口 + 关键行为，不逐行
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：流式轮次渲染、历史回放

## 目录

| 函数 | 行号 | 签名 | 一句话 |
|---|---|---|---|
| `_replay_history` | 13 | `_replay_history(task, last_n)` | 进入 chat 时回放之前的会话记录，让"继续对话"有上下文感。 |
| `_split_call` | 53 | `_split_call(detail)` | 从 "tool_name({...})" 形式的工具调用 detail 里取工具名。 |
| `_drain_status` | 57 | `_drain_status(agent)` | 取走并打印后台整理管线投递的状态消息（主线程打印，线程安全）。 |
| `_run_turn` | 62 | `_run_turn(agent, instruction)` | 执行一轮流式对话并负责全部展示。 |
| `_break_line` | 82 | `_break_line()` |  |
| `on_thinking` | 88 | `on_thinking(text)` |  |
| `on_answer_delta` | 101 | `on_answer_delta(text)` |  |
| `_start_tool_watch` | 122 | `_start_tool_watch(name)` |  |
| `_tick` | 128 | `_tick()` |  |
| `_stop_tool_watch` | 141 | `_stop_tool_watch()` |  |
| `on_tool_call` | 146 | `on_tool_call(name, arguments)` |  |
| `on_tool_result` | 154 | `on_tool_result(name, result)` |  |
| `on_progress` | 161 | `on_progress(text)` |  |

## 逐函数解读

### `_replay_history(task, last_n)`（13）

进入 chat 时回放之前的会话记录，让"继续对话"有上下文感。

### `_split_call(detail)`（53）

从 "tool_name({...})" 形式的工具调用 detail 里取工具名。

### `_drain_status(agent)`（57）

取走并打印后台整理管线投递的状态消息（主线程打印，线程安全）。

### `_run_turn(agent, instruction)`（62）

执行一轮流式对话并负责全部展示。

### `_break_line()`（82）

（无 docstring）

### `on_thinking(text)`（88）

（无 docstring）

### `on_answer_delta(text)`（101）

（无 docstring）

### `_start_tool_watch(name)`（122）

（无 docstring）

### `_tick()`（128）

（无 docstring）

### `_stop_tool_watch()`（141）

（无 docstring）

### `on_tool_call(name, arguments)`（146）

（无 docstring）

### `on_tool_result(name, result)`（154）

（无 docstring）

### `on_progress(text)`（161）

（无 docstring）

---

> 本文档由自动提取生成（函数签名 + 首行 docstring + 行号）。详细语义以源码注释为准。