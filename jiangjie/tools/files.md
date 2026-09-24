# `src/wovra/tools/files.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 工具层（🟢 浅读级：接口 + 关键行为，不逐行）
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：文件工具箱——只读（列/读/搜/找）+ 变更类（写/改/替换/删/移/回滚），另含两项跨工具状态设施：文件观察注册表（过期保护）与版本档案（checkpoint）。

## 目录（节 | 行号 | 内容）

| 节 | 行号 | 内容 |
|---|---|---|
| §1 遍历通道 | 29–143 | `_walk` 安全遍历（逐项校验）、`_is_hidden`、`_display_rel`、`_merge_spans` |
| §2 只读工具 | 145–555 | `list_files` / `read_file` / `search_files` / `glob_files` + 零命中分因提示 |
| §3 文件观察注册表 | 557–626 | 过期保护：`_observe_file` / `_stale_detail` / `_stale_error` |
| §4 版本档案 | 628–719 | checkpoint：`_history_slot` / `_archive_version` / `restore_file` |
| §5 变更类工具 | 721–880 | `delete_file` / `move_file` / `write_file`（AUDITED_TOOLS，Agent 完整审计） |
| §6 编辑 | 883–1053 | `edit_file` + 锚点未命中提示（`_closest_anchor_hint` / `_mini_diff` / `_change_diff` / `_persistent_anchor`） |
| §7 按行替换 | 1056–1126 | `replace_lines` + 删除内容显眼警告 |

## 0. 角色与调用关系

- **被谁调**：`agent/core.py`（工具 schema 的 files 部分）、`agent/lifecycle.py`、`blocks/`、CLI 预览等——凡模型读文件/写文件都走这里。
- **调谁**：`safety`（路径守卫/确认/审计/授权）、`limits`（超限落盘）、`permissions`（按 agent 归属的写/改/删守卫）、`observed`（观察快照，`observed.record`）、`documents`（附件原生解析）。
- **核心纪律**（模块 docstring，1–11）：遍历通道（search_files/glob_files）走 `_walk` 做**逐项**校验——起点校验不等于遍历逐项校验，rglob 会跟随符号链接穿出工作区（agent-test/tool-layer-audit-20260909.md 问题 #1 的教训）。

## 1. 遍历通道（29–143）

