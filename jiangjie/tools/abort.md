# `src/wovra/tools/abort.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 🟢 浅读级：接口 + 关键行为，不逐行
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：协作式中断

## 目录

| 函数 | 行号 | 签名 | 一句话 |
|---|---|---|---|
| `bind_abort` | 24 | `bind_abort(check)` | 给**当前线程**绑一个检查函数（`callable() -> bool`）。 |
| `unbind_abort` | 29 | `unbind_abort()` |  |
| `abort_requested` | 33 | `abort_requested()` | 当前这一步是否已被要求停止（没绑检查函数时恒为 False）。 |
| `abort_scope` | 45 | `abort_scope(check)` | 在 `with` 块内生效；出栈还原（嵌套时还原到外层的检查函数）。 |

## 逐函数解读

### `bind_abort(check)`（24）

给**当前线程**绑一个检查函数（`callable() -> bool`）。

### `unbind_abort()`（29）

（无 docstring）

### `abort_requested()`（33）

当前这一步是否已被要求停止（没绑检查函数时恒为 False）。

### `abort_scope(check)`（45）

在 `with` 块内生效；出栈还原（嵌套时还原到外层的检查函数）。

---

> 本文档由自动提取生成（函数签名 + 首行 docstring + 行号）。详细语义以源码注释为准。