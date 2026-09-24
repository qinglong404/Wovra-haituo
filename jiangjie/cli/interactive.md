# `src/wovra/cli/interactive.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 🟢 浅读级：接口 + 关键行为，不逐行
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：chat 主循环、本地命令

## 目录

| 函数 | 行号 | 签名 | 一句话 |
|---|---|---|---|
| `_flush_stdin` | 21 | `_flush_stdin()` | 清空终端输入缓冲。 |
| `_toolbar_text` | 45 | `_toolbar_text(task)` | 输入行底栏：当前阶段/工作项 + 快捷键提示。 |
| `_make_prompt_session` | 53 | `_make_prompt_session(task, input, output)` | 构造带底栏与快捷键的输入会话；非 TTY 或无 prompt_toolkit 返回 None。 |
| `_show_report` | 74 | `_show_report(event)` |  |
| `_show_todo` | 78 | `_show_todo(event)` |  |
| `_read_input` | 89 | `_read_input(session)` | 读取一行用户输入。 |
| `_local_command` | 111 | `_local_command(command, task, agent)` | 聊天输入行的本地命令（\ 或 / 前缀）：纯本地查看与操作，零模型成本。 |
| `_chat_help` | 165 | `_chat_help()` | chat 模式内的帮助。 |
| `cmd_chat` | 176 | `cmd_chat(args)` | wovra chat：交互模式，多轮对话。 |

## 逐函数解读

### `_flush_stdin()`（21）

清空终端输入缓冲。

### `_toolbar_text(task)`（45）

输入行底栏：当前阶段/工作项 + 快捷键提示。

### `_make_prompt_session(task, input, output)`（53）

构造带底栏与快捷键的输入会话；非 TTY 或无 prompt_toolkit 返回 None。

### `_show_report(event)`（74）

（无 docstring）

### `_show_todo(event)`（78）

（无 docstring）

### `_read_input(session)`（89）

读取一行用户输入。

### `_local_command(command, task, agent)`（111）

聊天输入行的本地命令（\ 或 / 前缀）：纯本地查看与操作，零模型成本。

### `_chat_help()`（165）

chat 模式内的帮助。

### `cmd_chat(args)`（176）

wovra chat：交互模式，多轮对话。

---

> 本文档由自动提取生成（函数签名 + 首行 docstring + 行号）。详细语义以源码注释为准。