关键常量：`_IGNORED_DIRS`（24–27，跳过 `.git/.venv/__pycache__/.pytest_cache/tasks/output/node_modules/.wovra`）、`_SYMLINK_IN_ROOT`/`_SYMLINK_SKIP`（35–36）、`_READ_MAX_LINES = 20_000`（40，2026-09-11 放开）、`_SEARCH_MAX_MATCHES = 200`（45）、`_GLOB_MAX_FILES = 1_000`（46）、`_SEARCH_MAX_BYTES = 8_000_000`（49，2026-09-12 由 1MB 放宽）。

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_walk` | 52 | `(root: Path, glob: str, symlinks: str = "root", skip_noise: bool = True)` | 安全遍历 root 下匹配 glob 的文件——逐项校验，越界即跳过 | 三层防护：① 起点 `_safe_directory` 校验；② 每个候选 `resolve()` 后仍在边界内（rglob 跟随 symlink 到界外时挡在读取之前）；③ 链接策略。**界外授权目录**（2026-09-11 用户拍板）：起点已授权时遍历边界从工作区切换到授权目录本身。去重：链接与目标同体只产出一次（按真实路径判重，否则 `glob *.txt` 把同一文件列两遍）。噪声目录判定基准是**起点**而不是工作区根（2026-09-12：显式 `directory='output/spill'` 必须能搜到刚落盘的大输出） |
| `_is_hidden` | 112 | `(relative: Path) -> bool` | 相对路径任一段以 `.` 开头 | 隐藏文件/目录 |
| `_display_rel` | 117 | `(path: Path) -> Path` | 路径 → 展示用相对路径；授权目录（界外）内文件回退为绝对路径 | search/glob 的输出会被模型用于 read_file（只收工作区相对路径），故界外授权文件输出绝对路径，模型改用 run_command 访问 |
| `_merge_spans` | 130 | `(hits: list[int], span: int, total: int) -> list[tuple[int, int]]` | 命中行号 → 合并后的行区间 | 每个命中扩成 `[i-span, i+span]`（裁到文件范围），相邻/重叠窗口并成一段——连续命中不重复输出 |

## 2. 只读工具（145–555）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `list_files` | 148 | `(directory: str = ".") -> list[str]` | 列出目录下的文件和子目录（不含递归） | 文件带大小与修改时间（帮模型决定分段读取策略/判断新鲜度）；目录尾加 `/`。参数误用预检（2026-09-13）：目录不存在/目标是文件 → 明确提示而不是裸 OSError |
| `read_file` | 177 | `(path: str, start_line: int = 1, num_lines: int = 200, pattern: str = "", context: int = 0) -> str` | 按行读取文件片段；csv/docx/xlsx/pptx/pdf 附件自动解析成文本 | **pattern 定位模式**（2026-09-12）：只返回匹配内容，按**行数范围**给（`第 a-b 行`），命中行标 `:`、context 行标 `-`，相邻命中合并；`context=N` 带前后 N 行。不传 pattern 即全量。编码：UTF-8 优先，`UnicodeDecodeError` 时 `documents.extract` 原生解析，解不出才回退提示（**绝不给乱码**，GAIA FINDINGS §3：实测一题堆出 2.3G 自造轮子）。读取后 `_observe_file` 记录状态。参数误用预检（2026-09-13）：文案保留"不存在"/"是目录"子串——lifecycle/blocks 靠它们判断读是否真发生。超限走 `limits.clip(..., source=path)`——原文就在盘上，不落副本 |
| `search_files` | 296 | `(pattern: str, directory: str = ".", glob: str = "*", context: int = 0) -> str` | 用正则搜索文本文件（类似 grep） | 返回 `路径:行号: 行内容`，默认最多 200 条（`WOVRA_OUTPUT_LIMIT` 可调）；超限完整清单落盘并报总条数（**不丢结果**）。`directory` 指向文件时**就在该文件里搜**（2026-09-13 摩擦修复）。单文件超 8MB 跳过；context 以 `⏎` 连接单行内上下文 |
| `_noise_breakdown` | 368 | `(paths: list[Path], root_scope: Path, lead: str)` | 命中里被噪声目录挡掉的部分 → (数量, 目录名, 示例目录) | lead = pattern 首段，示例优先取与它同类的那批 |
| `_lead_segment` | 393 | `(pattern: str) -> str` | pattern/glob 第一段（跳过 `**`） | 排噪声目录与取示例时的相关方向 |
| `_probe_noise_match` | 408 | `(root: Path, glob: str, regex) ` | 在默认跳过的产物目录里探一次内容命中 | 只走 `output`/`.wovra`（`_NOISE_PROBE_DIRS`，403）——.venv/__pycache__/node_modules 是第三方与构建产物不会是搜索目标，tasks/ 的会话数据不允许被推荐为搜索去向；预算 `_NOISE_PROBE_BYTES = 4_000_000`（405），探到即停 |
| `_search_no_match_hint` | 444 | `(root: Path, glob: str, regex) -> str` | search_files 零命中分因 | 噪声目录确有命中 / glob 路径过滤（`glob` 非 `*`/`**`/`**/*` 时提示） |
| `_no_match_hint` | 467 | `(root: Path, pattern: str, include_hidden: bool) -> str` | glob 零命中分因 | 三原因分述：噪声目录 / pattern 层级（`src/*.py` 意即"任意层级 src 下正好一层"，实测据此推出过错误机制）/ 隐藏文件未计入 |
| `glob_files` | 512 | `(pattern: str, directory: str = ".", include_hidden: bool = False) -> str` | 按文件名通配查找（`*.py` 等价 `**/*.py`） | 与 search_files（搜内容）互补。默认最多 1,000 条，超限落盘报总数。`include_hidden` 控制隐藏文件；注意 `*` 不匹配 `.env`——模式本身也要能匹配（如 `.*`） |

## 3. 文件观察注册表（557–626）

设计（557–561）：本进程读/写过的文件 → `(mtime_ns, size)`。edit_file/write_file 前核对：文件在观察后被外部（用户/其他会话/其他进程）改动 → 拒绝执行并要求重新 read_file。键是 **(agent, path)**（563–565，2026-09-17 修）：V4 分流后同一进程多个 agent 各自观察，进程级全局会让 B 的写入刷新 A 的记录 → A 的过期写入检测漏报。

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_observe_file` | 568 | `(path: Path, content: str | None = None) -> None` | 记下这次读到/写到的状态；给了 content 存内容快照 | 内容快照让"被改过"的**差异**可算；快照与 agent 层观察是同一份存储（`observed.record`，内容寻址重复无害） |
| `_stale_detail` | 590 | `(path: Path, now: str | None = None) -> str` | 「变了哪几行」——相对本 agent 上次看到的内容 | 过期拒绝只说"被改过"不够（每次得整读才知道变了什么），快照里存着上次内容，直接给出 hunk（`observed.stale_report`） |
| `_stale_error` | 610 | `(path: Path, now: str | None = None) -> str | None` | 文件在观察后被外部修改 → 返回拒绝原因；否则 None | **按当前 agent 的记录判**；`(mtime_ns, size)` 任一不同即过期 |

