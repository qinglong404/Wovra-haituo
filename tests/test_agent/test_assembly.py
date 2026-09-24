"""Agent 运行时测试（自 test_agent.py 拆分，2026-09-11）。

本模块：test_assembly。"""

import json
from wovra import task as task_module
from wovra.agent import Agent
from wovra.task import Task

# 共享夹具/工具（_helpers.py 是原文件的公共头部）
from ._helpers import *  # noqa: F401,F403

def test_expand_history_reads_full_content():
    long_answer = "很长的回答开头。" + "细节" * 100 + "很长的回答结尾。"
    task = Task.create(goal="x")
    task.rounds = [_round(1, "第一轮原始提问", long_answer)]
    agent = Agent(llm=_StubLLM(), tools=[], task=task)

    full = agent.expand_history(["R1-E02"], level="full")
    assert "很长的回答结尾" in full  # 展开能取回头部之外的原文

    summary = agent.expand_history(["R1"], level="summary")
    assert "澄清：第一轮原始提问" in summary and "[R1-E01]" in summary


def test_managed_mode_uses_full_for_current_round():
    """当前 Round 全量保留：自己的完整回答不出现在截断索引里。"""
    task = Task.create(goal="x")
    task.rounds = [_round(1, "第一轮原始提问", "第一轮完整回答内容")]
    agent = Agent(llm=_StubLLM(), tools=[], task=task)
    _make_open_round(agent, 2, "继续")
    agent._record_event("final_answer", {"role": "assistant", "content": "本轮完整的最终回答"})

    msgs = agent._assemble_messages()

    assert any("本轮完整的最终回答" in (m.get("content") or "") for m in msgs)


def test_expand_history_tolerates_string_ids_and_case(monkeypatch):
    """模型偶尔传逗号字符串 ids 和大写 level，必须容错。"""
    task = Task.create(goal="x")
    task.rounds = [_round(1, "第一轮原始提问", "第一轮完整回答内容")]
    agent = Agent(llm=_StubLLM(), tools=[], task=task)

    result = agent.expand_history("R1-E01,R1-E02", level="Full")
    assert "第一轮原始提问" in result
    assert "第一轮完整回答内容" in result


def test_unorganized_rounds_stay_full_until_organized(monkeypatch):
    """前缀纪律：未整理轮次永远全量在上下文，无论轮数多少、体量多大——
    分辨率损失只允许来自整理，不来自装配（三档滑窗已废除）。"""
    task = Task.create(goal="分层回归")
    task.rounds = [
        _round(1, "处理 ICP 配准误差问题", "ICP 误差分析完成"),
        _round(2, "修改界面按钮颜色", "按钮改好了"),
        _round(3, "调整界面布局间距", "布局调整完毕"),
        _round(4, "继续处理 ICP 配准", "ICP 参数已更新"),
    ]
    for r in task.rounds:
        r["org_state"] = ""  # 全部未整理
    agent = Agent(llm=_StubLLM(), tools=[], task=task)
    _make_open_round(agent, 5, "ICP 误差为什么还是这么大")

    msgs = agent._assemble_messages()
    bodies = "\n".join(m.get("content", "") for m in msgs)

    # 每一轮的完整原文都在——没有一个轮被静默降档
    for answer in ("ICP 误差分析完成", "按钮改好了", "布局调整完毕", "ICP 参数已更新"):
        assert answer in bodies


