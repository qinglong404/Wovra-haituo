"""当前这一版（原 V4）的形状：取消重组 ＋ 整理停用 ＋ 分域按活性文件。

对照组（`WOVRA_V4` 开关与按域视图装配那一路）已于 2026-09-22 删除；
本文件的用例是这一版口径的钉子。
"""

import json

from wovra import registry as registry_module
from wovra import task as task_module
from wovra.agent import Agent
from wovra.task import Task
from wovra.truncate import make_event

from ._helpers import _StubLLM


def _agent(monkeypatch, tmp_path, rounds, **agent_kw):
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    task = Task.create(goal="g")
    task.rounds = rounds
    agent = Agent(llm=_StubLLM(), tools=[], task=task, **agent_kw)
    agent.rounds = rounds
    return agent, task


def _rounds_with_file(path: str, seq: int = 1) -> list[dict]:
    """一轮：写了一个文件（活性文件的机械来源是 FileLedger 的写操作）。"""
    return [{
        "seq": seq,
        "user_input": {"original": "写个文件", "normalized": ""},
        "events": [
            make_event(f"R{seq}-E01", "user", {"role": "user", "content": "写个文件"}),
            make_event(f"R{seq}-E02", "tool_call", {
                "role": "assistant", "content": "",
                "tool_calls": [{"id": f"w{seq}", "type": "function",
                                "function": {"name": "write_file",
                                             "arguments": json.dumps({"path": path,
                                                                      "content": "x"})}}],
            }),
            make_event(f"R{seq}-E03", "tool_result",
                       {"role": "tool", "tool_call_id": f"w{seq}",
                        "content": f"已写入 {path}"}, tool_name="write_file"),
            make_event(f"R{seq}-E04", "final_answer",
                       {"role": "assistant", "content": "写好了"}),
        ],
        "refined_index": {}, "end_state": "completed", "org_state": "",
    }]


def test_v4_does_not_run_organization_but_does_split(monkeypatch, tmp_path):
    """整理那一路（org）已随对照组删除；水位只驱动**结算 ＋ 结构树**。"""
    agent, _task = _agent(monkeypatch, tmp_path, _rounds_with_file("a.py"),
                          org_watermark=0, org_grace_rounds=0)
    agent.last_context_estimate = 10 ** 6
    calls: list[str] = []

    assert not hasattr(agent, "_organize_rounds"), "整理那一路已删（不留入口）"
    monkeypatch.setattr(agent, "_settle_round_notes",
                        lambda **kw: calls.append("notes"))
    monkeypatch.setattr(agent, "_maybe_split_v4", lambda: calls.append("split"))
    agent._maybe_organize_batch()
    assert calls == ["notes", "split"]        # 结算在前、结构树在后


def test_v4_split_reads_live_files_not_block_map(monkeypatch, tmp_path):
    """分域的输入只有活性文件（路径 + 首行）；没有块地图、没有块归属。"""
    agent, task = _agent(
        monkeypatch, tmp_path,
        # 两个文件在**不同轮**动过 → 同轮共现分两簇（代码的『拆不拆』判据要求 ≥2 簇）
        _rounds_with_file("gaia_bench/run.py")
        + _rounds_with_file("gaia_bench/report.md", seq=2),
        org_watermark=0, org_grace_rounds=0)
    seen: dict = {}

    def fake_stream(messages, tools=None, purpose="working"):
        seen["text"] = "\n".join(str(m.get("content")) for m in messages)
        seen["tools"] = tools
        return "", [{
            "id": "c1", "name": "submit_domains",
            "arguments": json.dumps({
                "domains": [{"name": "A", "parent": "", "path": "gaia_bench/"}],
                "responsibilities": {"A": "跑评测"},
            }, ensure_ascii=False),
        }], None

    monkeypatch.setattr(agent, "_stream_call", fake_stream)
    agent._maybe_split_v4()

    assert "[活性文件]" in seen["text"]
    assert "gaia_bench/run.py" in seen["text"]          # 活性文件进了输入
    assert "gaia_bench/report.md" in seen["text"]
    assert "[分块地图]" not in seen["text"]              # 块地图不再进分域输入
    assert task.rounds[0]["split_state"] == "ready"      # 批次标记
    assert any(str(e.get("name")) == "A" for e in (task.registry or []))   # 产物落注册表


def test_forked_agent_gets_the_same_tail_envelope(monkeypatch, tmp_path):
    """**fork 过的 agent 也要拿到尾部信封**（2026-09-22 用户："不是有 todo 吗？咋不用呢？"）。

    原先 fork 那条路**直接 return**：凡激活过的子 agent，手上只有"自己的轮 ＋ 别人的段落"，
    拿不到 `[todo]`/账本（`[任务状态]`）、身份卡、职责表、执行者索引、传话、文件变更通知，
    连用户粘贴的附件与刚看到的图都送不到——计划与拍板无处可查，只能每步在思考里重推
    （实测 R7：41 步、思考 213,551 字符、27.5 分钟）。这里钉住"两条路同一套尾部"。
    """
    rounds = [_round_writing(1, "a/one.py"), _round_writing(2, "a/two.py")]
    agent, task = _agent(monkeypatch, tmp_path, rounds)
    task.registry.append({"id": "A", "name": "甲", "files": ["a/one.py", "a/two.py"],
                          "forked_at": 1})
    # 账本里放一条"已决策"，todo 里放一个进行中的阶段——这两样必须能进它的上下文
    task.task_state = {"goal": "把甲这条线做完",
                       "decisions": ["甲的口径按 X（R1·Main）"]}
    task.todos = {"甲": {"milestone": {"goal": "甲第一阶段", "acceptance": ["跑通"],
                                      "status": "active"},
                        "steps": [{"text": "先改 a/one.py", "done": False}]}}
    rounds[1]["active_view"] = "甲"
    agent.rounds = rounds
    agent.current_round = rounds[1]
    agent.messages = []

    text = json.dumps(agent._assemble_messages(deliver=False), ensure_ascii=False)

    assert "[任务状态]" in text, "账本（已决策/已知问题）没进 fork 过的 agent"
    assert "[当前阶段]" in text and "甲第一阶段" in text, "todo 段落没进（计划无处可放）"
    assert "[当前身份]" in text and "[全局职责表]" in text, "身份卡/职责表没进"


def test_open_round_does_not_leak_into_other_views(monkeypatch, tmp_path):
    """**还在跑的那一轮不进别人的视图**（2026-09-22 用户："为什么 A 在跑，main 对应的
    上下文也在涨？其只需要等 A 整理好之后增加一次就可以吧"）。

    开放轮是"在飞"的工作：它只该出现在**它自己那一轮**的装配里（正在干的那个 agent 的
    实时流），不该逐条算进每个 agent 的体量——否则界面上的数字一轮里一直在涨，而它永远
    用不上（主 agent 只在轮开启时起手；等它真被调用时那一轮已闭合、有段落就按段落进）。
    """
    rounds = [_round_writing(1, "a/one.py"), _round_writing(2, "b/two.py")]
    rounds[0]["end_state"] = "completed"
    rounds[0]["note_state"] = "done"
    rounds[0]["note"] = {"seq": 1, "sentence": "写了 a/one.py", "failures": [],
                         "executor": "Main", "ledger_append": {}}
    rounds[1]["end_state"] = "open"                 # 还在跑
    rounds[1]["active_view"] = "甲"
    # 给这一轮的事件塞个**唯一标记**：文件地图/信封里只有路径，拿路径断言会误判
    for e in rounds[1]["events"]:
        for tc in ((e.get("message") or {}).get("tool_calls") or []):
            tc["function"]["arguments"] = json.dumps(
                {"path": "b/two.py", "content": "MARKER_OPEN_ROUND"})
    agent, task = _agent(monkeypatch, tmp_path, rounds)
    task.registry.append({"id": "A", "name": "甲", "files": ["b/two.py"],
                          "forked_at": 2})
    agent.current_round = None

    # 整条消息序列化（**含 tool_calls**）：标记写在工具调用参数里，只看 content 会漏
    shared = json.dumps(agent._assemble_messages(deliver=False), ensure_ascii=False)
    assert "写了 a/one.py" in shared, "已闭合轮的段落照旧进"
    assert "MARKER_OPEN_ROUND" not in shared, "别人还在跑的轮不该进共享装配（数字会一直涨）"

    mine = agent._fork_baseline("甲", rounds)
    own = json.dumps(mine or [], ensure_ascii=False)
    assert "MARKER_OPEN_ROUND" in own, "自己那一轮（即便是开放轮）必须照旧全量——那是它正在干的工作集"


def test_split_is_refused_by_code_when_nobody_is_full(monkeypatch, tmp_path):
    """**分不分由代码判**：一条线都没到水位 → 记"不分"、标 skipped、**不调模型**。

    用户口径（2026-09-20）："假如第一次分域出来 A B C，而第二次是 A 满了，其就需要判断
    是否需要将 A 的工作量继续往下分。而且现在分域是由代码决定的，LLM 画的是结构树。
    不是其说分不分的。"
    """
    rounds = [_round_writing(1, "a/one.py"), _round_writing(2, "b/two.py")]
    rounds[0]["domains"] = [{"name": "甲", "files": ["a/one.py"]},
                            {"name": "乙", "files": ["b/two.py"]}]
    agent, task = _agent(monkeypatch, tmp_path, rounds)        # 默认水位 100,000（远高于材料）
    task.registry.append({"id": "A", "name": "甲", "files": ["a/one.py"]})
    task.registry.append({"id": "B", "name": "乙", "files": ["b/two.py"]})
    monkeypatch.setattr(agent, "_stream_call",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("判'不拆'时不该调模型")))
    monkeypatch.setattr(agent, "_persist_rounds", lambda: None)

    agent._maybe_split_v4()

    assert [str(r.get("split_state")) for r in task.rounds] == ["skipped", "skipped"]
    notes = "\n".join(str(h.get("detail")) for h in task.history)
    assert "不分" in notes and "没有到水位的域" in notes


def test_first_split_also_waits_for_the_watermark(monkeypatch, tmp_path):
    """第一次分域同样**没到水位就不拆**（代码判据，与后续分域同一条线）。"""
    rounds = [_round_writing(1, "a/one.py"), _round_writing(2, "b/two.py")]
    agent, task = _agent(monkeypatch, tmp_path, rounds)      # 默认水位 100,000
    monkeypatch.setattr(agent, "_stream_call",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("没到水位不该调模型")))
    monkeypatch.setattr(agent, "_persist_rounds", lambda: None)

    agent._maybe_split_v4()

    assert [str(r.get("split_state")) for r in task.rounds] == ["skipped", "skipped"]
    assert "还没到水位" in "\n".join(str(h.get("detail")) for h in task.history)


