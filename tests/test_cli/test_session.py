"""CLI 测试（自 test_cli.py 拆分，2026-09-11）。

本模块：test_session。"""

from wovra import task as task_module
from wovra.task import Task

# 共享夹具/工具（_helpers.py 是原文件的公共头部）
from ._helpers import *  # noqa: F401,F403

def test_resolve_numeric_id_maps_to_recency_order(monkeypatch, tmp_path):
    _use_tmp_root(monkeypatch, tmp_path)
    first_id = _seed_task("较早", updated_at="2020-01-01T00:00:00")
    _seed_task("较晚")

    from wovra.cli import _resolve_task_id

    # 编号 1 = 最近更新的任务
    assert _resolve_task_id("1") != first_id
    # 完整 id 原样通过
    assert _resolve_task_id(first_id) == first_id
    # 超范围编号友好报错
    try:
        _resolve_task_id("99")
    except SystemExit as e:
        assert "编号 99 不存在" in str(e)
    else:
        raise AssertionError("应该以 SystemExit 报错")


def test_session_lock_rejects_live_holder_and_cleans_stale(tmp_path):
    """会话锁：活进程持锁 → 拒绝；死进程的陈旧锁 → 清除后放行。"""
    import os as _os

    from wovra import task as task_module
    from wovra.cli import _acquire_session_lock
    from wovra.task import Task

    monkeypatch_root = tmp_path
    original_root = task_module.TASKS_ROOT
    task_module.TASKS_ROOT = monkeypatch_root
    try:
        task = Task.create(goal="锁测试")
        task.save()

        # 当前测试进程持有锁（存活）→ 第二次获取必须被拒
        _acquire_session_lock(task)
        try:
            _acquire_session_lock(task)
        except SystemExit as e:
            assert "正在另一个进程中使用" in str(e)
        else:
            raise AssertionError("活进程持锁时应拒绝")

        # 持锁进程"死亡"（伪造一个必然不存在的 PID）→ 陈旧锁清除后放行
        dead = tmp_path / task.id / ".lock"
        dead.write_text("999999999", encoding="utf-8")
        _acquire_session_lock(task)  # 不应抛异常
        assert dead.read_text() == str(_os.getpid())  # 锁被当前进程重新持有
    finally:
        task_module.TASKS_ROOT = original_root


def test_resolve_mode_defaults_and_persistence(monkeypatch, tmp_path):
    """模式解析：显式 --mode > 会话记录 > 默认 managed；切换写回会话。"""
    _use_tmp_root(monkeypatch, tmp_path)
    from wovra.cli import _resolve_mode

    task = Task.create(goal="g")
    task.save()
    assert _resolve_mode(None, task) == "managed"
    assert task.mode == "managed"

    task.mode = "baseline"
    task.save()
    assert _resolve_mode(None, task) == "baseline"  # 恢复时沿用会话记录
    assert _resolve_mode("managed", task) == "managed"  # 显式指定优先
    assert task.mode == "managed"  # 切换已写回


def test_resume_command_carries_baseline_mode():
    """续用命令：baseline 会话带 --mode；managed 是默认值可省略。"""
    from wovra.cli import _resume_command

    task = Task.create(goal="g")
    task.mode = "baseline"
    assert _resume_command(task) == f"wovra chat {task.id} --mode baseline"
    task.mode = "managed"
    assert _resume_command(task) == f"wovra chat {task.id}"


def test_revive_failed_round_makes_it_resumable(monkeypatch, tmp_path):
    r"""失败轮要能续跑，且两个前端**共用同一份实现**（2026-09-24）。

    轮因异常（ReadTimeout/断网）收成 `failed` 时，事件与花费都在、只缺一个最终
    回答——用户敲 `\c` 或点「继续」就是要接着干。serve 侧 2026-09-21 修过，
    CLI 一直只认 `""`/`open`，于是**同一份磁盘状态两个前端行为相反**。
    现在两侧都走 `revive_failed_round`，这条钉住它的行为。
    """
    from wovra.cli.session import has_open_round, revive_failed_round

    class _Agent:
        def __init__(self, task):
            self.task = task
            self.rounds = [{"seq": 3, "end_state": "failed",
                            "fail_reason": "ReadTimeout: 读超时", "events": [{"a": 1}]}]
            self.persisted = 0

        def _persist_rounds(self):
            self.persisted += 1

    task = Task.create(goal="g")
    agent = _Agent(task)
    assert not has_open_round(agent), "失败轮本来不算开放"

    assert revive_failed_round(agent) is True
    last = agent.rounds[-1]
    assert last["end_state"] == "open", last
    # 痕迹留着：失败原因与轮内事件一字不动（续跑后还能查为什么失败过）
    assert last["fail_reason"] == "ReadTimeout: 读超时"
    assert last["events"] == [{"a": 1}]
    assert any(e["kind"] == "resume" and "由失败态转为可续跑" in e["detail"]
               for e in task.history), task.history
    assert agent.persisted == 1, "转完要落盘，否则重开会话又变回 failed"
    assert has_open_round(agent) is True, "转完就该能续"

    # 幂等：已 open 的轮不再转、不再留痕
    before = len(task.history)
    assert revive_failed_round(agent) is False
    assert len(task.history) == before


def test_revive_failed_round_ignores_completed_and_empty(monkeypatch, tmp_path):
    """已完成轮 / 没有轮：都不动（别把闭合的轮改回开放的）。"""
    from wovra.cli.session import has_open_round, revive_failed_round

    class _Agent:
        def __init__(self, rounds):
            self.task = Task.create(goal="g")
            self.rounds = rounds

        def _persist_rounds(self):
            raise AssertionError("不该落盘")

    done = _Agent([{"seq": 1, "end_state": "completed", "events": []}])
    assert revive_failed_round(done) is False
    assert done.rounds[-1]["end_state"] == "completed", "闭合轮不许被改回开放"
    assert has_open_round(done) is False

    empty = _Agent([])
    assert revive_failed_round(empty) is False
    assert has_open_round(empty) is False


def test_cli_console_encoding_guard_is_installed(monkeypatch):
    """CLI 导入期要给 stdout/stderr 装 UTF-8 兜底（2026-09-24）。

    中文 Windows 控制台默认 GBK，而本项目满屏中文——实测 `PYTHONIOENCODING=gbk
    python -m wovra help` **整屏乱码**（用户报告的原话就是"怎么总是乱码"）。

    **不能只断言"当前 encoding 不是 gbk"**：pytest 抓走 stdout 时本来就不是 GBK，
    那样断言在撤掉兜底后照样绿（第一版就是这么写的，被 revert-验证照出来）。
    这里把 stdout 换成**真的 GBK 流**再重新导入 `wovra.cli`，看兜底有没有把它掰
    成 UTF-8——那才是它真正要干的事。
    """
    import importlib
    import io
    import sys

    fake = io.TextIOWrapper(io.BytesIO(), encoding="gbk", errors="strict",
                            newline="")
    monkeypatch.setattr(sys, "stdout", fake)
    monkeypatch.setattr(sys, "stderr", fake)
    try:
        importlib.reload(importlib.import_module("wovra.cli"))
    finally:
        pass

    enc = (sys.stdout.encoding or "").lower()
    assert "gbk" not in enc and "cp936" not in enc, (
        f"编码兜底没生效：GBK 流仍是 {enc}——`wovra help` 会整屏乱码"
    )
    assert sys.stdout.errors == "replace", f"errors 策略不对：{sys.stdout.errors}"

    # 而且要能真写出中文（不是只改了属性）
    sys.stdout.write("Wovra 中文输出\n")
    sys.stdout.flush()