def test_expand_history_supports_block_ids():
    """紧凑视图以块 ID 为定位锚：expand_history("R1-B1") 取回整块原文。"""
    task = Task.create(goal="x")
    task.rounds = [{
        "seq": 1,
        "user_input": {"original": "改按钮", "normalized": "改按钮颜色"},
        "events": [
            {"id": "R1-E01", "type": "tool_call", "status": "", "truncated": "调用 edit_file",
             "message": {"role": "assistant", "tool_calls": [
                 {"id": "c1", "type": "function",
                  "function": {"name": "edit_file",
                               "arguments": "{\"path\": \"app.py\"}"}}]}},
            {"id": "R1-E02", "type": "final_answer", "status": "", "truncated": "改好了",
             "message": {"role": "assistant", "content": "按钮已改成蓝色，刷新即可看到"}},
        ],
        "blocks": [{
            "id": "R1-B1", "kind": "work", "start": 0, "end": 1,
            "start_event": "R1-E01", "end_event": "R1-E02",
            "touched_files": ["app.py"], "wrote_files": ["app.py"],
            "command_types": [],
        }],
        "refined_index": {}, "end_state": "completed", "org_state": "done",
    }]
    agent = Agent(llm=_StubLLM(), tools=[], task=task)

    out = agent.expand_history("R1-B1")
    assert "R1-E01" in out and "edit_file" in out and "app.py" in out
    assert "按钮已改成蓝色" in out
    assert "未找到块" not in out


def test_current_round_events_not_folded():
    """轮内赦免：开放轮事件全量进上下文（旧折叠机制曾诱发重读死循环）。"""
    from wovra import truncate

    agent = _agent_with([])
    agent.rounds = []
    agent.current_round = {
        "seq": 1, "user_input": {"original": "q", "normalized": ""},
        "events": [], "refined_index": {}, "end_state": "open", "org_state": "",
    }
    agent.messages = []
    for i in range(60):
        event = truncate.make_event(
            f"R1-E{i:02d}", "tool_result",
            {"role": "tool", "tool_call_id": f"c{i}", "content": f"内容标记{i}" * 30},
            tool_name="read_file",
        )
        agent.current_round["events"].append(event)
        agent.messages.append(event["message"])

    msgs = agent._assemble_messages()
    joined = json.dumps(msgs, ensure_ascii=False)
    assert "内容标记0" in joined and "内容标记59" in joined  # 首尾都在
    assert "已折叠" not in joined


def test_current_round_folds_only_when_over_model_window():
    """唯一的天花板是模型窗口：估算超限才紧急折叠最老事件，正常任务碰不到。"""
    from wovra import truncate

    agent = _agent_with([])
    agent.rounds = []
    agent.current_round = {
        "seq": 1, "user_input": {"original": "q", "normalized": ""},
        "events": [], "refined_index": {}, "end_state": "open", "org_state": "",
    }
    agent.messages = []
    for i in range(6):
        # 每条 ~300 个 CJK 字 ≈ 300+ tok，6 条远超下面设置的窗口
        content = "数据" * 100 + f"标记{i}"
        event = truncate.make_event(
            f"R1-E{i:02d}", "tool_result",
            {"role": "tool", "tool_call_id": f"c{i}", "content": content},
            tool_name="read_file",
        )
        agent.current_round["events"].append(event)
        agent.messages.append(event["message"])
    agent.context_limit = 300  # 预算 = 90% = 270

    msgs = agent._assemble_messages()
    joined = json.dumps(msgs, ensure_ascii=False)
    assert "紧急折叠" in joined
    assert "标记5" in joined  # 最近的事件保留全量
    assert "标记0" not in joined  # 最老的折叠为索引行（索引行只有前 120 字）


def test_expand_history_full_returns_complete_content():
    """expand_history 不再截断："完整原文"的承诺必须兑现。"""
    from wovra.truncate import make_event

    big = "结果" * 5000  # 10000 字符
    agent = _agent_with([])
    agent.rounds = [{
        "seq": 1, "user_input": {"original": "q", "normalized": ""},
        "events": [make_event(
            "R1-E02", "tool_result",
            {"role": "tool", "tool_call_id": "c1", "content": big},
            tool_name="read_file",
        )],
        "refined_index": {}, "end_state": "completed", "org_state": "done",
    }]

    out = agent._read_full_event("R1-E02")

    assert big in out  # 全文返回，无 4KB 上限


