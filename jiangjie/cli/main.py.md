# `src/wovra/cli/main.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 🟢 浅读级：接口 + 关键行为，不逐行
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：CLI 入口——argparse 定义全部子命令、分发到各 cmd_* 处理器；`wovra` 命令的"总开关"。

## 目录

| 节 | 行号 | 内容 |
|---|---|---|
| §0 | 1–19 | 角色与调用关系、模块 docstring、import |
| §1 | 21–52 | `cmd_run`：单发型一轮执行（wovra run） |
| §2 | 54–61 | `cmd_report`：人机协同报告（零模型成本） |
| §3 | 63–79 | `cmd_maint`：整理/分域进度视图 |
| §4 | 81–125 | `cmd_views`：按域分化的上下文视图（检视口） |
| §5 | 128–157 | `cmd_list`：任务列表（编号倒序） |
| §6 | 159–211 | `cmd_delete`：删除会话（持锁保护 + 确认） |
| §7 | 213–292 | `main`：argparse 装配与分发 |

---

## §0 角色与调用关系（1–19）

- **入口点**：包 `__init__` 把 `wovra.cli:main` 导出为 `wovra` 命令（`pyproject`/`setup` 的 console_scripts 指向）。
- **被谁调**：用户敲 `wovra ...`（或 `python -m wovra`）。
- **调谁**：`prompt._build_agent`（构造 Agent）、`session.*`（锁/任务解析/记账）、`render._run_turn`（执行一轮）、`interactive.cmd_chat`（交互循环）、`serve.cmd_serve`（网页通道）、`ui.*`（终端渲染）、`tools.stop_session_backgrounds`（收尾清理）。
- 子命令分两类：**单发型**（run/report/maint/views/list/delete，都在本文件）与**驻留型**（chat/serve，实现在别的模块，本文件只挂 `set_defaults(func=...)`）。

```python
from .. import task as task_module          # 9  任务目录常量 TASKS_ROOT
from ..agent import MODE_MANAGED            # 11 上下文策略常量（当前仅 managed）
from ..serve import cmd_serve               # 13 serve 子命令
from ..tools import stop_session_backgrounds # 14 收尾停后台
```

## §1 `cmd_run`（21–52）——wovra run：对既有任务执行一轮

- 签名：`def cmd_run(args: argparse.Namespace) -> None:`（21）
- 一句话：一次性进程跑一轮；不给指令时让模型"自主决定下一步"（长时任务自主推进雏形）。

关键行为：

1. `_load_task` 载入任务并 `_acquire_session_lock` 持会话锁（27–28）；`finally` 里停后台、放锁（50–52）——一次性进程，会话结束后台任务一并收掉。
2. 指令优先级：命令行 `args.instruction` > 父任务派发的 `task.pending_instruction`（子任务异步派发的决策回传通道）> 默认自主推进文案（35–38）；取用后清空 `pending_instruction` 并落盘（39–41）。
3. `_resolve_mode` 解析上下文策略，`_build_agent(..., async_organization=False)`——run 模式整理**同步**执行，退出前结果必须落盘（33–34）。
4. `_run_turn(agent, instruction)` 执行并渲染本轮（42）。
5. 收尾补整理：`agent.organize_backlog(force=True)` 无视水位闸门（进程退出前的唯一时机），随后 `_record_leftover_maintenance` 把收尾期维护成本补记进 usage 账（47–48）。

## §2 `cmd_report`（54–61）——wovra report：人机协同报告

- 签名：`def cmd_report(args: argparse.Namespace) -> None:`（54）
- 一句话：机械渲染 TaskState 与轮次（`ui.report_view`），零模型成本、随时可看。

关键行为：

- `_load_task` 后直接 `print(ui.report_view(task, _child_summaries(task.id)))`（60–61）——细节展开靠报告里的事件 ID（`R{k}-E{nn}`），由用户对主 agent 说"展开"按 ID 剥开，本命令不做模型调用。

## §3 `cmd_maint`（63–79）——wovra maint：整理/分域进度

- 签名：`def cmd_maint(args: argparse.Namespace) -> None:`（63）
- 一句话：task.json 的机械渲染——整理分布（org_state/代次/水位）、分域产物、维护批次记账一览。

关键行为：

- `task_id` 缺省时取 `_all_tasks()` 最近更新的会话（71–78，`tasks[0]` 即"编号 1"）。
- 空库时给引导提示而不是报错（75–77）；最终 `print(ui.maint_view(task))`（79）。

## §4 `cmd_views`（81–125）——wovra views：按域分化的上下文视图

- 签名：`def cmd_views(args: argparse.Namespace) -> None:`（81）
- 一句话：Level 1 第二步（装配按域分化）的**检视口**——每个域实际会拿到什么上下文材料，逐域打出来。

关键行为：

