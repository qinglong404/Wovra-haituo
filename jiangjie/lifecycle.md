# `src/wovra/lifecycle.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 🟢 浅读级：接口 + 关键行为，不逐行
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：文件生命周期账本（FileLedger）

## 目录

| 函数 | 行号 | 签名 | 一句话 |
|---|---|---|---|
| `op_failed` | 54 | `op_failed(content)` | 读/删操作的返回文本是否表示"没真发生"（失败）。 |
| `_call_info` | 70 | `_call_info(call)` | tool_call → (工具名, 参数 dict)；参数解析失败按空参处理。 |
| `_empty_entry` | 84 | `_empty_entry(path, event_id)` |  |
| `__init__` | 103 | `__init__(self, entries)` |  |
| `update` | 108 | `update(self, round_, blocks)` | 扫一轮事件，登记文件交互；返回本轮触及的文件路径列表。 |
| `_apply` | 163 | `_apply(self, path, op, event_id)` |  |
| `sync_disk` | 178 | `sync_disk(self, exists)` | 磁盘对账：写了但磁盘上已不存在的文件翻 dead（rm 没走 |
| `state_of` | 195 | `state_of(self, path)` |  |
| `live_files` | 199 | `live_files(self)` | 当前 LIVE 文件（按首次出现顺序）——分域子 agent 数量上限的输入。 |
| `live_count` | 203 | `live_count(self)` |  |
| `entries` | 206 | `entries(self)` |  |
| `to_dict` | 209 | `to_dict(self)` |  |

## 逐函数解读

### `op_failed(content)`（54）

读/删操作的返回文本是否表示"没真发生"（失败）。

### `_call_info(call)`（70）

tool_call → (工具名, 参数 dict)；参数解析失败按空参处理。

### `_empty_entry(path, event_id)`（84）

（无 docstring）

### `__init__(self, entries)`（103）

（无 docstring）

### `update(self, round_, blocks)`（108）

扫一轮事件，登记文件交互；返回本轮触及的文件路径列表。

### `_apply(self, path, op, event_id)`（163）

（无 docstring）

### `sync_disk(self, exists)`（178）

磁盘对账：写了但磁盘上已不存在的文件翻 dead（rm 没走

### `state_of(self, path)`（195）

（无 docstring）

### `live_files(self)`（199）

当前 LIVE 文件（按首次出现顺序）——分域子 agent 数量上限的输入。

### `live_count(self)`（203）

（无 docstring）

### `entries(self)`（206）

（无 docstring）

### `to_dict(self)`（209）

（无 docstring）

---

> 本文档由自动提取生成（函数签名 + 首行 docstring + 行号）。详细语义以源码注释为准。