def test_split_is_refused_when_the_line_cannot_be_divided(monkeypatch, tmp_path):
    """文件**总是同轮一起动** = 一摊活 → 不分（分不开，拆了也是瞎猜）。"""
    rounds = [_round_writing(1, "a/one.py", "a/two.py")]        # 同轮 → 连成一簇
    agent, task = _agent(monkeypatch, tmp_path, rounds, org_watermark=0,
                         org_grace_rounds=0)
    monkeypatch.setattr(agent, "_stream_call",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("判'不拆'时不该调模型")))
    monkeypatch.setattr(agent, "_persist_rounds", lambda: None)

    agent._maybe_split_v4()

    assert task.rounds[0]["split_state"] == "skipped"
    assert "分不开" in "\n".join(str(h.get("detail")) for h in task.history)


def test_split_focuses_the_line_that_is_full(monkeypatch, tmp_path):
    """判"要分"时，指令里点明**哪条线**要往下分（模型只画那一条的树）。"""
    rounds = [_round_writing(1, "a/one.py"), _round_writing(2, "a/two.py"),
              _round_writing(3, "b/three.py"), _round_writing(4, "b/four.py")]
    rounds[0]["domains"] = [{"name": "甲", "files": ["a/one.py", "a/two.py"]},
                            {"name": "乙", "files": ["b/three.py", "b/four.py"]}]
    agent, task = _agent(monkeypatch, tmp_path, rounds, org_watermark=1,
                         org_grace_rounds=0)
    task.registry.append({"id": "A", "name": "甲",
                          "files": ["a/one.py", "a/two.py"]})
    task.registry.append({"id": "B", "name": "乙",
                          "files": ["b/three.py", "b/four.py"]})
    seen: dict = {}

    def fake_stream(messages, tools=None, purpose="working"):
        seen["text"] = "\n".join(str(m.get("content")) for m in messages)
        return "", [{"id": "c1", "name": "submit_domains",
                     "arguments": json.dumps({
                         "domains": [{"name": "甲", "parent": "", "path": "a/one.py"},
                                     {"name": "甲-1", "parent": "甲", "path": "a/two.py"},
                                     {"name": "乙", "parent": "",
                          "paths": ["b/three.py", "b/four.py"]}],
                         "responsibilities": {"甲-1": "另一摊"},
                     }, ensure_ascii=False)}], None

    monkeypatch.setattr(agent, "_stream_call", fake_stream)
    monkeypatch.setattr(agent, "_persist_rounds", lambda: None)
    agent._maybe_split_v4()

    assert "[这一批往下分的线]" in seen["text"], "没告诉模型这一批要往下分哪条线"
    assert ("甲" in seen["text"]) or ("乙" in seen["text"])
    assert any("分域：聚焦" in str(h.get("detail")) for h in task.history)
    # **原样留档**（用户 2026-09-22："第二次调用画的新节点呢？"）：模型画的树与"新节点"
    # 必须能在轮上查到，否则再问一次又答不出来（机械后处理会改写那份树）
    drawn = task.rounds[0].get("split_drawn") or {}
    assert "甲-1" in drawn.get("nodes", []), drawn
    assert "甲-1" in drawn.get("new", []), drawn
    assert any("这一批画出" in str(h.get("detail")) for h in task.history)


def test_same_name_nodes_merge_into_one_agent(monkeypatch, tmp_path):
    """同名同父的顶层节点**机械归并**（实测缺陷：同名会被落地成两个同名 agent）。

    名字是路由与执行者索引的唯一身份——产物里同一个职责写成两个节点时，
    代码把它们合成一个（路径取并集），而不是造两个分不清的 agent。
    """
    domains = [
        {"name": "上下文装配与附件注入", "path": "src/wovra/attachments.py"},
        {"name": "上下文装配与附件注入",
         "paths": ["src/wovra/agent/assembly.py", "tests/test_attachments.py"]},
        {"name": "上下文装配与附件注入", "parent": "别的父", "path": "x.py"},
        {"name": "serve 接口层", "path": "src/wovra/serve.py"},
    ]
    notes = Agent._merge_same_name_domains(domains)

    assert len(domains) == 3                                   # 顶层两条合成一条
    merged = domains[0]
    assert merged["name"] == "上下文装配与附件注入"
    assert merged["paths"] == ["src/wovra/attachments.py",
                               "src/wovra/agent/assembly.py",
                               "tests/test_attachments.py"]
    assert "path" not in merged
    assert domains[1]["name"] == "上下文装配与附件注入"          # 父不同的同名节点不并
    assert domains[1]["parent"] == "别的父"
    assert "同名节点归并" in notes[0] and "×2" in notes[0]


def test_same_name_merge_reaches_registry_as_one_agent(monkeypatch, tmp_path):
    """归并后的产物落地 → 注册表里这个名字只出现一次。"""
    from wovra import registry as registry_module

    domains = [
        {"name": "域X", "path": "a/x.py", "description": "短"},
        {"name": "域X", "path": "b/x.py", "description": "更长的描述，落地时留下这条"},
    ]
    Agent._merge_same_name_domains(domains)
    assert domains[0]["paths"] == ["a/x.py", "b/x.py"]
    entries = registry_module.build_entries(domains, "")
    assert [e["name"] for e in entries] == ["域X"]              # 一个名字一个 agent
    assert entries[0]["description"].startswith("更长的描述")   # 描述取信息多的那条


def test_split_failure_leaves_reason_on_round(monkeypatch, tmp_path):
    """分域失败必留痕：原因同时写**轮字段**（抗并发写丢 history）与 history。"""
    agent, task = _agent(monkeypatch, tmp_path,
                         _rounds_with_file("a.py")
                         + _rounds_with_file("b.py", seq=2),
                         org_watermark=0, org_grace_rounds=0)
    monkeypatch.setattr(agent, "_split_rounds", lambda *a, **k: False)
    agent._maybe_split_v4()

    assert task.rounds[0]["split_state"] == "failed"
    assert "分域未返回可用产物" in task.rounds[0]["split_note"]
    assert any(h.get("kind") == "split" and "V4 分域失败" in str(h.get("detail"))
               for h in task.history)


def test_split_failure_uses_pending_reason_and_exception(monkeypatch, tmp_path):
    """原因优先取暂存里的（产物不可用），异常路则带上异常原文。"""
    agent, task = _agent(monkeypatch, tmp_path,
                         _rounds_with_file("a.py")
                         + _rounds_with_file("b.py", seq=2),
                         org_watermark=0, org_grace_rounds=0)
    task.rounds[0]["pending_org"] = {"split_assessment": {"reason": "产物被截断"}}
    monkeypatch.setattr(agent, "_split_rounds", lambda *a, **k: False)
    agent._maybe_split_v4()
    assert task.rounds[0]["split_note"] == "产物被截断"

    agent2, task2 = _agent(monkeypatch, tmp_path,
                           _rounds_with_file("a.py", seq=1)
                           + _rounds_with_file("b.py", seq=2),
                           org_watermark=0, org_grace_rounds=0)

    def boom(*_args, **_kwargs):
        raise RuntimeError("端点 400：产物结构非法")

    monkeypatch.setattr(agent2, "_split_rounds", boom)
    agent2._maybe_split_v4()
    assert "端点 400" in task2.rounds[0]["split_note"]
    assert task2.rounds[0]["split_state"] == "failed"


def test_split_instruction_forbids_duplicate_names():
    """指令里必须留着"别写两个同名节点"那条（防复发；代码归并是保证，这条是减压）。"""
    from wovra.agent.prompts import _SPLIT_LIVE_INSTRUCTIONS as text

    assert "别写成两个同名节点" in text


def test_split_prompt_carries_format_discipline_before_instruction():
    """格式纪律（2026-09-11"护栏前移"）要接在**现行**分域调用里，且在指令之前。

    实测根因：长中文叙述里混进未转义 ASCII 双引号会截断提交参数。旧整理路
    有这道"防"（`_ORG_FORMAT_DISCIPLINE`），随对照组删除一并没了——现在只由
    失败后的带诊断重发（治）兜底，这里把它接回提交之前（防）。
    """
    from wovra.agent.maintenance import _split_live_prompt

    text = _split_live_prompt(["1. src/a.py"], ["- src/a.py｜轮 1"])
    assert "[格式纪律]" in text and "不要使用英文双引号" in text
    # 纪律紧挨着指令体（材料 → 纪律 → 指令），提交那句仍收尾
    assert text.index("[格式纪律]") < text.rindex("[分域结构指令]")
    assert text.index("[格式纪律]") < text.index("完成后调用 submit_domains")
    # 结算路不夹带它（各调用只带自己的纪律）
    from wovra.agent.prompts import _ROUND_NOTE_INSTRUCTION
    assert "[格式纪律]" not in _ROUND_NOTE_INSTRUCTION


# ---- 过分域的机械兜底（2026-09-17：用户"A-F 有些过分分域了"）----


def _round_writing(seq: int, *paths: str) -> dict:
    """一轮：写若干个文件（活性文件＝被写过的文件，机械判据用）。"""
    events = [make_event(f"R{seq}-E00", "user", {"role": "user", "content": "干活"})]
    for i, path in enumerate(paths, 1):
        events.append(make_event(f"R{seq}-E{i:02d}-C", "tool_call", {
            "role": "assistant", "content": "",
            "tool_calls": [{"id": f"w{seq}-{i}", "type": "function",
                            "function": {"name": "write_file",
                                         "arguments": json.dumps({"path": path,
                                                                  "content": "x"})}}],
        }))
        events.append(make_event(f"R{seq}-E{i:02d}-R", "tool_result",
                                 {"role": "tool", "tool_call_id": f"w{seq}-{i}",
                                  "content": f"已写入 {path}"}, tool_name="write_file"))
    events.append(make_event(f"R{seq}-EF", "final_answer",
                             {"role": "assistant", "content": "写好了"}))
    return {"seq": seq, "user_input": {"original": "干活", "normalized": ""},
            "events": events, "refined_index": {}, "end_state": "completed",
            "org_state": ""}


