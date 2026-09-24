# `src/wovra/tools/interaction.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 工具层（🟢 浅读级：接口 + 关键行为，不逐行）
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：用户交互与扩展点——`ask_user`（提问）、用户 Hooks（pre/post_tool，`.wovra/hooks/`）、`get_current_time`（当前时间）。

## 目录（节 | 行号 | 内容）

| 节 | 行号 | 内容 |
|---|---|---|
| §1 ask_user | 16–95 | 选项拆分、读取回答、字母选择展开 |
| §2 用户 Hooks | 97–160 | `.wovra/hooks/pre_tool.py` / `post_tool.py` 前后拦截 |
| §3 当前时间 | 162–166 | `get_current_time` |

## 0. 角色与调用关系

- **被谁调**：`agent/core.py`（工具 schema 的 ask_user/get_current_time；`run_pre_hook`/`run_post_hook` 在每次工具调用前后执行）。
- **调谁**：`safety`（`_user_input_pending` 标记、workspace_root 定位 hooks 目录）。
- **核心口径**（docstring，1–5）：钩子是用户自己的文件（`.wovra/hooks/`）——审计、禁写区、公司策略都变成**配置而非代码**。**钩子出错/超时静默跳过**：扩展机制绝不能带垮工具本身。

## 1. ask_user（16–95）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_split_choices` | 20 | `(choices) -> list[str]` | 把模型给的 choices 拆成候选项（零 LLM） | 兼容四种形态：`|` 分隔（约定格式）、换行分隔（deepseek 实测会传换行而非 `|`）、全角分号分隔（实测模型把选项写成一整句"选甲；选乙；选丙"）、list/tuple（绕过 schema 类型时）。选项自带编号前缀（`A.`/`B、`，`_CHOICE_LABEL_RE`，17）时去掉——否则渲染成 "A. A. xxx" |
| `_read_answer` | 42 | `(prompt_text: str) -> str` | 读一行用户回答 | 交互终端用 prompt_toolkit——它按**显示宽度**处理光标，中文/emoji 的退格编辑不错位；裸 `input()` 走内核行编辑，UTF-8 中文按字节删、部分终端上删除会错位（实测）。非 TTY / 无 ptk / ptk 在伪造 tty 上失败都退回 input() |
| `ask_user` | 64 | `(question: str, choices: str = "", multi: bool = False) -> str` | 就需求或编码细节向用户提问，等待终端输入 | choices 用 `|` 分隔（不要用换行或列表）。渲染 `[模型提问]` + 选项字母表（最多 8 个，敲字母选择/逗号分隔多选/自由回答）。非交互环境返回"无法获取用户输入"提示。等待期间置 `safety._user_input_pending`（看门狗不计时长）。字母输入展开为选项原文（`用户的回答: A | C`），无法解析的按自由文本采纳 |

## 2. 用户 Hooks（97–160）

约定（97–106，zcode-borrowings.md 1.4）：`.wovra/hooks/pre_tool.py` 每次工具调用前执行（stdin 收 JSON `{"tool", "arguments"}`）；exit 0 = 放行（stdout 忽略），exit 非 0 = 拦截，stdout 作为拒绝理由回传模型。`.wovra/hooks/post_tool.py` 工具执行成功后执行（stdin 同上 + `"result"`）；非空 stdout 作为 `[hooks 反馈]` 追加到结果。`_HOOK_TIMEOUT = 10`（108）。

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_hook_script` | 111 | `(name: str) -> Path | None` | 定位钩子脚本 | `workspace_root() / ".wovra" / "hooks" / name`，是文件才返回 |
| `_run_hook` | 116 | `(script: Path, payload: dict) -> tuple[int, str] | None` | 执行一个钩子脚本，返回 (exit_code, stdout) | `sys.executable` 跑脚本（不依赖系统 python），stdin 传 JSON，`PYTHONUTF8=1`，cwd = 工作区；超时/OSError 返回 None（静默跳过） |
| `run_pre_hook` | 131 | `(tool: str, arguments: dict) -> str | None` | 工具调用前的用户钩子。返回拦截理由（阻塞执行），None = 放行 | 无脚本/执行失败都放行；exit 非 0 拦截，stdout 首选作理由（空 stdout 用默认理由），审计留痕 |
| `run_post_hook` | 151 | `(tool: str, arguments: dict, result: str) -> str | None` | 工具执行成功后的用户钩子。返回非空反馈（追加到结果），None = 无 | 反馈截断到 1000 字符 |

## 3. 当前时间（162–166）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `get_current_time` | 162 | `() -> str` | 获取当前本地时间（ISO 格式） | `datetime.now().isoformat(timespec="seconds")` |

## 附录：函数索引

| 函数 | 行号 | 函数 | 行号 |
|---|---|---|---|
| `_split_choices` | 20 | `_run_hook` | 116 |
| `_read_answer` | 42 | `run_pre_hook` | 131 |
| `ask_user` | 64 | `run_post_hook` | 151 |
| `_hook_script` | 111 | `get_current_time` | 162 |

关键常量：`_CHOICE_LABEL_RE`（17）、`_HOOK_TIMEOUT`（108）。

## 已知问题 / 坑

1. **钩子失败静默跳过**（126–127、141）：扩展机制不能带垮工具本身——但这也意味着钩子坏了没人知道，只有审计/日志能查。
2. **ask_user 在非交互环境不阻塞**（78–79）：返回占位提示让模型基于已有信息继续——不要试图硬等用户。
3. **多选输入必须是逗号分隔字母**（88–94）：`A,C` 形态，其他文本按自由回答采纳。
4. ~~**ask_user 的 choices 超过 8 个会 IndexError**（91）~~：~~`letters` 仅 8 字符（ABCDEFGH），选项超过 8 个时 `letters[len(options)-1]` 越界，任何非空回答都会触发 IndexError——异常上抛被 `agent/core.py::_invoke_tool`（1769 行 `except Exception`）兜成"工具执行出错"，与"最多 8 个"的截断语义相悖。源码修复建议：`letters[min(len(options), 8) - 1]`。~~ **已修复**（提交 `9fe77d5`，2026-09-24：改为 `letters[min(len(options), 8) - 1]`）。
