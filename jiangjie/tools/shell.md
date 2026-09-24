# `src/wovra/tools/shell.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 工具层（🟢 浅读级：接口 + 关键行为，不逐行）
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：Shell 工具——`run_command`（黑名单 + 工作区约束 + 确认门 + 输出默认全量）+ `_kill_process_tree` 整树强杀（本模块与 background 共用）。

## 目录（节 | 行号 | 内容）

| 节 | 行号 | 内容 |
|---|---|---|
| §1 进程树强杀 | 14–41 | `_kill_process_tree`（Windows taskkill /T、POSIX killpg） |
| §2 输出解码 | 43–76 | `_oem_encoding`（Windows OEM 代码页）、`_decode_output` |
| §3 run_command | 79–249 | 防护链（黑名单→禁写区→越界→确认门）→ 执行（临时文件重定向、轮询中断/超时）→ 回执 |

## 0. 角色与调用关系

- **被谁调**：`agent/core.py` 工具 schema 的 run_command 部分；`background.py` 复用 `_decode_output`/`_kill_process_tree`。
- **调谁**：`safety`（黑名单/禁写区/越界/确认门/授权/`NONINTERACTIVE_ENV`）、`limits`（`clip` 超限落盘）、`abort`（协作式中断轮询）。
- **防护总链**（模块 docstring，1–4）：`_DENIED_PATTERNS` 黑名单 → `readonly_command_denial`（禁写区，不可授权）→ `_command_escape_targets`（越界，可授权）→ `_confirm_reason`（敏感操作确认门）。输出默认全量返回（上限 200,000 字符，`WOVRA_OUTPUT_LIMIT` 可调），真超限落盘 `output/spill/` 并给路径。

## 1. 进程树强杀（14–41）

常量：`_COMMAND_TIMEOUT = 60`（14）、`_ABORT_POLL_SECONDS = 0.2`（16，等待子进程的轮询间隔——够短停止基本立刻生效，又不空转烧 CPU）。

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_kill_process_tree` | 18 | `(pid: int) -> None` | 强杀 pid 及其全部后代进程 | Windows 的 `Popen.kill()` 只杀 shell 本身（shell=True 时是 cmd.exe），孙进程会变孤儿活下来——既泄漏进程/端口，还攥着输出管道让清理阶段的 communicate 永久阻塞。整树强杀（`taskkill /F /T`）从根上杜绝。POSIX 侧配合 `start_new_session`：子进程自成进程组，`os.killpg(pid, SIGKILL)` 一网打尽；killpg 失败回退 `os.kill` |

## 2. 输出解码（43–76）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_oem_encoding` | 43 | `() -> str` | Windows 控制台所用 OEM 代码页对应的 Python 编码名（非 Windows 回 utf-8） | 为什么不能只靠 utf-8（2026-09-11 实测，worklog §9.6-P3）：已给子进程设 `PYTHONUTF8=1`，但那只约束 Python 自己；cmd.exe 内建报错与大量原生程序按 **OEM 代码页**输出——中文 Windows 上 cmd 说 `'x' 不是内部或外部命令` 给的是 GBK 字节，按 utf-8 解码成乱码回传模型。`ctypes.windll.kernel32.GetOEMCP()` → `cp<代码页>` |
| `_decode_output` | 63 | `(raw: bytes) -> str` | 解码子进程输出：先 UTF-8 严格试，失败再 OEM 代码页 | 合法 UTF-8 与 GBK 混淆概率极低，且"先到先得"是确定性规则；两者都不行才退回替换解码 |

## 3. run_command（79–249）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `run_command` | 79 | `(command: str, timeout: int | None = None) -> str` | 在项目根目录运行一条 shell 命令，返回退出码与输出 | 见下分步 |

执行流程（按行号）：

