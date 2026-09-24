# `src/wovra/tools/safety.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 工具层（🟢 浅读级：接口 + 关键行为，不逐行）
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：工具层安全底座——工作区属主、审计挂钩、路径防护、命令越界判定、确认门、禁写区、越界授权。`wovra.tools` 里其余模块（files/shell/background/web/interaction）全部依赖它；它自身不 import 包内其它模块（仅 `_task_store_root` 懒导入 task 以避免循环依赖）。

## 目录（节 | 行号 | 内容）

| 节 | 行号 | 内容 |
|---|---|---|
| §1 工作区属主 | 48–128 | 进程默认 `PROJECT_ROOT`、线程绑定 `_WORKSPACE`/`_AGENT`、七个属主函数 |
| §2 常量判定表 | 130–217 | 黑名单 `_DENIED_PATTERNS`、系统路径白名单、设备只读前缀与写意图正则 |
| §3 命令掩码 | 237–348 | 解释器/工具路径放行、Windows 绝对路径通道、引号/heredoc 掩码 |
| §4 命令词表与开关判定 | 351–555 | `_ROOT_TARGET_COMMANDS`、`_CMD_OPTION_WORDS`、`_is_cmd_option`、`_win_switch_context` 等 |
| §5 越界判定（五通道） | 557–867 | 根斜杠、链接穿透、相对上溯、绝对路径、cd 目标；`_command_escape_targets` 汇总 |
| §6 审计挂钩 | 869–884 | `set_audit_recorder` / `_audit`（旁路写"参数之外的事实"进任务历史） |
| §7 路径守卫（两道判定） | 886–1179 | 词法层 `_safe_path_lexical` → 解析层 `_safe_write_path`/`_safe_read_path`/`_safe_directory` |
| §8 禁写区 | 914–1069 | `tasks/` 只读（不可授权）：`protected_readonly_roots`、`readonly_write_denial`、`readonly_command_denial` |
| §9 确认门 | 1181–1273 | 敏感操作 y/N、非交互放行留痕、`_CONFIRM_PATTERNS`、递归删除确认 |
| §10 越界授权 | 1276–1452 | `.wovra/authorized-paths.json`：规范化、过宽驳回、`_request_path_authorization` |

## 0. 角色与调用关系

- **被谁调**：`files.py`（路径守卫、禁写区、确认、审计、授权）、`shell.py` 与 `background.py`（`_DENIED_PATTERNS`、`_command_escape_targets`、`readonly_command_denial`、`_confirm_reason`、`_request_path_authorization`、`NONINTERACTIVE_ENV`）、`web.py`（`_audit`）、`interaction.py`（`_user_input_pending`）；运行时 agent 调 `bind_agent`/`set_audit_recorder`（`agent/core.py` 377/1746）与 `workspace_bound_target`（`agent/maintenance.py` 571/985）。
- **调谁**：几乎只调 stdlib；`_task_store_root` 懒导入 `..task` 读 `TASKS_ROOT`。
- **核心设计**（模块 docstring，1–34）：
  1. **有效工作区 = 线程绑定优先、进程默认兜底**（2026-09-15 重构）：serve 多线程下 `Task.load` 曾改写进程级 `PROJECT_ROOT`，导致一个标签页点开别的会话把另一轮的文件世界换掉（已实测复现），改线程绑定后互不打扰。
  2. **路径安全两道判定**：① 词法层拒绝 `..` 且不跟随末段链接；② 解析层再拦"解析后指向界外的链接"（需授权一次）。
  3. **越界授权**（2026-09-11 用户拍板）：跨工作区访问先请求用户授权一次（交互 y/N，非交互安全拒绝），授权写入 `.wovra/authorized-paths.json` 持久化，之后放行。粒度：单文件或目录。

## 1. 工作区属主（48–128）