def test_expand_round_summary_shows_block_view():
    """expand_history summary 档优先显示块视图（折叠行的第一级展开）。"""
    r1 = _mk_file_round(1, "写文件", ["a.txt"])
    r1["org_state"] = "done"
    r1["block_summaries"] = {"R1-B1": "创建 a.txt：测试写入"}
    r1["user_input"]["normalized"] = "写一个文件"
    agent = Agent(llm=_StubLLM(), tools=[])
    agent.rounds = [r1]
    out = agent.expand_history("R1", level="summary")
    assert "块视图：" in out
    assert "R1-B1: 创建 a.txt：测试写入" in out
    # 轮级 full 已退役（2026-09-17）：只给指引与检索入口，不整轮倒出
    full = agent.expand_history("R1", level="full")
    assert "个事件" in full and "pattern=" in full
    assert "写文件" not in full


# ---- expand_history 展开通道（2026-09-11 实测修复：此前从未真实展开过） ----


def test_expand_block_uses_live_v3_not_stale_persisted():
    """块展开认现场 v3 块号，不认持久化的旧 v1 编号。

    实测 103 轮里 42 轮两者编号不一致（v3 按文件聚合、v1 按写操作截止）：
    用持久化编号会"块号不存在"或取到别的块。整理产物的块号来自 v3，
    所以展开也必须以 v3 为准。
    """
    r = _mk_file_round(1, "写两个文件", ["a.txt", "b.txt"])
    # 持久化 blocks 是旧 v1 编号：只有 B1（模拟错位轮）
    r["blocks"] = [{
        "id": "R1-B1", "kind": "work", "start": 0, "end": 1,
        "start_event": "R1-E01", "end_event": "R1-E02",
        "touched_files": ["a.txt"], "wrote_files": ["a.txt"],
        "command_types": [],
    }]
    agent = Agent(llm=_StubLLM(), tools=[], task=Task.create(goal="x"))
    agent.rounds = [r]

    # v3 现场算出 a.txt / b.txt 两个块 → R1-B2 必须能展开
    out = agent.expand_history("R1-B2")
    assert "未找到块" not in out
    assert "b.txt" in out


def test_expand_merged_group_anchor_expands_all_members():
    """合并组锚点（紧凑视图里的 [R1-2]）可直接展开——逐轮拼出组内轮次。"""
    r1 = _round(1, "甲问题", "甲回答")
    r2 = _round(2, "乙问题", "乙回答")
    r1["merged_anchor"] = "R1-2"
    r2["merged_skip"] = "R1-2"
    agent = Agent(llm=_StubLLM(), tools=[], task=Task.create(goal="x"))
    agent.rounds = [r1, r2]

    out = agent.expand_history("R1-2", level="full")     # 轮级 full 退役：逐轮给指引
    assert out.count("个事件") == 2
    out_summary = agent.expand_history("R1-2", level="summary")
    assert "甲问题" in out_summary and "乙问题" in out_summary


def test_expand_levels_are_distinct_for_organized_round():
    """三档确有区分：truncated=事件索引、summary=块视图、full=退役指引（不再倒原文）。"""
    r = _round(1, "写文件", "写好了")
    r["org_state"] = "done"
    r["block_summaries"] = {"R1-B1": "创建 a.txt：写入测试内容"}
    agent = Agent(llm=_StubLLM(), tools=[], task=Task.create(goal="x"))
    agent.rounds = [r]

    trunc = agent.expand_history("R1", level="truncated")
    summ = agent.expand_history("R1", level="summary")
    full = agent.expand_history("R1", level="full")

    assert "块视图" not in trunc and "[R1-E01]" in trunc      # 最粗：索引行
    assert "块视图" in summ and "创建 a.txt" in summ          # 中：块视图
    # 轮级 full 退役（2026-09-17）：不整轮倒出，只给检索/窗口入口
    assert "个事件" in full and "写好了" not in full
    # 三档内容互不相同
    assert len({trunc, summ, full}) == 3


# ---- 协议补缝：检查点轮边界的 tool_call/tool_result 跨轮拆分 ------------