1. **审计**（95）：无论执行与否，命令原文都进审计。
2. **黑名单**（96–101）：`_DENIED_PATTERNS` 子串命中直接拒绝，拒绝文本回传模型。
3. **禁写区**（102–106）：`readonly_command_denial` 先于越界授权——它**不可授权**（2026-09-15 用户拍板）。
4. **越界**（107–139）：`_command_escape_targets` 命中 → `_request_path_authorization`（目标已授权或用户当场授权一次即放行；未授权拒绝并点明触发片段 `escape_offender`）。`.venv/` 命中链接拦截时给 `uv run` 提示（110–118）——uv 建的 venv 解释器是指向工作区外系统 Python 的符号链接，这是安全层的有意行为。
5. **确认门**（140–149）：`_confirm_reason` 命中敏感操作 → `_ask_yes_no` 询问（默认拒绝，非交互放行留审计）。
6. **超时参数**（150）：默认 60s，timeout 夹到 [1, 600]。
7. **执行**（152–213）：
   - 输出重定向到**临时文件**而不是 PIPE（152–155）：文件没有"写端被孙进程攥住"的问题（http.server 这类孤儿进程曾把管道清理阶段永久挂死），也没有 PIPE 缓冲写满导致的子进程阻塞。
   - 子进程环境（157–162）：`PYTHONUTF8=1`（强制 UTF-8 输出，否则中文按各自主观编码混流必乱码）+ `WOVRA_NONINTERACTIVE=1`（显式非交互——Windows 下 NUL 的 isatty() 仍为 True，只靠 stdin 判定会落"打印提示→读 EOF→拒绝"的中间态）。
   - `stdin=DEVNULL`（164–171）：子进程继承终端 stdin 时 isatty=True，命令内部若再触发工具层确认门会阻塞在用户看不见的提示上，等待期间按键还会被那个 input() 吃掉——敲到 y 就等于无提示授权了界外访问。接 DEVNULL 后读 stdin 立即 EOF，确认门走确定的非交互路径。
   - Popen 参数（172–187）：`cwd=safety.workspace_root()` 固定工作目录；POSIX `start_new_session`（自成进程组，超时 killpg 不伤自身）；Windows `CREATE_NEW_PROCESS_GROUP`（新进程组免疫 Ctrl+C——用户中断对话不能带走正在运行的服务器/安装进程）。
   - **短轮询等待**（188–213）：不再一把 `wait(wait)` 到底——停止本轮要能**立刻**生效（2026-09-16 用户实测：命令跑着时点停止，界面一直"停止中"）。每轮先查 `abort.abort_requested()`，置真就 `_kill_process_tree` 整树强杀并回报"已中止"；超时同样整树强杀并回报"超时被强制终止"。
8. **回执**（215–249）：stdout/stderr 分开回传（`_decode_output`），头行 `exit_code=N（耗时 X.Xs）`。**耗时进结果**（2026-09-08 用户拍板）：模型看到"这条跑了 90s"才有自调节信号。内嵌 `_clip`（230–243）：默认全量返回，只在超爆阀时降级——历史教训：原实现只留前 1500 字符（中段直接消失）、后改"首尾各留一大段"（上限太小且白留——正常 `dir /s`、跑一次测试就撞上，模型看不到中段就换方法反复猜、白烧数轮到数十轮往返）。现行口径：未超限原样全量；真超限只内联开头一小段预览 + 原文体量（字符/行数）+ 落盘路径，完整内容 read_file 取回——大输出不进上下文，但一个字都不丢。

## 附录：函数索引

| 函数 | 行号 |
|---|---|
| `_kill_process_tree` | 18 |
| `_oem_encoding` | 43 |
| `_decode_output` | 63 |
| `run_command` | 79 |
| `_clip`（run_command 内嵌） | 230 |

关键常量：`_COMMAND_TIMEOUT`（14）、`_ABORT_POLL_SECONDS`（16）。

## 已知问题 / 坑

1. **shell 通道是字符串级启发式**（同 safety）：变量拼接、base64、自定义脚本文件里的写入绕得过——完整隔离需要容器/低权限用户。
2. **前台常驻服务不要用 run_command**（80–84）：http.server 之类永不退出的命令只会白等到超时——长驻服务用 `run_background`。
3. **stdout/stderr 分开回传**：stderr 里的内容不合并进 stdout，模型要自己看两段。
4. **超时是"整树强杀"而非优雅终止**（203–208）：SIGKILL/taskkill /F，不会留给进程清理机会——需要优雅退出语义的场合别用裸命令。
