# `src/wovra/blocks/labels.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 🟢 浅读级：接口 + 关键行为，不逐行
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：生命周期标签 → 标签行

> **V4 状态**：块结构在 V4 下已**边缘化**——不再喂给模型（V4 用每轮一段话）。它仍用于：
> ①文件生命周期账本（`segment_round_by_file` 给 `FileLedger`）；②`expand_history` 的块回放；
> ③执行者索引/归属（`views`）。读它主要为理解历史会话数据里的 `blocks` 字段。

## 目录

| 函数 | 行号 | 签名 | 一句话 |
|---|---|---|---|
| `lifecycle_tags` | 8 | `lifecycle_tags(b, versions_before)` | 文件块的生命周期标签（可多标签，按定义拼接）： |
| `state_label` | 43 | `state_label(ledger_state)` | 文件状态显示：live→LIVE / dead→DEAD / read_only→LIVE（存在即可用）。 |
| `label_line` | 48 | `label_line(b, versions_before, state, round_has_tools)` | 块标签行（只打标签，不写内容）。 |
| `round_has_tool_calls` | 72 | `round_has_tool_calls(r)` | 本轮是否有工具类调用（run_command 非环境、调研类 list_files/ |
| `block_end_state` | 89 | `block_end_state(ledger_state, b)` | 块结束时文件状态（零 LLM，供块标签行显示）：块内删除→dead |

## 逐函数解读

### `lifecycle_tags(b, versions_before)`（8）

文件块的生命周期标签（可多标签，按定义拼接）：

### `state_label(ledger_state)`（43）

文件状态显示：live→LIVE / dead→DEAD / read_only→LIVE（存在即可用）。

### `label_line(b, versions_before, state, round_has_tools)`（48）

块标签行（只打标签，不写内容）。

### `round_has_tool_calls(r)`（72）

本轮是否有工具类调用（run_command 非环境、调研类 list_files/

### `block_end_state(ledger_state, b)`（89）

块结束时文件状态（零 LLM，供块标签行显示）：块内删除→dead

---

> 本文档由自动提取生成（函数签名 + 首行 docstring + 行号）。详细语义以源码注释为准。