def _checkpoint_split_rounds():
    """检查点轮边界的两轮：R1 以 verify 的 tool_call 结尾，R2 以其结果开头。

    这是 verify_milestone = 轮边界的固有形态：tool_call 落在闭合一侧，
    tool 结果落在开启一侧。R1 已整理、R2 未整理时装配流会出现悬空 tool。
    """
    call_msg = {"role": "assistant", "content": "",
                "tool_calls": [{"id": "c1", "type": "function",
                                "function": {"name": "todo",
                                             "arguments": "{\"action\":\"verify_milestone\"}"}}]}
    result_msg = {"role": "tool", "tool_call_id": "c1", "content": "大步已验收"}
    r1 = {
        "seq": 1,
        "user_input": {"original": "干活", "normalized": "澄清：干活"},
        "events": [
            {"id": "R1-E01", "type": "user", "status": "", "truncated": "干活",
             "message": {"role": "user", "content": "干活"}},
            {"id": "R1-E02", "type": "tool_call", "status": "",
             "truncated": "todo(verify_milestone)", "message": call_msg},
        ],
        "refined_index": {}, "end_state": "completed", "org_state": "done",
    }
    r2 = {
        "seq": 2,
        "user_input": {"original": "[运行时] 大步验收通过，轮次在此闭合",
                       "normalized": ""},
        "events": [
            {"id": "R2-E01", "type": "tool_result", "status": "",
             "truncated": "大步已验收", "message": result_msg},
            {"id": "R2-E02", "type": "final_answer", "status": "",
             "truncated": "收尾",
             "message": {"role": "assistant", "content": "收尾"}},
        ],
        "refined_index": {}, "end_state": "completed", "org_state": "",
    }
    return r1, r2, call_msg


def _assert_no_dangling_tool(msgs):
    """协议不变量：任何 tool 消息的前一条必须是带 tool_calls 的 assistant。"""
    for i, m in enumerate(msgs):
        if m.get("role") == "tool":
            prev = msgs[i - 1] if i else None
            assert prev is not None and prev.get("role") == "assistant" \
                and prev.get("tool_calls"), (
                f"位置 {i} 的 tool 消息悬空（前一条："
                f"{(prev or {}).get('role')}）——严格端点会 400"
            )


def test_checkpoint_split_pair_survives_compact_boundary():
    """已整理轮以 tool_call 结尾 + 未整理轮以 tool 结果开头 → 补缝。

    紧凑视图不含 tool_calls 消息；不补则装配流 tool 悬空，DeepSeek 400
    （2026-09-12 用 Wovra 改 Wovra 会话实测）。"""
    r1, r2, call_msg = _checkpoint_split_rounds()
    task = Task.create(goal="x")
    task.rounds = [r1, r2]
    agent = Agent(llm=_StubLLM(), tools=[], task=task)
    _make_open_round(agent, 3, "继续")

    msgs = agent._assemble_messages()

    _assert_no_dangling_tool(msgs)
    # 补上的正是 R1 的收尾 tool_call 原文（不是合成物）
    assert any(m.get("tool_calls") == call_msg["tool_calls"] for m in msgs)


def test_checkpoint_split_at_current_round_boundary():
    """同款补缝在当前轮边界：上一已整理轮以 tool_call 结尾、当前轮以
    tool 结果开头（结果事件先进本轮，本轮尚无别的消息）。"""
    r1, _, _ = _checkpoint_split_rounds()
    task = Task.create(goal="x")
    task.rounds = [r1]
    agent = Agent(llm=_StubLLM(), tools=[], task=task)
    agent.current_round = {
        "seq": 2, "user_input": {"original": "[运行时] 大步验收通过",
                                 "normalized": ""},
        "events": [], "refined_index": {}, "end_state": "open", "org_state": "",
    }
    agent.rounds.append(agent.current_round)
    agent.messages = []
    agent._record_event("tool_result", {"role": "tool", "tool_call_id": "c1",
                                        "content": "大步已验收"})

    msgs = agent._assemble_messages()

    _assert_no_dangling_tool(msgs)


