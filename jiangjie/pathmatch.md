# `src/wovra/pathmatch.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 🟢 浅读级：接口 + 关键行为，不逐行
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：路径鲁棒匹配

## 目录

| 函数 | 行号 | 签名 | 一句话 |
|---|---|---|---|
| `norm` | 25 | `norm(path)` | 路径归一：反斜杠统一、折叠斜杠、**消解 `.` 与 `..`**、去尾部斜杠、去空白。 |
| `basename` | 63 | `basename(path)` |  |
| `dirname` | 67 | `dirname(path)` |  |
| `_file_like` | 72 | `_file_like(path)` | 像"文件"的条目才参与模糊（末段带扩展名）；目录前缀不参与。 |
| `_tail_hit` | 77 | `_tail_hit(query, candidate)` | 一方是另一方的尾巴，且尾巴从路径分隔符开始。 |
| `matches` | 85 | `matches(query, candidates)` | query（Runtime 侧的真路径）是否被 candidates（模型抄的路径们）命中。 |
| `under` | 113 | `under(path, prefix)` | path 是否在目录 prefix 下（含相等）。 |
| `entry_matches` | 128 | `entry_matches(path, entry)` | 单个"条目"（可能是文件，也可能是旧形态的目录前缀）是否认领 path。 |

## 逐函数解读

### `norm(path)`（25）

路径归一：反斜杠统一、折叠斜杠、**消解 `.` 与 `..`**、去尾部斜杠、去空白。

### `basename(path)`（63）

（无 docstring）

### `dirname(path)`（67）

（无 docstring）

### `_file_like(path)`（72）

像"文件"的条目才参与模糊（末段带扩展名）；目录前缀不参与。

### `_tail_hit(query, candidate)`（77）

一方是另一方的尾巴，且尾巴从路径分隔符开始。

### `matches(query, candidates)`（85）

query（Runtime 侧的真路径）是否被 candidates（模型抄的路径们）命中。

### `under(path, prefix)`（113）

path 是否在目录 prefix 下（含相等）。

### `entry_matches(path, entry)`（128）

单个"条目"（可能是文件，也可能是旧形态的目录前缀）是否认领 path。

---

> 本文档由自动提取生成（函数签名 + 首行 docstring + 行号）。详细语义以源码注释为准。