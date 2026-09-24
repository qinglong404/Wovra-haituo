# `src/wovra/tools/limits.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 🟢 浅读级：接口 + 关键行为，不逐行
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：输出上限 + 超限落盘（output/spill/）

## 目录

| 函数 | 行号 | 签名 | 一句话 |
|---|---|---|---|
| `preview_chars` | 38 | `preview_chars()` | 超限时内联的预览字符数。`WOVRA_PREVIEW_CHARS` 可调；非法值退回默认。 |
| `output_limit` | 51 | `output_limit()` | 工具返回值的字符上限。`WOVRA_OUTPUT_LIMIT` 可调；非法值退回默认。 |
| `list_limit` | 64 | `list_limit(default)` | 列表型工具（搜索命中、glob 结果）的条数上限。 |
| `_spill_dir` | 81 | `_spill_dir()` |  |
| `spill` | 89 | `spill(text, name)` | 把完整内容落盘，返回相对工作区的路径；失败返回 None（不影响主流程）。 |
| `clip` | 108 | `clip(text, name, limit, source)` | 超限时只内联开头预览 + 体量 + 取回方式；未超限原样返回。 |
| `_overflow_note` | 128 | `_overflow_note(text, preview_n, saved, source)` | 超限提示：先说原文有多大，再说去哪取/怎么定位，最后给省事的替代做法。 |

## 逐函数解读

### `preview_chars()`（38）

超限时内联的预览字符数。`WOVRA_PREVIEW_CHARS` 可调；非法值退回默认。

### `output_limit()`（51）

工具返回值的字符上限。`WOVRA_OUTPUT_LIMIT` 可调；非法值退回默认。

### `list_limit(default)`（64）

列表型工具（搜索命中、glob 结果）的条数上限。

### `_spill_dir()`（81）

（无 docstring）

### `spill(text, name)`（89）

把完整内容落盘，返回相对工作区的路径；失败返回 None（不影响主流程）。

### `clip(text, name, limit, source)`（108）

超限时只内联开头预览 + 体量 + 取回方式；未超限原样返回。

### `_overflow_note(text, preview_n, saved, source)`（128）

超限提示：先说原文有多大，再说去哪取/怎么定位，最后给省事的替代做法。

---

> 本文档由自动提取生成（函数签名 + 首行 docstring + 行号）。详细语义以源码注释为准。