## 4. 版本档案（628–719）

设计（628–631）：每次覆盖/编辑/按行替换前，旧内容自动归档到 `.wovra/history/<相对路径>/`（路径中的 `/` 替换为 `__`）。每文件保留最近 `_HISTORY_KEEP = 10` 份（633），超出淘汰最旧；restore_file 列出并回滚（回滚前当前内容也归档——回滚本身可再回滚）。

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_history_slot` | 636 | `(target: Path) -> Path | None` | 文件 → 版本档案目录 | 从有效工作区**现算**（测试可重定向）；授权目录外的文件（界外链接目标）返回 None（跳过归档，写入照常） |
| `_archive_version` | 652 | `(target: Path) -> str | None` | 把当前内容归档为一份历史版本，返回版本时间戳 | 时间戳 = 秒级时间 + 进程内递增序号（`_VERSION_SEQ`，649）——同秒多次归档也保证字典序 = 时间序；非文本/不可读不归档但不阻止写 |
| `restore_file` | 674 | `(path: str, version: str = "") -> str` | 列出或回滚文件的历史版本 | version 空 → 列出（时间戳 + 体量 + 首行）；传时间戳前缀（如 `20260907-14`）→ 回滚，匹配必须恰好 1 份。回滚前当前内容先归档。文件被外部修改过会拒绝（防覆盖用户新改动）。预检：目标是目录 → 明确提示；**不存在**的文件不加预检——已删除文件是合法找回对象 |

## 5. 变更类工具（721–880）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `delete_file` | 721 | `(path: str) -> str` | 删除文件（删除前自动归档可回滚） | 删除是破坏性操作：交互环境 y/N 确认（默认拒绝）、非交互放行并留审计。**符号链接语义**（2026-09-10 修正，审计问题 #3）：词法解析（`_safe_path_lexical`），删的永远是**链接本身**，绝不顺着链接删目标；链接指向界外也照删不误（删链接不碰目标是界内操作）。禁写区与 `permissions.check("delete")` 都先拦。文案避开"不存在"——lifecycle/blocks 用子串判定操作失败，删悬空链接是**成功**的删除 |
| `move_file` | 767 | `(path: str, new_path: str) -> str` | 移动/重命名（可逆，审计留痕，不覆盖目标） | `new_path` 已存在即拒绝（永不静默覆盖）；目标已存在且是目录时给出"移进该目录"的提示路径（2026-09-13 摩擦修复）。源与目标都查禁写区与权限。悬空链接可以移动（移动的是链接名）但要说清。移动后观察注册表同步更新（pop 源 + `_observe_file` 目标） |
| `write_file` | 821 | `(path: str, content: str, force: bool = False) -> str` | 创建或整体覆盖文本文件 | 覆盖是全量的（只改一部分用 edit_file）。覆盖前 `_archive_version` + 旧内容经 `_audit` 完整留底（超 20,000 字符截断）。过期检测 `_stale_error`。**防呆拦截**：新内容比现有内容缩小过半（且现有 ≥1000 字符）时拦截，`force=true` 确认重试——失误的"整体薄壳化"与有意重写在结果上一样，只有大小差异可查（实测教训）。允许写到尚不存在的子目录（`mkdir(parents=True)`）。成功后 `permissions.claim("write", path)`——新建（F5）与公共文件首次写/改（P6）都落册。回执带 `_change_diff` 的改动 diff |

## 6. 编辑（883–1053）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_closest_anchor_hint` | 883 | `(text: str, old_text: str, threshold: float = 0.6) -> tuple[int, str] | None` | 锚点未命中时找与 old_text 最接近的区域 | `SequenceMatcher` 对等长行窗口逐一比对，返回 (行号, 首行)；阈值以下不产生提示 |
| `_mini_diff` | 907 | `(provided: str, actual: str, max_lines: int = 24) -> str` | 「你提供的 vs 文件实际」的最小差异展示 | 模型照着改一次 old_text 就能命中，省一整轮重读；逐字符相同时提示不可见空白（全角空格/行尾空格/`\r\n` 是实测陷阱） |
| `_change_diff` | 926 | `(before: str, after: str, max_lines: int = 20) -> str` | 改动前后的最小 diff——成功写的回执里带上 | 2026-09-13 用户口径：改完文件后 `git diff` 对未跟踪新文件什么都不显示，"我到底改成了什么"无法自证。diff 直接放回执省一次 read_file 往返。只回变动行（`n=1`），去掉 `---/+++` 两行头 |
| `edit_file` | 950 | `(path: str, old_text: str, new_text: str, replace_all: bool = False) -> str` | 把文件中出现的 old_text 替换为 new_text（默认要求恰好一次） | **强制唯一定位**是防"替换了不想替换的地方"的关键约束；`replace_all=True` 全部替换。锚点未命中 → 报错 + `_closest_anchor_hint` + `_mini_diff`；出现多次 → 报各次行号。**过期保护放行例外**：文件被改过但 old_text 在**当前磁盘内容**里恰好唯一命中 → 放行（实测摩擦：明明只差一处引用，却被要求整读一遍）。编辑前归档；替换片段完整留底审计；成功后 `permissions.claim("edit")`。回执带持久锚点与 diff |
| `_persistent_anchor` | 1037 | `(text: str, line_no: int, max_lookback: int = 40) -> str` | 编辑点上方最近的「持久锚点」：注释/函数/类定义行 | 行号多轮编辑后漂移，注释与函数名存活得久——回显它下一轮还能靠它定位（实测反馈：行号快照易误读）。语言无关启发式向上最多看 40 行 |

