# `src/wovra/economics.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 🟢 浅读级：接口 + 关键行为，不逐行
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：分域经济判据

## 目录

| 函数 | 行号 | 签名 | 一句话 |
|---|---|---|---|
| `split_benefit` | 36 | `split_benefit(b_before, b_after, n_future, c_split=PREFIX_BREAK_TOKENS)` | 机械算式 `(B − B′) × N_future − C_split`，返回可留痕的判定包。 |
| `assess` | 61 | `assess(b_before, views, *, c_split=PREFIX_BREAK_TOKENS)` | 对一批视图做经济评估：整体收益 + 逐域明细。 |
| `format_lines` | 90 | `format_lines(assessed, limit=6)` | 人/账本视图用的几行结论（不 dump 细节）。 |
| `assess_from_watermarks` | 112 | `assess_from_watermarks(b_before, watermarks=None, *, c_split=PREFIX_BREAK_TOKENS)` | 便捷入口：直接吃 `views.view_watermarks()` 的产物。 |

## 逐函数解读

### `split_benefit(b_before, b_after, n_future, c_split=PREFIX_BREAK_TOKENS)`（36）

机械算式 `(B − B′) × N_future − C_split`，返回可留痕的判定包。

### `assess(b_before, views, *, c_split=PREFIX_BREAK_TOKENS)`（61）

对一批视图做经济评估：整体收益 + 逐域明细。

### `format_lines(assessed, limit=6)`（90）

人/账本视图用的几行结论（不 dump 细节）。

### `assess_from_watermarks(b_before, watermarks=None, *, c_split=PREFIX_BREAK_TOKENS)`（112）

便捷入口：直接吃 `views.view_watermarks()` 的产物（主 agent 兜底桶除外，不参与"要不要拆出"）。

> 口径提醒：`tokens` 须与 `B` 同源（装配口径）——裸 `view_watermarks` 的 `tokens` 是材料口径，
> 直接进算式会出方向相反结论（views.py:1097-1108 注释 + worklog §44.3-3；真实调用点
> maintenance.py:3150/3167 传装配口径覆写）。

---

> 本文档由自动提取生成（函数签名 + 首行 docstring + 行号）。详细语义以源码注释为准。