进程默认工作区解析顺序（48–60）：`WOVRA_WORKSPACE` 环境变量 → 启动目录 `Path.cwd().resolve()`（2026-09-07 用户拍板删掉"子目录自动回退仓库根"的反 Surprise 规则）。线程绑定用 `threading.local()`（62–71）：thread-local **不随新线程继承**，派生线程要用 `workspace_bound_target` 把父线程那份带进去。

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `bind_agent` | 74 | `(name: str) -> None` | 记下当前正在执行工具的 agent 视图名 | 观察记录（读过什么、内容快照）要**按 agent 分开**：进程级全局会让 B 的写入刷新 A 的"新鲜度"，导致 A 的过期写入检测漏报（V4 §3.7 真缺陷）。绑定时机＝`core._invoke_tool` 工具调用前后 |
| `current_agent` | 78 | `() -> str` | 读当前 agent 名（未绑返回空串） | files 的观察注册表以 `(agent, path)` 为键用 |
| `workspace_root` | 82 | `() -> Path` | 当前线程的有效工作区：线程绑定优先、进程默认兜底 | **兜底有陷阱**（2026-09-18 实测）：忘了绑的线程会落到 serve 的**启动目录**——那恰好在界内，于是既读得到也不会问越界授权。要分辨用 `is_bound()` |
| `is_bound` | 95 | `() -> bool` | 本线程有没有显式绑定工作区 | 兜底本身合法（CLI 场景）；可疑的是"有会话却走了兜底"——绑定点被跳过 |
| `bind_workspace` | 104 | `(path) -> Path` | 把工作区绑定到**当前线程** | `Path(path).resolve()` 后写 `_WORKSPACE.root`，返回 root |
| `unbind_workspace` | 111 | `() -> None` | 解除当前线程绑定（回进程默认） | 测试隔离用 |
| `workspace_bound_target` | 116 | `(fn)` | 线程入口包装：把父线程的有效工作区带进新线程 | 闭包 `_run`（124–127）先 `bind_workspace(root)` 再调 fn；后台整理/分域线程靠它读对目录 |

## 2. 常量判定表（130–217）

- **成败判定已迁出**（130–135）：原 `FAILURE_MARKERS` 全文子串判定有 42 条假阳性（成功的 read_file 读到含"工具执行出错"字样的源码被误判失败）。唯一权威口径现在是 `tools/status.py::classify`（首行锚定 + exit_code + ok/error/deny 三分类），本模块不再保留任何判定表。
- **`_DENIED_PATTERNS`**（142–174）：破坏性命令黑名单，子串匹配、宁可误杀。含 `-delete`、`sudo `、`mkfs`、`dd if=`、fork 炸弹、`shutdown`、`chmod -R`、`mv -f`、管道执行（`| sh` 等）、`curl `/`wget `（下载外部内容配合管道执行）、`unlink `/`truncate `/`shred `、`fdisk`、`init 0/6`、`kill -9 -1`、写设备（`> /dev/sd`、`of=/dev/sd`）等。**git 破坏性操作与 `rm -r` 已移出**改走确认门（见 §9）。
- **工作区约束**（176–184）：run_command 是裸 shell，此前 `cd ..` 就能自由进出工作区；审计只测了 `cd ..`，实际绝对路径（`cat /etc/passwd`）是更大的口子。故拦两类：① cd 到界外；② 命令行里的界外**绝对路径**字面量。仍是粗筛（变量拼接、`python -c` 里的 `os.chdir`、base64 绕得过），完整隔离需要容器/低权限用户。
- **`_ALLOWED_ABS_PREFIXES`/`_ALLOWED_ABS_EXACT`**（192–198）：读系统信息用的绝对路径白名单（`/etc/hosts`、`/dev/null` 等）。`/proc/self` 被移出——`cat /proc/self/cwd/../outside/secret.txt` 可绕过绝对路径检测（探针实测）。`.venv/bin/python` 命中"指向界外的链接"被拦是有意行为，正确用法是 `uv run`。
- **`_DEVICE_READ_PREFIXES` + `_DEVICE_WRITE_HINT`**（205–217）：设备/内核只读路径（`/dev/tty*`、`/sys/class/tty`、`/sys/bus/usb/devices`、`/proc/cpuinfo` 等）有条件放行——**只读**，有写意图照拦。

## 3. 命令掩码（237–348）

