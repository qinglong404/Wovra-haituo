# `src/wovra/split_lifecycle.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 🟢 浅读级：接口 + 关键行为，不逐行
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：分域生命周期

## 目录

| 函数 | 行号 | 签名 | 一句话 |
|---|---|---|---|
| `_existing_by_name` | 40 | `_existing_by_name(registry)` |  |
| `plan` | 48 | `plan(domains, registry, watermarks, b_before, c_split)` | 给每个域定一个生命周期动作。 |
| `apply_status` | 94 | `apply_status(registry, actions)` | 把动作里的 status 落到注册表条目上（原地），返回被改动的 id 列表。 |
| `summary_lines` | 119 | `summary_lines(actions, limit)` | 人/账本视图用的结论行（不 dump 细节）。 |
| `split_action_count` | 141 | `split_action_count(items, action)` |  |

## 逐函数解读

### `_existing_by_name(registry)`（40）

（无 docstring）

### `plan(domains, registry, watermarks, b_before, c_split)`（48）

给每个域定一个生命周期动作。

### `apply_status(registry, actions)`（94）

把动作里的 status 落到注册表条目上（原地），返回被改动的 id 列表。

### `summary_lines(actions, limit)`（119）

人/账本视图用的结论行（不 dump 细节）。

### `split_action_count(items, action)`（141）

（无 docstring）

---

> 本文档由自动提取生成（函数签名 + 首行 docstring + 行号）。详细语义以源码注释为准。