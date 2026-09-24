# `src/wovra/tools/permissions.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 🟢 浅读级：接口 + 关键行为，不逐行
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：按 agent 归属限制写/改/删

## 目录

| 函数 | 行号 | 签名 | 一句话 |
|---|---|---|---|
| `set_file_guard` | 33 | `set_file_guard(guard)` | 绑定文件权限守卫（None = 不设限）。 |
| `guard_scope` | 45 | `guard_scope(guard)` | 在 with 块内生效的权限守卫（`agent/core._invoke_tool` 用它）。 |
| `check` | 56 | `check(op, path)` | 查权限：None = 放行；否则返回给模型看的拒绝理由。 |
| `claim` | 71 | `claim(op, path)` | 操作成功后通知守卫（新文件归属创建者；守卫可选实现）。 |

## 逐函数解读

### `set_file_guard(guard)`（33）

绑定文件权限守卫（None = 不设限）。

### `guard_scope(guard)`（45）

在 with 块内生效的权限守卫（`agent/core._invoke_tool` 用它）。

### `check(op, path)`（56）

查权限：None = 放行；否则返回给模型看的拒绝理由。

### `claim(op, path)`（71）

操作成功后通知守卫（新文件归属创建者；守卫可选实现）。

---

> 本文档由自动提取生成（函数签名 + 首行 docstring + 行号）。详细语义以源码注释为准。