def test_domains_never_apart_chain_does_not_remove_twice(monkeypatch, tmp_path):
    """合并链上**被并掉的节点不能 remove 两次**（2026-09-18 实测事故）。

    会话 `20260918-104931-987e97`：三个顶层域里"文件少"的那个先后与两个"文件多"的
    都满足合并——第一次把它从 domains 里 remove 掉，第二次再 remove 同一个对象就抛
    `ValueError: list.remove(x): x not in list`，整批分域失败（history 里只有一句
    "V4 分域失败（R1–R4）：ValueError…"）。书签必须记在**被并掉**那方的索引上。
    """
    rounds = [_round_writing(7, "a.py", "b.py", "c.py"),
              _round_writing(8, "a.py", "b.py", "c.py")]
    agent, _task = _agent(monkeypatch, tmp_path, rounds)
    domains = [
        {"name": "甲", "files": ["a.py"]},                       # 小（被并两次的那方）
        {"name": "乙", "files": ["a.py", "b.py"]},
        {"name": "丙", "files": ["a.py", "c.py"]},
    ]

    notes = agent._merge_never_apart_domains(domains, rounds)   # 修前这里抛 ValueError

    assert len(notes) == 2                                       # 甲→乙、乙＋甲→丙 两条
    assert len(domains) == 1                                     # 三条活并成一条
    for f in ("a.py", "b.py", "c.py"):
        assert f in domains[0]["files"]


def test_domain_drop_is_by_identity_not_by_equality(monkeypatch, tmp_path):
    """删节点必须**按对象身份**，不能按值相等（2026-09-18 同类隐患审计）。

    `list.remove` 比的是 `==`：产物里两个节点**内容完全一样**（同名、同文件）时，
    它会删掉列表里第一个等值项——也就是把想留下的那个删了、想删的留下了，而且
    **一声不响**（上一批修的 double-remove 是这条的显性版本：同一个对象删两次直接抛）。
    """
    from wovra.agent.maintenance import _drop_domain_by_identity

    keep = {"name": "甲", "files": ["a.py"]}
    dup = {"name": "甲", "files": ["a.py"]}          # 等值、不同对象
    domains = [keep, dup]

    assert _drop_domain_by_identity(domains, dup) is True
    assert len(domains) == 1
    assert domains[0] is keep                        # 删掉的是 dup，留下的还是 keep 这个对象

    # 不在列表里 → 返回 False（不抛），调用方自行决定要不要留痕
    assert _drop_domain_by_identity(domains, {"name": "丙"}) is False


def test_mechanical_steps_failure_does_not_kill_the_batch(monkeypatch, tmp_path):
    """机械后处理单步出错，**产物照常落地**（2026-09-18 用户："以后如何杜绝"）。

    `_merge_same_name_domains` / `_bind_files_by_path` / `_merge_never_apart_domains`
    / `_auto_claim` 是纯代码的结构性整理，产出是"更干净的 domains"，**不是**分域
    成立的前提。任一步抛异常就整批 failed，代价是"模型已经算出正确的树，却被我们
    自己的整理步骤葬掉"（实测 §193：四轮全 failed、一个 agent 都没长出来）。
    护栏：跳过 + 留痕，产物继续落地。
    """
    rounds = [_round_writing(7, "a/one.py"), _round_writing(8, "b/two.py")]
    agent, task = _agent(monkeypatch, tmp_path, rounds,
                         org_watermark=0, org_grace_rounds=0)
    product = {"domains": [{"name": "甲", "path": "a/"},
                           {"name": "乙", "path": "b/"}],
               "split_assessment": {}, "unassigned": {}}
    # 只桩模型调用（真实管线照跑）：返回一个合法产物
    monkeypatch.setattr(agent, "_stream_call",
                        lambda messages, tools=None, purpose="": (
                            "", [{"name": "submit_domains",
                                  "arguments": json.dumps(product, ensure_ascii=False)}],
                            {}))
    monkeypatch.setattr(agent, "_persist_rounds", lambda: None)

    # 同名归并这一步炸掉（模拟实测那种 ValueError）
    def boom(_domains):
        raise ValueError("list.remove(x): x not in list")
    monkeypatch.setattr(agent, "_merge_same_name_domains", boom)

    agent._maybe_split_v4()

    assert all(str(r.get("split_state")) == "ready" for r in task.rounds), \
        "机械步骤出错不该让整批分域失败"
    notes = "\n".join(str(h.get("detail")) for h in task.history
                      if h.get("kind") == "maintenance")
    assert "同名节点归并 出错已跳过" in notes and "ValueError" in notes


def test_domains_never_apart_are_merged(monkeypatch, tmp_path):
    """**从未分开过**的两个域并成一个（活跃轮被包含，且共现 ≥2 轮）。"""
    rounds = [_round_writing(7, "a/one.py", "b/two.py"),
              _round_writing(8, "a/one.py", "b/two.py"),
              _round_writing(9, "a/one.py"),
              _round_writing(10, "c/three.py")]
    agent, _task = _agent(monkeypatch, tmp_path, rounds)
    domains = [
        # 活跃轮 {7,8,9}
        {"name": "附件与装配", "files": ["a/one.py", "b/two.py"], "description": "附件通道"},
        # 活跃轮 {7,8} ⊆ 上面 → 从没单独出现过 → 并
        {"name": "前端", "files": ["b/two.py"], "description": "前端"},
        # 活跃轮 {10} → 分开过 → 是另一条活
        {"name": "工具层", "files": ["c/three.py"], "description": "工具"},
    ]
    notes = agent._merge_never_apart_domains(domains, rounds)

    # 合并后的名字要把原来那摊活说出来（名字即路由身份，不能名不副实）
    assert [d["name"] for d in domains] == ["附件与装配＋前端", "工具层"]
    kept = next(d for d in domains if d["name"].startswith("附件与装配"))
    assert "b/two.py" in kept["files"]                 # 文件不丢
    assert notes and "前端" in notes[0]


def test_domains_with_identical_active_rounds_merge(monkeypatch, tmp_path):
    """活跃轮**完全相同**的两个域是一摊活——但**要 ≥2 轮共现**才算证据。

    口径改动（2026-09-20 用户报障后）：原先"只有一轮证据时也算"。一轮共现里，
    凡是那轮碰过的域两两都"从未分开"——那不是证据，是一个样本。实测会话
    `20260918-165925-fe2e72` 的两次分域各按这条吞掉一条工作线（batch R1-R4 时
    「视觉眼睛」与「工作日志」活跃集合都是 {R3}；batch 只剩 R6 时更多域都是 {R6}），
    最后拼出「视觉眼睛与看图预算＋项目说明与工作日志＋webui 前端页面」三段名，
    注册表留下同名空壳（界面写"B 未激活（零成本待命）"）。
    """
    # ① 一轮共现 → 不并（一个样本）
    one = [_round_writing(7, "a/one.py", "b/two.py")]
    agent, _task = _agent(monkeypatch, tmp_path, one)
    domains = [{"name": "甲", "files": ["a/one.py"]},
               {"name": "乙", "files": ["b/two.py"]}]
    assert agent._merge_never_apart_domains(domains, one)
    assert len(domains) == 2, "一轮共现不算'从未分开'"
    assert any("一个样本" in n for n in
               agent._merge_never_apart_domains(domains, one)), "要留痕说明为什么没并"

    # ② 两轮共现、谁都没单独出现过 → 并（这才是"从未分开"）
    two = [_round_writing(7, "a/one.py", "b/two.py"),
           _round_writing(8, "a/one.py", "b/two.py")]
    agent2, _task2 = _agent(monkeypatch, tmp_path, two)
    domains2 = [{"name": "甲", "files": ["a/one.py"]},
                {"name": "乙", "files": ["b/two.py"]}]
    assert agent2._merge_never_apart_domains(domains2, two)
    assert len(domains2) == 1


def test_two_existing_agents_are_never_fused_by_the_mechanical_merge(monkeypatch, tmp_path):
    """**既有 agent 不许被"从未分开"吞掉**（2026-09-20 实测：名字即身份）。

    会话 `20260918-165925-fe2e72`：两次分域各把两条既有工作线拼成一个名字，
    注册表里留下同名空壳（界面写"B 未激活（零成本待命）"）。判据只该给**新提出来的
    节点**瘦身，不该重划老身份。
    """
    rounds = [_round_writing(7, "a/one.py", "b/two.py"),
              _round_writing(8, "a/one.py", "b/two.py")]
    agent, task = _agent(monkeypatch, tmp_path, rounds)
    for entry in task.registry:                      # 两个都已是注册表里的 agent
        if entry.get("id") != "Main":
            entry["name"] = "甲"
    task.registry.append({"id": "A", "name": "甲", "files": ["a/one.py"],
                          "history_files": []})
    task.registry.append({"id": "B", "name": "乙", "files": ["b/two.py"],
                          "history_files": []})
    domains = [{"name": "甲", "files": ["a/one.py"]},
               {"name": "乙", "files": ["b/two.py"]}]

    notes = agent._merge_never_apart_domains(domains, rounds)

    assert len(domains) == 2, "既有 agent 被机械并掉了"
    assert any("既有 agent" in n for n in notes)


def test_single_shared_round_with_exclusive_rounds_does_not_merge(monkeypatch, tmp_path):
    """只在一轮里同现、但各自都有独占轮 → 不并（否则一晚的活跃轮就把整棵树并成一个）。"""
    rounds = [_round_writing(7, "a/one.py", "b/two.py", "c/three.py"),
              _round_writing(8, "a/one.py"),
              _round_writing(9, "b/two.py"),
              _round_writing(10, "c/three.py")]
    agent, _task = _agent(monkeypatch, tmp_path, rounds)
    domains = [{"name": "甲", "files": ["a/one.py"]},
               {"name": "乙", "files": ["b/two.py"]},
               {"name": "丙", "files": ["c/three.py"]}]

    assert agent._merge_never_apart_domains(domains, rounds) == []
    assert len(domains) == 3


