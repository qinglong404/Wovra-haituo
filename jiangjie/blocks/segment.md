# `src/wovra/blocks/segment.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 🟢 浅读级：接口 + 关键行为，不逐行
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：轮 → 块（按文件聚合，v1/v3 两种切法）

> **V4 状态**：块结构在 V4 下已**边缘化**——不再喂给模型（V4 用每轮一段话）。它仍用于：
> ①文件生命周期账本（`segment_round_by_file` 给 `FileLedger`）；②`expand_history` 的块回放；
> ③执行者索引/归属（`views`）。读它主要为理解历史会话数据里的 `blocks` 字段。

## 目录

| 函数 | 行号 | 签名 | 一句话 |
|---|---|---|---|
| `_new_block` | 13 | `_new_block(kind)` |  |
| `_finalize` | 24 | `_finalize(seq, bno, cur)` | 剥掉私有字段，落成可持久化的最小 Block 结构。 |
| `segment_round` | 39 | `segment_round(r)` | 把一个 Round 的事件流切成 Block 列表（纯函数，零 LLM）。 |
| `close` | 59 | `close()` |  |
| `_block_kind` | 127 | `_block_kind(name, args)` | tool_call → 归属块类：file / environment / tool（零 LLM）。 |
| `_op_failure` | 148 | `_op_failure(op, results)` | 读/删操作的结果失败分类：幽灵 / 越界 / None（成功或通用工具出错）。 |
| `_fblock` | 172 | `_fblock(kind, idx)` |  |
| `_finalize_fblock` | 183 | `_finalize_fblock(seq, bno, b)` | 剥私有字段，落成可持久化的 v3 块结构。 |
| `segment_round_by_file` | 206 | `segment_round_by_file(r)` | 按工作对象聚合一个 Round 的块（纯函数，零 LLM）。 |
| `new_file` | 225 | `new_file(path, idx)` |  |
| `new_env` | 233 | `new_env(idx)` |  |

## 逐函数解读

### `_new_block(kind)`（13）

（无 docstring）

### `_finalize(seq, bno, cur)`（24）

剥掉私有字段，落成可持久化的最小 Block 结构。

### `segment_round(r)`（39）

把一个 Round 的事件流切成 Block 列表（纯函数，零 LLM）。

### `close()`（59）

（无 docstring）

### `_block_kind(name, args)`（127）

tool_call → 归属块类：file / environment / tool（零 LLM）。

### `_op_failure(op, results)`（148）

读/删操作的结果失败分类：幽灵 / 越界 / None（成功或通用工具出错）。

### `_fblock(kind, idx)`（172）

（无 docstring）

### `_finalize_fblock(seq, bno, b)`（183）

剥私有字段，落成可持久化的 v3 块结构。

### `segment_round_by_file(r)`（206）

按工作对象聚合一个 Round 的块（纯函数，零 LLM）。

### `new_file(path, idx)`（225）

（无 docstring）

### `new_env(idx)`（233）

（无 docstring）

---

> 本文档由自动提取生成（函数签名 + 首行 docstring + 行号）。详细语义以源码注释为准。