- `_INTERPRETER_PATH`（240–242）：`/usr/bin/python3 script.py` 这类"指向可执行文件本体"的形式放行；不放行目录列举（`ls /usr/bin` 仍拦）。
- `_WIN_ABS_PATH`（249–251）：Windows 绝对路径通道（盘符 `C:\x`、UNC `\\server\share`）。前导断言排除词内冒号（URL 里的 `p://`）与路径中间位置。
- **引号掩码**（253–274）：commit message、`echo "…"`、`grep -e '…'` 里的 token 会被误判成路径，检测前先把**数据**引号段替换为占位符；但解释器的 `-c/-e` 段是**真实要执行的代码**，必须保留。按命令名区分：`_CODE_EXEC_COMMANDS`（260–263）白名单里的 `bash -c`/`python3 -c`/`perl -e` 保留，其余掩码。

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_heredoc_is_code` | 277 | `(line: str) -> bool` | 这一行启动的 heredoc，正文是不是要执行的代码 | `git commit -F - <<'MSG'`（git 读正文）→ 数据；`uv run python - <<'PY'` → 代码。判据是**整行**里有没有解释器词——只看段首词会把 `uv run ... python -` 的正文当数据放过去 |
| `_mask_heredoc_bodies` | 295 | `(command: str) -> str` | 把数据类 heredoc 正文掩码（解释器正文保留） | 实测现场：`git commit -F - <<'MSG'` 正文里写 `/api/settings` 被整条驳回。正文没闭合（命令截断）时保守按原样返回 |
| `_mask_quoted_text` | 327 | `(command: str) -> str` | 掩码数据引号段/数据 heredoc；代码解释器段还原保留 | `_keep`（337–339）把白名单 `-c/-e` 段先取出、占位符替换，其余引号段变 `TEXT`，最后还原 |

## 4. 命令词表与开关判定（351–555）

两个判定（`_has_root_slash_target` 孤立 `/`、`_follows_path_command` 纯点斜 token）共用一份词表 `_ROOT_TARGET_COMMANDS`（368–382）：POSIX 常用词 + Windows cmd 文件/路径读写类词。`_CMD_OPTION_WORDS`（387–391）是 cmd 多字母开关白名单（`nobreak`、`recurse`、`exclude`…）。`_WIN_SWITCH_COMMANDS`（415–425）只收"POSIX 上不存在或用法完全不同"的 Windows 专属命令——`cat /etc/passwd` 里的 `/etc` 与 `dir /TC` 里的 `/TC` 词法上无法区分，只能看段内命令词。`_KNOWN_UNIX_ROOT_DIRS`（431–435）：真实根级目录名，永远不是 Windows 开关。`_TEXT_COMMANDS`（465–467）：`echo`/`printf` 等纯文本命令，参数是文本不是路径。

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_value_is_abs_path` | 394 | `(value: str) -> bool` | 开关"值"部分是否是绝对路径形态（盘根/UNC） | 2026-09-12 补：`robocopy src dst /XD:C:\Windows` 的值以盘符开头，不能当开关放行 |
| `_segment_command_word` | 438 | `(head: str) -> str` | 取 head 所在段（最后一个 `;`/`&`/`|`/`(`/反引号之后）的首个词 | 反引号也算段界（2026-09-13 实测回归）：``echo `cat /界外文件` `` 真的执行反引号里的命令，段首词必须是 `cat` 不是 `echo`；去 `\` 前缀与 `.exe/.cmd/.bat` 后缀 |
| `_win_switch_context` | 470 | `(head: str) -> bool` | token 前文本是否处在 Windows 命令的参数位置 | 包装器 `cmd /c dir /tc` 看第一个词 `cmd` 也算 |
| `_follows_redirect` | 481 | `(masked: str, start: int) -> bool` | token 是否紧跟重定向符（`>`/`>>`/`<`） | `echo x > /etc/passwd` 是写通道必须受检；`echo abc /tmp` 只是文本 |
| `_is_cmd_option` | 490 | `(token: str, head: str | None = None) -> bool` | `/x` 形态 token 是否是命令开关而非路径 | 判据（保守）：单字母 `/X`、已知多字母开关名、`<名>:<值>` 带值形态（值还要过 `_value_is_abs_path`）、或"段内命令词是 Windows 命令且 body 短纯字母且不在 `_KNOWN_UNIX_ROOT_DIRS`"。背景：cmd 的 `/s /b /t` 曾被当"界外绝对路径"反复弹授权，碎片还落进授权清单（其中 `D:\` 一条放行整块 D 盘）。代价知情：根目录下恰好叫 `X:` 的路径会被当开关放行——实测不存在这种用法 |

## 5. 越界判定（557–867）

五条通道，在 `_command_escape_targets` 汇总（顺序：cd → 绝对路径 → 相对上溯 → 链接穿透）：

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_has_root_slash_target` | 557 | `(masked: str) -> bool` | 孤立 `/` 是否指向根目录 | `find / -name x`、`ls -la /`、`root=/` → True；`echo a / b`、`1 / 2` → False。引号操作数（`Path(d) / "cli"`，2026-09-16 提示词审阅 §7 实测）不算——那是路径拼接运算符；赋值右值（`root=/`）算 |
| `_linked_outside` | 593 | `(command: str) -> str | None` | 命令里出现"界内指向界外的链接"时返回该 token | 探针实测的洞：`cat escape.txt` 无绝对路径无 `..` 但链接指向界外。只解析**像文件名的相对 token**（含 `.` 或 `/`、非选项非 URL 非裸词），逐个 `root / token` 检查 is_symlink 且 resolve 后落在界外 |
| `_follows_path_command` | 634 | `(command: str, token: str) -> bool` | 纯点/斜 token 是否处在路径参数位置（前一个 token 是命令词或选项） | 与孤立 `/` 同一杆秤：`ls ..` → True、`echo ..` → False。任一出现位置命中即 True（保守） |
| `_traverses_outside` | 668 | `(command: str) -> str | None` | 相对路径 token 经归一化后落在界外 → 返回该 token | **拒绝而非归一化**：`cat a/../b.txt` 归一回界内属正常写法不误伤；纯 `.`/`/` 上溯 token 走 `_follows_path_command` 判定（2026-09-12 修复：`dir ..` 真的能列界外目录） |
| `_outside_absolute_paths` | 698 | `(command: str, masked: str | None = None) -> list[str]` | 找出命令行里指向工作区之外的绝对路径字面量 | 前导断言排除 `.`/`-`（`./x` 是相对路径）、`=` 与全角标点（文本里的 `/tc）===` 曾被整段当路径）；纯文本命令参数放行但**重定向目标除外**；过 `_is_cmd_option` 的开关放行；工作区内前缀、`_ALLOWED_ABS_*`、`_device_read_ok`、`_INTERPRETER_PATH` 放行；Windows 侧（`os.name == "nt"`，760–772）另扫 `_WIN_ABS_PATH` |
| `_command_escape_targets` | 776 | `(command: str) -> tuple[str, list[str]] | None` | 检测"离开工作区"意图，返回 (原因, 越界目标列表) | 目标列表供授权门用；cd 判定锚定**命令位置**（`echo 'cd ..' > note.txt` 放行）；`cd /home/.../Wovra`（工作区本身）放行。返回的 reason 形如 `cd 到工作区之外`、`访问工作区之外的绝对路径（/x）` |
| `_extract_cd_targets` | 818 | `(command: str) -> list[str]` | cd 越界时提取目标路径（归一化为绝对路径） | `cd ..` → 工作区父目录；`cd ~` → 家目录；`cd /tmp` → /tmp；提取失败返回空（授权门退化为"仅放行已授权项"） |
| `_command_escape` | 843 | `(command: str) -> str | None` | 只返回原因字符串的便捷版 | 包装 `_command_escape_targets` |
| `escape_offender` | 849 | `(command: str, targets: list[str] | None = None) -> str` | 越界拒绝时点明"是哪一段触发的" | 实测摩擦：只说"试图访问…（/api/settings）"时模型靠二分猜。返回 `第 N 行的 \`片段\`（命中目标 x）`，判不出返回空串 |