def test_report_domain_does_become_an_agent(monkeypatch, tmp_path):
    """**留痕/报告类域照常建 agent**（2026-09-17 用户口径更正）。

    我先前加过"留痕类域一律不建 agent"的准则，理解偏了：用户要的是"可以有一个 agent
    专门写报告"，而**活性文件不许无人管**——无人管就是机制错误（见落地后的完整性检查）。
    """
    from wovra import registry as registry_module

    agent, _task = _agent(monkeypatch, tmp_path, _rounds_with_file("a.py"))
    domains = [
        {"name": "报告与留痕", "files": ["docs/worklog.md", ".gitignore"],
         "description": "写 worklog 与自检报告"},
        {"name": "真活", "files": ["src/wovra/attachments.py"]},
    ]
    assert not hasattr(agent, "_demote_bookkeeping_domains")   # 那条准则已拆掉
    entries = registry_module.build_entries(domains, "")
    assert [e["name"] for e in entries] == ["报告与留痕", "真活"]


def test_ownerless_live_file_absorbed_to_public(monkeypatch, tmp_path):
    """无主活性文件自动进公共区（2026-09-20 统一口径：无主 = 待认领，不是机制问题）。

    旧行为（2026-09-17）把"活性文件无人管"报成 ⛔ 机制问题叫人——与 2026-09-18 起的
    公共区机制重复（同样的事实，一处显示"谁都能先动手"、一处报"请报告"），正是用户说
    的"新老机制混杂"。现在统一：无主活性文件并入 `Task.public_files`，谁都能先动手，
    第一次写/改的 agent 得所有权。
    """
    agent, task = _agent(monkeypatch, tmp_path, _rounds_with_file("src/wovra/attachments.py"))
    progress: list[str] = []
    agent.on_progress = progress.append

    # 注册表里只有 Main（且 Main 名下没有文件）＋ 该文件没有任何域认领 → 无主
    task.registry = [{"id": "Main", "name": "主agent", "files": []}]
    task.public_files = []
    fresh = agent._absorb_ownerless_live_files(task.registry)

    assert fresh == ["src/wovra/attachments.py"]
    assert "src/wovra/attachments.py" in (task.public_files or [])
    assert not any(h.get("kind") == "split_defect" and "无人管" in str(h.get("detail"))
                   for h in task.history)


def test_owned_live_file_is_quiet(monkeypatch, tmp_path):
    """有主就不吸收（正常态）。"""
    agent, task = _agent(monkeypatch, tmp_path, _rounds_with_file("src/wovra/attachments.py"))
    task.registry = [{"id": "Main", "name": "主agent", "files": []},
                     {"id": "A", "name": "附件", "files": ["src/wovra/attachments.py"]}]
    assert agent._absorb_ownerless_live_files(task.registry) == []


def test_identity_tools_only_advertised_after_split(monkeypatch, tmp_path):
    """**分域前不广告身份类工具**（转交/咨询/会合/通知/名册/改职责）——省掉"我是谁"的思考。

    只影响"广告"（请求里的 tools 数组）；工具方法本身照旧注册着（直接调用可用）。
    """
    agent, task = _agent(monkeypatch, tmp_path, _rounds_with_file("a.py"))
    names = lambda a: {s["function"]["name"] for s in a._stage_schemas()}

    pre = names(agent)
    assert not pre & set(Agent._IDENTITY_TOOLS)
    assert "submit_round_notes" in pre and "expand_history" in pre   # 常数/提交类常驻
    # 旧整理路的出口随对照组删除（2026-09-22）：常驻数组里不该再有它
    assert "submit_organization" not in pre and "submit_domains" in pre

    task.registry.append({"id": "A", "name": "附件", "files": ["a.py"]})
    post = names(agent)
    assert set(Agent._IDENTITY_TOOLS) <= post
    assert post - pre == set(Agent._IDENTITY_TOOLS)                  # 只多出身份类


def test_system_prompt_does_not_promise_disabled_mechanisms(monkeypatch):
    """提示词不许把**已停用**的机制说成"运行时会给你的东西"（2026-09-24）。

    踩过的实例：运行时通知那段把"文件地图"列为信封内容举例，而那份地图的注入
    2026-09-22 起已整体停用（`core._inject_file_map_if_changed` 恒返回 False，
    worklog §226）。模型于是在**等一个永远不来的信号**，还可能把"没收到"当成
    自己漏看了——举例必须是当下真会来的东西。

    这条钉的是不变式：**提示词里出现的基础设施名词，要么当下真的在用，要么就是
    在说"它不在了"**。所以这里同时断言"文件地图"不出现在提示词正文里。
    """
    from wovra.cli.prompt import _system_prompt

    for stage in ("pre", "post"):
        text = _system_prompt("managed", stage)
        assert "文件地图" not in text, (
            f"分域{stage} 的提示词里仍有'文件地图'——该机制已停用，"
            f"列在'运行时会给你'的举例里会让模型等一个不来的信号"
        )
        # 举例里仍要有真在用的东西（别把这条理解成"举例删空"）
        assert "任务状态" in text, text[:200]


def test_system_prompt_is_staged_for_the_split(monkeypatch):
    """提示词分期：分域前不写职责域/路由那套；分域后追加（用户口径）。"""
    from wovra.cli.prompt import _system_prompt

    pre = _system_prompt("managed", "pre")
    post = _system_prompt("managed", "post")
    for word in ("route_to", "join_with", "update_responsibility", "职责域"):
        assert word not in pre, f"分域前的提示词里不该出现 {word}"
        assert word in post
    assert "只有你一个 agent" in pre


def test_main_cannot_read_others_files_after_split(monkeypatch, tmp_path):
    """分域后主 agent **连读也不干**：读别人文件 → 指路（交给主人，省一次读）。"""
    agent, task = _agent(monkeypatch, tmp_path, _rounds_with_file("a.py"))
    task.registry.append({"id": "A", "name": "附件", "files": ["src/wovra/attachments.py"]})
    agent.current_round = {"seq": 1, "active_view": "Main"}
    agent.rounds = [agent.current_round]

    blocked = agent._file_permission("read", "src/wovra/attachments.py")
    assert blocked and "读也算它的活" in blocked and "route_to" in blocked
    # 自己的文件照读；分域前（P4）也照读
    assert agent._file_permission("read", "src/wovra/attachments.py") is not None
    task.registry[:] = [{"id": "Main", "name": "主agent"}]
    assert agent._file_permission("read", "src/wovra/attachments.py") is None


def test_finalize_round_respects_end_state(monkeypatch, tmp_path):
    """`finalize_round(state)` 要**真按传入的终态落盘**（2026-09-20 修）。

    它原先收 `end_state` 参数却硬写 `"open"`——异常路径于是只能把轮丢在 open，
    而"末轮未闭合"会永久点亮前端的"运行中/回答中"（实测会话
    20260920-194452-95c01e：模型调用抛错后 job 结束、R1 留 open，页面永久
    "回答中"且什么都不输出）。异常是终态，必须能收成 `failed`。
    """
    agent, task = _agent(monkeypatch, tmp_path, _rounds_with_file("a.py"))
    round_ = {"seq": 1, "active_view": "Main", "events": [], "end_state": "open"}
    agent.rounds = [round_]
    agent.current_round = round_
    agent.finalize_round("failed")
    assert round_["end_state"] == "failed"
    assert agent.current_round is None

    # 缺省仍是 open（用户 ⏹ / 步数超限的"可续跑"语义不变）
    round2 = {"seq": 2, "active_view": "Main", "events": [], "end_state": ""}
    agent.rounds.append(round2)
    agent.current_round = round2
    agent.finalize_round()
    assert round2["end_state"] == "open"


def test_spawn_creates_an_agent_in_place(monkeypatch, tmp_path):
    """**就地新建**（无主的活）：`route_to(agent="new")` 建一条空条目并把本回合交给它。

    不跑分域分析、不重排注册表；名字先给占位（身份证不能空）。
    """
    agent, task = _agent(monkeypatch, tmp_path, _rounds_with_file("a.py"))
    agent.context_mode = "managed"
    round_ = {"seq": 9, "active_view": "Main", "events": [], "route_hops": 0}
    agent.rounds = [round_]
    agent.current_round = round_

    out = agent.route_to(agent="new", reason="这摊没人认领的收尾活")
    assert "就地新建" in out
    entry = next(e for e in task.registry if e["id"] == "A")
    assert entry["status"] == "active" and entry.get("name_provisional")
    assert entry["spawned_at"] == 9
    assert agent._pending_route == "A"                      # 本回合交给它
    assert round_["route_handoff"]["to"] == "A"
    assert any(h.get("kind") == "maintenance" and "就地新建 agent" in str(h.get("detail"))
               for h in task.history)


def test_tools_array_is_frozen_within_a_round(monkeypatch, tmp_path):
    """**轮内冻结 tools 数组**（AGENTS §2）：就地新建在轮中长出第一个子 agent 时，
    这一轮剩下的请求不许跟着换数组（换了＝整段前缀作废）。变化点落在下一次开轮。"""
    agent, task = _agent(monkeypatch, tmp_path, _rounds_with_file("a.py"))
    agent.context_mode = "managed"
    round_ = {"seq": 9, "active_view": "Main", "events": [], "route_hops": 0}
    agent.rounds = [round_]
    agent.current_round = round_
    agent._round_schemas = agent._compute_stage_schemas()      # 开轮时冻结（分域前）
    before = [s["function"]["name"] for s in agent._stage_schemas()]
    assert "route_to" not in before

    agent.route_to(agent="new", reason="新活")                  # 轮中长出 A

    assert [s["function"]["name"] for s in agent._stage_schemas()] == before   # 冻结住
    agent._round_schemas = None                                 # 下一轮：按新阶段重算
    assert "route_to" in [s["function"]["name"] for s in agent._stage_schemas()]


# ---- 增量演进：名字即身份，只增不重排（2026-09-17 用户口径）----


def test_incremental_landing_keeps_identity_and_only_adds(monkeypatch, tmp_path):
    """再分域时：**同名就地更新（id 不变）**、新名字发新 id、**没提到的既有条目不退休**。"""
    agent, task = _agent(monkeypatch, tmp_path, _rounds_with_file("a/x.py"))
    task.registry.append({"id": "A", "name": "附件通道", "description": "旧描述",
                          "files": ["a/x.py"], "history_files": []})
    task.registry.append({"id": "B", "name": "工具层", "description": "保持不动",
                          "files": ["b/y.py"], "history_files": []})
    domains = [
        {"name": "附件通道", "path": "a/", "description": "新描述",
         "files": ["a/x.py", "a/new.py"], "history_files": []},
        {"name": "前端", "path": "web/", "files": ["web/index.html"], "history_files": []},
    ]

    added, updated, settle = agent._land_domains_incremental(domains)

    by_name = {e["name"]: e for e in task.registry}
    assert by_name["附件通道"]["id"] == "A"                  # 名字即身份：id 不变
    assert by_name["附件通道"]["description"] == "新描述"
    assert sorted(by_name["附件通道"]["files"]) == ["a/new.py", "a/x.py"]
    assert added == ["C"] and updated == ["A"]               # 新名字拿最小空闲 id
    assert by_name["前端"]["id"] == "C"
    assert by_name["工具层"]["id"] == "B"                    # 没提到的：原样保留（不退休）
    assert by_name["工具层"]["files"] == ["b/y.py"]
    assert agent._absorb_ownerless_live_files(task.registry) == []