def test_file_notice_does_not_dangle_tool_at_seam(tmp_path, monkeypatch):
    """有文件变更通知时，补缝形态仍不许出现悬空 tool。

    通知是 user 消息；插在本轮开头的 tool 结果**之前**，那条 tool 的前一条
    就不再是带 tool_calls 的 assistant（严格端点 400）。
    """
    from wovra import observed as observed_module
    from wovra.tools import safety as safety_module

    safety_module.bind_workspace(tmp_path)
    rel = "a.py"
    (tmp_path / rel).write_text("v1\n", encoding="utf-8")
    observed_module.record(tmp_path, "Main", rel, "v1\n")
    (tmp_path / rel).write_text("v1\nv2\n", encoding="utf-8")   # 观察后变了 → 有通知

    r1, _, _ = _checkpoint_split_rounds()
    task = Task.create(goal="x")
    task.rounds = [r1]
    agent = Agent(llm=_StubLLM(), tools=[], task=task)
    agent.current_round = {
        "seq": 2, "user_input": {"original": "[运行时] 大步验收通过",
                                 "normalized": ""},
        "events": [], "refined_index": {}, "end_state": "open", "org_state": "",
        "active_view": "Main",
    }
    agent.rounds.append(agent.current_round)
    agent.messages = []
    agent._record_event("tool_result", {"role": "tool", "tool_call_id": "c1",
                                        "content": "大步已验收"})

    msgs = agent._assemble_messages()

    assert any("[文件变更" in str(m.get("content") or "") for m in msgs), "通知未注入"
    _assert_no_dangling_tool(msgs)


def _round_with_tools(seq: int, user: str, answer: str, result: str) -> dict:
    """带一次工具调用与结果的轮（用于检索/窗口测试）。"""
    from wovra.truncate import make_event
    return {
        "seq": seq,
        "user_input": {"original": user, "normalized": ""},
        "events": [
            make_event(f"R{seq}-E01", "user", {"role": "user", "content": user}),
            make_event(
                f"R{seq}-E02", "tool_call",
                {"role": "assistant", "content": "跑一下",
                 "tool_calls": [{"id": f"c{seq}", "type": "function",
                                 "function": {"name": "run_command",
                                              "arguments": json.dumps({"command": "pytest"})}}]},
            ),
            make_event(f"R{seq}-E03", "tool_result",
                       {"role": "tool", "tool_call_id": f"c{seq}", "content": result},
                       tool_name="run_command"),
            make_event(f"R{seq}-E04", "final_answer",
                       {"role": "assistant", "content": answer}),
        ],
        "refined_index": {}, "end_state": "completed", "org_state": "done",
    }


def _round_with_write(seq: int, path: str) -> dict:
    """带一次 write_file 的轮（用于 file: scope 测试）。"""
    from wovra.truncate import make_event
    return {
        "seq": seq,
        "user_input": {"original": "写文件", "normalized": ""},
        "events": [
            make_event(f"R{seq}-E01", "user", {"role": "user", "content": "写文件"}),
            make_event(
                f"R{seq}-E02", "tool_call",
                {"role": "assistant", "content": "",
                 "tool_calls": [{"id": f"w{seq}", "type": "function",
                                 "function": {"name": "write_file",
                                              "arguments": json.dumps({"path": path, "content": "x"})}}]},
            ),
            make_event(f"R{seq}-E03", "tool_result",
                       {"role": "tool", "tool_call_id": f"w{seq}",
                        "content": f"已写入 {path}"}, tool_name="write_file"),
            make_event(f"R{seq}-E04", "final_answer",
                       {"role": "assistant", "content": "写好了"}),
        ],
        "refined_index": {}, "end_state": "completed", "org_state": "done",
    }


def _history_agent(rounds: list) -> Agent:
    agent = Agent(llm=_StubLLM(), tools=[], task=Task.create(goal="x"))
    agent.rounds = rounds
    return agent