## 6. 审计挂钩（869–884）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `set_audit_recorder` | 877 | `(fn) -> None` | Agent 绑定任务时注册回调 | 工具把"参数之外的事实"（被覆盖文件旧内容等）写进任务历史；走旁路而不是工具参数，为了不污染模型看到的工具 schema |
| `_audit` | 882 | `(text: str) -> None` | 若有 recorder 就调用 | 静默无副作用 |

## 7. 路径守卫：两道判定（886–1179）

模块注释（886–912）完整说明设计：**两层都是拒绝而非归一化**——"随便绕、落地在界内就行"守不住，简单规则才可审计。词法层做四件事：归一化写法（`\\` 当分隔符、剥空段与 `.` 段）、拒绝绝对路径（前导 `/` 或盘符）、**逐段**拒绝任何 `..`（`sub/../t1.txt` 归一化后虽在界内照样拒）、中间段 resolve 复核（堵"中间某段是指向界外的链接"）。**末段刻意不解析**：返回 `parent / cleaned[-1]` 是链接本身——delete/move 靠这条才能操作链接而不是目标。

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_within_root` | 1072 | `(path: Path) -> bool` | path 解析后是否落在工作区内（不抛错） | `resolve()` 在 strict=False 下对不存在的路径也能归一化 `..` 与已存在链接前缀；链接成环等病态一律视为界外 |
| `_safe_path_lexical` | 1084 | `(relative: str) -> Path` | 词法解析——不跟随末段链接，词法拒绝任何 `..` | 空路径/`.`/`./` → 返回 `workspace_root()`；失败一律 `ValueError`（文本带 PROJECT_ROOT 与"不接受 `..` 上溯"提示），不做自动纠正 |
| `_safe_write_path` | 1118 | `(relative: str, *, _allow_readonly: bool = False) -> Path` | 写入类工具统一入口 | 词法 → 界外链接解析（`_within_root` 失败则请求授权一次，未授权 `ValueError`）→ 禁写区拒写（`deny_readonly_write`） |
| `_safe_read_path` | 1150 | `(relative: str) -> Path` | 读类入口 | 边界判定与写类完全一致，但**不禁禁写区**（`_allow_readonly=True`）——复盘会话记录是正常需求 |
| `_safe_directory` | 1159 | `(directory: str) -> Path` | 目录类参数（list/search/glob）统一入口 | 同词法规则；指向界外的链接需授权一次（授权目录 = 其下全部内容） |

## 8. 禁写区（914–1069）

设计（914–934）：`tasks/` 是会话记录的真相来源，只该由 Runtime 落盘（`Task.save`/`_persist_rounds`）。工具层**拒写、放读**；与越界授权**不同**——禁写区不可授权。默认禁写区 = 工作区 `tasks/` + 任务库根（`TASKS_ROOT`），`WOVRA_READONLY_DIRS` 可追加。

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_task_store_root` | 959 | `() -> Path | None` | 任务库根（懒导入，避免 safety↔task 循环依赖） | 拿不到就只按工作区 `tasks/` 判 |
| `protected_readonly_roots` | 968 | `() -> tuple[Path, ...]` | 禁写区根目录（解析后绝对路径，去重） | 任务库若**包含工作区**（测试/演示形态）则不保护——那等于把整个工作区变只读 |
| `readonly_hit` | 997 | `(path) -> Path | None` | path 是否落在禁写区（含根自身） | 命中返回那个根，否则 None |
| `readonly_write_denial` | 1009 | `(target, *, shown: str = "") -> str | None` | 禁写区命中 → 给模型看的拒绝文本 | 两种接线共用一份文案：抛异常的写类工具（走 `deny_readonly_write`）与字符串回报的（delete/move 直接返回） |
| `deny_readonly_write` | 1027 | `(target, *, shown: str = "") -> None` | 命中即抛 `ValueError` | 读类不调用、也不可授权 |
| `_readonly_tokens` | 1034 | `(command: str) -> list[str]` | 命令里指向禁写区的路径 token（仅"有写意图"时才算） | 两组 marker：`_READONLY_MUTATE_VERBS`（命令位置锚定的 `rm/mv/cp/git checkout…`，940–946）+ 解释器内联写（`_READONLY_SCRIPT` + `_READONLY_SCRIPT_WRITE`，948–952）；重定向/tee 目标单独收（`_READONLY_REDIRECT`，954–956） |
| `readonly_command_denial` | 1056 | `(command: str) -> str | None` | 命令"写到禁写区"→ 返回拒绝文案（**不可授权**） | 在 authorize 之前判定、不进授权清单 |

