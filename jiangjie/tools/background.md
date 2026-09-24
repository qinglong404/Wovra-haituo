# `src/wovra/tools/background.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 工具层（🟢 浅读级：接口 + 关键行为，不逐行）
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：后台任务注册表与生命周期——启动、列举、增量查看、停止（按会话归属管理）。

## 目录（节 | 行号 | 内容）

| 节 | 行号 | 内容 |
|---|---|---|
| §1 注册表 | 17–53 | `list_background`、会话归属、日志目录 |
| §2 启动 | 56–143 | `run_background`（防护链同 run_command）+ `_launch_background` |
| §3 查看 | 146–213 | `check_background`（增量输出）+ `_exit_mismatch_note` + `_ownership_error` |
| §4 停止 | 216–247 | `stop_session_backgrounds` / `stop_background`（整树强杀） |

## 0. 角色与调用关系

- **被谁调**：`agent/core.py` 工具 schema 的 background 部分；会话收尾时调 `stop_session_backgrounds`。
- **调谁**：`safety`（黑名单/禁写区/越界/确认门/`NONINTERACTIVE_ENV`）、`limits`（`clip`）、`shell._decode_output` / `shell._kill_process_tree`（复用）。
- **控制句柄仅存活于本进程**（docstring，1–5）：Wovra 退出后进程仍在运行，日志保留在 `.wovra-background/` 下。`list_background` 归此模块（读后台注册表）。

## 1. 注册表（17–53）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `list_background` | 17 | `() -> str` | 列出本会话启动的所有后台任务及其状态 | 每行：`tid [owner] 状态 [常驻] 命令前 60 字符`；状态 = 运行中 / 已退出（exit_code） |
| `set_current_session` | 40 | `(task_id: str | None) -> None` | 标记当前会话 | 后台任务按会话归属，防止跨会话误管 |
| `_log_dir` | 46 | `() -> Path` | 后台日志目录（`.wovra-background/`）——**现算**，不 import 期定死 | 2026-09-15：工作区改成线程绑定后，"进程启动目录"不再等于"干活的工作区"，import 期算出的常量会把日志写到启动目录去 |

注册表全局（35–37）：`_BACKGROUND_TASKS: dict[str, dict]`、`_BACKGROUND_SEQ = itertools.count(1)`、`_CURRENT_SESSION`。条目含 `proc/log/pos/command/session/keep_alive`。

## 2. 启动（56–143）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `run_background` | 56 | `(command: str, keep_alive: bool = False) -> str` | 后台启动一条 shell 命令（服务器/监听/长安装），立即返回任务 ID | 防护链与 run_command 相同：黑名单 → 禁写区（不可授权）→ 越界（可授权）→ 确认门。任务归属启动它的会话：会话退出时默认一并关闭；需要跨会话存活的常驻进程（如长期开发服务器）设 `keep_alive=True`。返回 `后台任务 bg-N 已启动（PID x）` + check/stop 用法 |
| `_launch_background` | 108 | `(command: str, keep_alive: bool) -> tuple[str, subprocess.Popen]` | 启动并登记，返回 (task_id, proc) | 输出重定向到日志文件（`<task_id>.log`，增量查看用）；`PYTHONUTF8=1` + `WOVRA_NONINTERACTIVE=1`（同 run_command）；`stdin=DEVNULL`（后台命令不该悬在"用户看不见的确认提示"上等输入——启动即假死、且等待期按键可能被误当授权）；`cwd=workspace_root()` 固定工作目录；POSIX `start_new_session` + Windows `CREATE_NEW_PROCESS_GROUP`（与 run_command 同一套树杀约定——新进程组免疫 Ctrl+C，用户中断主会话不能带走后台子任务，实测 0xC000013A 全军覆没的教训） |

## 3. 查看（146–213）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `check_background` | 146 | `(task_id: str) -> str` | 查看运行状态与**增量输出**（自上次查看以来的新增部分） | 未找到/跨会话 → 明确错误。增量输出默认全量返回（2026-09-11 放开：原先切末 2000 字符，日志开头被静默丢掉——而"什么时候开始报错的"恰恰在开头）。超限时指明**日志原文**（不是副本）：它能被 read_file(pattern=...) 定位、被 search_files 搜 |
| `_exit_mismatch_note` | 177 | `(proc: subprocess.Popen, running: bool, text: str) -> str` | 退出码为 0 但输出像报错 → 明确标出（TOOLING_REVIEW.md §4.5） | 实测坑：`uv add pyserial` 后台跑完 `exit_code=0`，内部其实报 "No pyproject.toml found"——只看返回头会以为成功。不猜语义，只做两件确定性的事：退出码 0 时输出命中已知错误形态（`_ERRORISH_RE`，200–205：error/failed/traceback/异常/失败…）就标 `⚠ 输出含报错字样`；日志为空也点出来 |
| `_ownership_error` | 208 | `(task_id: str, entry: dict) -> str | None` | 跨会话管理防护 | 任务只归启动它的会话管，其他会话报"请在那个会话中管理" |

## 4. 停止（216–247）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `stop_session_backgrounds` | 216 | `() -> int` | 会话退出时停止当前会话启动的所有后台任务（keep_alive 除外） | 返回停止数量；进程崩溃时子进程成孤儿——日志仍在 `.wovra-background/` 下可手动清理 |
| `stop_background` | 233 | `(task_id: str) -> str` | 停止后台任务（整树强杀），返回退出状态 | 未找到/跨会话先拦；`_kill_process_tree` 强杀后 `wait(timeout=5)` 收尸；杀完没退 → 提示稍后 check 确认 |

## 附录：函数索引

| 函数 | 行号 | 函数 | 行号 |
|---|---|---|---|
| `list_background` | 17 | `_launch_background` | 108 |
| `set_current_session` | 40 | `check_background` | 146 |
| `_log_dir` | 46 | `_exit_mismatch_note` | 177 |
| `run_background` | 56 | `_ownership_error` | 208 |
| `stop_session_backgrounds` | 216 | `stop_background` | 233 |

关键常量：`_BACKGROUND_TASKS`（35）、`_BACKGROUND_SEQ`（36）、`_CURRENT_SESSION`（37）、`_ERRORISH_RE`（200）。

## 已知问题 / 坑

1. **控制句柄仅存活于本进程**（150、237）：Wovra 重启后 `check_background`/`stop_background` 都找不到旧任务——进程本身还在跑，只能手动查日志/杀进程。
2. **`_exit_mismatch_note` 是词面命中**（177–205）：宁可"其实没问题"的一次提醒，也不要静默成功——命中的不一定真错，看日志为准。
3. **stop_background 强杀后最多等 5 秒**（243–246）：杀不死（内核态卡死等）就只提示"已发送终止信号但未退出"。