def test_expand_round_full_retired_gives_pointers_only():
    """轮级 full：只给事件数/体量与检索入口，不把原文倒出来。"""
    agent = _history_agent([_round_with_tools(1, "跑测试", "跑完了", "断言失败：越界拦截")])
    out = agent.expand_history("R1", level="full")
    assert "个事件" in out and "pattern=" in out
    assert "断言失败" not in out
    assert "pattern=" in out and "level=summary" in out


def test_expand_event_full_still_complete():
    """事件级 full 未被退役：单事件原文仍完整取回。"""
    big = "结果" * 300
    agent = _history_agent([_round_with_tools(1, "跑测试", "跑好了", big)])
    assert big in agent.expand_history("R1-E03", level="full")


def test_history_find_reports_hits_and_total():
    rounds = [_round_with_tools(i, f"第{i}问", f"第{i}答", f"命中关键 key{i}") for i in (1, 2)]
    out = _history_agent(rounds).expand_history(pattern="命中关键")
    assert "命中 2 处" in out
    assert "R1/R1-E03" in out and "R2/R2-E03" in out


def test_history_find_pages_with_offset():
    """一次只列 limit 处，并给出续取指针（有界返回）。"""
    rounds = [_round_with_tools(i, f"第{i}问", f"第{i}答", "共同词") for i in range(1, 8)]
    agent = _history_agent(rounds)
    first = agent.expand_history(pattern="共同词")
    assert "命中 7 处" in first
    assert first.count("（result）") == agent._HISTORY_LIMIT
    assert "offset=5" in first and "续取" in first
    second = agent.expand_history(pattern="共同词", offset=5)
    assert "R6/R6-E03" in second and "R7/R7-E03" in second


def test_history_find_scope_limits_to_round():
    rounds = [_round_with_tools(i, f"第{i}问", f"第{i}答", "共同词") for i in (1, 2, 3)]
    out = _history_agent(rounds).expand_history(pattern="共同词", scope="R2")
    assert "命中 1 处" in out and "R2/R2-E03" in out and "R1/R1-E03" not in out


def test_history_find_source_filter():
    """来源可收：找工具结果里的结论，不该被"哪次调用用过这工具"淹没。"""
    agent = _history_agent([_round_with_tools(1, "跑测试", "跑完了", "这里是结果")])
    assert "命中 0 处" in agent.expand_history(pattern="run_command", source="result")
    assert "命中 1 处" in agent.expand_history(pattern="run_command", source="call")


def test_history_find_file_scope_uses_file_blocks():
    rounds = [_round_with_write(1, "a.txt"), _round_with_write(2, "b.txt")]
    agent = _history_agent(rounds)
    hit = agent.expand_history(pattern="已写入", scope="file:a.txt")
    assert "命中 1 处" in hit and "R1/R1-E03" in hit
    assert "命中 0 处" in agent.expand_history(pattern="已写入", scope="file:c.txt")


def test_history_show_returns_window_and_continue_hint():
    long_result = "开头" + "细节" * 900 + "结尾"
    agent = _history_agent([_round_with_tools(1, "问", "答", long_result)])
    out = agent.expand_history(ids="R1-E03", around="细节", chars=100)
    assert "全文" in out and "细节" in out and "续读" in out
    missing = agent.expand_history(ids="R1-E03", around="绝不存在的词")
    assert "没有" in missing and "pattern" in missing


def test_history_find_zero_hits_gives_next_step():
    """0 命中给"下一步怎么做"（换词/放宽正则/去 scope），不解释、不断言历史里没有。"""
    agent = _history_agent([_round_with_tools(1, "问", "答", "结果")])
    out = agent.expand_history(pattern="绝不存在的词")
    assert "命中 0 处" in out and "换词" in out


def test_history_records_usage_for_later_tuning():
    """每次取用都记账（模式/命中数/返回体量）——"暂时不设上限，有数据了再说"的依据。"""
    task = Task.create(goal="x")
    agent = Agent(llm=_StubLLM(), tools=[], task=task)
    agent.rounds = [_round_with_tools(1, "问", "答", "命中词")]
    agent.expand_history(pattern="命中词")
    lines = [str(h.get("detail")) for h in task.history if h.get("kind") == "expand"]
    assert lines and "find" in lines[-1] and "返回" in lines[-1]


