# `src/wovra/cli/session.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 🟢 浅读级：接口 + 关键行为，不逐行
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：会话锁、任务/模式解析

## 目录

| 函数 | 行号 | 签名 | 一句话 |
|---|---|---|---|
| `_session_lock_path` | 13 | `_session_lock_path(task)` |  |
| `_process_alive` | 16 | `_process_alive(pid)` | 跨平台探测进程是否存活（无法确认时保守视为存活）。 |
| `_acquire_session_lock` | 59 | `_acquire_session_lock(task)` | 会话锁：同一会话同一时刻只允许一个进程操作（V2 单写者假设的显式防护）。 |
| `_release_session_lock` | 96 | `_release_session_lock(task)` |  |
| `_all_tasks` | 102 | `_all_tasks()` | 按更新时间倒序读出所有任务（与 list 的展示顺序一致）。 |
| `_resolve_task_id` | 120 | `_resolve_task_id(ref)` | 把用户输入的编号（如 "1"）或完整任务 id 解析成任务 id。 |
| `_load_task` | 135 | `_load_task(ref)` | 加载任务；不存在时给出友好报错而不是堆栈。 |
| `_resolve_mode` | 142 | `_resolve_mode(args_mode, task)` | 模式解析：显式 --mode > 会话记录的 > 默认 managed。 |
| `_resume_command` | 153 | `_resume_command(task)` | 续用命令：baseline 会话带上 --mode，避免恢复时静默切回 managed。 |
| `_record_leftover_maintenance` | 160 | `_record_leftover_maintenance(agent, task, note)` | 收尾期完成的整理/压缩成本补记。 |
| `_child_summaries` | 175 | `_child_summaries(parent_id)` | 子任务摘要（委托给 task 模块的 find_children（src/wovra/task.py:253，模块级函数）；供 report 命令共用：wovra report / 交互内 report / serve report）。 |

## 逐函数解读

### `_session_lock_path(task)`（13）

（无 docstring）

### `_process_alive(pid)`（16）

跨平台探测进程是否存活（无法确认时保守视为存活）。

### `_acquire_session_lock(task)`（59）

会话锁：同一会话同一时刻只允许一个进程操作（V2 单写者假设的显式防护）。

### `_release_session_lock(task)`（96）

（无 docstring）

### `_all_tasks()`（102）

按更新时间倒序读出所有任务（与 list 的展示顺序一致）。

### `_resolve_task_id(ref)`（120）

把用户输入的编号（如 "1"）或完整任务 id 解析成任务 id。

### `_load_task(ref)`（135）

加载任务；不存在时给出友好报错而不是堆栈。

### `_resolve_mode(args_mode, task)`（142）

模式解析：显式 --mode > 会话记录的 > 默认 managed。

### `_resume_command(task)`（153）

续用命令：baseline 会话带上 --mode，避免恢复时静默切回 managed。

### `_record_leftover_maintenance(agent, task, note)`（160）

收尾期完成的整理/压缩成本补记。

### `_child_summaries(parent_id)`（175）

子任务摘要（委托给 task 模块的 find_children（src/wovra/task.py:253，模块级函数）；供 report 命令共用：wovra report / 交互内 report / serve report）。

---

> 本文档由自动提取生成（函数签名 + 首行 docstring + 行号）。详细语义以源码注释为准。