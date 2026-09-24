# `src/wovra/blocks/digest.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 🟢 浅读级：接口 + 关键行为，不逐行
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：块摘要/检视视图

> **V4 状态**：块结构在 V4 下已**边缘化**——不再喂给模型（V4 用每轮一段话）。它仍用于：
> ①文件生命周期账本（`segment_round_by_file` 给 `FileLedger`）；②`expand_history` 的块回放；
> ③执行者索引/归属（`views`）。读它主要为理解历史会话数据里的 `blocks` 字段。

## 目录

| 函数 | 行号 | 签名 | 一句话 |
|---|---|---|---|
| `_block_event_indices` | 18 | `_block_event_indices(r, b)` | 块内事件在轮事件流里的下标（v3 优先按 ID 取，v1 回退连续区间）。 |
| `block_digest` | 43 | `block_digest(r, b)` | 块的确定性摘要（机制二 LLM 标注的输入）：路由式信息，零 LLM。 |
| `render_round` | 91 | `render_round(r, blocks)` | 把一个 Round 的分块渲染成人读视图（检查用；不改任何数据）。 |

## 逐函数解读

### `_block_event_indices(r, b)`（18）

块内事件在轮事件流里的下标（v3 优先按 ID 取，v1 回退连续区间）。

### `block_digest(r, b)`（43）

块的确定性摘要（机制二 LLM 标注的输入）：路由式信息，零 LLM。

### `render_round(r, blocks)`（91）

把一个 Round 的分块渲染成人读视图（检查用；不改任何数据）。

---

> 本文档由自动提取生成（函数签名 + 首行 docstring + 行号）。详细语义以源码注释为准。