1. 缺省 task_id 取最近更新会话（92–99）；`views` 模块是延迟 import（101–104），缺失时 `SystemExit` 带人话。
2. 无 `--domain`：`build_views` 后只打摘要行（`human_report` 里 `- ` 开头行）＋提示"用 views <域id> 看全文"（107–113）。
3. 有 `--domain`：按 `name`（精确）或 `path_id`（精确/大小写不敏感）匹配域，未命中列出所有现存域并退出（115–123）；命中打完整视图文本（124–125）。
4. 全程零 LLM、不改会话状态，纯读取（同 report/maint 一类）。

## §5 `cmd_list`（128–157）——wovra list：任务列表

- 签名：`def cmd_list(args: argparse.Namespace) -> None:`（128）
- 一句话：按更新时间倒序列出全部任务，带数字编号；编号即倒序下标。

关键行为：

- 列对齐先 `pad` 再 `paint`（136–144）——着色码会破坏 f-string 补齐计算，必须先补宽后上色。
- 目标列截断到 36 字符（147–148）；时间 `T` 换空格取前 16 位（149）。
- 编号按最近更新排序，run/chat/show 可直接用编号当 `<id>`（157）。

## §6 `cmd_delete`（159–211）——wovra delete：删除会话

- 签名：`def cmd_delete(args: argparse.Namespace) -> None:`（159）
- 一句话：删除会话目录（不可恢复）；被持锁的活会话拒绝删除。

关键行为：

1. `_resolve_task_id` 支持编号或完整 id；目录不存在报人话（166–171）。
2. 展示字段"尽力而为"读：task.json 半途损坏也是合法删除对象（173–179）。
3. 锁检查（181–195）：`.lock` 存在且 `_process_alive(pid)` 为真 → 拒绝；读不出 pid 的锁视为陈旧、随目录一起删。
4. 默认交互确认 `[y/N]`，非 y/yes 取消；`--force` 跳过（197–208）；`shutil.rmtree` 后报成功（210–211）。

## §7 `main`（213–292）——argparse 装配与分发

- 签名：`def main(argv: list[str] | None = None) -> None:`（213）
- 一句话：定义 9 个子命令（run/chat/list/delete/report/maint/serve/views/help），解析后分发到对应 func。

关键行为：

- **子命令 → 函数 → 关键行为速查表**：

| 子命令 | func | 行号 | 关键参数与行为 |
|---|---|---|---|
| `run` | `cmd_run` | 230–235 | `task_id` + 可选 `instruction` + `--mode`（仅 managed）；一轮执行后收尾补整理 |
| `chat` | `cmd_chat` | 237–241 | 可选 `task_id`（省略新建）+ `--mode`；驻留型交互循环，实现在 interactive.py |
| `list` | `cmd_list` | 243–244 | 无参；倒序列任务 |
| `delete` | `cmd_delete` | 246–251 | `task_id` + `-f/--force`；确认删除 |
| `report` | `cmd_report` | 253–255 | `task_id`；机械报告 |
| `maint` | `cmd_maint` | 257–260 | 可选 `task_id`（省略取最近更新） |
| `serve` | `cmd_serve` | 262–266 | `--host`（默认 127.0.0.1）、`--port`（默认 8600）；本地只读可视化 |
| `views` | `cmd_views` | 268–275 | 可选 `domain` + 可选 `task_id` |
| `help` | — | 277 | 无 func，与裸 `wovra` 一样打帮助（282–284） |

- 分发：`args.func(args)`（287）；`LLMConfigError` 专捕——配置错误打一条人话（指向 `.env` 检查项）并 `SystemExit(1)`，不打 traceback（288–292）。

## 附录：函数索引

| 函数 | 行号 | 作用 |
|---|---|---|
| `cmd_run` | 21 | run 子命令：一轮执行 + 收尾整理 |
| `cmd_report` | 54 | report 子命令：机械报告 |
| `cmd_maint` | 63 | maint 子命令：整理/分域进度 |
| `cmd_views` | 81 | views 子命令：域视图检视口 |
| `cmd_list` | 128 | list 子命令：任务列表 |
| `cmd_delete` | 159 | delete 子命令：删除会话 |
| `main` | 213 | CLI 入口：argparse + 分发 |

## 已知问题/坑

- **编号不稳定**：`list` 的编号随任务活跃度变化（最近更新永远是 1），脚本化使用必须用完整任务 id（session.py §5 有说明）。
- `--mode` 目前 choices 只有 `MODE_MANAGED`；`baseline` 等实验模式不在 CLI 暴露（提示词/装配层仍支持，见 prompt.py）。
- `cmd_delete` 的锁检查与 `_acquire_session_lock` 是两套判据（前者读锁文件探测存活，后者 O_EXCL 建锁）——并发窗口内以持锁方为准。