def test_incremental_landing_merges_duplicate_names_first(monkeypatch, tmp_path):
    """落地**之前**先收口已累积的同名（同名即同一身份）。

    重复怎么来的：产物落地按**名字**就地更新，加载期回填按**位置**发 id——
    同一棵树在两条路径上认到不同 id，两条就都留下了。此前合并只在加载期跑，
    运行中产生的同名要等下次重载才收口；这期间本批的 `by_name`（同名取最后
    一个）与路由的 `_registry_entry_for`（同名取第一个）会指向不同条目。
    """
    agent, task = _agent(monkeypatch, tmp_path, _rounds_with_file("a/x.py"))
    task.registry.append({"id": "A", "name": "附件通道",
                          "files": ["a/x.py"], "history_files": []})
    task.registry.append({"id": "B", "name": "附件通道",        # 同名空壳
                          "files": [], "history_files": []})
    domains = [{"name": "附件通道", "path": "a/",
                "files": ["a/x.py"], "history_files": []}]

    agent._land_domains_incremental(domains)

    same = [e for e in task.registry if e.get("name") == "附件通道"]
    assert len(same) == 1                                   # 落地前已合成一条
    assert same[0]["id"] == "A"                             # 保留有文件的那条
    assert "合并同名" in "\n".join(str(h.get("detail")) for h in task.history)


def test_incremental_landing_settles_ownership(monkeypatch, tmp_path):
    """归属结算：被新域接手的文件，从别的条目（含主 agent）清单里减掉。"""
    agent, task = _agent(monkeypatch, tmp_path, _rounds_with_file("a/x.py"))
    task.registry[0]["files"] = ["a/x.py"]                   # 主 agent 手里有它
    domains = [{"name": "附件", "path": "a/", "files": ["a/x.py"], "history_files": []}]

    agent._land_domains_incremental(domains)

    main = next(e for e in task.registry if e["id"] == "Main")
    assert main["files"] == []                               # 主 agent 交出来了
    assert next(e for e in task.registry if e["name"] == "附件")["files"] == ["a/x.py"]


def test_incremental_landing_keeps_claims_this_batch_did_not_cover(monkeypatch, tmp_path):
    """**已认领的文件不因"这批产物没盖到它"而丢**（2026-09-20 用户口径）。

    用户原话："公共文件是后面第一次写/改的 agent 得所有权……有人认领来就摘，不管
    是否下次分域结果，其和分域没有关系。"——实测（探针）原先这条不成立：产物按
    `path` 重建各节点 `files`，甲的 `output/x.txt` 没被任何范围命中就从甲的清单里
    消失，再被记进公共区（谁都能改）。这里钉住"仍归原主"，同时确认**没人认领的**
    照旧进公共区。
    """
    agent, task = _agent(monkeypatch, tmp_path,
                         _rounds_with_file("output/x.txt") + _rounds_with_file("src/a.py", seq=2))
    task.registry.append({"id": "A", "name": "甲",
                          "files": ["output/x.txt"], "history_files": []})
    domains = [{"name": "甲", "path": "src/", "files": ["src/a.py"], "history_files": []},
               {"name": "乙", "path": "web/", "files": ["web/y.js"], "history_files": []}]

    agent._land_domains_incremental(domains)

    by_name = {e["name"]: e for e in task.registry}
    assert sorted(by_name["甲"]["files"]) == ["output/x.txt", "src/a.py"], "认领不该被重建吃掉"
    assert "output/x.txt" not in (task.public_files or []), "有主的文件不该进公共区"
    assert any("认领保持" in str(h.get("detail")) for h in task.history)
    assert registry_module.registry_defects(task.registry) == [], "贴回不许造成 F2 重叠"


def test_incremental_landing_hands_over_claims_the_batch_does_cover(monkeypatch, tmp_path):
    """产物**明确**把文件划给了别的节点 → 归属照常易主（认领不是铁板一块）。"""
    agent, task = _agent(monkeypatch, tmp_path, _rounds_with_file("a/x.py"))
    task.registry.append({"id": "A", "name": "甲",
                          "files": ["a/x.py"], "history_files": []})

    agent._land_domains_incremental([
        {"name": "甲", "path": "b/", "files": ["b/z.py"], "history_files": []},
        {"name": "乙", "path": "a/", "files": ["a/x.py"], "history_files": []}])

    by_name = {e["name"]: e for e in task.registry}
    assert by_name["甲"]["files"] == ["b/z.py"], "产物盖到了 → 甲交出来"
    assert by_name["乙"]["files"] == ["a/x.py"]


def test_incremental_landing_matches_by_file_overlap_when_renamed(monkeypatch, tmp_path):
    """模型改名了也**不丢身份**：名字匹配不上时按文件重叠 ≥50% 认到既有条目。"""
    agent, task = _agent(monkeypatch, tmp_path, _rounds_with_file("a/x.py"))
    task.registry.append({"id": "A", "name": "老名字",
                          "files": ["a/x.py", "a/y.py"], "history_files": []})
    # 名字换了，但两片文件还是那两片 → 该认到 A
    domains = [{"name": "新名字", "path": "a/",
                "files": ["a/x.py", "a/y.py"], "history_files": []}]

    added, updated, _settle = agent._land_domains_incremental(domains)

    entry = next(e for e in task.registry if e["id"] == "A")
    assert added == [] and updated == ["A"]                  # 没新建、更新的是 A
    assert entry["name"] == "新名字"
    assert any("文件重叠" in str(h.get("detail")) for h in task.history)


def test_executor_index_is_derived_from_the_events(monkeypatch, tmp_path):
    """执行者索引（事实态）：谁**实际**碰过哪些文件、在哪些轮——按 `route_to` 分段归位。"""
    from wovra import views as views_module

    rounds = [
        _round_writing(7, "src/wovra/attachments.py"),          # Main 自己写
        {  # R8：主 agent 转交 → A 改文件（换手点在 route_to 的调用事件之后）
            "seq": 8, "user_input": {"original": "改一下", "normalized": ""},
            "events": [
                make_event("R8-E01", "user", {"role": "user", "content": "改一下"}),
                make_event("R8-E02", "tool_call", {
                    "role": "assistant", "content": "",
                    "tool_calls": [{"id": "r1", "type": "function",
                                    "function": {"name": "route_to",
                                                 "arguments": json.dumps({"agent": "A"})}}]}),
                make_event("R8-E03", "tool_result",
                           {"role": "tool", "tool_call_id": "r1", "content": "已转交"},
                           tool_name="route_to"),
                make_event("R8-E04", "tool_call", {
                    "role": "assistant", "content": "",
                    "tool_calls": [{"id": "w1", "type": "function",
                                    "function": {"name": "write_file",
                                                 "arguments": json.dumps(
                                                     {"path": "src/wovra/serve.py",
                                                      "content": "x"})}}]}),
                make_event("R8-E05", "tool_result",
                           {"role": "tool", "tool_call_id": "w1",
                            "content": "已写入 src/wovra/serve.py"},
                           tool_name="write_file"),
            ],
            "refined_index": {}, "end_state": "completed", "org_state": "",
            "active_view": "A",
        },
    ]
    lines = views_module.executor_index_lines(rounds)
    text = "\n".join(lines)

    assert "Main：src/wovra/attachments.py（改，R7）" in text
    assert "A：src/wovra/serve.py（改，R8）" in text
    # 只读过标"读"（不等于归它管）
    read_only = [{"seq": 9, "user_input": {"original": "看", "normalized": ""},
                  "events": [
                      make_event("R9-E01", "user", {"role": "user", "content": "看"}),
                      make_event("R9-E02", "tool_call", {
                          "role": "assistant", "content": "",
                          "tool_calls": [{"id": "r2", "type": "function",
                                          "function": {"name": "read_file",
                                                       "arguments": json.dumps(
                                                           {"path": "README.md"})}}]}),
                      make_event("R9-E03", "tool_result",
                                 {"role": "tool", "tool_call_id": "r2",
                                  "content": "内容"}, tool_name="read_file"),
                  ], "refined_index": {}, "end_state": "completed", "org_state": "",
                  "active_view": "Main"}]
    assert "README.md（读，R9）" in "\n".join(views_module.executor_index_lines(read_only))


def test_spawned_agent_gets_its_duty_from_its_own_round(monkeypatch, tmp_path):
    """**自动补职责**：就地新建的 agent 没自己补时，用它那一轮的段落兜底（并留痕）。"""
    agent, task = _agent(monkeypatch, tmp_path, _rounds_with_file("a.py"))
    agent.context_mode = "managed"
    round_ = {"seq": 9, "active_view": "Main", "events": [], "route_hops": 0}
    agent.rounds = [round_]
    agent.current_round = round_
    agent.route_to(agent="new", reason="收尾这摊活")
    entry = next(e for e in task.registry if e["id"] == "A")
    assert entry.get("name_provisional") is True

    # 它这一轮干完，产出段落（没人调 update_responsibility）
    round_["note"] = {"seq": 9, "sentence": "收尾这摊活：改了 a.py 并跑通测试", "failures": [],
                      "executor": "A", "ledger_append": {}}
    round_["note_state"] = "done"
    agent._fill_spawned_agent_duties(round_)

    assert entry.get("name_provisional") is None            # 占位标记撤掉
    assert entry["description"].startswith("收尾这摊活：改了 a.py")
    assert any("自动补职责" in str(h.get("detail")) for h in task.history)


