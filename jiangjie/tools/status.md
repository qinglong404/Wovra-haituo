# `src/wovra/tools/status.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 🟢 浅读级：接口 + 关键行为，不逐行
> **行号基准**：当前工作区版本（git f6cab03，2026-09-15）；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：工具结果成败判定的唯一权威

## 目录

| 函数 | 行号 | 签名 | 一句话 |
|---|---|---|---|
| `first_line` | 155 | `first_line(content)` | 结果文本的首行（剥掉 task 内部记录用的 `工具名 -> ` 包装）。 |
| `classify` | 162 | `classify(content)` | 工具结果 → `ok` / `error` / `deny`（见模块 docstring 的三条规则）。 |
| `failed` | 177 | `failed(content)` | 是否"没成"（error 与 deny 的并集）。 |
| `denied` | 182 | `denied(content)` |  |
| `label` | 186 | `label(content_or_status)` | 给人看的一字状态（'成功' / '失败' / '拒绝'）。 |

## 逐函数解读

### `first_line(content)`（155）

结果文本的首行（剥掉 task 内部记录用的 `工具名 -> ` 包装）。

### `classify(content)`（162）

工具结果 → `ok` / `error` / `deny`（见模块 docstring 的三条规则）。

### `failed(content)`（177）

是否"没成"（error 与 deny 的并集）。

### `denied(content)`（182）

（无 docstring）

### `label(content_or_status)`（186）

给人看的一字状态（'成功' / '失败' / '拒绝'）。

---

> 本文档由自动提取生成（函数签名 + 首行 docstring + 行号）。详细语义以源码注释为准。