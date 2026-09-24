# `src/wovra/blocks/common.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 🟢 浅读级：接口 + 关键行为，不逐行
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：共用底座（事件/消息形状、块常量）

> **V4 状态**：块结构在 V4 下已**边缘化**——不再喂给模型（V4 用每轮一段话）。它仍用于：
> ①文件生命周期账本（`segment_round_by_file` 给 `FileLedger`）；②`expand_history` 的块回放；
> ③执行者索引/归属（`views`）。读它主要为理解历史会话数据里的 `blocks` 字段。

## 目录

| 函数 | 行号 | 签名 | 一句话 |
|---|---|---|---|
| `tag_command` | 45 | `tag_command(command)` | shell 命令 → 六类标签（零 LLM）。 |
| `_call_info` | 57 | `_call_info(call)` | tool_call → (工具名, 参数 dict)；参数解析失败按空参处理。 |
| `_remember` | 68 | `_remember(block, key, value)` | 去重保序地记录一个值（文件路径 / 命令标签）。 |
| `_head` | 73 | `_head(text, limit)` |  |

## 逐函数解读

### `tag_command(command)`（45）

shell 命令 → 六类标签（零 LLM）。

### `_call_info(call)`（57）

tool_call → (工具名, 参数 dict)；参数解析失败按空参处理。

### `_remember(block, key, value)`（68）

去重保序地记录一个值（文件路径 / 命令标签）。

### `_head(text, limit)`（73）

（无 docstring）

---

> 本文档由自动提取生成（函数签名 + 首行 docstring + 行号）。详细语义以源码注释为准。