def test_spawned_agent_status_is_reconciled_with_its_rounds(monkeypatch, tmp_path):
    """就地新建的域，`status` 要按"它名下有没有轮"校准（2026-09-24，外部评审查出）。

    `_spawn_agent` 建条目时写死 `status="active"`，而**唯一会改它的**
    `split_lifecycle.apply_status` 只处理"分域产物里点到名的域"——就地新建的
    不在其中。于是它若此后一轮都没干（路由没走它），条目**永远停在 active**：
    自称在干活、实际什么也没做。

    判据与 `apply_status` 同一条：**名下有命中轮 → active，否则 dormant**。
    """
    agent, task = _agent(monkeypatch, tmp_path, _rounds_with_file("a.py"))
    agent.context_mode = "managed"
    round_ = {"seq": 9, "active_view": "Main", "events": [], "route_hops": 0}
    agent.rounds = [round_]
    agent.current_round = round_
    agent.route_to(agent="new", reason="收尾这摊活")
    entry = next(e for e in task.registry if e["id"] == "A")
    assert entry["status"] == "active"          # 建的时候是 active（接手本轮，合理）

    # ① 它名下**没有**任何轮 → 应校准为 dormant（否则永远自称在干活）
    agent._fill_spawned_agent_duties(round_)
    assert entry["status"] == "dormant", (
        f"建了没派上用场的域还自称 active：{entry['status']}"
    )
    assert any("新建域状态校准" in str(h.get("detail")) for h in task.history), \
        "校准要留痕（不然不知道为什么变了）"

    # ② 它名下**有**轮 → 保持/回到 active（两边判据一致）
    round_["active_view"] = "A"
    agent._fill_spawned_agent_duties(round_)
    assert entry["status"] == "active", entry["status"]


def test_serve_meta_exposes_awaiting_user(monkeypatch):
    """`awaiting_user` 上屏：serve 的轮元数据要把它透出去（前端据此渲染 ⏳ 行）。"""
    from wovra import serve as serve_module
    meta = serve_module._round_meta({
        "seq": 1, "folded": False, "org_state": "", "events": [],
        "note": {"seq": 1, "sentence": "给了八条", "failures": [],
                 "awaiting_user": "要不要让 B 合进报告"},
    })
    assert meta["awaiting_user"] == "要不要让 B 合进报告"


# ---- fork：未激活共享 → 首次激活快照 → 自己的轮全量/别人的轮段落 → 水位回落 ----


def _fork_fixture(monkeypatch, tmp_path):
    """两轮：R1 主 agent 干（写了 a/x.py），R2 转交 A 干（写了 a/y.py）。"""
    rounds = [_round_writing(1, "a/x.py"),
              _round_writing(2, "a/y.py")]
    rounds[1]["active_view"] = "A"
    rounds[0]["note"] = {"seq": 1, "sentence": "主 agent 建了 a/x.py", "failures": [],
                         "executor": "Main", "ledger_append": {}}
    rounds[0]["note_state"] = "done"
    rounds[1]["note"] = {"seq": 2, "sentence": "A 建了 a/y.py", "failures": [],
                         "executor": "A", "ledger_append": {}}
    rounds[1]["note_state"] = "done"
    agent, task = _agent(monkeypatch, tmp_path, rounds)
    task.registry.append({"id": "A", "name": "附件", "files": ["a/y.py"]})
    agent.rounds = rounds
    agent.current_round = None
    return agent, task, rounds


def test_unactivated_agent_shares_the_public_context(monkeypatch, tmp_path):
    """**未激活**的 agent 不持有自己的上下文（forked_at=0 → 走公共那条线）。"""
    agent, task, rounds = _fork_fixture(monkeypatch, tmp_path)
    assert agent._fork_baseline("A", rounds[:1]) is None      # 没激活 → 按公共上下文装配
    assert "a/x.py" in "\n".join(
        str(m.get("content")) for m in agent._assemble_messages()
    )


def test_forked_agent_sees_own_rounds_raw_and_others_as_paragraphs(monkeypatch, tmp_path):
    """fork 过：**自己干的轮全量原文**（含已折档的）、其余的轮只进那一段话。

    口径（v4-intent §3.8，2026-09-22 订正）：自己的轮**不因公共折档被压成段落**——
    前缀冻结（"已 fork 的子 agent 不跟着这次折叠走"），公共那条线的 `folded` 只服务
    公共上下文与**未来的** fork/回落。子 agent 自己的压缩走**回落**
    （`_maybe_fall_back_to_public`：到**自己的**水位时重建为"当前公共上下文 ＋ 职责"）。
    原先这里写着 `own and not folded`（2026-09-20 那次改动），把已折档的自己轮也压成
    段落——于是子 agent 的上下文永远长不到自己的水位，`回落`/自己的分域判定永不触发。
    """
    agent, task, rounds = _fork_fixture(monkeypatch, tmp_path)
    next(e for e in task.registry if e["id"] == "A")["forked_at"] = 2
    rounds[1]["folded"] = True          # R2：A 自己干的、**已折档** → 对它仍按原文进
    # R3：A 自己干的、还没折档的轮 → 同样按原文进
    rounds.append(_round_writing(3, "a/z.py"))
    rounds[2]["active_view"] = "A"
    rounds[2]["note_state"] = "done"
    rounds[2]["note"] = {"seq": 3, "sentence": "A 建了 a/z.py", "failures": [],
                         "executor": "A", "ledger_append": {}}

    base = agent._fork_baseline("A", rounds)
    text = "\n".join(str(m.get("content")) for m in base)

    assert "已写入 a/z.py" in text                          # 自己干的轮：全量原文
    assert "已写入 a/y.py" in text                          # 自己干的**已折档**轮：仍全量
    assert "主 agent 建了 a/x.py" in text                   # 别人的轮：**那一段话**
    assert "已写入 a/x.py" not in text                      # 别人的轮不是全量原文（只进段落）
    assert "👤 干活" in text                                # 用户原话逐字仍在


def test_fork_baseline_starts_at_the_baseline_point(monkeypatch, tmp_path):
    """`forked_at` 是基线点：**它之前**自己干过的轮也只进段落（那是接手时的公共快照）。"""
    agent, task, rounds = _fork_fixture(monkeypatch, tmp_path)
    next(e for e in task.registry if e["id"] == "A")["forked_at"] = 3
    rounds[1]["active_view"] = "A"       # R2 也是 A 干的，但在基线点之前
    rounds.append(_round_writing(3, "a/z.py"))
    rounds[2]["active_view"] = "A"       # R3 = 基线点那一轮
    rounds[2]["note_state"] = "done"
    rounds[2]["note"] = {"seq": 3, "sentence": "A 建了 a/z.py", "failures": [],
                         "executor": "A", "ledger_append": {}}

    base = agent._fork_baseline("A", rounds)
    text = "\n".join(str(m.get("content")) for m in base)

    assert "已写入 a/y.py" not in text                      # 基线之前：按段落
    assert "已写入 a/z.py" in text                          # 基线起：按原文


def test_route_to_marks_the_first_activation(monkeypatch, tmp_path):
    """首次激活＝fork：换视图时盖章（零成本，只记轮号），并且只盖一次。"""
    import wovra.registry as registry_module

    agent, task = _agent(monkeypatch, tmp_path, _rounds_with_file("a.py"))
    task.registry.append({"id": "A", "name": "附件", "files": ["a.py"]})
    round_ = {"seq": 5, "active_view": "Main", "events": [], "route_hops": 0}
    agent.rounds = [round_]
    agent.current_round = round_
    agent._pending_route = "A"
    assert agent._apply_pending_route() is True

    entry = next(e for e in task.registry if e["id"] == "A")
    assert entry["forked_at"] == 5
    assert any("首次激活＝fork" in str(h.get("detail")) for h in task.history)
    assert registry_module.mark_forked(task.registry, "A", 9) is None   # 已经 fork 过，不改


def test_fallback_reforks_when_sub_agent_hits_the_watermark(monkeypatch, tmp_path):
    """子 agent 到水位＝**回落**（不是自己折）：`forked_at` 推到**当前轮**（轮闭合那一刻生效）；公共占 40% 时先折。"""
    agent, task = _agent(monkeypatch, tmp_path, [], org_watermark=1000, org_grace_rounds=0)
    next(e for e in task.registry if e["id"] == "Main")["ctx_cur"] = 500
    task.registry.append({"id": "A", "name": "附件", "files": ["a.py"],
                          "forked_at": 3, "ctx_cur": 1200})
    round_ = {"seq": 9, "active_view": "A", "events": [], "route_hops": 0}

    agent._maybe_fall_back_to_public(round_)

    entry = next(e for e in task.registry if e["id"] == "A")
    # 闭合那一刻把"到 R9 为止"的全文一起替换掉 → 新前缀从 R10 起
    assert entry["forked_at"] == 10 and entry["ctx_cur"] == 0
    assert any("回落：" in str(h.get("detail")) for h in task.history)
    assert any("公共上下文已占 40% 水位" in str(h.get("detail")) for h in task.history)



def test_split_go_counts_a_line_that_just_hit_the_watermark(monkeypatch, tmp_path):
    """**刚在轮闭合处到过水位的那条线**也要进分域判定（回落与分域是同一次到水位触发的两件事）。

    判据是当场测量的（`_view_assembly_watermarks`），而回落**紧接着**就把那条线替换掉了——
    替换后它的体量掉回公共那份，判据再也看不见它。故回落前后把"当时量到的体量"作为证据
    （`over_hint`）交给判定。
    """
    import wovra.registry as registry_module

    agent, task = _agent(
        monkeypatch, tmp_path,
        _rounds_with_file("src/a.py", 1) + _rounds_with_file("src/a.py", 2),
        org_watermark=100000, org_grace_rounds=0,
    )
    # 一棵只有「附件」一个节点的树；两轮都在同一个文件上 → 一簇（分不开）
    registry_module.land(task.registry, [
        {"id": "Main", "name": "主agent"},
        {"id": "A", "name": "附件", "files": ["src/a.py"]},
    ])
    for r in agent.rounds:
        r["domains"] = [{"name": "附件", "description": "", "file_domains": ["src/a.py"]}]
    agent.last_context_estimate = 10

    # 没有 hint：那条线此刻没到水位 → 不分（"没有到水位的域"）
    go, focus, files, why = agent._split_go()
    assert go is False and "没有到水位的域" in why, why

    # 有 hint（它刚在闭合处量到 123,507）：按它判——文件一簇 → 仍不分，但理由换成"分不开"
    go, focus, files, why = agent._split_go(("附件", 123507))
    assert go is False and "一簇" in why and "分不开" in why, why