def test_emergency_fold_threshold_reads_the_knob(monkeypatch):
    """紧急折叠线必须**读旋钮**，不是字面量（2026-09-24 修，外部评审查出）。

    原先写的是 `self.context_limit * 0.9`——这个 0.9 从来没跟配置面板上的
    `WOVRA_COMPRESS_THRESHOLD`（"窗口保底阈值"）对齐，于是用户改那个旋钮
    **完全不生效**：一个能改、有说明、但不接线的假旋钮（本项目的"半通电"
    问题类型，另一个是 `prompt_breakdown`）。

    这条测试同时锁住默认值：接上旋钮时把默认从 0.8 改成 0.9，因为三处文档
    都写 90%、硬编码也是 0.9，只有旋钮登记表里的 0.8 是孤立的错值——不这么
    改就等于顺手收紧了紧急折叠的触发点（那是行为变更，不该混在 bug 修复里）。
    """
    from wovra import truncate

    def _agent_with_events():
        agent = _agent_with([])
        agent.rounds = []
        agent.current_round = {
            "seq": 1, "user_input": {"original": "q", "normalized": ""},
            "events": [], "refined_index": {}, "end_state": "open",
            "org_state": "",
        }
        agent.messages = []
        for i in range(6):
            event = truncate.make_event(
                f"R1-E{i:02d}", "tool_result",
                {"role": "tool", "tool_call_id": f"c{i}",
                 "content": "数据" * 100 + f"标记{i}"},
                tool_name="read_file",
            )
            agent.current_round["events"].append(event)
            agent.messages.append(event["message"])
        return agent

    # 窗口 400：默认 0.9 → 线 360，6 条 ≈1800 tok 必超 → 折
    agent = _agent_with_events()
    agent.context_limit = 400
    assert "紧急折叠" in json.dumps(agent._assemble_messages(),
                                   ensure_ascii=False)

    # 把线抬到 100%（0.98 也够）→ 线 392，仍超；换成 5.0 则不可能超
    monkeypatch.setenv("WOVRA_COMPRESS_THRESHOLD", "5.0")
    agent = _agent_with_events()
    agent.context_limit = 400
    assert "紧急折叠" not in json.dumps(agent._assemble_messages(),
                                       ensure_ascii=False), \
        "旋钮没接线：改了阈值行为不变"

    # 反向：把线压到极低 → 必然触发，证明旋钮两个方向都可调
    monkeypatch.setenv("WOVRA_COMPRESS_THRESHOLD", "0.01")
    agent = _agent_with_events()
    agent.context_limit = 400
    assert "紧急折叠" in json.dumps(agent._assemble_messages(),
                                   ensure_ascii=False)


