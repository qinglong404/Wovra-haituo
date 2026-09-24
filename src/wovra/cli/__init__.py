"""Wovra CLI（2026-09-11 重构，纯搬迁）。

    main.py         入口：argparse、子命令分发、run/report/list/delete
    session.py      会话锁、任务/模式解析、残留记账
    prompt.py       系统提示词与 Agent 构造（组合根）
    render.py       _run_turn（流式渲染 + 看门狗）、回放、状态行
    interactive.py  cmd_chat 主循环、本地命令

包 __init__ 再导出全部原名——`wovra.cli:main` 入口点与外部
（tests/scripts/experiments）对 cli 模块级名字的引用保持不变。
"""

import sys as _sys

# **控制台编码兜底**（2026-09-24，外部评审查出）：中文 Windows 的控制台默认
# GBK，而本项目**满屏中文**——不加这道，`wovra help/list/chat` 的每个字都是
# `���`（实测 `PYTHONIOENCODING=gbk python -m wovra help` 整屏乱码，rc=0 不崩）。
# 这是用户第一次打开工具就会撞上、最劝退的一类问题。
#
# 为什么放**包导入期**：两个入口都从这里进——`wovra` 控制台脚本（入口点
# `wovra.cli:main`）与 `python -m wovra`（`__main__.py` → 本包）。放进 `main()`
# 会漏掉 argparse 在进 `main()` 之前就可能打出的字（`--help` 走的就是那条）。
#
# `errors="replace"` 而非报错：GBK 编不出的字符（emoji、生僻字）宁可显示成 `?`，
# 也不能让**整条命令崩在打印上**（历史教训：诊断脚本就因 `UnicodeEncodeError` 崩过）。
#
# **必须连 encoding 一起设成 utf-8**（实测教训）：只设 `errors="replace"` 时编码
# 仍是 GBK，中文照样整屏乱码——`reconfigure` 不会替你换编码。设成 utf-8 后现代
# Windows 终端（Windows Terminal / VS Code / conhost 的 UTF-8 模式）正常显示。
# 设了之后若终端真的只认 GBK，最坏是显示成替换字符，而不是崩。
for _name in ("stdout", "stderr"):
    try:
        _stream = getattr(_sys, _name, None)
        if _stream is not None and hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001——编码兜底失败不该挡住 CLI 启动
        pass

from .main import (  # noqa: F401
    cmd_delete,
    cmd_list,
    cmd_maint,
    cmd_report,
    cmd_run,
    main,
)
from .session import (  # noqa: F401
    _acquire_session_lock,
    _all_tasks,
    _child_summaries,
    _load_task,
    _process_alive,
    _record_leftover_maintenance,
    _release_session_lock,
    _resolve_mode,
    _resolve_task_id,
    _resume_command,
    _session_lock_path,
)
from .prompt import (  # noqa: F401
    _build_agent,
    _prompt_stage,
    _system_prompt,
    _workspace_instructions,
)
from .render import (  # noqa: F401
    _drain_status,
    _replay_history,
    _run_turn,
    _split_call,
)
from .interactive import (  # noqa: F401
    _LOCAL_HELP,
    _chat_help,
    _flush_stdin,
    _local_command,
    _make_prompt_session,
    _read_input,
    _toolbar_text,
    cmd_chat,
)