def test_fallback_also_triggers_the_split_judgment(monkeypatch, tmp_path):
    """落下替换**也要触发分域机制**（用户口径 2026-09-22："A 触发替换也要触发分域机制的"）。"""
    agent, task = _agent(monkeypatch, tmp_path, [], org_watermark=1000, org_grace_rounds=0)
    task.registry.append({"id": "A", "name": "附件", "files": ["a.py"],
                          "forked_at": 3, "ctx_cur": 5000})
    agent.async_organization = False                  # 同步档：当场判，便于断言
    calls: list = []
    monkeypatch.setattr(agent, "_maybe_split_v4",
                        lambda *a, **kw: calls.append(("split", a, kw)))
    round_ = {"seq": 9, "active_view": "附件", "events": [], "route_hops": 0}

    agent._maybe_fall_back_to_public(round_)

    assert calls, "回落必须顺带触发一次分域判定"
    assert getattr(agent, "_over_hint", None) == ("附件", 5000), "判据要拿到替换前的体量（按域名索引）"
    entry = next(e for e in task.registry if e["id"] == "A")
    assert entry["forked_at"] == 10 and entry["ctx_cur"] == 0        # 替换照做


def test_fallback_skips_main_and_unforked(monkeypatch, tmp_path):
    """主 agent 不 fork、也不回落；没 fork 过的 agent 没有可回落的东西。"""
    agent, task = _agent(monkeypatch, tmp_path, [], org_watermark=1000, org_grace_rounds=0)
    task.registry.append({"id": "A", "name": "附件", "files": ["a.py"], "ctx_cur": 99999})
    agent._maybe_fall_back_to_public({"seq": 9, "active_view": "A"})     # forked_at=0
    assert next(e for e in task.registry if e["id"] == "A")["ctx_cur"] == 99999
    agent._maybe_fall_back_to_public({"seq": 9, "active_view": "Main"})
    assert not any("回落" in str(h.get("detail")) for h in task.history)


def test_receiver_does_not_see_the_router_step(monkeypatch, tmp_path):
    """接手方**看不到路由器那一步**（2026-09-18 修，V4 断线第二处）。

    `route_to` 的回执是写给**转出方**的（"就此停手——不要再自己动手……下一步就是
    它干活"），接手方读到它就会当场停手。实测会话 `20260920-135936-e115aa` 的 R5：
    主 agent 转给 A 之后，A 只写了句"已转给 A 接手"就收尾——**没人干活**。
    视图路径早有 `_strip_router_steps` + `_handoff_lines`，V4 取消重组后那条路不再走；
    现在 fork 分支与 managed 分支都经 `_current_round_for`，两处都不再漏。
    """
    agent, task = _agent(monkeypatch, tmp_path, [])
    task.registry.append({"id": "A", "name": "前端", "files": ["webui/x.js"],
                          "forked_at": 1})
    agent.rounds = [{
        "seq": 1, "active_view": "A", "route_hops": 1, "end_state": "open",
        "route_handoff": {"from": "Main", "to": "A", "reason": "前端渲染缺陷"},
        "events": [
            make_event("R1-E01", "user", {"role": "user", "content": "按钮点了没反应"}),
            make_event("R1-E02", "tool_call", {
                "role": "assistant", "content": "",
                "tool_calls": [{"id": "r1", "type": "function",
                                "function": {"name": "route_to",
                                             "arguments": json.dumps(
                                                 {"agent": "A", "reason": "前端"})}}],
            }),
            make_event("R1-E03", "tool_result", {
                "role": "tool", "tool_call_id": "r1",
                "content": "已转交 A（前端）：它在本回合内直接接手。**就此停手**"
                           "——不要再自己动手；下一步就是它干活。",
            }, tool_name="route_to"),
        ],
    }]
    agent.current_round = agent.rounds[0]
    agent.messages = [e["message"] for e in agent.rounds[0]["events"]]

    body = "\n".join(str(m.get("content") or "") for m in agent._assemble_messages())

    assert "就此停手" not in body, "接手方读到了写给转出方的回执——它会当场停手"
    assert "已转交 A（" not in body
    assert "[回合内转交]" in body, "接手方没拿到'这活现在在你手上、直接干'的说明"
    assert "请直接动手把这一轮干完" in body
    assert "不要再转回主 agent" in body


def test_route_to_self_guard_compares_ids_not_names(monkeypatch, tmp_path):
    """**转给自己**要按 **id** 拦（2026-09-18 修，R5"没人干活"的机制那一半）。

    `active_view` 存的是**名字**（既有约定），而入参 id/名字任一种写法都收——直接比
    字符串会漏。实测会话 `20260920-135936-e115aa` 的 R5：A 接手的轮里 `active_view`
    是名字 `Main（主agent）-1`，模型又调 `route_to(agent="A")` 时两边不相等、没被拦下，
    轮上留下一条自转记录，活没人干。
    """
    agent, task = _agent(monkeypatch, tmp_path, [])
    task.registry.append({"id": "A", "name": "Main（主agent）-1", "files": ["webui/x.js"]})
    agent.current_round = {"seq": 1, "active_view": "Main（主agent）-1",
                           "route_hops": 0, "events": []}
    agent.rounds = [agent.current_round]

    out = agent.route_to("A", "前端的事")          # 入参是 id，当前视图存的是名字

    assert "不要再转给自己" in out, f"自转没被拦下：{out}"
    assert agent._pending_route == ""             # 没登记转交


def test_domain_name_carrying_main_agent_identity_is_renamed(monkeypatch, tmp_path):
    """名字里带**主 agent 身份**的节点按它管的文件改名（2026-09-18，用户"这么随意吗？"）。

    模型在上下文里见过职责表的 `Main（主agent）：…` 那一行，就把主 agent 当树根，产出
    `Main（主agent）-1`／`-2` 当域的名字——而**名字即身份**（路由/页面/执行者索引都按
    名字认人），这名字会被读成"主 agent 的变体"。
    """
    agent, task = _agent(monkeypatch, tmp_path, [])
    task.registry = [{"id": "Main", "name": "主agent", "files": []}]
    names = agent._land_domains_incremental([
        {"name": "Main（主agent）-1",
         "files": ["webui/index.html", "scripts/a.py", "scripts/b.py"]},
        {"name": "前端页面", "files": ["webui/x.js"]},
    ])[0]

    got = sorted(str(e.get("name")) for e in task.registry if e.get("id") != "Main")
    assert got == ["scripts", "前端页面"], got     # 带主 agent 身份的那个被机械改名
    assert "Main（主agent）-1" in "\n".join(
        str(h.get("detail")) for h in task.history)   # 原名留痕，可复核


def test_no_identity_blocks_before_split(monkeypatch, tmp_path):
    """**分域前不注入**职责表/执行者索引/身份卡（2026-09-21 用户："现在没有分域，
    哪来的职责和分别？"）。

    这三样都是**多 agent 才有意义**的东西：注册表只有 Main 时，职责表只有它一条、
    索引只有它自己，而身份卡那套"只做路由、不干活、对职责表问一句这活落在谁的域里"
    更是无的放矢。此前只要 V4 开着就注入，模型被迫回"收到执行者索引——本会话就是
    Main"（实测会话 20260921-153950-afe98d 续跑时反复出现）。
    """
    import json as _json

    agent, task = _agent(monkeypatch, tmp_path, _rounds_with_file("src/wovra/serve.py"))
    assert not agent._has_sub_agents()          # 只有 Main
    agent.current_round = agent.rounds[-1]
    agent.messages = [e["message"] for e in agent.current_round["events"]]
    blob = _json.dumps(agent._assemble_messages(), ensure_ascii=False)
    for tag in ("[全局职责表]", "[执行者索引]", "[当前身份]"):
        assert tag not in blob, f"分域前不该注入 {tag}"


def test_identity_blocks_appear_after_split(monkeypatch, tmp_path):
    """分域之后照旧注入（别把功能改没）：有别的 agent 才需要职责表/索引/路由纪律。"""
    import json as _json

    agent, task = _agent(monkeypatch, tmp_path, _rounds_with_file("src/wovra/serve.py"))
    task.registry.append({"id": "A", "name": "前端渲染",
                          "files": ["webui/index.html"], "status": "active"})
    assert agent._has_sub_agents()
    agent.current_round = agent.rounds[-1]
    agent.messages = [e["message"] for e in agent.current_round["events"]]
    blob = _json.dumps(agent._assemble_messages(), ensure_ascii=False)
    for tag in ("[全局职责表]", "[执行者索引]", "[当前身份]"):
        assert tag in blob, f"分域后必须注入 {tag}"


def test_route_hint_is_injected_under_v4(monkeypatch, tmp_path):
    """V4 断线第三处：`[上一轮落点]`＋`[路由建议]` 必须进 V4 装配（2026-09-21）。

    `_route_view` 每轮都算 `route_hint`（规则起点），但注入点此前只在**视图路径**
    （`_assemble_view_messages`）——V4 取消了那条路，于是主 agent 手里只有
    "只做路由、不干活"的身份卡，却**拿不到"这一条更像谁的活"**：知道该转，
    不知道转给谁（实测会话 20260918-165925-fe2e72）。
    """
    import json as _json

    rounds = _rounds_with_file("webui/index.html")
    rounds[0]["active_view"] = "A"            # 上一轮是 A 在答 → 事实段该给
    agent, task = _agent(monkeypatch, tmp_path, rounds)
    task.registry.append({"id": "A", "name": "前端渲染",
                          "files": ["webui/index.html"], "status": "active"})
    agent._open_or_reuse_round("webui/index.html 的徽章挪一下")

    assert agent.current_round["route_hint"].get("view") == "前端渲染"   # 前置：建议算出来了
    blob = _json.dumps(agent._assemble_messages(), ensure_ascii=False)
    assert "[上一轮落点]" in blob and "A" in blob        # 事实段
    assert "[路由建议]" in blob and "前端渲染" in blob     # 建议段
    assert "判断权在你" in blob                          # 建议不是命令
    # 子 agent 在干活时不注入路由依据：路由不是它的动作（与视图路径同口径）
    agent.current_round["active_view"] = "A"
    agent._thread_cache = None
    sub = _json.dumps(agent._assemble_messages(), ensure_ascii=False)
    assert "[路由建议]" not in sub


