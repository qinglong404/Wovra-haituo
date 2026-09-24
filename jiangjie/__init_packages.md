# `src/wovra/**/__init__.py` 逐行详解（包结构与再导出）

> [!IMPORTANT]
> **文档状态：现状** — 按行号逐行解释 5 个 `__init__.py`（🟢 浅读级：导出了什么、为什么）
>
> **行号基准**：2026-09-22 工作区版本。行内行号会漂移，**以包名与节号为准**。
>
> **这一文件的角色**：包的**再导出层**——`__init__.py` 是纯搬迁的重构产物（2026-09-11），
> 类由 mixin 组装、常量/工具再导出，**外部（cli/tests/scripts）的访问路径保持不变**。

---

## §1 `src/wovra/__init__.py`——包入口（.env 加载）

```python
"""Wovra：面向结构化、长时运行 AI 工作的运行时。"""

from pathlib import Path                                            # 6
from dotenv import load_dotenv                                      # 8

# .env 必须在任何子模块导入前加载：工具层的 PROJECT_ROOT（工作区）
# 等配置在导入期读取环境变量。llm.py 里的重复调用是无害幂等。
_PACKAGE_ROOT = Path(__file__).resolve().parent.parent              # 13
load_dotenv(dotenv_path=_PACKAGE_ROOT / ".env")                     # 14
```

**最关键的一行是 14**：`.env` 必须在任何子模块导入前加载——工具层的 `PROJECT_ROOT` 等配置在导入期
读取环境变量。**`llm.py` 里的重复调用是无害幂等**（先 import 谁都会触发它，重复 load 无害）。

---

## §2 `src/wovra/agent/__init__.py`——Agent 组装

```python
from .core import _CoreMixin                                       # 9
from .ledger import _LedgerMixin                                   # 10
from .assembly import _AssemblyMixin                               # 11
from .maintenance import _MaintenanceMixin                         # 12
```

**这是"四段 mixin 组装为同一个 Agent 类"的地方**：

```text
CoreMixin（构造/轮生命周期/工具分发）
  + LedgerMixin（工具方法：todo/通信/转交/守卫）
  + AssemblyMixin（上下文装配）
  + MaintenanceMixin（水位维护管线）
  = Agent
```

**兼容再导出**（14–30）：`MODE_MANAGED`/`_runtime_reminder`/`_schema_of` 等 + 提示词/schema 常量
（`_TODO_SCHEMA` 等）——拆分前是 agent 模块级名字，测试与脚本按 `from wovra.agent import …` 引用，
保持原访问路径。

---

## §3 `src/wovra/tools/__init__.py`——工具箱再导出

**设计原则——"审计换权限"**（docstring）：
- 能力上，agent 从"只读研究员"升级为能产出、能执行的执行者；
- 代价上，每个变更类工具的完整内容都会被 Agent 记入任务历史（可追溯）；
- 破坏性操作不做"确认弹窗"，直接硬拒绝——宁可让模型换一种做法。

**路径安全层两个入口**（docstring）：
- `_safe_path_lexical`：词法拒绝 `..`，不跟随末段链接（delete/move 用）；
- `_safe_write_path`/`_safe_directory`：上述 + 拒绝指向界外的链接。

**遍历通道额外走 `_walk` 逐项校验**（rglob 会跟随符号链接穿出工作区——tool-layer-audit 问题 #1 的教训）。

---

## §4 `src/wovra/cli/__init__.py`——CLI 再导出

```python
from .main import (cmd_delete, cmd_list, cmd_maint, cmd_report, cmd_run, main)  # 13–20
from .session import (_acquire_session_lock, _all_tasks, _child_summaries, …)  # 21–30
```

**`wovra.cli:main` 是 console_scripts 入口点**（pyproject）。五个模块的分工：
`main`（argparse/分发）/`session`（锁/解析）/`prompt`（_build_agent 组合根）/`render`（_run_turn）/
`interactive`（cmd_chat）。

---

## §5 `src/wovra/blocks/__init__.py`——块结构再导出

**Block 结构化（机制一）：纯规则、零 LLM**。docstring 里的 v1 块结构示例：

```json
{ "id": "R17-B1", "kind": "work|environment",
  "start": 0, "end": 4, "start_event": "R17-E01", "end_event": "R17-E05",
  "touched_files": ["icp.py"], "wrote_files": ["icp.py"],
  "command_types": ["test"] }
```

**事件原文不复制**——渲染/整理时按下标回查，块本身零 token 成本。

**注意 docstring 已过时**（V4 下）："轮内以写/改文件为截止划分 Block"是 v1 口径；V4 主线是
`segment_round_by_file`（v3 按文件聚合），v1 只保留为兼容/离线检视。

---

## §6 `src/wovra/__main__.py`——`python -m wovra` 入口

```python
from .cli import main                                              # ~4
if __name__ == "__main__":                                         # ~6
    main()                                                         # ~7
```

**`python -m wovra` 入口**：转给 `cli.main()`（与 `wovra` 命令同一入口）。