## 9. 确认门（1181–1273）

设计（1181–1184）：黑名单拦"绝对不做"的；确认层拦"有实际副作用但合法"的（安装依赖、版本提交、删除/移动/权限变更）。交互环境 y/N 询问（**默认拒绝**）；非交互环境自动放行并留审计标记——实验与脚本不被阻塞，代价记录在案。

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `user_input_pending` | 1191 | `() -> bool` | 工具是否正在等待用户输入 | 等待期不算执行时长，终端看门狗静默；用户思考不设超时 |
| `_confirm_hint` | 1213 | `(command: str) -> str` | 确认门的补充说明 | 递归删除（`_RECURSIVE_RM`，1210）时讲清不可恢复 + 给 `delete_file` 替代做法 |
| `_confirm_reason` | 1221 | `(command: str) -> str | None` | 命令命中敏感操作 → 返回命中的模式 | `_CONFIRM_PATTERNS`（1195–1203）：`git commit/merge/push/reset/clean/checkout/restore`、`pip install`、`uv add`、`npm i`、`rm/del/erase/rmdir`、`mv/move`、`chmod/chown/icacls`、`taskkill/kill`、`docker rm` 等 |
| `_noninteractive` | 1237 | `() -> bool` | 当前进程是否按非交互处理 | 显式标记 `WOVRA_NONINTERACTIVE=1` 优先（shell/background 启动子进程时注入），其次 `stdin.isatty()`；无法判定时保守按非交互。背景：Windows 下 NUL 设备的 `isatty()` 仍返回 True（实测），只靠 isatty 判定跨平台不一致 |
| `_ask_yes_no` | 1256 | `(question: str) -> bool` | 交互 y/N（默认拒绝）；非交互自动放行并留审计 | 等待期间置 `_user_input_pending`；`Ctrl+C` 不吞——向上传播 = 打断本轮 |