def test_emergency_fold_never_starts_with_orphan_tool():
    """折叠边界不许落在 `tool` 上（2026-09-24 修，外部评审查出）。

    折叠循环只看 token 预算、零协议检查，而 `[block] + msgs[fold:]` 若切在
    `assistant(tool_calls)` 与其 `tool(result)` 之间，剩下第一条就是**孤立的
    tool**——配对的那个 assistant 已被折进索引行文本，严格端点必 400。
    实测原实现里 **fold 取奇数必触发**（事件序列是 assistant/tool 交替）。

    修法是往前推一格（把配对的 assistant 一起折进去），与上面"宁多折不少折"
    同口径。这条测试遍历各个窗口大小，把每个可能的 fold 值都走一遍。
    """
    from wovra import truncate

    def build_agent(limit: int):
        agent = _agent_with([])
        agent.rounds = []
        agent.current_round = {
            "seq": 1, "user_input": {"original": "q", "normalized": ""},
            "events": [], "refined_index": {}, "end_state": "open",
            "org_state": "",
        }
        agent.messages = []
        for i in range(4):
            for kind, msg in (
                ("tool_call", {"role": "assistant", "content": "",
                               "tool_calls": [{"id": f"c{i}", "type": "function",
                                               "function": {"name": "read_file",
                                                            "arguments": "{}"}}]}),
                ("tool_result", {"role": "tool", "tool_call_id": f"c{i}",
                                 "content": "结果" * 60}),
            ):
                ev = truncate.make_event(f"R1-E{i:02d}{kind[0]}", kind, msg,
                                         tool_name="read_file")
                agent.current_round["events"].append(ev)
                agent.messages.append(ev["message"])
        agent.context_limit = limit
        return agent

    # 扫一遍窗口大小，覆盖各种 fold 落点
    for limit in range(200, 1600, 37):
        msgs = build_agent(limit)._assemble_messages()
        assert msgs, f"limit={limit} 装配出空数组"
        first = msgs[0]
        # 第一条要么是折叠索引行（user），要么是正常起点；
        # **绝不能是孤立 tool**（那说明它的 assistant 被折掉了）
        assert first.get("role") != "tool", (
            f"limit={limit}：折叠后首条是孤立 tool"
            f"（tool_call_id={first.get('tool_call_id')}），严格端点会 400"
        )
        if "紧急折叠" in str(first.get("content")):
            assert first["role"] == "user"          # 索引行必须是 user
            if len(msgs) > 1:
                assert msgs[1].get("role") != "tool", \
                    f"limit={limit}：索引行之后紧跟孤立 tool"
            # len(msgs)==1 是合法结果：全部事件都折进索引行，没有 remainder


def test_tools_array_counts_toward_the_context_estimate(monkeypatch, tmp_path):
    """tools 数组要**算进** `last_context_estimate`（2026-09-24，外部评审查出）。

    它随**每一次**请求发出（实测分域前 6,665 tok、分域后 8,564 tok），而原先
    `_estimate_messages` 只看消息——于是水位判据（拿这个数跟 `org_watermark` 比）
    系统性低估：水位设 100K 时真实体量到 ~107K 才触发。小会话上更夸张
    （空会话估 799 vs 真实 7,464，9.3 倍）。`context=` 落账、窗口占比展示、
    `economics` 的 B 值都读这个数，全是同一份低估。
    """
    from wovra.agent import Agent
    from wovra.task import Task
    from wovra import task as task_module

    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    task = Task.create(goal="g")
    agent = Agent(llm=_StubLLM(), tools=[], task=task)

    msgs = agent._assemble_messages()
    tools_tokens = agent._tools_tokens()
    assert tools_tokens > 0, "tools 估算为 0——它明明随每次请求发出"
    assert agent.last_context_estimate == agent._estimate_messages(msgs) + tools_tokens, \
        "tools 没被算进体量"


def test_measuring_view_watermarks_does_not_clobber_the_estimate(monkeypatch, tmp_path):
    """量各视图体量**不许顺手改掉水位判据量**（2026-09-24，外部评审查出）。

    `_view_assembly_watermarks` 里的 `_assemble_messages(deliver=False)` 会**就地写**
    `last_context_estimate`，而那是水位判据/折叠线/落账/economics 共用的量。量完不
    还回去，后面读到的就是"最后一个视图的体量"（实测 −97.4%）。
    `core._refresh_view_observations` 的同款调用**是有**存/恢复的——同源不同命。
    """
    from wovra import task as task_module
    from wovra.agent import Agent
    from wovra.task import Task

    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    task = Task.create(goal="g")
    task.rounds = [{"seq": 1, "active_view": "Main", "events": [],
                    "end_state": "completed"}]
    task.registry.append({"id": "A", "name": "甲", "status": "active", "inbox": []})
    agent = Agent(llm=_StubLLM(), tools=[], task=task)
    agent.rounds = task.rounds
    agent.last_context_estimate = 30000          # 假装这是本轮真实装配体量

    out = agent._view_assembly_watermarks(task.registry)
    assert out, "逐视图读数还是要产出"
    assert agent.last_context_estimate == 30000, (
        f"量体量顺手改掉了水位判据量：{agent.last_context_estimate}"
    )
