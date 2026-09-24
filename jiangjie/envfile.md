# `src/wovra/envfile.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 🟢 浅读级：接口 + 关键行为，不逐行
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：.env 原子读写

## 目录

| 函数 | 行号 | 签名 | 一句话 |
|---|---|---|---|
| `env_path` | 24 | `env_path() -> Path` | `.env` 位置：`WOVRA_ENV_FILE` 优先，否则仓库根（本文件上溯三级）。 |
| `_unquote` | 32 | `_unquote(raw: str) -> str` |  |
| `_quote` | 46 | `_quote(value: str) -> str` | 含空白/引号/`#` 的值加双引号并转义，其余原样写。 |
| `load_pairs` | 55 | `load_pairs(path: Path \| None = None) -> dict[str, str]` | 文件里当前生效的键值（同键后者覆盖前者）。文件不存在返回空表。 |
| `set_values` | 70 | `set_values(updates: dict[str, str], path: Path \| None = None) -> list[str]` | 把 `updates` 写进文件（值 `""` = 清空该键），返回真正改到的键。 |

## 逐函数解读

### `env_path() -> Path`（24）

`.env` 位置：`WOVRA_ENV_FILE` 优先，否则仓库根（本文件上溯三级）。

### `_unquote(raw: str) -> str`（32）

（无 docstring）

### `_quote(value: str) -> str`（46）

含空白/引号/`#` 的值加双引号并转义，其余原样写。

### `load_pairs(path: Path | None = None) -> dict[str, str]`（55）

文件里当前生效的键值（同键后者覆盖前者）。文件不存在返回空表。

### `set_values(updates: dict[str, str], path: Path | None = None) -> list[str]`（70）

把 `updates` 写进文件（值 `""` = 清空该键），返回真正改到的键。

---

> 本文档由自动提取生成（函数签名 + 首行 docstring + 行号）。详细语义以源码注释为准。