## 10. 越界授权（1276–1452）

设计（1276–1280）：授权路径写入 `.wovra/authorized-paths.json`（与版本归档同目录，gitignored——绝对路径是机器本地状态）。授权粒度：单文件或目录（目录授权 = 其下全部内容，按前缀匹配）。

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_authorized_store` | 1282 | `() -> Path` | 授权清单路径 | `workspace_root() / ".wovra" / "authorized-paths.json"` |
| `_is_too_broad` | 1286 | `(path: Path) -> bool` | 目标是否过于宽泛：文件系统根，或工作区本身的祖先目录 | §9 教训：`D:\` 让整块盘放行；§70：`D:\BC` 是工作区父目录，授权它 = 放行界外整棵树。判不了就保守驳回 |
| `_is_fs_root` | 1305 | `(path: Path) -> bool` | 文件系统根/盘根 | 根目录永不可授权（授权 = 放行整块盘） |
| `_is_junk_target` | 1318 | `(path: Path) -> bool` | 目标形态不像真路径 → 拒收 | 文件名含 `=`、全角标点、Windows 非法字符（`: * ? " < > |`）的一律按碎片驳回。写入口才是不变量该守的地方 |
| `_normalize_auth_targets` | 1335 | `(targets: list[str]) -> tuple[list[str], list[str]]` | 授权目标规范化，剔除过宽/碎片 | 返回 (可用目标, 被驳回目标) |
| `_load_authorized` | 1359 | `() -> list[str]` | 读授权清单 | 读失败返回空 |
| `_save_authorized` | 1367 | `(paths: list[str]) -> None` | 写授权清单 | 建父目录 + UTF-8 JSON |
| `is_authorized` | 1375 | `(target: str) -> bool` | target 是否已被授权（精确匹配或位于授权目录下） | **防御性过滤**：清单里的过宽条目一律不作数（§9/§70 教训）——脏数据不能靠一条就让工作区边界失效 |
| `add_authorization` | 1396 | `(target: str) -> None` | 把目标写入授权清单（幂等） | 规范化后写入；根目录拒绝并审计 |
| `auth_rejection_note` | 1409 | `() -> str` | 最近一次授权请求的驳回说明 | 供调用方拼进拒绝文本，空串表示无 |
| `_request_path_authorization` | 1414 | `(targets: list[str], tool: str) -> bool` | 越界目标未授权时向用户请求授权一次 | 交互 y/N（默认拒绝）；**非交互环境安全拒绝**（越界不是普通敏感操作——`_ask_yes_no` 对脚本自动放行是怕阻塞实验，授权自动放行等于静默打开工作区边界）。目标先规范化：根目录/盘根直接驳回**且不询问**，理由经 `auth_rejection_note()` 交给调用方 |

## 附录：函数索引