## 7. 按行替换（1056–1126）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `replace_lines` | 1056 | `(path: str, start_line: int, end_line: int, new_content: str) -> str` | 按行号把 `[start_line, end_line]` 区间（含两端）替换为 new_content（空串即删除） | 行号来自 read_file 回显——确定性编辑不依赖文本匹配，适合 old_text 反复匹配失败。纪律：行号必须以最近一次 read_file 为准，中间写过要先重读。末尾换行产生的空元素不是真实行（1088–1090）。替换前归档；旧块与新块都留底（超长截断 5000）。**被删掉的内容摆到显眼处**（实测损伤：区间里几行不该删的常量被一起吃掉，回执只说"N 行 → M 行"）：用 `difflib` 的 `delete` 块判"原文里没有、新内容里也没有"的行，列出警告 + restore_file 指路 |

## 附录：函数索引

| 函数 | 行号 | 函数 | 行号 |
|---|---|---|---|
| `_walk` | 52 | `_history_slot` | 636 |
| `_is_hidden` | 112 | `_archive_version` | 652 |
| `_display_rel` | 117 | `restore_file` | 674 |
| `_merge_spans` | 130 | `delete_file` | 721 |
| `list_files` | 148 | `move_file` | 767 |
| `read_file` | 177 | `write_file` | 821 |
| `search_files` | 296 | `_closest_anchor_hint` | 883 |
| `_noise_breakdown` | 368 | `_mini_diff` | 907 |
| `_lead_segment` | 393 | `_change_diff` | 926 |
| `_probe_noise_match` | 408 | `edit_file` | 950 |
| `_search_no_match_hint` | 444 | `_persistent_anchor` | 1037 |
| `_no_match_hint` | 467 | `replace_lines` | 1056 |
| `glob_files` | 512 | — | — |
| `_observe_file` | 568 | `_stale_error` | 610 |
| `_stale_detail` | 590 | — | — |

关键常量：`_IGNORED_DIRS`（24）、`_READ_MAX_LINES`（40）、`_SEARCH_MAX_MATCHES`（45）、`_GLOB_MAX_FILES`（46）、`_SEARCH_MAX_BYTES`（49）、`_file_registry`（565）、`_HISTORY_KEEP`（633）、`_VERSION_SEQ`（649）。

## 已知问题 / 坑

1. **`_stale_error` 只对"本 agent 观察过"的文件生效**（613）：本进程从未观察过的文件无从判断过期，保持原行为（write_file 有完整留底兜底）。
2. **`_archive_version` 对非文本/不可读文件跳过归档**（658–661）：写操作照常进行，只是没有历史版本可回滚。
3. **read_file 的 pattern 模式不参与 start_line/num_lines**（191–193）：要按行取窗口就传 start_line/num_lines，两者是互斥的用法。
4. **`search_files` 的 `context` 以 `⏎` 连接单行内上下文**（344）：跨行上下文只在单行内拼接，要看整段还是 read_file pattern + context。
