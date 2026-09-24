"""工具层测试（自 test_tools.py 拆分，2026-09-11）。

本模块：test_audit。"""

import json
from wovra import task as task_module
from wovra.agent import Agent
from wovra.task import Task
from wovra.tools import run_command, write_file

# 共享夹具/工具（_helpers.py 是原文件的公共头部）
from ._helpers import *  # noqa: F401,F403

def test_audit_survives_into_a_wrapped_background_thread(monkeypatch, tmp_path):
    """审计记录器要**带进后台线程**（2026-09-24，外部评审查出）。

    recorder 是 thread-local，新建线程拿到 `None` —— 于是后台维护/结算线程里的
    `_audit(...)` **静默消失**。而 `_audit` 记的是"为什么允许"（授权、确认放行、
    拒绝），它在最不可见的后台线程上断掉等于**授权链断裂**。与只读工具批次那处
    （线程池）同型：修法都是"提交/启动前从父线程取出"。
    """
    import threading

    from wovra.tools import safety

    recorded: list = []
    safety.set_audit_recorder(recorded.append)
    safety.reset_audit_dropped()

    def _worker():
        safety._audit("后台线程里发生的授权")

    thread = threading.Thread(target=safety.workspace_bound_target(_worker))
    thread.start()
    thread.join()

    assert "后台线程里发生的授权" in recorded, (
        f"后台线程的审计丢了（已记 {recorded}）——检查 workspace_bound_target "
        f"有没有把 recorder 带过去"
    )
    assert safety.audit_dropped_count() == 0, "带过去了就不该有丢失计数"


def test_audit_drop_is_counted_not_silent(monkeypatch):
    """真的没有 recorder 时，**丢了多少条要能读出来**（2026-09-24 加）。

    原先 `fn is None` 直接静默返回——事后谁也说不清"没发生"还是"没记上"。现在
    计数（离线脚本本来就没有 recorder，故不报错、只计数）。
    """
    import threading

    from wovra.tools import safety

    # 干净线程（不经 workspace_bound_target）：recorder 必为 None
    safety.set_audit_recorder(None)
    safety.reset_audit_dropped()

    def _bare():
        safety._audit("这条会丢")

    thread = threading.Thread(target=_bare)
    thread.start()
    thread.join()

    assert safety.audit_dropped_count() == 1, safety.audit_dropped_count()
    # 清零是显式行为（测试隔离用）
    safety.reset_audit_dropped()
    assert safety.audit_dropped_count() == 0


def test_agent_audits_overwrite_with_old_content_backup(monkeypatch, tmp_path):
    """覆盖文件时，旧内容通过审计挂钩完整留底，可对照还原。"""
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    from wovra import tools

    monkeypatch.setattr(tools.safety, "PROJECT_ROOT", tmp_path)

    # 旧文件先存在，随后被 agent 覆盖
    (tmp_path / "note.txt").write_text("这是旧内容", encoding="utf-8")

    task = Task.create(goal="审计测试")
    agent = Agent(llm=_StubLLM(), tools=[write_file], task=task)
    agent._execute("c1", "write_file", '{"path": "note.txt", "content": "新内容"}')

    backups = [e for e in task.history if e["kind"] == "file_change"]
    assert len(backups) == 1
    assert "[write_file 旧内容备份]" in backups[0]["detail"]
    assert "这是旧内容" in backups[0]["detail"]
    # 新内容在常规的 tool_call 记录里
    assert any("新内容" in e["detail"] for e in task.history if e["kind"] == "tool_call")


def test_first_creation_has_no_backup_but_tool_call_recorded(monkeypatch, tmp_path):
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    from wovra import tools

    monkeypatch.setattr(tools.safety, "PROJECT_ROOT", tmp_path)

    task = Task.create(goal="审计测试")
    agent = Agent(llm=_StubLLM(), tools=[write_file], task=task)
    agent._execute("c1", "write_file", '{"path": "note.txt", "content": "审计内容"}')

    # 创建（无旧内容）没有备份事件，但常规调用记录在
    assert not [e for e in task.history if e["kind"] == "file_change"]
    assert any("审计内容" in e["detail"] for e in task.history if e["kind"] == "tool_call")
    assert (tmp_path / "note.txt").read_text(encoding="utf-8") == "审计内容"


def test_dangerous_command_is_audited_and_not_executed(monkeypatch, tmp_path):
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    from wovra import tools

    monkeypatch.setattr(tools.safety, "PROJECT_ROOT", tmp_path)

    task = Task.create(goal="拒绝测试")
    agent = Agent(llm=_StubLLM(), tools=[run_command], task=task)
    agent._execute("c1", "run_command", json.dumps({"command": "rm -rf /"}))

    # 拒绝结果回传给模型：`rm -rf /` 仍被**拒绝**——2026-09-15 起它走的是
    # "递归删除确认门 + 根目录不可授权"两道判定（TOOLING_REVIEW.md §4.2 把
    # `rm -r` 从黑名单移入确认门，但文件系统根**永不可授权**的硬线没松），
    # 故这里断言"被拒"，不再断言具体是哪一道拦的。
    tool_msg = next(m for m in agent.messages if m["role"] == "tool")
    assert "已拒绝" in tool_msg["content"]
    assert "过于宽泛" in tool_msg["content"] or "不可授权" in tool_msg["content"]
    # 审计记录完整保留了试图执行的命令原文
    assert any("rm -rf /" in e["detail"] for e in task.history if e["kind"] == "file_change")