| 函数 | 行号 | 函数 | 行号 |
|---|---|---|---|
| `bind_agent` | 74 | `_follows_redirect` | 481 |
| `current_agent` | 78 | `_is_cmd_option` | 490 |
| `workspace_root` | 82 | `_has_root_slash_target` | 557 |
| `is_bound` | 95 | `_linked_outside` | 593 |
| `bind_workspace` | 104 | `_follows_path_command` | 634 |
| `unbind_workspace` | 111 | `_traverses_outside` | 668 |
| `workspace_bound_target` | 116 | `_outside_absolute_paths` | 698 |
| `_device_read_ok` | 220 | `_command_escape_targets` | 776 |
| `_heredoc_is_code` | 277 | `_extract_cd_targets` | 818 |
| `_mask_heredoc_bodies` | 295 | `_command_escape` | 843 |
| `_mask_quoted_text` | 327 | `escape_offender` | 849 |
| `_value_is_abs_path` | 394 | `set_audit_recorder` | 877 |
| `_segment_command_word` | 438 | `_audit` | 882 |
| `_win_switch_context` | 470 | `_task_store_root` | 959 |
| `protected_readonly_roots` | 968 | `_safe_directory` | 1159 |
| `readonly_hit` | 997 | `user_input_pending` | 1191 |
| `readonly_write_denial` | 1009 | `_confirm_hint` | 1213 |
| `deny_readonly_write` | 1027 | `_confirm_reason` | 1221 |
| `_readonly_tokens` | 1034 | `_noninteractive` | 1237 |
| `readonly_command_denial` | 1056 | `_ask_yes_no` | 1256 |
| `_within_root` | 1072 | `_authorized_store` | 1282 |
| `_safe_path_lexical` | 1084 | `_is_too_broad` | 1286 |
| `_safe_write_path` | 1118 | `_is_fs_root` | 1305 |
| `_safe_read_path` | 1150 | `_is_junk_target` | 1318 |
| `_normalize_auth_targets` | 1335 | `_save_authorized` | 1367 |
| `_load_authorized` | 1359 | `add_authorization` | 1396 |
| `is_authorized` | 1375 | `auth_rejection_note` | 1409 |
| `_request_path_authorization` | 1414 | — | — |

关键常量：`PROJECT_ROOT`（56）、`_DENIED_PATTERNS`（142）、`_ALLOWED_ABS_PREFIXES`（192）、`_ALLOWED_ABS_EXACT`（195）、`_DEVICE_READ_PREFIXES`（205）、`_DEVICE_WRITE_HINT`（213）、`_CODE_EXEC_COMMANDS`（260）、`_ROOT_TARGET_COMMANDS`（368）、`_CMD_OPTION_WORDS`（387）、`_WIN_SWITCH_COMMANDS`（415）、`_KNOWN_UNIX_ROOT_DIRS`（431）、`_TEXT_COMMANDS`（465）、`_READONLY_SUBDIR`（935）、`_READONLY_ENV`（936）、`_READONLY_MUTATE_VERBS`（940）、`_CONFIRM_PATTERNS`（1195）、`_RECURSIVE_RM`（1210）、`NONINTERACTIVE_ENV`（1231）。

## 已知问题 / 坑

1. **shell 越界检测是字符串级启发式**（176–184、932–934 自述）：变量拼接、base64 编码、自定义脚本里的 `os.chdir` 都绕得过——它挡的是"模型顺手去改会话记录/读系统文件"这一类真实动作，完整隔离需要容器/低权限用户。
2. **`_is_cmd_option` 的知情代价**（514–515）：根目录下恰好叫 `X:`（单字母+冒号）的路径会被当开关放行——实测不存在这种用法，而误拦合法命令是每天都在发生的。
3. **`_has_root_slash_target` 的边界**（571–574）：引号内（含 `python3 - <<'PY'` heredoc 正文）的绝对路径历史上就不拦（引号文本按数据掩码是既有设计），`-c/-e` 代码段是白名单例外照扫。
4. **兜底工作区的陷阱**（82–89）：忘了 `bind_workspace` 的线程会落到 serve 启动目录且不触发越界授权——用 `is_bound()` 分辨。
5. **`_mask_heredoc_bodies` 只认第一条 heredoc**（320）：一行多条 heredoc 少见，正文掩码只处理第一条。
6. **authorized-paths.json 可被手工编辑成脏数据**——`is_authorized` 的防御性过滤（§10）是兜底，不清理文件。
