"""wovra serve 的契约测试：派生函数 + HTTP 冒烟（本机回环，零模型）。"""

import base64
import json
import re
import sys
import threading
import urllib.request
from pathlib import Path

import pytest

from wovra import serve
from wovra import task as task_module
from wovra import views as views_module


def test_execute_turn_failure_closes_round_as_failed(tmp_path, monkeypatch):
    """轮内异常 → 轮收成 `failed` 并落原因（2026-09-20 修）。

    原先 `_execute_turn` 的 `except Exception` 只写 job 状态，轮留在 `open`；
    而"末轮未闭合"会永久点亮前端的"运行中/回答中"——job 早已失败却表现为
    "一直回答中、什么都不输出"（实测会话 20260920-194452-95c01e）。
    """
    tasks = tmp_path / "tasks"
    (tasks / "s1").mkdir(parents=True)
    # 工作区要真实存在（绑定闸门会校验），并由下面 patch 的 is_bound 满足
    (tmp_path / "ws").mkdir()
    task = {"id": "s1", "goal": "g", "status": "in_progress",
            "workspace": str(tmp_path / "ws"), "mode": "managed",
            "registry": [{"id": "Main", "name": "主agent"}],
            "rounds": [{"seq": 1, "end_state": "open", "active_view": "Main",
                        "events": [], "user_input": {"original": "x"}}],
            "history": []}
    (tasks / "s1" / "task.json").write_text(
        json.dumps(task, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(task_module, "TASKS_ROOT", tasks)

    class _Boom:
        """最小 agent：`run` 抛错；`finalize_round` 用**真实语义**（改终态并落盘）。"""

        def __init__(self, task):
            self.task = task
            self.current_round = None
            self.rounds = task.rounds
            self.async_organization = True

        def run(self, *_a, **_k):
            # 模拟"第 3 次模型调用抛错"：轮已经开着、事件已落，然后异常
            self.current_round = {"seq": 1, "end_state": "open", "events": []}
            self.rounds = self.task.rounds = [self.current_round]
            raise RuntimeError("模拟模型调用失败")

        def finalize_round(self, end_state="open"):
            if self.current_round is None:
                return
            self.current_round["end_state"] = str(end_state)
            self.current_round = None
            self.task.save()

        def organize_backlog(self):
            pass

    boom = _Boom(task_module.Task.load("s1"))
    monkeypatch.setattr(serve, "_build_turn_agent", lambda task: boom)
    monkeypatch.setattr(serve, "_JOBS", {"j1": {"job_id": "j1", "task_id": "s1",
                                                "status": "queued", "live": []}})
    # 工作区绑定闸门：本用例测的是"轮内异常"，绑定本身由别的用例覆盖——
    # 这里让 is_bound/workspace_root 与声明的目录一致，流程才走得到 run()。
    from wovra.tools import safety as _safety
    monkeypatch.setattr(_safety, "is_bound", lambda: True)
    monkeypatch.setattr(_safety, "workspace_root", lambda: str(Path(task["workspace"]).resolve()))
    serve._execute_turn("j1", "s1", "自检")

    saved = json.loads((tasks / "s1" / "task.json").read_text(encoding="utf-8"))
    last = saved["rounds"][-1]
    assert last["end_state"] == "failed"          # 不再永远留在 open
    assert "模拟模型调用失败" in str(last.get("fail_reason") or "")
    assert serve._JOBS["j1"]["status"] == "error"


def test_resume_after_failed_round_reopens_it(tmp_path, monkeypatch):
    """**失败轮也能续跑**（2026-09-21 修，用户报"R4 已失败 · 点继续没反应"）。

    轮因异常收成 `failed` 后，`resume()` 只认 open 轮 → `/c` 直接抛
    "没有可继续的开放轮次"，前端那个「继续」按钮点了等于没点。现在续跑前
    先把 `failed` 转回 `open`（事件与花费一字不动，`fail_reason` 留作痕迹）。
    """
    tasks = tmp_path / "tasks"
    (tasks / "s1").mkdir(parents=True)
    (tmp_path / "ws").mkdir()
    task = {"id": "s1", "goal": "g", "status": "in_progress",
            "workspace": str(tmp_path / "ws"), "mode": "managed",
            "registry": [{"id": "Main", "name": "主agent"}],
            "rounds": [{"seq": 1, "end_state": "failed", "active_view": "Main",
                        "events": [], "user_input": {"original": "x"},
                        "fail_reason": "ReadTimeout: The read operation timed out"}],
            "history": []}
    (tasks / "s1" / "task.json").write_text(
        json.dumps(task, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(task_module, "TASKS_ROOT", tasks)

    seen: dict = {}

    class _Resumable:
        """最小 agent：记录续跑时看到的轮状态，并把它干到闭合。"""

        def __init__(self, task):
            self.task = task
            self.rounds = task.rounds
            self.current_round = None
            self.async_organization = True

        def resume(self, **_kw):
            last = self.rounds[-1]
            seen["state_at_resume"] = last.get("end_state")
            last["end_state"] = "completed"
            self.task.save()
            return "接着干完了"

        def organize_backlog(self):
            pass

        def _persist_rounds(self):
            self.task.rounds = self.rounds
            self.task.save()

    agent = _Resumable(task_module.Task.load("s1"))
    monkeypatch.setattr(serve, "_build_turn_agent", lambda task: agent)
    monkeypatch.setattr(serve, "_JOBS", {"j1": {"job_id": "j1", "task_id": "s1",
                                                "status": "queued", "live": []}})
    from wovra.tools import safety as _safety
    monkeypatch.setattr(_safety, "is_bound", lambda: True)
    monkeypatch.setattr(_safety, "workspace_root",
                        lambda: str(Path(task["workspace"]).resolve()))

    serve._execute_turn("j1", "s1", None)          # content=None = /c 续跑

    # 续跑那一刻轮已被转回 open（否则 resume 会拒绝）
    assert seen["state_at_resume"] == "open"
    saved = json.loads((tasks / "s1" / "task.json").read_text(encoding="utf-8"))
    assert saved["rounds"][-1]["end_state"] == "completed"
    assert serve._JOBS["j1"]["status"] == "done"
    # 失败原因留作痕迹，不因续跑被抹掉
    assert saved["rounds"][-1].get("fail_reason")


def test_round_seq_for_treats_failed_as_resumable():
    """续跑的**轮号预报**要把 failed 算成"可接着干"——否则前端挂不上直播块。"""
    class _A:
        rounds = [{"seq": 7, "end_state": "failed"}]
    assert serve._round_seq_for(_A(), None) == 7

    class _B:
        rounds = [{"seq": 3, "end_state": "completed"}]
    assert serve._round_seq_for(_B(), None) == 0


def test_session_meta_running_needs_live_job(server, tmp_path, monkeypatch):
    """`running` 只认活动作业；末轮未闭合不再冒充"运行中"（2026-09-20 修）。"""
    code, body = _get(server + "/api/sessions/s1")
    assert code == 200
    # fixture 的 s1 没有 rounds → 没在跑
    assert body["running"] is False
    # 造一个"末轮 open、但没有作业"的会话 → running 仍为 False（关键回归点）
    t = _fake_task()
    t["rounds"] = [{"seq": 1, "end_state": "open", "events": []}]
    (tmp_path / "tasks" / "s1" / "task.json").write_text(
        json.dumps(t, ensure_ascii=False), encoding="utf-8")
    code, body = _get(server + "/api/sessions/s1")
    assert code == 200
    assert body["running"] is False               # 不再被 open 轮点亮
    assert body["round_open"] is True             # 但如实报出"未闭合"（驱动续跑条）


def test_parse_llm_call_full_row():
    row = serve.parse_llm_call(
        "[working] prompt=5,226 cached=0 miss=5,226 completion=185 "
        "ttft=2.0s dur=2.7s finish=tool_calls"
    )
    assert row["purpose"] == "working"
    assert row["prompt"] == 5226 and row["cached"] == 0 and row["miss"] == 5226
    assert row["completion"] == 185
    assert row["ttft"] == 2.0 and row["dur"] == 2.7
    assert row["finish"] == "tool_calls"


def test_parse_llm_call_rejects_other_kinds():
    assert serve.parse_llm_call("[managed] steps=60 context=40,262") is None
    assert serve.parse_llm_call("") is None


def test_usage_totals_aggregates():
    history = [
        {"kind": "llm_call", "time": "t1",
         "detail": "[working] prompt=100 cached=90 miss=10 completion=5 ttft=1.0s finish=stop"},
        {"kind": "llm_call", "time": "t2",
         "detail": "[working] prompt=200 cached=100 miss=100 completion=8 ttft=2.0s finish=tool_calls"},
        {"kind": "usage", "detail": "不是 llm_call 行，跳过"},
    ]
    totals = serve.usage_totals(history)
    assert totals["calls"] == 2
    assert totals["prompt"] == 300 and totals["cached"] == 190 and totals["miss"] == 110
    assert totals["ttft_sum"] == 3.0
    assert totals["finish"] == {"stop": 1, "tool_calls": 1}
    assert len(totals["rows"]) == 2


def test_usage_totals_ttft_work_only_and_no_first_excluded():
    """TTFT 均值的口径（2026-09-15 用户报"虚大"）：

    * **只算干活轮**：整理/分域的批量调用输入 8–20 万 tok，首字本来就有
      15–123s（实测 orgtest 一条 123.3s），平均进来就虚高；
    * **没有首字的调用不是延迟样本**（`nofirst=1`，空响应/被护栏切断那种），
      它此前会以"全程耗时"冒充 TTFT 混进均值。
    """
    history = [
        {"kind": "llm_call",
         "detail": "[working] prompt=100 cached=0 miss=100 completion=5 ttft=4.0s dur=5.0s"},
        {"kind": "llm_call",
         "detail": "[organization] prompt=80,000 cached=0 miss=80,000 completion=9,000 "
                   "ttft=123.3s dur=147.4s finish=tool_calls"},
        {"kind": "llm_call",
         "detail": "[working] prompt=200 cached=0 miss=200 completion=0 ttft=0.0s dur=47.0s nofirst=1"},
        {"kind": "llm_call",
         "detail": "[working] prompt=300 cached=0 miss=300 completion=8 ttft=6.0s dur=7.0s"},
    ]
    totals = serve.usage_totals(history)
    assert totals["calls"] == 4
    assert totals["nofirst"] == 1
    assert abs(totals["ttft_sum"] - (4.0 + 123.3 + 6.0)) < 1e-6    # 没有首字的不进和
    assert totals["ttft_work_n"] == 2                              # 两个干活轮样本
    assert abs(totals["ttft_work_sum"] - 10.0) < 1e-6
    assert totals["ttft_work_sum"] / totals["ttft_work_n"] == 5.0  # 均值 = 5.0（不是 33.3）


def test_tool_call_count_counts_each_invocation_not_results():
    """工具调用数 = history 里 `tool_call` 行数（逐调用落账，并行批次一行一条）。

    顶部六格用它替代"总步数"：一步（一次 LLM 交互）可以并行调多个工具，
    `工具调用 / LLM 调用` 的比值就是并行度。`tool_result`、`usage` 等其它
    kind 一概不算。
    """
    history = [
        {"kind": "tool_call", "detail": "read_file({...})"},
        {"kind": "tool_result", "detail": "read_file -> ..."},
        {"kind": "tool_call", "detail": "glob_files({...})"},
        {"kind": "tool_call", "detail": "search_files({...})"},
        {"kind": "llm_call", "detail": "[working] prompt=1 cached=0 miss=1 completion=1 ttft=1.0s"},
        {"kind": "usage", "detail": "[managed] steps=1"},
    ]
    assert serve.tool_call_count(history) == 3
    assert serve.tool_call_count(None) == 0
    assert serve.tool_call_count([]) == 0


def _fake_task() -> dict:
    return {
        "id": "s1", "goal": "测试目标", "status": "in_progress",
        "workspace": "C:/x/proj", "mode": "managed",
        "created_at": "2026-09-12T10:00:00", "updated_at": "2026-09-12T11:00:00",
        "task_state": {"escalations": ["等拍板"], "experiments": []},
        "todo": {"milestone": {"goal": "大步一"}, "steps": [{"done": False}]},
        "registry": [{"id": "A", "name": "主agent", "status": "active", "inbox": []}],
        "history": [{"kind": "llm_call", "time": "t1",
                     "detail": "[working] prompt=100 cached=90 miss=10 completion=5 "
                               "ttft=1.0s finish=stop"},
                    {"kind": "usage", "time": "t2",
                     "detail": "[managed] steps=5 context=50,000 prompt=45,000 "
                               "completion=1,200 缓存命中 43,000 tok（95.6%） "
                               "未命中 2,000 tok（4.4%）"
                               " by=[Main steps=5 prompt=45,000 cached=43,000"
                               " miss=2,000 completion=1,200]"},
                    {"kind": "usage", "time": "t3",
                     "detail": "[managed] steps=2 context=60,000 prompt=30,000 "
                               "completion=800 缓存命中 29,000 tok 未命中 1,000 tok"},
                    {"kind": "usage", "time": "t4",
                     "detail": "[managed] steps=2 context=70,000 prompt=20,000 "
                               "completion=300 缓存命中 19,000 tok 未命中 1,000 tok"},
                    # 维护批量调用：输入巨大、首字必然慢（实测一条 123.3s）——
                    # 顶部六格的 TTFT 均值必须**只**算干活轮，不能把它平均进去
                    {"kind": "llm_call", "time": "t5",
                     "detail": "[organization] prompt=83,000 cached=0 miss=83,000 "
                               "completion=10,000 ttft=123.3s dur=147.4s finish=tool_calls"},
                    # 工具调用：`tool_call` 行**逐调用**落账（并行批次也一行一条），
                    # `tool_result` 不算调用（顶部六格"工具调用"数它）
                    {"kind": "tool_call", "time": "t6",
                     "detail": "read_file({\"path\": \"a.py\"})"},
                    {"kind": "tool_result", "time": "t7",
                     "detail": "read_file -> print(1)"},
                    {"kind": "tool_call", "time": "t8",
                     "detail": "glob_files({\"pattern\": \"*\"})"}],
        "rounds": [
            {"seq": 1, "user_input": {"original": "干活"}, "end_state": "completed",
             "org_state": "done", "org_generation": 1, "steps_used": 7,
             "domains": [{"name": "工具层", "file_domains": ["src/"]}],
             "events": [{"id": "R1-E01", "type": "user", "status": "",
                         "timestamp": "2026-09-12T10:59:14",
                         "thinking": "推理全文",
                         "message": {"role": "user", "content": "干活"}}],
             "blocks": [{"id": "R1-B1", "file": "a.py", "kind": "file",
                         "events": ["R1-E01"]}]},
            {"seq": 2, "user_input": {"original": "继续"}, "end_state": "open",
             "org_state": "", "steps_used": 2, "events": []},
        ],
    }


def test_session_summary_derives_org_and_usage():
    s = serve.session_summary("s1", _fake_task())
    assert s["goal"] == "测试目标" and s["rounds"] == 2
    assert s["org"] == {"done": 1, "pending": 0, "failed": 0, "raw": 1}
    assert s["escalations"] == 1 and s["todo_milestone"] == "大步一"
    assert s["usage"]["calls"] == 2 and s["usage"]["prompt"] == 100 + 83000
    assert s["tools"] == 2                     # 工具调用次数（tool_result 不算）
    assert s["last_round"] == {"seq": 2, "events": 0, "end_state": "open"}


def test_session_meta_strips_events_keeps_blocks():
    meta = serve.session_meta("s1", _fake_task())
    assert meta["round_list"][0]["events"] == 1          # 事件只留计数
    assert meta["round_list"][0]["t0"] == "2026-09-12T10:59:14"  # 首末事件时间
    assert meta["round_list"][0]["t1"] == "2026-09-12T10:59:14"
    assert meta["round_list"][1]["t0"] == ""             # 无事件轮不瞎编
    assert meta["round_list"][0]["blocks"][0]["id"] == "R1-B1"
    assert meta["registry"][0]["id"] == "A"
    assert "escalations" in meta["task_state"]


def test_http_context_dump(tmp_path, monkeypatch):
    """上下文对照：raw = 全量原文；view = 当前装配视图。"""
    import json as _json
    from dataclasses import asdict as _asdict
    from wovra.task import Task
    tasks = tmp_path / "tasks3"
    (tasks / "c1").mkdir(parents=True)
    task = Task(id="c1", goal="读文档", workspace=str(tmp_path))
    task.rounds = [{
        "seq": 1, "user_input": {"original": "读一下"},
        "events": [
            {"id": "R1-E01", "type": "user", "truncated": "读一下",
             "message": {"role": "user", "content": "读一下"}},
            {"id": "R1-E02", "type": "final_answer", "truncated": "读完了",
             "message": {"role": "assistant", "content": "读完了，结论是 X"}},
        ],
        "end_state": "completed", "org_state": "done",
    }]
    (tasks / "c1" / "task.json").write_text(
        _json.dumps(_asdict(task), ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(task_module, "TASKS_ROOT", tasks)
    raw = serve.context_dump("c1", "raw")
    assert raw["available"] and raw["mode"] == "raw"
    assert raw["messages"][0]["content"] == "读一下"
    assert "未经整理" in raw["note"]
    view = serve.context_dump("c1", "view")
    assert view["available"] and view["mode"] == "view"
    assert view["count"] >= 1 and view["total_chars"] > 0
    assert serve.context_dump("ghost", "raw") is None


def test_round_meta_exposes_split_result():
    """分域结果透出：已落实字段 + 未落实 pending_org 都要能看见。"""
    data = _fake_task()
    data["rounds"][0].pop("domains", None)     # 走"尚未落实的 pending_org"这条路
    data["rounds"][0]["pending_org"] = {
        "domains": [{"name": "工具层", "description": "守卫与审批",
                     "files": ["src/wovra/tools/permissions.py"],
                     "chat_block_ids": ["R1-B7"]}],
        "unassigned": {"block_ids": ["R1-B9"], "reason": "纯聊天"},
    }
    meta = serve.session_meta("s1", data)
    sp = meta["round_list"][0]["split"]
    assert sp["domains"][0]["name"] == "工具层"
    assert sp["domains"][0]["files"] == ["src/wovra/tools/permissions.py"]
    assert sp["domains"][0]["chat_block_ids"] == ["R1-B7"]
    assert sp["unassigned"] == ["R1-B9"]      # 新口径：块 ID 列表（前端直接渲染）
    assert sp["live_files"] == []             # 该夹具没有"写过的"文件块
    assert sp["pending"] is True
    assert meta["round_list"][1]["split"] is None      # 无分域数据的轮不编造


def test_round_meta_tolerates_legacy_split_product():
    """老会话兼容：unassigned 直接是列表、域只给 file_domains 也不许崩。"""
    data = _fake_task()
    data["rounds"][0]["split_assessment"] = {
        "splittable": True, "reason": "两条独立工作线"}
    data["rounds"][0]["domains"] = [
        {"name": "工具层", "file_domains": ["src/wovra/tools"]}]
    data["rounds"][0]["unassigned"] = ["R1-B9"]
    sp = serve.session_meta("s1", data)["round_list"][0]["split"]
    assert sp["assessment"]["splittable"] is True
    assert sp["domains"][0]["file_domains"] == ["src/wovra/tools"]
    assert sp["unassigned"] == ["R1-B9"]


def test_pending_views_preview_is_readonly(tmp_path, monkeypatch):
    """待生效预览：内存模拟生效能物化域视图，且**不改动会话文件**。"""
    import json as _json
    from dataclasses import asdict as _asdict
    from wovra.task import Task
    tasks = tmp_path / "tasks4"
    (tasks / "p1").mkdir(parents=True)
    task = Task(id="p1", goal="g", workspace=str(tmp_path))
    task.rounds = [{
        "seq": 1, "user_input": {"original": "干活"},
        "events": [{"id": "R1-E01", "type": "user", "truncated": "干活",
                    "message": {"role": "user", "content": "干活"}}],
        "end_state": "completed", "org_state": "done",
        "pending_org": {
            "domains": [{"name": "域甲", "description": "d",
                         "file_domains": ["a.py"]}],
            "split_assessment": {"splittable": True, "reason": "r"},
        },
    }]
    tf = tasks / "p1" / "task.json"
    tf.write_text(_json.dumps(_asdict(task), ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(task_module, "TASKS_ROOT", tasks)
    out = serve.pending_views("p1")
    assert out is not None and "agents" in out
    # 预览绝不"生效"：产物仍留在暂存区、域未写进轮、注册表未长条目
    # （Task.load 自身的块迁移可能重排文件格式，那是幂等的既有行为）
    after = _json.loads(tf.read_text(encoding="utf-8"))
    assert after["rounds"][0].get("pending_org")
    assert not after["rounds"][0].get("domains")
    assert after["registry"] == []          # 注册表未被写入新域（夹具本就是空的）
    assert serve.pending_views("ghost") is None


def test_view_sizes_carries_window_and_caliber(tmp_path, monkeypatch):
    """「重组后分给每个 agent 多少」**登记完就能算**，不必等一轮对话。

    用户口径（2026-09-13）："我重组上下文，给每个 agent 分了多少内容？不是分完
    agent 就知道了吗？非得新消息干嘛？不知道准确 tok，不能拿字符推算吗？"——
    视图字节本来就从 rounds+registry 确定性派生，故投影随时可算；而且估算与
    运行时**同一把尺子**（tiktoken），不是拍脑袋。投影要"占窗口多少"就得给
    分母（未运行过的条目注册表 `window=0`），尺子也要如实交代。
    """
    import json as _json
    from dataclasses import asdict as _asdict
    from wovra.task import Task
    tasks = tmp_path / "tasks5"
    (tasks / "s1").mkdir(parents=True)
    task = Task(id="s1", goal="g", workspace=str(tmp_path))
    task.rounds = [{
        "seq": 1, "user_input": {"original": "干活"},
        "events": [{"id": "R1-E01", "type": "user", "truncated": "干活",
                    "message": {"role": "user", "content": "干活"}}],
        "end_state": "completed", "org_state": "done",
        "pending_org": {
            "domains": [{"name": "域甲", "description": "d",
                         "file_domains": ["a.py"]}],
            "split_assessment": {"splittable": True, "reason": "r"},
        },
    }]
    (tasks / "s1" / "task.json").write_text(
        _json.dumps(_asdict(task), ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(task_module, "TASKS_ROOT", tasks)

    d = serve.view_sizes("s1")
    assert d is not None
    assert d["window"] == 1_000_000            # 投影的分母（模型窗口）
    assert d["basis"].startswith(("tiktoken", "heuristic"))   # 尺子摆明
    assert d["agents"] and all("tokens" in a for a in d["agents"])
    assert any(a["is_main"] for a in d["agents"])


def test_view_sizes_cached_until_task_file_changes(tmp_path, monkeypatch):
    """投影按 task.json 的 (mtime_ns, size) 缓存——**文件没变不许重算**。

    为什么必须缓存（2026-09-13 实测）：这个投影要真装配每个视图（1.8–3.1s），
    而前端每切一次会话就拉一次；请求在算的途中被浏览器中止连接，`_json` 写回
    时抛 `ConnectionAbortedError`，几十段 traceback 刷屏、看着像服务崩了。
    """
    import json as _json
    from dataclasses import asdict as _asdict
    from wovra.task import Task
    tasks = tmp_path / "tasks6"
    (tasks / "s1").mkdir(parents=True)
    task = Task(id="s1", goal="g", workspace=str(tmp_path))
    task.rounds = [{"seq": 1, "user_input": {"original": "干活"}, "events": [],
                    "end_state": "completed", "org_state": "done"}]
    tf = tasks / "s1" / "task.json"
    tf.write_text(_json.dumps(_asdict(task), ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(task_module, "TASKS_ROOT", tasks)

    calls = {"n": 0}
    real = serve.pending_views

    def counting(tid, *a, **k):
        calls["n"] += 1
        return real(tid, *a, **k)

    monkeypatch.setattr(serve, "pending_views", counting)
    serve._VIEW_SIZES_CACHE.clear()
    first = serve.view_sizes("s1")
    assert serve.view_sizes("s1") == first
    assert calls["n"] == 1                       # 第二次命中缓存，没重算

    tf.write_text(tf.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    serve.view_sizes("s1")
    assert calls["n"] == 2                       # 文件一变就重算
    serve._VIEW_SIZES_CACHE.clear()


def test_json_and_bytes_tolerate_client_abort(monkeypatch):
    """客户端中止连接（刷新/切会话：Windows 上是 WinError 10053）**不是错误**。

    实测用户贴了一大片 `ConnectionAbortedError` traceback 来问"这是怎么回事"：
    `wfile.write` 时对端已经走了。HTTP 服务对此的常态做法是闭嘴收场——真错误
    照旧打（`_Server.handle_error` 只放过"对端已走"这一族）。
    """
    class _Boom:
        def write(self, _body):
            raise ConnectionAbortedError(
                10053, "你的主机中的软件中止了一个已建立的连接")

    h = serve._Handler.__new__(serve._Handler)
    h.wfile = _Boom()
    h.send_response = lambda *a, **k: None
    h.send_header = lambda *a, **k: None
    h.end_headers = lambda: None
    serve._Handler._json(h, {"ok": True})            # 不抛 = 通过
    serve._Handler._bytes(h, b"x", "text/plain")     # 不抛 = 通过

    # handle_error 只放过"对端已走"这一族；真错误必须照旧上报，不许吞
    from http.server import ThreadingHTTPServer
    passed: list = []
    monkeypatch.setattr(ThreadingHTTPServer, "handle_error",
                        lambda self, request, addr: passed.append(addr))
    server = serve._Server.__new__(serve._Server)
    try:
        raise ConnectionAbortedError(10053, "gone")
    except ConnectionAbortedError:
        serve._Server.handle_error(server, None, ("127.0.0.1", 1))
    assert passed == []                               # 对端已走：静默
    try:
        raise ValueError("真错误")
    except ValueError:
        serve._Server.handle_error(server, None, ("127.0.0.1", 1))
    assert passed == [("127.0.0.1", 1)]               # 真错误：照旧上报


def test_todo_log_derives_calls():
    """计划页流水：从轮事件抽 todo 调用（动作/文本/结果配对）。"""
    data = _fake_task()
    data["rounds"][0]["events"] += [
        {"id": "R1-E02", "type": "tool_call", "timestamp": "2026-09-12T10:59:20",
         "message": {"role": "assistant", "content": "", "tool_calls": [
             {"id": "t1", "type": "function", "function": {
                 "name": "todo", "arguments": '{"action": "push", "text": "写单测"}'}}]}},
        {"id": "R1-E03", "type": "tool_result", "timestamp": "2026-09-12T10:59:21",
         "message": {"role": "tool", "tool_call_id": "t1", "content": "已加入小步"}},
    ]
    log = serve.todo_log(data)
    assert len(log) == 1
    assert log[0]["action"] == "push" and log[0]["text"] == "写单测"
    assert log[0]["result"] == "已加入小步" and log[0]["seq"] == 1


def test_session_meta_corrects_legacy_window():
    """旧数据把水位 100K 存成 registry window——投影层即时校正为真实窗口。"""
    data = _fake_task()
    data["registry"][0]["window"] = 100_000
    meta = serve.session_meta("s1", data)
    assert meta["registry"][0]["window"] == 1_000_000


def test_session_meta_keeps_unobserved_window_at_zero():
    """`window=0` 是"这个 agent 一次都没跑过"的事实，不许补成默认窗口。

    实测误读（会话 20260913-125849-2963df）：刚登记的 4 个域一个都没运行，
    投影层补上 1M 后页面显示 `0/1M（0.00%）`，被读成"窗口空着没用"。真值
    `window=0` → 前端显示「未运行（无观测）」。
    """
    data = _fake_task()
    data["registry"] = [{"id": "Main", "name": "主agent", "status": "active",
                         "inbox": [], "ctx_cur": 235398, "window": 1_000_000},
                        {"id": "A", "name": "探针域", "status": "dormant",
                         "inbox": [], "ctx_cur": 0, "ctx_peak": 0, "window": 0}]
    meta = serve.session_meta("s1", data)
    by_id = {e["id"]: e for e in meta["registry"]}
    assert by_id["Main"]["window"] == 1_000_000
    assert by_id["A"]["window"] == 0                     # 未观测就是未观测


def test_session_meta_surfaces_cross_entry_registry_defects():
    """旧分域留下的归属重叠**只报不改**（用户口径：旧会话原样保留），
    但一个文件同时挂在两个 agent 名下这件事不许静默躺在页面上。"""
    data = _fake_task()
    data["registry"] = [
        {"id": "Main", "name": "主agent", "status": "active", "inbox": [],
         "files": ["output/_p1.py"]},
        {"id": "D", "name": "探针域", "status": "dormant", "inbox": [],
         "files": ["output/_p1.py"]},
    ]
    meta = serve.session_meta("s1", data)
    assert len(meta["registry_defects"]) == 1
    assert "output/_p1.py" in meta["registry_defects"][0]
    assert data["registry"][0]["files"] == ["output/_p1.py"]   # 数据未改写

    clean = _fake_task()
    assert serve.session_meta("s1", clean)["registry_defects"] == []


def test_round_detail_flattens_events():
    d = serve.round_detail(_fake_task(), 1)
    assert d["user_input"] == "干活"
    assert d["events"][0] == {"id": "R1-E01", "type": "user",
                              "agent": "Main",     # 轮内逐事件归属（route_to 后换手）
                              "time": "2026-09-12T10:59:14",
                              "thinking": "推理全文", "status": "",
                              "role": "user", "content": "干活",
                              "tool_calls": None, "tool_call_id": None}
    assert d["blocks"][0]["file"] == "a.py"
    assert serve.round_detail(_fake_task(), 99) is None


def test_event_agents_handover_at_route_call():
    """换手点 = `route_to` 的**工具调用事件之后**（调用者执行了那次调用）。

    与 `views.round_step_segments`（步数分段）**同一套判据、同一处实现**：
    调用与它的结果归路由方，其后的事件归接手方。否则会出现"这一步算 A 的步、
    气泡却挂在 B 名下"。
    """
    r = {"seq": 1, "active_view": "A", "events": [
        {"id": "R1-E01", "type": "user",
         "message": {"role": "user", "content": "干活"}},
        {"id": "R1-E02", "type": "tool_call",
         "message": {"role": "assistant", "content": "", "tool_calls": [
             {"id": "c1", "function": {"name": "route_to",
                                       "arguments": '{"agent": "A"}'}}]}},
        {"id": "R1-E03", "type": "tool_result",
         "message": {"role": "tool", "tool_call_id": "c1", "content": "已转交"}},
        {"id": "R1-E04", "type": "tool_call",
         "message": {"role": "assistant", "content": "", "tool_calls": [
             {"id": "c2", "function": {"name": "read_file", "arguments": "{}"}}]}},
    ]}
    assert serve._event_agents(r, "Main") == ["Main", "Main", "A", "A"]
    # 同一轮的步数分段也照这条线切（一个来源，两处消费）
    assert views_module.round_step_segments(r) == [("Main", 1), ("A", 1)]


def test_round_usage_map_steps_signature():
    """老数据（**没有时间戳、行里也没有轮号**）→ 保留步数签名归一路径。

    这是最后退路：它依赖 `steps_used` 与实际步数一致，一旦不符整条链错位
    （§59 的 R13 就是这样丢的），故只用于"救老账"。
    """
    data = _fake_task()
    for h in data["history"]:
        if h.get("kind") == "usage":
            h["time"] = ""                      # 无时间戳 → 走签名归一路径
    m = serve.round_usage_map(data)
    assert m[1]["calls"] == 2 and m[1]["prompt"] == 75000
    assert m[1]["cached"] == 72000 and m[1]["miss"] == 3000
    assert m[1]["completion"] == 2000 and m[1]["context"] == 60000
    assert m[1]["steps"] == 7                       # 结算覆盖步数
    # 分账实记（夹具里 t2 那行尾带了 by= 段）：轮的总消费 = 各调用方之和
    assert m[1]["by_agent"]["Main"]["prompt"] == 45000
    assert m[1]["by_agent"]["Main"]["steps"] == 5
    assert m[2] == {"steps": 2, "calls": 1, "prompt": 20000, "cached": 19000,
                    "miss": 1000, "completion": 300, "context": 70000,
                    "by_agent": {}}          # 没有分账段的老行 → 空，不编数


def test_round_usage_map_prefers_explicit_round_number():
    """新数据：落账行里带 `round=n`（`core._usage_record_and_drain` 写的）→ 精确归属。

    为什么必须写进行里：老的"按 steps_used 逐轮吞行"一旦某轮步数与实际不符，
    整条链错位（实测 R13 因此一行都没分到，页面上没有成本格，见 §59）。
    """
    data = _fake_task()
    h = next(x for x in data["history"] if x.get("kind") == "usage")
    h["detail"] = h["detail"].replace("[managed]", "[managed] round=2", 1)
    for x in data["history"]:
        if x.get("kind") == "usage":
            x["time"] = ""                      # 其余行无时间戳 → 走签名归一
    m = serve.round_usage_map(data)
    assert m[2]["steps"] == 5 and m[2]["prompt"] == 45000
    assert 1 in m and m[1]["steps"] == 4        # 另两行仍按签名归给 R1（target 7）


def test_round_usage_map_assigns_by_open_time():
    """有时间戳 → 按**开轮时刻**分桶：落在"最后一个已开轮的轮"。

    轮按时间顺序不重叠，故这条机械规则不会歧义，且天然支持一轮多行
    （中断写一行、续跑闭合再写一行）。
    """
    data = _fake_task()
    data["rounds"][1]["events"] = [
        {"id": "R2-E01", "type": "user", "timestamp": "2026-09-12T11:30:00",
         "message": {"role": "user", "content": "继续"}},
    ]
    rows = [x for x in data["history"] if x.get("kind") == "usage"]
    rows[0]["time"] = "2026-09-12T10:59:14"     # R1 窗内
    rows[1]["time"] = "2026-09-12T11:00:00"     # R1 窗内（R1 两段）
    rows[2]["time"] = "2026-09-12T11:30:05"     # R2 窗内
    m = serve.round_usage_map(data)
    assert m[1]["calls"] == 2 and m[1]["prompt"] == 75000
    assert m[2]["calls"] == 1 and m[2]["prompt"] == 20000


def test_session_meta_round_list_has_usage():
    data = _fake_task()
    for h in data["history"]:
        if h.get("kind") == "usage":
            h["time"] = ""                      # 老账：无时间戳 → 签名归一
    meta = serve.session_meta("s1", data)
    assert meta["round_list"][0]["usage"]["prompt"] == 75000
    assert meta["round_list"][1]["usage"]["calls"] == 1
    # 消费**按调用方实记**（落账行尾的 by= 段），不做事后按轮推断
    a = meta["agent_stats"][0]
    assert a["agent"] == "Main" and a["prompt"] == 45000 and a["cost_known"] is True
    assert a["steps"] == 5 and a["billed_rounds"] == 2
    # 轮账恒等式（按阶段分）：夹具里 R1 是产出域树的批次（分域前），R2 是
    # 分域之后产生、还没有落点的轮 → 分域前 1 + 无落点 1 = 总 2 轮
    acc = meta["round_account"]
    assert acc["total"] == 2 and acc["presplit"] == 1 and acc["unassigned"] == 1
    assert acc["balanced"] is True
    assert [s["label"] for s in acc["stages"]] == ["分域前", "第 1 次分域后"]


def test_round_detail_after_filter():
    """C3 实时跟随便签：after=R{n}-E{m} 只回该事件之后的部分。"""
    data = _fake_task()
    data["rounds"][0]["events"] = [
        {"id": f"R1-E0{i}", "type": "tool_call", "status": "",
         "message": {"role": "assistant", "content": f"第{i}步"}}
        for i in range(1, 5)
    ]
    d = serve.round_detail(data, 1, after="R1-E02")
    assert [e["id"] for e in d["events"]] == ["R1-E03", "R1-E04"]
    assert serve.round_detail(data, 1, after="R1-E04")["events"] == []


# ---- HTTP 冒烟（本机回环） ----------------------------------------------------


@pytest.fixture()
def server(tmp_path):
    tasks = tmp_path / "tasks"
    (tasks / "s1").mkdir(parents=True)
    (tasks / "s1" / "task.json").write_text(
        json.dumps(_fake_task(), ensure_ascii=False), encoding="utf-8")

    class _H(serve._Handler):
        pass

    _H.cache = serve.SummaryCache(tasks)
    _H.tasks_root = tasks
    httpd = serve.ThreadingHTTPServer(("127.0.0.1", 0), _H)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{port}"
    httpd.shutdown()


def _get(url, method="GET", body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def test_fs_list_reports_sep_and_handles_roots(tmp_path):
    """目录浏览要把分隔符报给前端（2026-09-15 修"点文件夹说目录不存在"）。

    原先前端自己写死反斜杠拼子目录路径，Linux 上点一个文件夹就请求
    `/home/qinglong404\foo` → 服务端判"目录不存在"，用户根本选不了工作目录。
    前端现在用响应里的 `sep` 拼路径，所以这个字段是**契约**。
    """
    import os

    root = serve.fs_list(None)
    assert root["sep"] == os.sep
    if os.name != "nt":
        assert root["roots"] == ["/"] and root["path"] == "" and root["dirs"] == []
    (tmp_path / "sub").mkdir()
    (tmp_path / "Sub2").mkdir()
    d = serve.fs_list(str(tmp_path))
    assert d["sep"] == os.sep
    assert d["path"] == str(tmp_path)
    assert d["dirs"] == ["sub", "Sub2"]      # 大小写不敏感排序
    assert "error" not in d
    bad = serve.fs_list(str(tmp_path / "nope"))
    assert bad["error"] == "目录不存在" and bad["sep"] == os.sep
    rel = serve.fs_list("relative/path")
    assert rel["error"] == "目录不存在"


def test_http_plan_carries_live_kpis(server):
    """`/plan` 除了计划账本，还带**顶部六格的现算值**（按步更新用，2026-09-15）。

    用户口径："将现在页面最上面六个显示，改成按步更新，不要再按轮更新了。"
    跑轮期间前端每 tick 拉一次这个轻量口：usage/rounds/steps 与 `session_meta`
    同源同口径（`usage_totals(history)` + Σ`steps_used`），但每 tick 现读——
    账本行逐调用落盘，拉到就能重画，不必等轮闭合。
    """
    code, body = _get(server + "/api/sessions/s1/plan")
    assert code == 200
    assert body["todo"]["milestone"]["goal"] == "大步一"
    u = body["usage"]
    assert u["calls"] == 2 and u["prompt"] == 100 + 83000 and u["cached"] == 90
    assert u["miss"] == 10 + 83000 and u["completion"] == 5 + 10000
    assert abs(u["ttft_sum"] - (1.0 + 123.3)) < 1e-6
    # **TTFT 均值只认干活轮样本**（2026-09-15 用户报"虚大"）：维护那 123.3s 不进
    assert u["ttft_work_n"] == 1 and abs(u["ttft_work_sum"] - 1.0) < 1e-6
    assert body["tools"] == 2                  # 工具调用次数（按步更新，含并行批次）
    # 与 `session_meta` **同源同口径**（同一次口径两处读，数字必须一致）
    _, meta = _get(server + "/api/sessions/s1")
    assert body["rounds"] == len(meta["round_list"])
    assert body["steps"] == sum((r.get("steps_used") or 0)
                                for r in meta["round_list"])
    # /plan 与 session_meta 的工具调用数同源同口径
    assert body["tools"] == meta["tools"]
    code, body = _get(server + "/api/sessions/nope/plan")
    assert code == 404


def test_http_plan_carries_live_ctx(server, tmp_path):
    """`/plan` 还要带**各 agent 的上下文观测**（按步更新用，2026-09-17）。

    用户口径："将前端的上下文窗口改成每步一更新，而不是一轮一更新。"
    `ctx_cur` 由运行时**每次装配**（一轮内每步装配一次）就地更新、随步落盘；
    前端每 tick 合并这个字段并重画顶部条 = 每步一更新。
    """
    task_file = tmp_path / "tasks" / "s1" / "task.json"
    data = json.loads(task_file.read_text(encoding="utf-8"))
    data["registry"] = [
        {"id": "Main", "name": "主agent", "status": "active",
         "ctx_cur": 131072, "ctx_peak": 200000, "window": 1000000},
        {"id": "A", "name": "域甲", "status": "dormant",
         "ctx_cur": 0, "ctx_peak": 0, "window": 0},
    ]
    task_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    code, body = _get(server + "/api/sessions/s1/plan")
    assert code == 200
    assert [r["id"] for r in body["ctx"]] == ["Main", "A"]
    main = body["ctx"][0]
    assert main["ctx_cur"] == 131072 and main["ctx_peak"] == 200000
    assert main["window"] == 1000000
    # 与 session_meta 的注册表同源同口径（同一个字段两处读，数字必须一致）
    _, meta = _get(server + "/api/sessions/s1")
    assert main["ctx_cur"] == meta["registry"][0]["ctx_cur"]


def test_http_settings_roundtrip(server, tmp_path, monkeypatch):
    """`/api/settings`：GET 回参数表（密钥只回掩码）+ POST 写 `.env`。

    契约要点（前端配置面板全部依赖它）：分组存在；密钥不回明文；写完
    `.env` 真的改了、且**无关行逐字节保留**；非法值 400 且不落盘。
    """
    env = tmp_path / "repo.env"
    env.write_text("# 别动这行\nWovra_MODEL=gpt-4o-mini\n", encoding="utf-8")
    monkeypatch.setenv("WOVRA_ENV_FILE", str(env))
    monkeypatch.setenv("Wovra_API_KEY", "sk-secret-9876")
    monkeypatch.delenv("WOVRA_ORG_WATERMARK", raising=False)

    code, body = _get(server + "/api/settings")
    assert code == 200
    by_key = {i["key"]: i for i in body["items"]}
    assert by_key["Wovra_API_KEY"]["masked"].endswith("9876")
    assert by_key["Wovra_API_KEY"]["value"] == ""
    assert {g["id"] for g in body["groups"]} >= {"model", "search", "ctx", "maint"}
    assert body["env_file"] == str(env)

    code, body = _get(server + "/api/settings", method="POST",
                      body={"values": {"WOVRA_ORG_WATERMARK": "42000"}})
    assert code == 200 and body["saved"] == ["WOVRA_ORG_WATERMARK"]
    text = env.read_text(encoding="utf-8")
    assert "# 别动这行" in text and "Wovra_MODEL=gpt-4o-mini" in text
    assert "WOVRA_ORG_WATERMARK=42000" in text
    assert body["settings"]["items"][0]["key"]              # 保存后回带最新表

    code, body = _get(server + "/api/settings", method="POST",
                      body={"values": {"WOVRA_ORG_WATERMARK": "abc"}})
    assert code == 400 and body["errors"]["WOVRA_ORG_WATERMARK"] == "要整数"
    assert "abc" not in env.read_text(encoding="utf-8")
    code, _ = _get(server + "/api/settings", method="POST", body={})
    assert code == 400


def test_http_providers_crud_and_session_model(server, tmp_path, monkeypatch):
    """`/api/providers` 增删改/设当前 + `/api/sessions/{id}/model` 写会话选择。

    契约要点（配置页与聊天页两个下拉都靠它）：密钥不回明文；增删改即时落盘；
    会话级选择只改 task.json 的三个字段、非法强度值 400。
    """
    from wovra import providers as providers_module

    monkeypatch.setenv("WOVRA_PROVIDERS_FILE", str(tmp_path / "providers.json"))
    for key in ("Wovra_API_KEY", "Wovra_BASE_URL", "Wovra_MODEL"):
        monkeypatch.delenv(key, raising=False)

    code, body = _get(server + "/api/providers")
    # 思考等级已扩为九档（off/auto + minimal..ultra），供模型配置页下拉用
    assert code == 200 and body["providers"] == []
    assert body["levels"] == list(providers_module.REASONING_LEVELS)

    code, body = _get(server + "/api/providers", method="POST",
                      body={"provider": {"name": "甲", "base_url": "https://a/v1",
                                         "api_key": "sk-abc12345", "models": ["m1"]},
                            "current": True})
    assert code == 200 and len(body["providers"]) == 1
    pid = body["providers"][0]["id"]
    assert body["current"] == pid
    assert body["providers"][0]["api_key"] == ""            # 前端不回明文
    assert body["providers"][0]["masked"].endswith("2345")
    assert providers_module.get(pid)["api_key"] == "sk-abc12345"   # 后端存着

    # 改一条：密钥留空沿用旧值
    code, body = _get(server + "/api/providers", method="POST",
                      body={"provider": {"id": pid, "name": "甲改名",
                                         "base_url": "https://a2/v1"}})
    assert code == 200
    assert providers_module.get(pid)["api_key"] == "sk-abc12345"
    assert providers_module.get(pid)["name"] == "甲改名"

    # 缺 provider → 400
    code, _ = _get(server + "/api/providers", method="POST", body={})
    assert code == 400
    # 删掉它 → 清单空
    code, body = _get(server + "/api/providers", method="POST",
                      body={"action": "remove", "id": pid})
    assert code == 200 and body["providers"] == []


def test_http_session_model_selection(server, tmp_path, monkeypatch):
    """会话级模型/思考强度：写进 task.json，meta 回读，非法值 400。"""
    monkeypatch.setenv("WOVRA_PROVIDERS_FILE", str(tmp_path / "providers.json"))
    code, body = _get(server + "/api/sessions/s1")
    assert code == 200
    assert body["provider"] == "" and body["model"] == "" and body["reasoning"] == ""

    code, body = _get(server + "/api/sessions/s1/model", method="POST",
                      body={"provider": "p1", "model": "m-x", "reasoning": "high"})
    assert code == 200 and body["model"] == "m-x" and body["reasoning"] == "high"

    code, body = _get(server + "/api/sessions/s1")
    assert body["provider"] == "p1" and body["model"] == "m-x"
    assert body["reasoning"] == "high"

    code, body = _get(server + "/api/sessions/s1/model", method="POST",
                      body={"reasoning": "乱写"})
    # 思考等级九档（off/auto + minimal..ultra），不再是旧三档
    assert code == 400 and "minimal" in body["error"] and "ultra" in body["error"]
    code, _ = _get(server + "/api/sessions/nope/model", method="POST",
                   body={"model": "m"})
    assert code == 404


def test_http_attach_endpoint(server, tmp_path):
    """粘贴附件落盘 + 换回引用行（2026-09-17）。

    契约：用户消息里只带 `【附件】path=…` 一行，内容由装配期展开注入——
    服务端这一步只负责把材料安全地放进工作区并把引用行给前端。
    """
    task_file = tmp_path / "tasks" / "s1" / "task.json"
    data = json.loads(task_file.read_text(encoding="utf-8"))
    data["workspace"] = str(tmp_path)          # fixture 里是假路径 C:/x/proj
    task_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    code, body = _get(server + "/api/sessions/s1/attach", method="POST",
                      body={"name": "pasted.py", "text": "print(1)\n"})
    assert code == 200
    assert body["path"].startswith("wovra-attachments/")\
        and body["path"].endswith("-pasted.py")
    assert body["marker"] == f"【附件】path={body['path']}"
    assert (tmp_path / body["path"]).read_text(encoding="utf-8") == "print(1)\n"

    # 图片：data URL 走字节路径（粘贴截图）
    png = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n").decode()
    code, body = _get(server + "/api/sessions/s1/attach", method="POST",
                      body={"name": "shot.png", "data_url": png})
    assert code == 200 and body["path"].endswith("-shot.png")

    # 什么都没有 → 400；会话不存在 → 404
    code, _ = _get(server + "/api/sessions/s1/attach", method="POST",
                   body={"name": "a.txt"})
    assert code == 400
    code, _ = _get(server + "/api/sessions/nope/attach", method="POST",
                   body={"text": "x"})
    assert code == 404


def test_http_attach_without_workspace_is_refused(server, tmp_path):
    """没有工作目录的会话：明确拒绝（附件必须落在工具能读到的地方）。"""
    task_file = tmp_path / "tasks" / "s1" / "task.json"
    data = json.loads(task_file.read_text(encoding="utf-8"))
    data["workspace"] = ""
    task_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    code, body = _get(server + "/api/sessions/s1/attach", method="POST",
                      body={"name": "a.txt", "text": "x"})
    assert code == 400 and "工作目录" in body["error"]


def test_http_sessions_endpoint(server):
    code, body = _get(server + "/api/sessions")
    assert code == 200 and body["sessions"][0]["id"] == "s1"
    code, body = _get(server + "/api/sessions/s1")
    assert code == 200 and body["round_list"][0]["seq"] == 1
    code, body = _get(server + "/api/sessions/s1/rounds/1")
    assert code == 200 and body["events"][0]["id"] == "R1-E01"
    code, body = _get(server + "/api/sessions/nope")
    assert code == 404
    # 写通道收窄为两个具名端点（新建会话 / turn），其余 POST 一律 404
    code, body = _get(server + "/api/sessions/s1", method="POST")
    assert code == 404
    code, body = _get(server + "/api/sessions/../../etc", method="GET")
    assert code == 404  # 路径穿越不出去（id 白名单）


def test_serve_builds_turn_agent_with_async_organization(tmp_path, monkeypatch):
    """**serve 的整理必须异步**（与 chat 同款，§86）。

    用户当场质疑："整理、分域不是异步吗？怎么会卡我和 AI 对话呢？"——他问对了：
    `async_organization=False`（serve 原先的配法）会让 `close_round()` 在**这一轮
    的作业线程里同步跑完**整理 + 分域两次 LLM 调用（实测 106 秒、硬上限 900 秒）。
    后果是两道闸一起挡住下一句话：
      * `job["status"]` 一直 `running` → 前端停在"回答中…"、发送按钮按不动；
      * `_TURN_GATE` 一直握着 → 再发一条就是 409「上一轮还在运行」。

    所以这条不许再退回同步（"一次性进程 `wovra run`"才需要同步：退出前必须补完账）。
    """
    from wovra.task import Task

    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path / "tasks")
    (tmp_path / "tasks").mkdir(exist_ok=True)
    task = Task.create(goal="异步整理")
    agent = serve._build_turn_agent(task)
    assert agent.async_organization is True, "serve 必须异步整理，否则整轮对话被维护挡住"
    assert agent.context_mode  # managed：水位闸门仍然生效


def test_http_turn_job_flow(server, monkeypatch):
    """C4 写通道：POST turn → 作业排队 → 执行线程 → done。

    _execute_turn 被 monkeypatch（不真跑 agent）——测的是作业协议。
    """
    import time as _time
    seen = {}

    def fake_execute(job_id, task_id, content):
        seen["job"] = (job_id, task_id, content)
        _time.sleep(0.2)
        serve._JOBS[job_id]["status"] = "running"
        serve._JOBS[job_id]["status"] = "done"
        serve._JOBS[job_id]["answer"] = "完成"

    monkeypatch.setattr(serve, "_execute_turn", fake_execute)
    body = json.dumps({"content": "继续推进"}).encode("utf-8")
    req = urllib.request.Request(server + "/api/sessions/s1/turn",
                                 data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        assert r.status == 202
        job_id = json.loads(r.read())["job_id"]
    for _ in range(40):
        code, j = _get(server + f"/api/jobs/{job_id}")
        if j["status"] == "done":
            break
        _time.sleep(0.1)
    assert j["status"] == "done" and j["answer"] == "完成"
    assert seen["job"][1] == "s1" and seen["job"][2] == "继续推进"


def test_http_turn_rejects_empty_and_busy(server, monkeypatch):
    body = json.dumps({"content": "  "}).encode("utf-8")
    req = urllib.request.Request(server + "/api/sessions/s1/turn",
                                 data=body, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            code = r.status
    except urllib.error.HTTPError as e:
        code = e.code
    assert code == 400  # 空内容

    serve._JOBS["busy1"] = {"job_id": "busy1", "task_id": "s1",
                            "status": "running"}
    try:
        req = urllib.request.Request(server + "/api/sessions/s1/turn",
                                     data=json.dumps({"content": "x"}).encode(),
                                     method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                code = r.status
        except urllib.error.HTTPError as e:
            code = e.code
            assert code == 409  # 上一轮还在跑
    finally:
        serve._JOBS.pop("busy1", None)


def test_http_serves_index(server):
    with urllib.request.urlopen(server + "/", timeout=5) as r:
        html = r.read().decode("utf-8")
    assert r.status == 200 and "WOVRA" in html


def test_http_view_endpoint(tmp_path, monkeypatch):
    """上下文视图端点：物化某 agent 的装配（检查分域/重组用）。"""
    import urllib.error
    import urllib.parse

    tasks = tmp_path / "tasks"
    (tasks / "s1").mkdir(parents=True)
    data = _fake_task()
    data["registry"] = [{"id": "A", "name": "主agent", "status": "active"}]
    data["rounds"][0]["domains"] = [
        {"name": "工具层", "description": "工具实现",
         "file_domains": ["src/wovra/tools/"], "block_ids": ["R1-B1"]}]
    (tasks / "s1" / "task.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(task_module, "TASKS_ROOT", tasks)

    class _H(serve._Handler):
        pass

    _H.cache = serve.SummaryCache(tasks)
    _H.tasks_root = tasks
    httpd = serve.ThreadingHTTPServer(("127.0.0.1", 0), _H)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    try:
        url = base + "/api/sessions/s1/views/" + urllib.parse.quote("工具层")
        with urllib.request.urlopen(url, timeout=10) as r:
            assert r.status == 200
            body = json.loads(r.read().decode("utf-8"))
        assert body["available"] is True
        assert body["messages"], "视图物化应至少产出系统/职责表段"
        assert body["total_chars"] > 0
        # 不存在的会话 → 404
        try:
            urllib.request.urlopen(base + "/api/sessions/nope/views/x",
                                   timeout=5)
            raise AssertionError("应 404")
        except urllib.error.HTTPError as e:
            assert e.code == 404
    finally:
        httpd.shutdown()


def test_http_ask_bridge_flow(server, monkeypatch, tmp_path):
    """C4.5 交互桥：轮内 ask_user/敏感确认路由到网页——POST answer 放行。

    _build_agent 替身为假 agent：run() 里调用被桥接的 ask_user 与
    _ask_yes_no，验证 pending 发布 → answer 回填 → 轮完成的全链路。
    """
    import time as _time

    from wovra.cli import prompt as cli_prompt
    from wovra.tools import safety as safety_mod

    tasks = tmp_path / "tasks3"
    (tasks / "s1").mkdir(parents=True)
    # 工作目录给**真目录**（2026-09-18）：这个用例跑真的 `/turn`，而 serve 的开工闸门
    # 会拒绝"会话声明了工作目录却没绑上"的轮（防读到运行器自己的仓库、还不问授权）。
    # 夹具里那个 `C:/x/proj` 是假路径，正好撞上这道闸门——那不是缺陷，是闸门在工作。
    data = _fake_task()
    data["workspace"] = str(tmp_path)
    (tasks / "s1" / "task.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(task_module, "TASKS_ROOT", tasks)

    captured = {}

    class FakeAgent:
        def run(self, content, **kw):
            captured["ask"] = cli_prompt.ask_user("选哪种模式？", "A|B", False)
            captured["confirm"] = safety_mod._ask_yes_no("允许安装依赖？")
            return "已按选择执行"

        def organize_backlog(self):
            pass

    def fake_build(task, mode="managed", **kw):
        # 真的 `_build_agent` 会在这里把自己的工作区绑到本线程（那是它的职责之一）。
        # 这个替身同样要绑——serve 的开工闸门会核对"声明的工作目录 == 实际绑的"，
        # 不绑就等于"文件世界落回运行器启动目录"，闸门拦下是对的。
        safety_mod.bind_workspace(str(task.workspace))
        return FakeAgent()

    monkeypatch.setattr(cli_prompt, "_build_agent", fake_build)

    body = json.dumps({"content": "继续"}).encode("utf-8")
    req = urllib.request.Request(server + "/api/sessions/s1/turn",
                                 data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        assert r.status == 202
        job_id = json.loads(r.read())["job_id"]

    # 等待 pending 问题出现（ask 先到）
    pending = None
    for _ in range(60):
        code, j = _get(server + f"/api/jobs/{job_id}")
        if j.get("pending"):
            pending = j["pending"]
            break
        _time.sleep(0.05)
    assert pending and pending["type"] == "ask"
    assert pending["question"] == "选哪种模式？"
    assert pending["choices"] == ["A", "B"]

    # 回答选项 A → 桥接展开后进入 confirm
    req = urllib.request.Request(server + f"/api/jobs/{job_id}/answer",
                                 data=json.dumps({"answer": "A"}).encode(),
                                 method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        assert r.status == 200

    # 等待 confirm 出现
    pending2 = None
    for _ in range(60):
        code, j = _get(server + f"/api/jobs/{job_id}")
        if j.get("pending"):
            pending2 = j["pending"]
            break
        _time.sleep(0.05)
    assert pending2 and pending2["type"] == "confirm"

    # 回答 y → 放行 → 轮完成
    req = urllib.request.Request(server + f"/api/jobs/{job_id}/answer",
                                 data=json.dumps({"answer": "y"}).encode(),
                                 method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        assert r.status == 200

    for _ in range(60):
        code, j = _get(server + f"/api/jobs/{job_id}")
        if j["status"] == "done":
            break
        _time.sleep(0.05)
    assert j["status"] == "done"
    assert captured["ask"] == "用户的回答: A"        # 字母 → 选项原文展开
    assert captured["confirm"] is True               # y → 放行
    serve._JOBS.pop(job_id, None)


def _server_on(tmp_tasks: Path):
    class _H(serve._Handler):
        pass

    _H.cache = serve.SummaryCache(tmp_tasks)
    _H.tasks_root = tmp_tasks
    httpd = serve.ThreadingHTTPServer(("127.0.0.1", 0), _H)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{port}"


def test_http_create_with_workspace(tmp_path, monkeypatch):
    """新建会话选工作目录：记录到 task.workspace、目录自动创建。"""
    tasks = tmp_path / "tasks"
    tasks.mkdir(parents=True)
    monkeypatch.setattr(task_module, "TASKS_ROOT", tasks)
    httpd, base = _server_on(tasks)
    try:
        ws = tmp_path / "my-project"
        req = urllib.request.Request(
            base + "/api/sessions",
            data=json.dumps({"workspace": str(ws)}).encode("utf-8"),
            method="POST", headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.status == 201
            created = json.loads(r.read())
        assert created["workspace"] == str(ws)
        assert ws.is_dir()
        # 落盘验证：task.workspace 已持久化
        on_disk = json.loads((tasks / created["id"] / "task.json")
                             .read_text(encoding="utf-8"))
        assert on_disk["workspace"] == str(ws)
    finally:
        httpd.shutdown()


def test_http_create_rejects_fs_root(tmp_path, monkeypatch):
    tasks = tmp_path / "tasks"
    tasks.mkdir(parents=True)
    monkeypatch.setattr(task_module, "TASKS_ROOT", tasks)
    httpd, base = _server_on(tasks)
    try:
        drive_root = Path(sys.executable).drive + "\\"
        req = urllib.request.Request(
            base + "/api/sessions",
            data=json.dumps({"workspace": drive_root}).encode("utf-8"),
            method="POST", headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                code = r.status
        except urllib.error.HTTPError as e:
            code = e.code
        assert code == 400          # 盘根不可为工作区
    finally:
        httpd.shutdown()


def test_http_delete_session(tmp_path, monkeypatch):
    """删除会话：目录移除 + 摘要缓存清除。"""
    tasks = tmp_path / "tasks"
    (tasks / "s1").mkdir(parents=True)
    (tasks / "s1" / "task.json").write_text(
        json.dumps(_fake_task(), ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(task_module, "TASKS_ROOT", tasks)
    httpd, base = _server_on(tasks)
    try:
        req = urllib.request.Request(base + "/api/sessions/s1",
                                     method="DELETE")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                assert r.status == 200
        except urllib.error.HTTPError as e:
            raise AssertionError(f"删除失败: {e.code}")
        assert not (tasks / "s1").exists()
        # 再 GET → 404
        try:
            with urllib.request.urlopen(base + "/api/sessions/s1", timeout=5) as r:
                raise AssertionError("应 404")
        except urllib.error.HTTPError as e:
            assert e.code == 404
    finally:
        httpd.shutdown()


def test_http_batch_delete(server, tmp_path):
    """批量删除：逐个复用单删判定；失败项逐条报告，不拖累其余。"""
    for sid in ("s2", "s3"):
        d = tmp_path / "tasks" / sid
        d.mkdir()
        (d / "task.json").write_text("{}", encoding="utf-8")
    code, body = _get(server + "/api/sessions", method="DELETE",
                      body={"ids": ["s1", "s2", "ghost"]})
    assert code == 200 and body["deleted"] == ["s1", "s2"]
    assert body["failed"] == [{"id": "ghost", "error": "session not found"}]
    assert not (tmp_path / "tasks" / "s1").exists()
    assert not (tmp_path / "tasks" / "s2").exists()
    assert (tmp_path / "tasks" / "s3").exists()   # 未列入的不动
    code, body = _get(server + "/api/sessions", method="DELETE", body={"ids": []})
    assert code == 400


def test_http_undo_and_local_cmd(server):
    """/undo 只撤开放轮；/cmd 文本命令（todo/help）走任务数据。"""
    code, body = _get(server + "/api/sessions/s1/undo", method="POST", body={})
    assert code == 200 and body["removed_events"] == 0   # s1 最后一轮是开放轮
    code, body = _get(server + "/api/sessions/s1/undo", method="POST", body={})
    assert code == 409                                    # 剩下的是闭合轮
    code, body = _get(server + "/api/sessions/s1/cmd", method="POST",
                      body={"name": "todo"})
    assert code == 200 and isinstance(body["text"], str)
    code, body = _get(server + "/api/sessions/s1/cmd", method="POST",
                      body={"name": "help"})
    assert code == 200 and "/c" in body["text"]
    code, body = _get(server + "/api/sessions/s1/cmd", method="POST",
                      body={"name": "xyz"})
    assert code == 400


def test_project_tree_prunes_and_lists(tmp_path):
    """项目树：列文件、剪掉 .git/node_modules 等重型目录、路径相对化。"""
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "src" / "a.py").write_text("x", encoding="utf-8")
    (root / "README.md").write_text("y", encoding="utf-8")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("z", encoding="utf-8")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "big.js").write_text("q", encoding="utf-8")
    out = serve.project_tree(str(root))
    paths = [f["p"] for f in out["files"]]
    assert paths == ["README.md", "src/a.py"]          # 排序 + 相对路径
    assert out["truncated"] is False
    assert serve.project_tree(str(tmp_path / "nope"))["error"]


def test_http_tree_endpoint(server, tmp_path):
    """GET /tree 用会话 workspace 出树；无 workspace 给空表 + 报因。"""
    code, body = _get(server + "/api/sessions/s1/tree")
    assert code == 200 and "files" in body
    assert body["error"]                               # s1 的 workspace 不存在
    code, body = _get(server + "/api/sessions/ghost/tree")
    assert code == 404


def test_split_choices_fullwidth_separators():
    """选项分割：全角分号/竖线也要拆（实测模型写成一整句的情况）。"""
    from wovra.tools.interaction import _split_choices
    got = _split_choices("只追加 worklog，先不提交；追加 worklog 并提交推送；暂不落账，继续留在工作区")
    assert len(got) == 3
    assert got[0].startswith("只追加 worklog")
    assert "暂不落账" in got[2]
    assert _split_choices("甲｜乙") == ["甲", "乙"]
    assert _split_choices(["A. 一", "B、二"]) == ["一", "二"]


def test_confirm_tag_and_safety_endpoint(server, tmp_path, monkeypatch):
    """确认标签归并（同类判据）+ 安全模式端点 + 会话字段持久化。"""
    from wovra.serve import confirm_tag
    assert confirm_tag("命令包含敏感操作（命中 `\\bgit\\s+(commit|tag)\\b`）") \
        == "cmd:\\bgit\\s+(commit|tag)\\b"
    assert confirm_tag("确认删除文件 D:/x/a.txt？（删除前自动归档）") == "del:D:/x/a.txt"
    assert confirm_tag("随便问问").startswith("q:")

    # 真实 Task（可持久化新字段）挂到 server 的 tasks_root 下
    import json as _json
    from dataclasses import asdict as _asdict
    from wovra.task import Task
    tasks = tmp_path / "tasks2"
    tasks.mkdir()
    t = Task(id="sf1", goal="g")
    (tasks / "sf1").mkdir()
    (tasks / "sf1" / "task.json").write_text(
        _json.dumps(_asdict(t), ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(task_module, "TASKS_ROOT", tasks)
    code, body = _get(server + "/api/sessions/sf1/safety", method="POST",
                      body={"mode": "auto"})
    assert code == 200 and body["mode"] == "auto"
    saved = _json.loads((tasks / "sf1" / "task.json").read_text(encoding="utf-8"))
    assert saved["safety_mode"] == "auto"
    code, body = _get(server + "/api/sessions/sf1/safety", method="POST",
                      body={"mode": "nonsense"})
    assert code == 400


def test_http_sse_stream(server):
    """SSE 端点：分片 data 行 + 终态 done 事件，写完即断。"""
    serve._JOBS["js"] = {"job_id": "js", "task_id": "s1", "status": "done",
                         "live": [{"k": "think", "s": "想"}]}
    try:
        req = urllib.request.Request(server + "/api/jobs/js/stream")
        with urllib.request.urlopen(req, timeout=5) as r:
            body = r.read().decode("utf-8")
            assert r.headers.get("Content-Type", "").startswith(
                "text/event-stream")
        assert '"k": "think"' in body and "data: " in body
        assert "event: done" in body and '"status": "done"' in body
    finally:
        serve._JOBS.pop("js", None)


def test_http_cancel_and_resume(server, monkeypatch):
    """⏹ 终止：置 cancel 标记；/c 续跑：入队 content=None 的作业。"""
    import time as _time
    seen = {}

    def fake_execute(job_id, task_id, content):
        seen[task_id] = content
        serve._JOBS[job_id]["status"] = "running"
        serve._JOBS[job_id]["status"] = "done"

    monkeypatch.setattr(serve, "_execute_turn", fake_execute)
    code, body = _get(server + "/api/sessions/s1/resume", method="POST", body={})
    assert code == 202 and body["job_id"]
    _time.sleep(0.3)
    assert seen.get("s1") is None            # 续跑不注入消息
    # cancel：作业在跑才可终止
    serve._JOBS["jc"] = {"job_id": "jc", "task_id": "s1", "status": "running"}
    try:
        code, body = _get(server + "/api/jobs/jc/cancel", method="POST", body={})
        assert code == 200 and body["ok"] is True
        assert serve._JOBS["jc"]["cancel"] is True
        serve._JOBS["jc"]["status"] = "done"
        code, body = _get(server + "/api/jobs/jc/cancel", method="POST", body={})
        assert code == 409
    finally:
        serve._JOBS.pop("jc", None)


def test_http_shutdown(server, monkeypatch):
    """⏻ 关停端点：空闲时先应答后退路；监听关闭后连接被拒；
    **并停掉本会话启动的后台进程**（2026-09-24，外部评审查出）。

    原先 serve 两条退出路径（Ctrl+C 与 `/api/shutdown`）都**不停后台进程**，而
    `run_background` 起的服务器/监听/长安装不是 daemon 线程、不随进程消失——
    serve 退出后它们继续占端口吃内存。CLI 两条路径一直在停（`cli/main.py`、
    `cli/interactive.py`），只有 serve 漏了。
    """
    import time as _time
    from wovra import tools as tools_module

    stops: list = []
    monkeypatch.setattr(tools_module, "stop_session_backgrounds",
                        lambda: stops.append(1) or 0)

    code, body = _get(server + "/api/shutdown", method="POST")
    assert code == 200 and body["ok"] is True
    _time.sleep(0.8)   # 等 0.3s 延迟的关停计时器生效
    assert stops, "关停时没停后台进程——它们会变成孤儿继续跑"
    try:
        urllib.request.urlopen(server + "/api/sessions", timeout=2)
        raise AssertionError("服务应已停止")
    except (urllib.error.URLError, TimeoutError, OSError):
        pass   # 连接拒绝/超时 = 监听已关闭（进程在真实部署随主线程退出）


def test_serve_exit_stops_session_backgrounds(monkeypatch):
    """`_stop_backgrounds_on_exit` 走真实现：起一个真后台进程，确认退出时被杀。

    只桩 `stop_session_backgrounds` 测不出"它到底干了什么"——这条起**真进程**、
    验"进程真的没了"。两条退出路径（Ctrl+C / `/api/shutdown`）共用这一处实现，
    故这里测的就是那两条路径的行为。
    """
    import os as _os
    import time as _time

    from wovra import tools as tools_module
    from wovra.cli.session import _process_alive

    tools_module.set_current_session("session-serve-exit")
    tools_module.background._BACKGROUND_TASKS.clear()
    sleeper = "ping -n 30 127.0.0.1" if _os.name == "nt" else "sleep 30"
    started = tools_module.run_background(sleeper)
    match = re.search(r"bg-\d+", started)
    assert match, started
    tid = match.group(0)
    _time.sleep(0.3)                       # 等子进程起来
    pid = tools_module.background._BACKGROUND_TASKS[tid]["proc"].pid
    assert _process_alive(pid), "后台进程没起来，测试前提不成立"

    try:
        serve._stop_backgrounds_on_exit()
        _time.sleep(0.6)
        assert not _process_alive(pid), f"退出时没杀掉后台进程（pid {pid} 还活着）"
        assert tid not in tools_module.background._BACKGROUND_TASKS, \
            "退出时该把任务从注册表移除"
        assert tools_module.check_background(tid).startswith("未找到")
    finally:
        tools_module.background._BACKGROUND_TASKS.clear()
        tools_module.set_current_session("")


def test_stop_backgrounds_on_exit_never_raises(monkeypatch):
    """退出清理失败不许上抛：那会把"已停止"变成崩溃。"""
    from wovra import tools as tools_module

    def _boom():
        raise RuntimeError("清理炸了")

    monkeypatch.setattr(tools_module, "stop_session_backgrounds", _boom)
    serve._stop_backgrounds_on_exit()      # 不抛即通过


def test_round_seq_reported_before_first_chunk():
    """开轮之前就要能报出轮号——前端靠它在"本轮消息块"里挂直播内容。

    用户 2026-09-13 实测："思考内容消息块，都被复制一份放到了下面：无落点
    （机制生效前） · 进行中"。根因：轮号原先只在**第一个分片到达时**才报，而
    前端的首次 catch-up 在 POST 返回后立刻发生——那时 round=0，前端整轮都找不到
    本轮正式块，临时块一直挂在下面（头部还套了历史老轮的"无落点"标签）。
    """
    class _A:
        rounds: list = []

    a = _A()
    a.rounds = [{"seq": 1, "end_state": "completed"}]
    assert serve._round_seq_for(a, "干活") == 2          # 新轮 = len(rounds)+1
    a.rounds = [{"seq": 1, "end_state": "completed"},
                {"seq": 2, "end_state": "open"}]
    assert serve._round_seq_for(a, None) == 2            # /c 续跑：那个开放轮
    a.rounds = [{"seq": 1, "end_state": "completed"}]
    assert serve._round_seq_for(a, None) == 0            # 没有开放轮 → 不编数
    a.rounds = []
    assert serve._round_seq_for(a, "第一轮") == 1
    # 没有 rounds 属性 → 按"空名下"处理（新轮 = 1），不炸也不编大数
    assert serve._round_seq_for(object(), "干活") == 1
    assert serve._round_seq_for(object(), None) == 0     # 续跑但找不到开放轮


def test_http_live_stream_and_live_job(server):
    """轮直播：job.live 增量按 after 取；会话元数据带运行中作业 id。

    还要带 **`round`（本轮 seq）**：前端靠它把直播内容挂进"本轮的消息块"。
    旧做法让前端猜（取 round_list 末条）——刚发出去那一瞬间 round_list 还没
    刷新，seq=0，直播内容就挂到页面底部、看着在消息块外面（用户 2026-09-13 报）。
    """
    # `_live` 还会给每个分片补两个"只有服务端知道"的字段（2026-09-13）：
    #   `ag` = 现在谁在干（一轮换手后内容该挂谁的块）；
    #   `st` = **已落事件数**，一步之内不变——前端据此清掉上一步的在飞正文。
    # 这里按同一段逻辑造一份分片（`_live` 是 `cmd_serve` 里的闭包，直接驱动不便），
    # 验证它经 HTTP 原样到达前端。
    from types import SimpleNamespace

    fake_agent = SimpleNamespace(current_round={"seq": 7, "events": [1, 2, 3]},
                                 _active_view=lambda: "域甲")
    chunk = {"k": "ans", "s": "答", "ag": str(fake_agent._active_view() or ""),
             "st": len((fake_agent.current_round or {}).get("events") or [])}
    serve._JOBS["jt"] = {"task_id": "s1", "status": "running", "round": 7,
                         "pending": {"type": "confirm", "question": "跑 git tag？"},
                         "live": [{"k": "think", "s": "想"}, chunk]}
    try:
        code, body = _get(server + "/api/jobs/jt/live?after=0")
        assert code == 200 and body["status"] == "running"
        assert len(body["chunks"]) == 2 and body["next"] == 2
        assert body["round"] == 7                     # 本轮 seq 由服务端给
        assert body["pending"]["type"] == "confirm"   # 审批栏由轮询驱动
        assert body["chunks"][1]["ag"] == "域甲"       # 执行方随分片到达
        assert body["chunks"][1]["st"] == 3            # 步锚点随分片到达
        code, body = _get(server + "/api/jobs/jt/live?after=1")
        assert body["chunks"][0]["k"] == "ans" and body["next"] == 2
        code, body = _get(server + "/api/jobs/jt")
        assert body["round"] == 7                     # 单次快照也带
        code, body = _get(server + "/api/jobs/ghost/live")
        assert code == 404
        code, body = _get(server + "/api/sessions/s1")
        assert body["live_job"] == "jt"      # 页面刷新后据此重挂直播
    finally:
        serve._JOBS.pop("jt", None)
    # 没开轮的作业（刚建、还没跑）不该编一个轮号出来
    serve._JOBS["jz"] = {"task_id": "s1", "status": "queued", "live": []}
    try:
        _code, body = _get(server + "/api/jobs/jz/live?after=0")
        assert body["round"] == 0
    finally:
        serve._JOBS.pop("jz", None)
    code, body = _get(server + "/api/sessions/s1")
    assert body["live_job"] is None


def test_maint_state_reports_phase_elapsed_and_last_defect():
    """维护进度：整理/分域在后台跑、轮闭合作业就结束——UI 只能靠这个现算态。

    用户报（2026-09-15）："分域又失败了，且没有UI进度提示"。前端原来的 `/plan`
    轮询以"有作业在跑"为前提，于是维护那一两分钟（实测 89s）页面毫无反馈。
    """
    import datetime as _dt

    # 在跑：history 里有"启动：批次"、没有"结束："；轮上分别写着两个阶段
    started = (_dt.datetime.now() - _dt.timedelta(seconds=45)).isoformat(timespec="seconds")
    data = {
        "rounds": [
            {"seq": 1, "org_state": "done", "split_state": "done"},
            {"seq": 2, "org_state": "pending", "split_state": ""},
        ],
        "history": [
            {"kind": "maintenance", "time": started,
             "detail": "启动：批次 R1-R2（2 轮，输入快照 10 条消息，硬上限 900s）"},
        ],
    }
    m = serve.maint_state(data)
    assert m["active"] is True and m["phase"] == "整理"
    assert m["org_pending"] == [2] and m["splitting"] == []
    assert 44 <= m["elapsed"] <= 90          # 宽松：只验"算了个正数、量级对"

    # 分域阶段：轮上 split_state=running
    data["rounds"][1]["org_state"] = "done"
    data["rounds"][1]["split_state"] = "running"
    m = serve.maint_state(data)
    assert m["active"] is True and m["phase"] == "分域" and m["splitting"] == [2]

    # 结束：出现"结束：" → 不再 active，但**最后结果要留着**（拒收原因必须看得见）
    data["history"] += [
        {"kind": "maintenance", "time": started, "detail": "结束：org=True split=True"},
        {"kind": "split_defect", "time": started,
         "detail": "分域产物被拒收（根基缺陷）：历史未落点：x.md 没有任何域认领"},
    ]
    data["rounds"][1]["split_state"] = "rejected"
    m = serve.maint_state(data)
    assert m["active"] is False and m["phase"] == ""
    assert "历史未落点" in m["last_defect"]
    assert m["last_end"].startswith("结束：") and m["finished_at"]

    # 没有维护痕迹的老会话：字段齐全、不炸
    empty = serve.maint_state({})
    assert empty["active"] is False and empty["elapsed"] == 0 and empty["phase"] == ""


def test_maint_state_does_not_call_a_terminal_split_ready(monkeypatch, tmp_path):
    """`split_state="ready"` 是**终态**，不能算"分域中"（2026-09-21）。

    `ready` 一写完就粘住（`_maybe_split_v4` 的批次过滤正是 `not in ("ready",)`；
    落点那侧把 `running` 改写成 `ready` 表示"分析完成"）。此前把它算进 `splitting`，
    凡是**分域过一次**的会话，此后每次维护都被报成"分域"——而实际在跑的是结算
    （整理），前端于是显示"⛏ 分域中…"（实测会话 20260918-165925-fe2e72：5 轮全
    `ready`，一有维护在跑就误报）。`deferred` 仍算在飞（产物就绪、等轮边界生效）。
    """
    from wovra import serve as serve_module
    import datetime as _dt

    started = (_dt.datetime.now() - _dt.timedelta(seconds=30)).isoformat(timespec="seconds")
    data = {
        "rounds": [
            {"seq": 1, "end_state": "completed", "note_state": "", "split_state": "ready"},
            {"seq": 2, "end_state": "completed", "note_state": "", "split_state": "ready"},
        ],
        "history": [{"kind": "maintenance", "time": started,
                     "detail": "启动：批次 R1-R2"}],
    }
    m = serve_module.maint_state(data)
    assert m["active"] is True
    assert m["splitting"] == []                  # ready 不是"在跑"
    assert m["phase"] == "整理"                   # 在跑的是结算（两轮 note 都还没写）

    data["rounds"][1]["split_state"] = "deferred"    # 产物就绪、等轮边界 → 仍算在飞
    m = serve_module.maint_state(data)
    assert m["splitting"] == [2] and m["phase"] == "分域"


def test_http_plan_and_meta_carry_maint(server):
    """`/plan`（每 tick）与 `session_meta`（首屏）都要带 maint——同源同口径。"""
    code, body = _get(server + "/api/sessions/s1/plan")
    assert code == 200 and "maint" in body
    assert body["maint"]["active"] is False          # 夹具没有维护痕迹
    _, meta = _get(server + "/api/sessions/s1")
    assert "maint" in meta


def test_plan_carries_forked_every_tick(server, tmp_path):
    """`/plan` 要带 `forked`（2026-09-21 用户："为什么非要重新刷新一下才好？"）。

    首次激活（fork）发生在**轮内**（`route_to` 那一刻盖 `forked_at`），而前端只在
    **轮数增长**时重取 `session_meta`——fork 不涨轮数，页面于是永远停在 fork 之前
    那份投影（`shared:true`），非整页刷新不切。`/plan` 本来就每 tick 现读注册表，
    把"有没有 agent 被激活"一并现读，前端一 tick 就翻口径。
    """
    # 夹具只有 Main（无戳）→ False
    _, body = _get(server + "/api/sessions/s1/plan")
    assert body["forked"] is False

    # 给某条盖上 fork 戳（轮数/条目数都不变）→ 同一个端点必须报 True
    tf = tmp_path / "tasks" / "s1" / "task.json"
    data = json.loads(tf.read_text(encoding="utf-8"))
    data["registry"].append({"id": "A2", "name": "附件", "status": "active",
                             "files": [], "forked_at": 6})
    data["rounds"] = [{"seq": 1, "end_state": "completed", "events": []}]
    tf.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    _, body = _get(server + "/api/sessions/s1/plan")
    assert body["forked"] is True, "轮内 fork 之后 /plan 必须现读出来（否则要整页刷新）"


def test_view_sizes_reports_the_observation_not_the_projection(monkeypatch, tmp_path):
    """预览**不许把假想写进观测**；观测另存 `measured`，主数走现算（2026-09-21 立、09-20 改）。

    `pending_views` 要真装配一遍各视图（那是"若现在生效会是什么样"），而装配会经
    `_touch_view_context` **就地写** `ctx_cur`——写进去的是"假如它现在跑一轮"的假想值。
    实测会话 20260918-165925-fe2e72：真实观测 Main=11,640，界面却显示 75,699——主 agent
    明明只做路由，看着像背着 7.6 万上下文（用户："怎么可能 main 上下文也这么多？"）。
    所以：**观测字段一个字节都不许被预览改**（本测试后半段），且报出去的数字必须
    标明来源——`tokens` 是现装一遍算的（材料一变就变），`measured` 才是它上次真跑的观测。
    """
    from wovra import serve as serve_module
    from wovra.task import Task

    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    sid = "projobs"
    task = Task.create(goal="g")
    task.id = sid                    # 存到 <tmp>/projobs/task.json（pending_views 按 id 取）
    task.rounds = [{
        "seq": 1, "user_input": {"original": "写个文件", "normalized": ""},
        "events": [{"id": "R1-E01", "type": "user",
                    "message": {"role": "user", "content": "写个文件"}},
                   {"id": "R1-E02", "type": "final_answer",
                    "message": {"role": "assistant", "content": "好了"}}],
        "end_state": "completed", "org_state": "",
    }]
    task.registry = [
        {"id": "Main", "name": "主agent", "status": "active", "files": [],
         # 真观测：主 agent 只在小装配里跑过（就当作 11,640 那种小值）
         "ctx_cur": 12345, "ctx_peak": 99999, "window": 1000000},
        {"id": "A", "name": "附件", "status": "active", "files": [],
         "ctx_cur": 54321, "ctx_peak": 54321, "window": 1000000, "forked_at": 1},
    ]
    task.save()

    got = serve_module.pending_views(sid)
    assert got is not None and got.get("forked") is True
    by_id = {a["id"]: a for a in got["agents"]}
    # 观测如实带出来（前端拿它标"· 实测 N（上次跑）"），没有被预览污染
    assert by_id["Main"]["measured"] == 12345
    assert by_id["A"]["measured"] == 54321
    # 主数 = 现装一遍算出来的体量（材料一变就变），不是上一次的观测
    assert 0 < by_id["Main"]["tokens"] != 12345
    assert 0 < by_id["A"]["tokens"] != 54321
    # 盘上也不能被写脏（本函数本来就"绝不落盘"，这里连观测都不许改）
    disk = json.loads((tmp_path / sid / "task.json").read_text(encoding="utf-8"))
    assert {e["id"]: e.get("ctx_cur") for e in disk["registry"]} == \
        {"Main": 12345, "A": 54321}


def test_maint_state_treats_unfinished_start_as_stale_not_running():
    """**未收尾的启动 ≠ 正在跑**（2026-09-15 做 README 截图时实测到的）。

    维护跑在后台线程里：进程被重启/杀掉就不会写「结束：」，旧逻辑于是让界面**永远**
    显示"分域中…已 1380s"。超过维护硬上限（900s）+ 余量 → 判为"上次没正常收尾"。
    """
    import datetime as _dt

    old = (_dt.datetime.now() - _dt.timedelta(seconds=1380)).isoformat(timespec="seconds")
    data = {"rounds": [{"seq": 1, "org_state": "pending", "split_state": "running"}],
            "history": [{"kind": "maintenance", "time": old,
                         "detail": "启动：批次 R1-R1（1 轮，输入快照 3 条消息，硬上限 900s）"}]}
    m = serve.maint_state(data)
    assert m["active"] is False and m["phase"] == "" and m["stale"] is True
    assert "没有正常收尾" in m["last_end"]

    # 刚启动（45s 前）：仍然算在跑，界面照常显示进度
    fresh = (_dt.datetime.now() - _dt.timedelta(seconds=45)).isoformat(timespec="seconds")
    data["history"][0]["time"] = fresh
    m = serve.maint_state(data)
    assert m["active"] is True and m["stale"] is False
    assert m["phase"] == "分域"          # 轮上 split_state=running → 分域阶段


def test_round_meta_folds_into_org_state_under_v4(monkeypatch):
    """V4 下"折叠"如实折算成整理状态（前端只认一个字段）。

    用户口径 2026-09-17："将折叠改回之前的整理吧，不然又显示'未整理'，又显示
    已折叠，然后轮整理状态全显示未整理"。故：折了的轮 = 已整理（done），没折的
    轮 = 未整理（raw）；旧链路自己写的 org_state 照旧优先。
    """
    from wovra import serve as serve_module

    folded = serve_module._round_meta({"seq": 1, "folded": True, "org_state": "", "events": []})
    raw = serve_module._round_meta({"seq": 2, "folded": False, "org_state": "",
                                    "end_state": "completed", "note_state": "done",
                                    "events": []})


def test_round_meta_pending_needs_maintenance_actually_running(monkeypatch):
    """**整理中**只在维护真的在跑时才算（2026-09-18 用户："R1、R2 都显示整理中，现在不是没有触发水位吗？"）。

    `note_state` 为空是**歧义的**：既可能是"后台正在写这一段话"，也可能是"水位没到、
    压根没开始整理"（后者是常态）。所以判 pending 必须带上服务端的上下文事实
    `maint_running`——没在跑时空着＝还没到水位，不是"整理中"。

    上一版只看"空且非 failed"就算 pending，于是**任何水位没到的会话里每个已闭合轮都被
    显示成「整理中」**（假信号还骗着前端的维护观察器一直武装，见 worklog §197）。
    """
    from wovra import serve as serve_module

    def meta(**kw):
        base = {"seq": 1, "end_state": "completed", "note_state": "",
                "folded": False, "events": []}
        return serve_module._round_meta({**base, **kw}, maint_running=kw.pop("running", False))

    # ① 维护没在跑、字没写 → 水位没到，是"未整理"（**本批修的假 pending**）
    assert meta(running=False)["org_state"] == "raw"
    # ② 维护在跑、这一轮还没轮到写 → 整理中
    assert meta(running=True)["org_state"] == "pending"
    # ③ 明写着在写（`note_state=running`）→ 整理中，不必靠上下文推
    assert meta(note_state="running", running=False)["org_state"] == "pending"
    # ④ 写失败是**结果**不是"进行中"
    assert meta(note_state="failed", running=True)["org_state"] == "raw"
    # ⑤ 产物写成了：还没折 = 未整理；折了 = 已整理
    assert meta(note_state="done")["org_state"] == "raw"
    assert meta(folded=True)["org_state"] == "done"
    # ⑥ 没闭合的轮谈不上"整理中"
    assert meta(end_state="open", running=True)["org_state"] == "raw"


def test_session_meta_pending_follows_maintenance_state(monkeypatch):
    """同一条会话：维护没在跑时，`round_list` 与摘要都不得报"整理中"。"""
    from wovra import serve as serve_module

    data = {
        "rounds": [{"seq": 1, "end_state": "completed", "note_state": "",
                    "folded": False, "events": []}],
        "history": [], "task_state": {}, "todo": {},
    }
    meta = serve_module.session_meta("s1", data)
    assert meta["maint"]["active"] is False
    assert [r["org_state"] for r in meta["round_list"]] == ["raw"]
    assert serve_module.session_summary("s1", data)["org"] == {
        "done": 0, "pending": 0, "failed": 0, "raw": 1}


def test_maint_state_surfaces_v4_split_failure_and_phase(monkeypatch):
    """V4 的分域失败与"整理中"阶段也要能从 `/plan` 的 maint 里看见。

    2026-09-18 实测：分域抛 ValueError 整批失败，页面上**一点提示都没有**——
    V4 不写"启动/结束"记录（`maint_state` 的 `active` 判据）、失败原因也没进
    `last_defect`（旧链路靠 history 的 split_defect）。两条都补上。
    """
    from wovra import serve as serve_module

    # 起始时刻取"刚刚"——维护硬上限之外的历史记录会被 `maint_state` 判成
    # "上次没正常收尾"（stale），那是另一条分支（见 §879 的注释）
    import datetime as _dt
    fresh = (_dt.datetime.now() - _dt.timedelta(seconds=30)).isoformat(timespec="seconds")
    data = {
        "rounds": [
            {"seq": 1, "end_state": "completed", "note_state": "", "folded": False,
             "split_state": "failed", "split_note": "ValueError: boom"},
        ],
        "history": [
            {"time": fresh, "kind": "maintenance", "detail": "启动：批次 R1-R1"},
            {"time": fresh, "kind": "split",
             "detail": "V4 分域失败（R1）：ValueError: boom"},
        ],
    }
    m = serve_module.maint_state(data)
    assert m["active"] is True and m["phase"] == "整理"      # 结算还没落 → 整理阶段
    assert "ValueError: boom" in m["last_defect"]

    # 分域在跑 → 阶段是分域；**失败提示不该因此消失**（重试期间用户仍要看得见
    # 上一次为什么失败——它落在 history 里，是持久来源）
    data["rounds"][0]["split_state"] = "running"
    m2 = serve_module.maint_state(data)
    assert m2["phase"] == "分域" and "ValueError: boom" in m2["last_defect"]

    # 没在跑、也没失败 → 不硬造提示
    clean = serve_module.maint_state({"rounds": [], "history": []})
    assert clean["active"] is False and clean["last_defect"] == ""


def test_turn_is_refused_when_session_workspace_is_unusable(tmp_path, monkeypatch):
    """工作目录不可用时**拒绝开工**，不许悄悄退回运行器启动目录（2026-09-18 用户报障）。

    不拦的代价不是"读不到"，而是**读错地方**：相对路径落到 serve 的启动目录——那是运行器
    自己的仓库，而且因为它**恰好在界内**，连越界授权都不会问。实测那条会话就是这样读到了
    本仓库的 `docs/*.md`（工作区是空的 `/home/qinglong404/bc/python/test`）。
    """
    from wovra.cli import prompt as cli_prompt
    from wovra.tools import safety as safety_module

    tasks = tmp_path / "tasks"
    (tasks / "s1").mkdir(parents=True)
    data = _fake_task()
    data["workspace"] = str(tmp_path / "这个目录不存在")
    (tasks / "s1" / "task.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(task_module, "TASKS_ROOT", tasks)

    class FakeAgent:
        def run(self, content, **kw):
            return "不该跑到这里"

        def organize_backlog(self):
            pass

    def fake_build(task, mode="managed", **kw):
        # 目录不可用：真的 `_build_agent` 会留标记、不绑定
        safety_module.unbind_workspace()
        task.__dict__["_workspace_bind_failed"] = str(task.workspace)
        return FakeAgent()

    # 两道闸门各钉一次（第二道是真正的兜底：不看标记，只看"绑定结果 == 声明的工作目录"）。
    # 只禁第一道时，第二道仍会拦——所以本用例对两道都成立。

    monkeypatch.setattr(cli_prompt, "_build_agent", fake_build)

    import time as _time

    httpd, base = _server_on(tasks)
    try:
        body = json.dumps({"content": "干活"}).encode("utf-8")
        req = urllib.request.Request(base + "/api/sessions/s1/turn", data=body,
                                     method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            job_id = json.loads(r.read())["job_id"]

        j = {}
        for _ in range(60):
            code, j = _get(base + f"/api/jobs/{job_id}")
            if j.get("status") in ("error", "done"):
                break
            _time.sleep(0.05)

        assert j.get("status") == "error", f"工作区不可用却让它开工了：{j}"
        assert "拒绝开工" in str(j.get("error")), f"错误不是闸门给的：{j.get('error')!r}"
        # 报错里要有"哪条路不可用"或"绑到哪/应为哪"（两道闸门任一的证据都算）
        err = str(j.get("error"))
        assert ("工作目录不可用" in err) or ("应为" in err), f"闸门报错说不清原因：{err!r}"
        assert "不该跑到这里" not in str(j.get("answer") or ""), "闸门没拦住，轮真的跑了"
    finally:
        httpd.shutdown()


def test_meta_running_is_derived_not_the_status_field(monkeypatch):
    """「在跑」按**事实**派生，不读 `status` 字段（2026-09-18 用户："状态不是闭合吗？咋还是跑轮"）。

    `status` 唯一的写入点是整理产物带 `is_done=True`，而 **V4 停用了整理那一路**
    → 它永远停在 `in_progress`。前端据此判"运行中"，于是：① 顶部永远显示「● 运行中」；
    ② 轮询门控一直放行，每 2.5s 重画并钉底——用户往上翻历史时被反复拽回最下面
    （同一条会话的用户报障）。
    """
    from wovra import serve as serve_module

    # 末轮已闭合、status 却还写着 in_progress（V4 的真实形状）→ 不该算在跑
    closed = {"status": "in_progress",
              "rounds": [{"seq": 1, "end_state": "completed"}]}
    assert serve_module._round_open(closed) is False

    # 末轮开放（或旧数据没有 end_state）→ 算在跑
    assert serve_module._round_open({"rounds": [{"seq": 1, "end_state": "open"}]}) is True
    assert serve_module._round_open({"rounds": [{"seq": 1, "end_state": ""}]}) is True
    assert serve_module._round_open({"rounds": []}) is False
    assert serve_module._round_open({}) is False

    # `session_meta` 里透出的 `running` 用的是同一条判据
    meta = serve_module.session_meta("s1", {
        "status": "in_progress", "task_state": {}, "todo": {}, "history": [],
        "rounds": [{"seq": 1, "end_state": "completed"}],
    })
    assert meta["running"] is False, "末轮闭合了就不该报运行中（status 字段不作数）"


def test_session_summary_counts_folded_as_done_under_v4(monkeypatch):
    """列表/摘要的整理计数与时间线同一套折算（2026-09-18 实测：折过的轮被数成"未整理"）。

    会话 `20260918-104931-987e97` 四轮全折（folded=True），时间线徽标已显示"已整理"，
    列表摘要却仍报"未整理 4"——`session_summary` 直读轮上 `org_state` 原字段，而 V4
    折叠不写它。修复：复用 `_round_meta` 的折算（折了＝done）。
    """
    from wovra import serve as serve_module

    data = {
        "rounds": [
            {"seq": 1, "org_state": "", "folded": True, "events": []},
            {"seq": 2, "org_state": "", "folded": False, "events": []},
            {"seq": 3, "org_state": "done", "folded": True, "events": []},
        ],
        "task_state": {}, "todo": {}, "history": [],
    }
    summary = serve_module.session_summary("s1", data)
    assert summary["org"] == {"done": 2, "pending": 0, "failed": 0, "raw": 1}


def test_views_payload_is_fork_aware(monkeypatch):
    """fork 之后各家上下文不再相同：投影要给**逐 agent** 的行，**而且是现算的体量**。

    口径（2026-09-20 用户："显示延迟……不要将除了文本替换以外的内容，放在新轮生效"）：
    原先给的是注册表里的 `ctx_cur`（它**上次真跑**时的观测）——整理把段落档折到 8K 了，
    界面还写 113.6K。现在逐 agent 现装一遍（`_fork_baseline`），`ctx_cur` 另存成
    `measured` 供前端标"· 实测 N"。
    """
    from wovra import serve as serve_module

    tricky = {"id": "s-fork"}

    class _Task:
        rounds = [{"seq": 1, "events": []}]
        registry = [
            {"id": "Main", "name": "主agent", "files": [], "ctx_cur": 900},
            {"id": "A", "name": "附件", "files": ["a.py"], "ctx_cur": 420, "forked_at": 3},
        ]

        def save(self):
            raise AssertionError("投影不该落盘")

    class _Agent:
        def _fork_baseline(self, view, rounds):
            """A 有自己那一份；Main 没 fork（`_fork_baseline` 返回 None）→ 共享那一份。"""
            if str(view) == "附件":
                return [{"role": "user", "content": "y" * 300}]
            return None

        def _assemble_messages(self, deliver=True):
            return [{"role": "user", "content": "z" * 90}]

        def _estimate_messages(self, msgs):
            return sum(len(str(m.get("content") or "")) for m in msgs) // 3

        def _agent_window(self):
            return 1_000_000

    payload = serve_module._shared_views_payload(_Agent(), _Task())

    assert payload["shared"] is False
    # `forked` 是独立标志：前端据此走"各自一份"的渲染，不能把 shared=False
    # 当成旧链路（那会去读 legacy 才有的 count/total_chars → 显示 0 条 0 字符）
    assert payload["forked"] is True
    rows = {r["id"]: r for r in payload["agents"]}
    # A 的 300 字符 → 现算 100 tok（**不是**它的旧观测 420）；旧观测另存 measured
    assert rows["A"]["tokens"] == 100 and rows["A"]["forked_at"] == 3
    assert rows["A"]["measured"] == 420
    assert rows["A"]["count"] == 1 and rows["A"]["total_chars"] == 300
    # Main 没 fork → 现装的是共享那一份（90 字符 → 30 tok），旧观测 900 只是 measured
    assert rows["Main"]["tokens"] == 30 and rows["Main"]["measured"] == 900
    assert "fork" in payload["note"]


def test_view_sizes_carries_forked_flag(monkeypatch, tmp_path):
    """`view_sizes` 要把 `forked` 透给前端（状态栏靠它区分"各自一份"与旧链路）。"""
    from wovra import serve as serve_module

    monkeypatch.setattr(serve_module, "pending_views", lambda tid: {
        "agents": [{"id": "A", "name": "附件", "is_main": False,
                    "tokens": 420, "forked_at": 3}],
        "shared": False, "forked": True, "window": 1_000_000, "note": "fork 后各自一份",
    })
    tid = "s-fork-size"
    (tmp_path / tid).mkdir()
    (tmp_path / tid / "task.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)

    out = serve_module.view_sizes(tid)

    assert out["shared"] is False and out["forked"] is True
    assert out["note"] == "fork 后各自一份"
    assert out["agents"][0]["tokens"] == 420


def test_v4_view_messages_gives_fork_baseline_not_domain_view(monkeypatch):
    """V4 下"这个 agent 看到什么"＝它的 fork 基线（或共享历史），

    不再拿 `_assemble_view_messages` 的按域视图冒充（那条路运行时已经不走）。
    """
    from wovra import serve as serve_module


    class _Task:
        rounds = [{"seq": 1}]

    class _Agent:
        current_round = None

        def _fork_baseline(self, view, past):
            return [{"role": "user", "content": f"{view} 自己的轮"}] if view == "A" else None

        def _assemble_messages(self, **_kw):
            # `_v4_view_bytes` 是**只读诊断**：必须带 `deliver=False` 调（不许取件）
            assert _kw.get("deliver") is False, _kw
            return [{"role": "user", "content": "共享历史"}]

        def _assemble_view_messages(self, view, past):
            raise AssertionError("V4 不该再物化按域视图")

    msgs, note = serve_module._v4_view_bytes(_Agent(), _Task(), "A")
    assert msgs[0]["content"] == "A 自己的轮" and "fork" in note

    msgs, note = serve_module._v4_view_bytes(_Agent(), _Task(), "Main")
    assert msgs[0]["content"] == "共享历史" and "共享历史" in note


def test_prune_jobs_keeps_running_and_recent_done():
    """`_JOBS` 必须有界（2026-09-24 修，外部评审查出无界增长）。

    它原先只增不减：每次用户发一轮 +1 条，而 serve 是常驻进程——跑几天后
    既是内存泄漏（`answer` 全文常驻），也是性能退化（六处判定各扫一遍
    全部 values）。但也不能收工即删：前端还要轮询 `/api/jobs/{jid}` 取结果、
    `/live` 看重放，删早了全 404。所以口径是"保最近若干条已完成"。
    """
    import wovra.serve as serve_module

    saved = dict(serve_module._JOBS)
    try:
        serve_module._JOBS.clear()
        # 塞一条**运行中**的 + 一堆已完成（序号递增，模拟真实产生方式）
        serve_module._JOBS["j1"] = {"job_id": "j1", "task_id": "s",
                                    "status": "running"}
        for n in range(2, 2 + serve_module._JOBS_DONE_KEEP + 10):
            serve_module._JOBS[f"j{n}"] = {"job_id": f"j{n}", "task_id": "s",
                                           "status": "done", "answer": f"a{n}"}

        serve_module._prune_jobs()

        assert "j1" in serve_module._JOBS, "进行中的作业绝不能裁"
        assert serve_module._JOBS["j1"]["status"] == "running"
        done = [j for j in serve_module._JOBS.values()
                if j["status"] == "done"]
        assert len(done) == serve_module._JOBS_DONE_KEEP
        # 保的是**最近**的：序号最大的那些还在，最老的那条已被裁
        assert "j2" not in serve_module._JOBS, "该裁最老的"
        newest = f"j{2 + serve_module._JOBS_DONE_KEEP + 9}"
        assert newest in serve_module._JOBS, "最新完成的那条必须留着"
    finally:
        serve_module._JOBS.clear()
        serve_module._JOBS.update(saved)


def test_prune_jobs_is_noop_below_limit():
    """没到上限时不做任何事（防止误裁正在被前端轮询的作业）。"""
    import wovra.serve as serve_module

    saved = dict(serve_module._JOBS)
    try:
        serve_module._JOBS.clear()
        serve_module._JOBS["j1"] = {"job_id": "j1", "task_id": "s",
                                    "status": "done", "answer": "x"}
        serve_module._prune_jobs()
        assert list(serve_module._JOBS) == ["j1"]
    finally:
        serve_module._JOBS.clear()
        serve_module._JOBS.update(saved)


def test_execute_turn_prunes_jobs_on_exit(tmp_path, monkeypatch):
    """`_execute_turn` 收尾必须**真的调用**裁剪（2026-09-24）。

    这条测的是**接线**，不是函数本身——上面 `test_prune_jobs_*` 只测
    `_prune_jobs()` 逻辑，把 `finally` 里的调用点删掉它照样全绿（实测过）。
    只测函数不测接线，正是本次审计在别处发现的"虚假安全感"模式，别在这里重犯。
    """
    from wovra import task as task_module
    from wovra.tools import safety as _safety
    from pathlib import Path

    tasks = tmp_path / "tasks"
    (tasks / "s1").mkdir(parents=True)
    (tmp_path / "ws").mkdir()
    task = {"id": "s1", "goal": "g", "status": "in_progress",
            "workspace": str(tmp_path / "ws"), "mode": "managed",
            "registry": [{"id": "Main", "name": "主agent"}],
            "rounds": [], "history": []}
    (tasks / "s1" / "task.json").write_text(
        json.dumps(task, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(task_module, "TASKS_ROOT", tasks)

    class _Boom:
        """轮内必崩——我们只要它走到 `finally`，崩不崩不影响裁剪。"""
        def __init__(self, t):
            self.task = t
            self.context_mode = "managed"
            self.async_organization = True
            self.current_round = None
            self.cancel_check = None

        def run(self, content, **kw):
            raise RuntimeError("模拟失败")

        def finalize_round(self, state):
            pass

    monkeypatch.setattr(serve, "_build_turn_agent",
                        lambda t: _Boom(task_module.Task.load("s1")))
    monkeypatch.setattr(_safety, "is_bound", lambda: True)
    monkeypatch.setattr(_safety, "workspace_root",
                        lambda: str(Path(task["workspace"]).resolve()))

    saved = dict(serve._JOBS)
    try:
        serve._JOBS.clear()
        # 塞满超上限的已完成作业 + 本条要跑的
        for n in range(1, serve._JOBS_DONE_KEEP + 6):
            serve._JOBS[f"j{n}"] = {"job_id": f"j{n}", "task_id": "s1",
                                    "status": "done", "answer": "x"}
        serve._JOBS["j999"] = {"job_id": "j999", "task_id": "s1",
                               "status": "queued", "live": []}

        serve._execute_turn("j999", "s1", "干活")

        assert serve._JOBS["j999"]["status"] == "error"   # 本作业确实跑过
        done = [j for j in serve._JOBS.values() if j["status"] == "done"]
        assert len(done) <= serve._JOBS_DONE_KEEP, \
            f"收尾没裁剪（仍有 {len(done)} 条已完成）——检查 finally 里的 _prune_jobs()"
    finally:
        serve._JOBS.clear()
        serve._JOBS.update(saved)


def test_execute_turn_records_background_maintenance_cost(tmp_path, monkeypatch):
    """serve 回合收尾必须把**后台维护成本**补记进 history（2026-09-24）。

    为什么需要这条：维护账本 `_maint_usage` 挂在 agent **实例**上，而 serve 每轮
    新建 agent；同步路径由 `run()` 里 `close_round()` 之后的 `_usage_record_and_drain()`
    自动收走，serve 因为 `async_organization=True` **永远走不到那里**。于是维护
    （一批分域 ~29 万 tok）完全不进 `/stats`，CLI 三条路径都在补记、只有 serve 是零。

    测的是**接线**：把 `finally` 里那段补记删掉，这条必须红。假 agent 直接给一个
    非零账本，不真跑 LLM。
    """
    from wovra import task as task_module
    from wovra.tools import safety as _safety
    from pathlib import Path

    tasks = tmp_path / "tasks"
    (tasks / "s1").mkdir(parents=True)
    (tmp_path / "ws").mkdir()
    task = {"id": "s1", "goal": "g", "status": "in_progress",
            "workspace": str(tmp_path / "ws"), "mode": "managed",
            "registry": [{"id": "Main", "name": "主agent"}],
            "rounds": [{"seq": 1, "end_state": "completed", "events": []}],
            "history": []}
    (tasks / "s1" / "task.json").write_text(
        json.dumps(task, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(task_module, "TASKS_ROOT", tasks)

    class _Agent:
        """只把该打的桩打上：账本是给定值，`run` 立刻返回。"""

        def __init__(self, t):
            self.task = t
            self.context_mode = "managed"
            self.async_organization = True
            self.current_round = {"seq": 1}
            self.turn_count = 1
            self.cancel_check = None
            self.on_event = None
            self.drained = False

        def run(self, content, **kw):
            return "干完了"

        def drain_maintenance_usage(self):
            self.drained = True
            return {
                "organization": {"prompt": 0, "completion": 0},
                "split": {"prompt": 250_000, "completion": 40_142},
                "note": {"prompt": 0, "completion": 0},
            }

        def flush_organization(self, timeout=0.0):
            return True

    agent_holder: list = []

    def _build(t):
        a = _Agent(t)
        agent_holder.append(a)
        return a

    monkeypatch.setattr(serve, "_build_turn_agent", _build)
    monkeypatch.setattr(_safety, "is_bound", lambda: True)
    monkeypatch.setattr(_safety, "workspace_root",
                        lambda: str(Path(task["workspace"]).resolve()))
    # `_release_session_lock` 是 `_execute_turn` **函数内**导入的（`from .cli.session
    # import ...`），模块上取不到，故不桩它——真实释放对本测试无害（锁路径在
    # `TASKS_ROOT` 重定向下指向 tmp）。

    saved = dict(serve._JOBS)
    try:
        serve._JOBS.clear()
        serve._JOBS["j1"] = {"job_id": "j1", "task_id": "s1",
                             "status": "queued", "live": []}
        serve._execute_turn("j1", "s1", "干活")
    finally:
        serve._JOBS.clear()
        serve._JOBS.update(saved)

    assert agent_holder and agent_holder[0].drained, \
        "收尾没调 drain_maintenance_usage()——检查 finally 里的补记段"
    fresh = task_module.Task.load("s1")
    rows = [h for h in (fresh.history or []) if h.get("kind") == "usage"]
    maint = [h for h in rows if "后台维护成本" in str(h.get("detail") or "")]
    assert maint, f"维护成本没落账（history 里的 usage 行：{rows}）"
    detail = str(maint[0]["detail"])
    assert "prompt=250,000" in detail, detail
    # 轮号必须写进行里（`round_usage_map` 的口径①认它）——serve 每轮新 agent，
    # 不写轮号这行会归错轮甚至并进末轮。
    assert "round=1" in detail, f"缺轮号，会归错轮：{detail}"
    # **行必须能被消费者解析**（本条测试当场抓到过反例）：`parse_usage_row` 在缺
    # `prompt=` 时直接返回 None，只写 `split=…` 的补记行会被整条丢掉——账记了、
    # 页面上没有，与漏记一个样。故这里断言解析得出数字，而不只是断言行存在。
    parsed = serve.parse_usage_row(detail)
    assert parsed is not None, f"落账行解析不出来（消费者会丢它）：{detail}"
    assert parsed["prompt"] == 250_000, parsed
    assert parsed["completion"] == 40_142, parsed
    assert parsed["round"] == 1, parsed
    # 并断言它真能进 `/stats` 的那张表（端到端，而不是只测解析器）
    agg = serve.round_usage_map({"rounds": fresh.rounds, "history": fresh.history})
    assert agg.get(1, {}).get("prompt", 0) >= 250_000, agg


@pytest.mark.parametrize("flush_ok,should_release", [(True, True), (False, False)])
def test_execute_turn_keeps_the_lock_when_maintenance_is_still_writing(
        tmp_path, monkeypatch, flush_ok, should_release):
    """维护没跑完时**不许放锁**（2026-09-24，外部评审查出）。

    `flush_organization(timeout=10)` 超时返回 False 表示维护线程**仍在写盘**
    （它只等超时、不取消线程）。原先无条件 `_release_session_lock` —— 锁的意义
    正是"防另一个进程同时写同一份 task.json"，超时后放锁等于在最需要它的时刻
    撤掉保护：第二个进程立刻抢到锁，与仍在写盘的后台线程并发写整份文件，后写的
    盖掉先写的（`_rebase_if_stale` 的并集合并救不回"对方写入期间我这边的读取"）。

    两个方向都测：跑完了要真的放锁（否则会话被永久占用），没跑完要不放锁。
    """
    from wovra import task as task_module
    from wovra.tools import safety as _safety
    from pathlib import Path

    tasks = tmp_path / "tasks"
    (tasks / "s1").mkdir(parents=True)
    (tmp_path / "ws").mkdir()
    (tasks / "s1" / "task.json").write_text(
        json.dumps({"id": "s1", "goal": "g", "status": "in_progress",
                    "workspace": str(tmp_path / "ws"), "mode": "managed",
                    "registry": [{"id": "Main", "name": "主agent"}],
                    "rounds": [{"seq": 1, "end_state": "completed", "events": []}],
                    "history": []}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(task_module, "TASKS_ROOT", tasks)

    released: list[str] = []
    # 桩掉**真正**的释放函数：`_execute_turn` 是函数内导入的，故要桩源模块
    from wovra.cli import session as session_module
    monkeypatch.setattr(session_module, "_release_session_lock",
                        lambda t: released.append(str(getattr(t, "id", ""))))

    class _Agent:
        def __init__(self, t):
            self.task = t
            self.context_mode = "managed"
            self.async_organization = True
            self.current_round = {"seq": 1}
            self.turn_count = 1
            self.cancel_check = None
            self.on_event = None

        def run(self, content, **kw):
            return "干完了"

        def organize_backlog(self, **kw):
            pass

        def drain_maintenance_usage(self):
            return {}

        def flush_organization(self, timeout=0.0):
            return flush_ok

    monkeypatch.setattr(serve, "_build_turn_agent", lambda t: _Agent(t))
    monkeypatch.setattr(_safety, "is_bound", lambda: True)
    monkeypatch.setattr(_safety, "workspace_root",
                        lambda: str(Path(tmp_path / "ws").resolve()))

    saved = dict(serve._JOBS)
    try:
        serve._JOBS.clear()
        serve._JOBS["j1"] = {"job_id": "j1", "task_id": "s1",
                             "status": "queued", "live": []}
        serve._execute_turn("j1", "s1", "干活")
        job = serve._JOBS["j1"]
    finally:
        serve._JOBS.clear()
        serve._JOBS.update(saved)

    if should_release:
        assert released == ["s1"], f"维护跑完了却没放锁（会话被永久占用）：{released}"
    else:
        assert released == [], f"维护仍在写盘却放锁了——第二个进程能立刻抢到：{released}"
        # 并且要让用户知道（前端可见 + 落痕），否则"为什么打不开"无从解释
        assert any("保留会话锁" in str(m.get("s") or "") for m in job["live"]), job["live"]
        fresh = task_module.Task.load("s1")
        assert any("保留会话锁" in str(h.get("detail") or "")
                   for h in (fresh.history or [])), fresh.history
        # 作业本身仍要正常收尾（不能因为不放锁就吞掉这一轮的回答）
        assert job["status"] == "done" and job["answer"] == "干完了", job


def test_cli_leftover_row_is_readable_by_the_consumer(tmp_path, monkeypatch):
    """CLI 的维护补记行也必须能被 `serve.parse_usage_row` 解析（2026-09-24）。

    CLI 早就在补记（`cli/session.py` 的 `_record_leftover_maintenance`，三处调用），
    但它写的行只有 `organization=1200 compaction=340`——消费者在缺 `prompt=` 时
    **直接返回 None**，于是 CLI 的维护成本在网页 `/stats` 上**一条都读不到**
    （外部评审实测：`CLI_leftover -> None`）。这条钉住"两个前端一份口径"。
    """
    from wovra import task as task_module
    from wovra.cli.session import _record_leftover_maintenance, maintenance_usage_detail

    detail = maintenance_usage_detail({
        "organization": {"prompt": 0, "completion": 0},
        "split": {"prompt": 250_000, "completion": 40_142},
        "note": {"prompt": 1_200, "completion": 300},
    })
    # 数字按 token 类别摊开（消费者只累加这几个键），明细仍保留给人看
    assert "prompt=251,200" in detail, detail
    assert "completion=40,442" in detail, detail
    assert "split=250,000+40,142" in detail, detail
    parsed = serve.parse_usage_row(f"[managed] round=7 context=0 {detail}（会话退出收尾补记）")
    assert parsed is not None, f"CLI 的补记行消费者读不到：{detail}"
    assert parsed["prompt"] == 251_200 and parsed["round"] == 7, parsed

    # 空账本不写噪音行
    assert maintenance_usage_detail({}) == ""
    assert maintenance_usage_detail({"split": {"prompt": 0, "completion": 0}}) == ""

    # 端到端：真的调一次记录函数，确认落进 history 且带轮号
    tasks = tmp_path / "tasks"
    (tasks / "s9").mkdir(parents=True)
    monkeypatch.setattr(task_module, "TASKS_ROOT", tasks)
    task = task_module.Task.create(goal="g")
    task.id = "s9"
    (tasks / "s9" / "task.json").write_text(
        json.dumps({"id": "s9", "goal": "g", "workspace": "", "mode": "managed",
                    "registry": [], "rounds": [], "history": []}, ensure_ascii=False),
        encoding="utf-8")
    task = task_module.Task.load("s9")

    class _Agent:
        context_mode = "managed"
        turn_count = 3

        def drain_maintenance_usage(self):
            return {"split": {"prompt": 900, "completion": 100}}

    _record_leftover_maintenance(_Agent(), task, "会话退出收尾补记")
    fresh = task_module.Task.load("s9")
    rows = [h for h in (fresh.history or [])
            if h.get("kind") == "usage" and "收尾补记" in str(h.get("detail"))]
    assert rows, f"没落账：{fresh.history}"
    assert "round=3" in rows[0]["detail"], rows[0]["detail"]
    assert serve.parse_usage_row(rows[0]["detail"]) is not None, rows[0]["detail"]


def test_cancel_wakes_a_waiting_ask(server):
    """⏹ 终止要能**叫醒"等用户回答"的那个 wait**（2026-09-24，外部评审查出）。

    原先 `/cancel` 只置 `job["cancel"]=True`，而那个标志只在**检查点**被读
    （步边界、流分片间、子进程轮询）——"等用户回答/审批"是阻塞在
    `ev.wait(_ask_timeout())` 上的，**不看**这个标志。于是用户按 ⏹ 后前端显示
    "已终止"，**轮线程却还卡着**，最长等到问用户超时（默认 1800 秒 = 30 分钟）。
    """
    import threading

    serve._JOBS["jcancel"] = {
        "job_id": "jcancel", "task_id": "s1", "status": "running",
        "live": [], "_ev": threading.Event(),
    }
    try:
        ev = serve._JOBS["jcancel"]["_ev"]
        assert not ev.is_set()
        code, body = _get(server + "/api/jobs/jcancel/cancel", method="POST", body={})
        assert code == 200 and body["ok"] is True
        assert serve._JOBS["jcancel"]["cancel"] is True
        assert ev.is_set(), (
            "取消没叫醒等回答的 wait——轮线程会一直卡到问用户超时（默认 30 分钟）"
        )
    finally:
        serve._JOBS.pop("jcancel", None)


def test_oversized_body_is_rejected_without_reading_it(server):
    """超大请求体要 413 且**不去读**（2026-09-24，外部评审查出）。

    原先 `rfile.read(length)` 无界——实测声明 8MB 就全量收下（无 413），
    一个声明 `Content-Length: 4GB` 的滴流客户端 = 一个钉死的线程 + 不断涨的缓冲。
    """
    import http.client
    from urllib.parse import urlparse

    host = urlparse(server).hostname
    port = urlparse(server).port
    conn = http.client.HTTPConnection(host, port, timeout=10)
    try:
        # 只声明、不发体：读起来会一直等——所以服务端必须"看头就拒"
        conn.putrequest("POST", "/api/sessions")
        conn.putheader("Content-Length", str(200 * 1024 * 1024))
        conn.endheaders()
        resp = conn.getresponse()
        assert resp.status == 413, f"没拒超大 body：{resp.status}"
        assert "过大" in resp.read().decode("utf-8")
    finally:
        conn.close()


def test_malformed_content_length_gets_400_not_a_dropped_connection(server):
    """头写坏要给 400，不是把连接丢掉（2026-09-24，外部评审查出）。

    原先 `int(...)` 抛 ValueError 穿透 handler → **连接被直接丢掉、一个字节都不回**
    （客户端只看到"连接被重置"，服务端 stderr 里才有 traceback）。
    """
    import socket
    from urllib.parse import urlparse

    host = urlparse(server).hostname
    port = urlparse(server).port
    sock = socket.create_connection((host, port), timeout=10)
    try:
        sock.sendall(b"POST /api/sessions HTTP/1.0\r\nHost: x\r\n"
                     b"Content-Length: abc\r\n\r\n")
        data = sock.recv(200).decode("utf-8", "replace")
        assert "400" in data.split("\r\n")[0], f"没回 400：{data[:80]!r}"
    finally:
        sock.close()


def test_frontend_never_uses_html_escapes_inside_inline_js_strings():
    r"""`onclick` 里的 JS 字符串**不许**用 `esc`（2026-09-24 修 XSS）。

    `esc` 产出的是 **HTML 实体**；放进 `onclick="f('…')"` 这种双引号属性里的
    单引号 JS 字符串时**会失效**——HTML 解析器先把实体解码回 `'`，那个引号就闭合了
    JS 字符串，后面的内容当代码执行（实测 `a');alert(1)//` 即可逃逸；数据源是
    **模型生成的文件名/域名字**，属真实可达的注入面）。

    正确做法是 `jsq`（反斜杠转义，HTML 解析器不碰 `\`）。这条静态钉住不变式：
    凡 `onclick=` 那一行里出现 `'${esc(`，就是又写错了。
    """
    from pathlib import Path

    html = Path(__file__).resolve().parents[1] / "webui" / "index.html"
    text = html.read_text(encoding="utf-8")
    offenders = [
        (n, line.strip()[:100])
        for n, line in enumerate(text.splitlines(), start=1)
        if "onclick=" in line and "'${esc(" in line
    ]
    assert not offenders, (
        "这些行的 onclick 里用了 esc（HTML 实体在 JS 字符串里会被解码回引号，"
        f"可逃逸）——改用 jsq：{offenders}"
    )
    # 修过的那几处确实用上了 jsq（防止有人"顺手改回去"）
    assert "'${jsq(" in text, "没有任何一处用 jsq——XSS 修复被回退了？"
