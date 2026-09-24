# `src/wovra/truncate.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 🟢 浅读级：接口 + 关键行为，不逐行
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：事件索引

## 目录

| 函数 | 行号 | 签名 | 一句话 |
|---|---|---|---|
| `_head` | 30 | `_head(text, limit)` | 折叠空白后取前 limit 字符——所有 Truncated 的兜底形状。 |
| `_tool_result_status` | 38 | `_tool_result_status(content, name)` | 提取工具结果的成败状态（供 Event.status 与截断文本使用）。 |
| `_truncate_tool_result` | 46 | `_truncate_tool_result(name, content)` | 工具结果的截断规则：优先保留结果、状态、关键错误。 |
| `make_event` | 72 | `make_event(event_id, type, message, tool_name)` | Event 工厂：从协议消息生成完整的事件记录。 |
| `event_index_line` | 115 | `event_index_line(event)` | 渲染一条事件的截断索引行（带 ID，供 expand_history 定位）。 |
| `render_round_events` | 121 | `render_round_events(round_data, limit)` | 把一个 Round 的事件渲染成 Truncated 流（Organization 的输入）。 |

## 逐函数解读

### `_head(text, limit)`（30）

折叠空白后取前 limit 字符——所有 Truncated 的兜底形状。

### `_tool_result_status(content, name)`（38）

提取工具结果的成败状态（供 Event.status 与截断文本使用）。

### `_truncate_tool_result(name, content)`（46）

工具结果的截断规则：优先保留结果、状态、关键错误。

### `make_event(event_id, type, message, tool_name)`（72）

Event 工厂：从协议消息生成完整的事件记录。

### `event_index_line(event)`（115）

渲染一条事件的截断索引行（带 ID，供 expand_history 定位）。

### `render_round_events(round_data, limit)`（121）

把一个 Round 的事件渲染成 Truncated 流（Organization 的输入）。

---

> 本文档由自动提取生成（函数签名 + 首行 docstring + 行号）。详细语义以源码注释为准。