def test_thread_delivery_lands_and_stays_frozen_under_v4(monkeypatch, tmp_path):
    """传话必须**送达**且**轮内冻结**（2026-09-21）。

    收件箱只有视图路径取件，V4 下没人取 → 消息永不送达、收件箱无界增长。
    补上取件后还有第二个坑：取件是破坏性的，若每步都取，第 1 步有、第 2 步
    就没有——轮次中部改装配字节，撞缓存前缀硬线（AGENTS.md §2）。故轮内冻结。
    维护快照与诊断**不许取件**：它们不是某人的回合。
    """
    import json as _json

    agent, task = _agent(monkeypatch, tmp_path, _rounds_with_file("src/wovra/serve.py"))
    task.registry.append({"id": "B", "name": "后端", "files": ["src/x.py"],
                          "status": "active"})
    agent._open_or_reuse_round("干活")
    main = agent._registry_entry_for("Main")
    main.setdefault("inbox", []).append({"from": "B", "message": "记得改徽章"})

    first = _json.dumps(agent._assemble_messages(), ensure_ascii=False)
    assert "[传话]" in first and "记得改徽章" in first
    assert main["inbox"] == []                      # 送达即清
    for _ in range(2):                              # 同轮后续每一步都还在（冻结）
        again = _json.dumps(agent._assemble_messages(), ensure_ascii=False)
        assert "[传话]" in again and "记得改徽章" in again

    main.setdefault("inbox", []).append({"from": "B", "message": "第二条"})
    agent._assemble_full_messages()                 # 维护快照：不取件
    assert len(main["inbox"]) == 1, "维护快照不许把传话取走"


def test_main_router_sees_paragraphs_not_raw_work(monkeypatch, tmp_path):
    """公共线只看**段落档**（用户口径 2026-09-22："整理＝一轮一段话"）。

    Main 只做路由，需要的是"每轮讲了什么"（段落 ＋ 执行者 ＋ 轮号），不是别人工作的
    原文。段落**一写出来就按它渲染**（不再等折档标志——`folded` 现在只表示二级形态
    "只留用户输入"）。不这样，未写段落轮的原文（一轮实测 63K 的工具输出）会挂在共享
    历史里，Main 每次起手都得付费（实测会话 20260918-165925-fe2e72 的 R7 起手：
    81,955 tok → 7,167 tok）。
    """
    import json as _json

    rounds = _rounds_with_file("src/a.py", 1) + _rounds_with_file("src/b.py", 2)
    for r in rounds:
        r["note_state"] = "done"          # 有产物，但**没折档**（水位没到）
        r["note"] = {"seq": r["seq"], "sentence": f"R{r['seq']} 一句话结论",
                     "failures": [], "awaiting_user": ""}
        r["active_view"] = "A"
        r.pop("folded", None)
    agent, task = _agent(monkeypatch, tmp_path, rounds)
    task.registry.append({"id": "A", "name": "前端", "files": ["src/a.py"],
                          "status": "active", "forked_at": 1})
    agent.current_round = None            # 没有开放轮 → 视图名落到主 agent

    router = _json.dumps(agent._assemble_messages(deliver=False), ensure_ascii=False)
    assert "R1 一句话结论" in router and "R2 一句话结论" in router   # 段落进了
    assert "write_file" not in router, "主 agent 不该拿到别人工作的原文（工具调用）"

    # **维护快照必须仍是全量材料**：整理/分域要拿原文干活（§44 的老病：裁过的输入
    # 会让维护看不到料）
    full = _json.dumps(agent._assemble_full_messages(), ensure_ascii=False)
    assert "write_file" in full, "维护快照被裁了——整理/分域会看不到料"

    # 干活的 agent 照旧：自己干的轮全量（fork 基线）
    agent._open_or_reuse_round("接着干")
    agent.current_round["active_view"] = "A"
    agent.messages = [e["message"] for e in agent.current_round["events"]]
    worker = _json.dumps(agent._assemble_messages(deliver=False), ensure_ascii=False)
    assert "write_file" in worker, "干活的 agent 该看到自己那几轮的原文"


def test_view_observations_refresh_when_material_changes_under_an_agent(monkeypatch, tmp_path):
    """观测量要在"材料变了"的边界重算（2026-09-21 用户："上下文窗口显示延迟"）。

    `ctx_cur` 原先只在**它自己真装配**时更新——折档/落地/改名/回落之后它本人没跑，
    界面就一直挂着旧数（实测会话 20260918-165925-fe2e72：真实 7.8K 却显示 113.6K，
    不整页刷新永不更新）。口径与显示侧一致：主 agent → 共享那条线；已激活 → 它自己的
    fork 基线；**未激活的不动**（显示侧据此说"未激活（零成本待命）"）。
    """
    rounds = _rounds_with_file("src/a.py", 1) + _rounds_with_file("src/b.py", 2)
    for r in rounds:
        r["note_state"] = "done"
        r["note"] = {"seq": r["seq"], "sentence": f"R{r['seq']} 一句话",
                     "failures": [], "awaiting_user": ""}
        r["active_view"] = "附件"
    agent, task = _agent(monkeypatch, tmp_path, rounds)
    task.registry.append({"id": "A", "name": "附件", "files": ["src/a.py"],
                          "status": "active", "forked_at": 1,
                          "ctx_cur": 999999, "ctx_peak": 999999, "window": 1000000})
    task.registry.append({"id": "B", "name": "后端", "files": ["src/b.py"],
                          "status": "active", "ctx_cur": 0, "window": 0})
    agent.rounds = rounds
    agent.current_round = None
    agent.last_context_estimate = 4242          # 水位判定用的值，巡检不许碰

    agent._refresh_view_observations()
    # **先验这条**：下面几条断言自己会调 `_assemble_messages`（那会改写它），顺序不能反
    assert agent.last_context_estimate == 4242, "巡检不许动水位判定用的体量"

    a = next(e for e in task.registry if e["id"] == "A")
    b = next(e for e in task.registry if e["id"] == "B")
    main = next(e for e in task.registry if e["id"] == "Main")
    assert a["ctx_cur"] == agent._estimate_messages(agent._fork_baseline("附件", rounds))
    assert a["ctx_cur"] < 999999, "旧的大数没被重算掉（界面会一直挂着它）"
    assert main["ctx_cur"] == agent._estimate_messages(
        agent._assemble_messages(deliver=False))
    assert b["ctx_cur"] == 0, "未激活的不该被写数（显示侧要说'未激活'）"
    assert a["window"] and int(a["window"]) > 0


def test_close_round_recomputes_view_observations(monkeypatch, tmp_path):
    """轮闭合收尾要顺手重算观测量——否则折档/回落后界面还挂着旧数（不刷新不动）。"""
    import json as _json

    agent, task = _agent(monkeypatch, tmp_path, _rounds_with_file("src/a.py"))
    calls = []
    real = agent._refresh_view_observations

    def spy():
        calls.append(1)
        return real()

    monkeypatch.setattr(agent, "_refresh_view_observations", spy)
    agent._open_or_reuse_round("干活")
    agent.close_round()
    assert calls, "close_round 没有重算观测量（折档/回落后界面会一直显示旧数）"


def test_prompt_does_not_contradict_itself_about_asking(monkeypatch):
    """「开工前问清楚」与「不要做一半回来问」不许互相打架（2026-09-24）。

    原文两句话挨着：①"先把细节问清楚、把范围收敛定死"、②"不要做一半回来问"
    ——模型读到的是一条**自相矛盾**的要求（问了就违反②、不问就违反①），只能
    各轮随机选一条，表现为"有时该问不问、有时做一半回来问"。
    修法是把边界写死：**问只在开工前那一次**（一次问全），开工后真做不下去
    用 `todo(defer_check)` 挂起、把其余做完再交代。
    """
    from wovra.cli.prompt import _system_prompt

    text = _system_prompt("managed", "pre")
    # 边界必须写明（否则又是"两句话都对、模型自己选"）
    assert "一次问全" in text, "没说清'问'只该发生在开工前那一次"
    assert "不许空手回来问" in text, "没把'开工后怎么做'接上"
    assert "defer_check" in text, "没给'做不下去时'的正确出口"
    # 原冲突句要已被替换掉
    assert "先把细节问清楚" not in text, "旧的冲突措辞还在"


def test_visual_acceptance_criterion_is_executable(monkeypatch):
    """视觉验收判据要**模型做得到**（2026-09-24，外部评审查出）。

    原句要求「E2E 检查**像素亮度**/配色」，而模型拿到的是图、不是像素数值——
    那条判据它执行不了，只能含糊地"看过就算了"（等于没有判据）。换成它能真做的：
    `screenshot` 看主体区域、`page_text` 核关键文字。
    """
    from wovra.cli.prompt import _system_prompt

    text = _system_prompt("managed", "pre")
    assert "像素亮度" not in text, "那条模型做不到的判据还在"
    assert "page_text" in text and "不是纯黑/纯白" in text, text[-400:]


def test_block_ref_validation_is_skipped_when_there_is_no_block_map():
    """没有分块地图时**不做块引用校验**（2026-09-24，外部评审查出）。

    V4 的输入没有块（调用点传的 `all_ids` 恒为空集），而校验判的是
    `raw not in all_ids` → **任何非空块 ID 都被判成缺陷**。可
    `_ORG_DOMAINS_SCHEMA` 里**仍然广告着** `block_ids`/`chat_block_ids`/
    `user_block_ids` 并让模型"逐字取自[分块地图]"——模型照 schema 一填，就触发
    缺陷 → 重发 → 仍坏 → `SplitCoverageError` **整批中止**，本轮拿不到任何域树。
    等于"照说明书做反而失败"。

    判据改成"**有地图才校验**"：没有可比对的集合时，校验是空转的。
    """
    from wovra.agent import Agent

    # V4：无地图 → 填了块 ID 也不再判错
    assert Agent._validate_block_refs(
        [{"name": "A", "path": "src/", "block_ids": ["R25-B1"],
          "chat_block_ids": ["R1-B2"], "user_block_ids": ["R3-B1"]}],
        {"block_ids": ["R9-B9"]}, set()) == []

    # 有地图时**照旧严格**（别把校验废掉）
    assert Agent._validate_block_refs(
        [{"name": "A", "block_ids": ["R25-B1"]}], None, {"R25-B1"}) == []
    defects = Agent._validate_block_refs(
        [{"name": "A", "block_ids": ["R99-B9"]}], None, {"R25-B1"})
    assert defects and "不存在的块 ID" in defects[0], defects
