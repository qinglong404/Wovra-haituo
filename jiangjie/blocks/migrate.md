# `src/wovra/blocks/migrate.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 🟢 浅读级：接口 + 关键行为，不逐行
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：v1 粗分块 → v3 按文件聚合的加载期迁移

> **V4 状态**：块结构在 V4 下已**边缘化**——不再喂给模型（V4 用每轮一段话）。它仍用于：
> ①文件生命周期账本（`segment_round_by_file` 给 `FileLedger`）；②`expand_history` 的块回放；
> ③执行者索引/归属（`views`）。读它主要为理解历史会话数据里的 `blocks` 字段。

## 目录

| 函数 | 行号 | 签名 | 一句话 |
|---|---|---|---|
| `is_v3` | 26 | `is_v3(block)` | 块是否为 v3 结构（v3 块恒带 `events` 键；v1 块只有连续区间）。 |
| `needs_migration` | 31 | `needs_migration(round_)` | 该轮的落盘块是否需要迁移（有块、且存在非 v3 块）。 |
| `migrate_round` | 39 | `migrate_round(round_)` | 就地迁移一轮；返回是否发生改动。 |
| `migrate_rounds` | 47 | `migrate_rounds(rounds)` | 批量迁移；返回 (改动轮数, [(seq, 旧块类, 新块类), ...])。 |

## 逐函数解读

### `is_v3(block)`（26）

块是否为 v3 结构（v3 块恒带 `events` 键；v1 块只有连续区间）。

### `needs_migration(round_)`（31）

该轮的落盘块是否需要迁移（有块、且存在非 v3 块）。

### `migrate_round(round_)`（39）

就地迁移一轮；返回是否发生改动。

### `migrate_rounds(rounds)`（47）

批量迁移；返回 (改动轮数, [(seq, 旧块类, 新块类), ...])。

---

> 本文档由自动提取生成（函数签名 + 首行 docstring + 行号）。详细语义以源码注释为准。