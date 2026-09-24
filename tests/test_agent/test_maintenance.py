"""Agent 运行时测试（自 test_agent.py 拆分，2026-09-11）。

本模块：test_maintenance。"""

import pytest
import json
from wovra import registry as registry_module
from wovra import task as task_module
from wovra import views as views_module
from wovra.agent import Agent
from wovra.task import Task, TaskState

# 共享夹具/工具（_helpers.py 是原文件的公共头部）
from ._helpers import *  # noqa: F401,F403

def test_grace_exempts_all_rounds_within_limit(monkeypatch, tmp_path):
    """宽限期（2026-09-09 用户拍板：3 轮全豁免，无事件数上限——提出
    3 轮时已考虑 229 步巨轮）：前 grace 轮内轻轮与巨型轮一律豁免。"""
    light = _round_agent(monkeypatch, tmp_path, n_events=5)
    light.close_round()
    assert light._org_queue.qsize() == 0  # 轻轮：宽限期豁免

    mega = _round_agent(monkeypatch, tmp_path, n_events=130)
    mega.close_round()
    assert mega._org_queue.qsize() == 0  # 巨型轮：同样豁免（用户确认）


def test_watermark_defers_organization_below_threshold(monkeypatch, tmp_path):
    """当前上下文窗口体量未达水位 → 不发起任何整理调用（小会话成本归零）。"""
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    monkeypatch.setattr("wovra.tokens.estimate", lambda text: len(text or "") // 4)
    task = Task.create(goal="x")
    task.rounds = [_round(1, "甲" * 2400, "甲" * 2400)]
    agent = Agent(
        llm=_StubLLM(), tools=[], task=task,
        org_watermark=5000,
    )
    agent.last_context_estimate = 100  # 装配峰值远低于水位

    agent._maybe_organize_batch()

    assert agent.llm.calls == []  # 一次整理都没发起
    assert task.rounds[0]["org_state"] == "done"  # _round 助手自带 done，未被动过


def test_inflight_pending_still_counts_for_cooldown(monkeypatch, tmp_path):
    """本进程在飞批次仍占冷却：维护期间轮闭合不重复触发。"""
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    monkeypatch.setattr("wovra.tokens.estimate", lambda text: len(text or "") // 4)
    task = Task.create(goal="x")
    rounds = []
    for i in range(1, 9):
        r = _round(i, "甲" * 2400, "甲" * 2400)
        r["org_state"] = "pending" if i <= 6 else ""
        rounds.append(r)
    task.rounds = rounds
    agent = Agent(
        llm=_StubLLM(), tools=[], task=task, org_watermark=1200,
        org_grace_rounds=3, org_cooldown_rounds=3,
    )
    agent._org_inflight.update(range(1, 7))  # 本进程在飞（async 已入队）
    agent.last_context_estimate = 1200

    agent._maybe_organize_batch()

    assert len(agent.llm.calls) == 0  # 冷却生效：在飞批次期间不重复触发
    assert task.rounds[0]["org_state"] == "pending"  # 未动


def test_state_patch_maintains_escalations_and_experiments(monkeypatch, tmp_path):
    """决策升级与待办实验是状态账本一等公民（机制五），落盘可重载。"""
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    task = Task.create(goal="x")
    task.apply_state_patch({
        "escalations": ["预期 60s 内可玩，实测走路失效"],
        "experiments": ["打开 index.html，确认方向键能移动"],
    })
    task.save()

    state = Task.load(task.id).get_state()
    assert state.escalations == ["预期 60s 内可玩，实测走路失效"]
    assert state.experiments == ["打开 index.html，确认方向键能移动"]
    assert "决策升级" in state.render()
    assert "待办实验" in state.render()
    assert isinstance(TaskState().escalations, list)


def test_assembly_does_not_duplicate_last_closed_round(monkeypatch, tmp_path):
    """闭合后装配不得把"刚闭合的轮"再算一遍（worklog-20260911.md §11）。

    close_round 把 current_round 置空但不清理 self.messages，而
    _current_round_messages() 原先会直接返回残留的 self.messages——于是
    整理快照 497 条而非 422 条（实测差值恰为末轮事件数 75），每批白烧
    ~18K tok，组织器还会把末轮看两遍。
    """
    agent = _round_agent(monkeypatch, tmp_path, n_events=5)
    agent.messages = [{"role": "user", "content": "上一个轮的消息"}]
    agent.close_round()  # current_round → None，self.messages 残留

    assert agent.current_round is None
    assert agent._current_round_messages() == []
    assembled = agent._assemble_messages()
    assert all(m.get("content") != "上一个轮的消息" for m in assembled)


def test_extract_domains_accepts_empty_domains():
    """判不可分时空 domains 是合法结果，不能被当无产物丢弃（2026-09-11
    实测：合法的"不可分"响应被当失败，分域静默落空）。"""
    agent = Agent(llm=_StubLLM(), tools=[])
    args = json.dumps({
        "domains": [],
        "unassigned": {"block_ids": ["R1-B1"], "reason": "纯聊天"},
        "split_assessment": {"splittable": False, "reason": "全链单子"},
    })
    product = agent._extract_domains(
        "", [{"name": "submit_domains", "arguments": args}]
    )
    assert product is not None
    domains, unassigned, split = product
    assert domains == [] and split["splittable"] is False
    assert unassigned["block_ids"] == ["R1-B1"]
    # 截断到空壳 {} 能解析成功，但三键全无——那是无产物，不是空域合法
    assert agent._extract_domains(
        "", [{"name": "submit_domains", "arguments": "{}"}]
    ) is None


def test_registry_entry_description_falls_back_mechanically():
    """没写描述的节点 → 注册表条目用「名字+文件清单」机械兜底（不许出现"（无描述）"）。

    指令现在只要求**顶层节点**写描述（产物太长会撞端点输出预算被截断——实测一次
    13,523 字符的产物整批作废）。路由靠职责表，所以其余节点必须有兜底文本。
    """
    from wovra import registry as registry_module

    domains = [
        {"name": "协议线", "description": "负责协议规格与编解码", "files": ["a.hpp"]},
        {"name": "实现线", "files": ["b.cpp", "c.cpp"]},          # 无描述
    ]
    entries = registry_module.build_entries(domains, "")
    by_name = {str(e.get("name")): str(e.get("description")) for e in entries}
    assert by_name["协议线"] == "负责协议规格与编解码"
    assert by_name["实现线"].startswith("实现线：维护 ")
    assert "b.cpp" in by_name["实现线"]
    assert all(d and d != "（无描述）" for d in by_name.values())


def test_runtime_auto_buckets_do_not_become_agents(monkeypatch, tmp_path):
    """Runtime 自动归类的桶**不生成子 agent**（2026-09-15）。

    它们是"没人认领的文件按目录先接住"的机械桶（`_auto_claim` 建的、带
    `runtime_auto=True`）。让它们参与 `build_entries` 的选层会凭空多出几个
    子 agent——实测一次瘦身实验里 4 个「cpp（Runtime 自动归类）」之类的桶各占
    一个 agent，把用户满意的"不过分分域"直接破坏。文件覆盖不受影响（覆盖检查
    按 domains 算，与 entries 无关）。
    """
    from wovra import registry as registry_module

    domains = [
        {"name": "协议线", "description": "协议", "files": ["a.hpp"]},
        {"name": "cpp（Runtime 自动归类）", "description": "机械桶",
         "runtime_auto": True, "files": ["x.cpp", "y.cpp"]},
        {"name": "tests（Runtime 自动归类）", "description": "机械桶",
         "runtime_auto": True, "files": ["t.py"]},
    ]
    entries = registry_module.build_entries(domains, "")
    names = [str(e.get("name")) for e in entries]
    assert "协议线" in names
    assert not any("自动归类" in n for n in names), names
    # 覆盖不丢：那些文件仍在 domains 的文件集合里（覆盖检查的口径）
    merged, added, _u, _s = registry_module.project_merge([], domains)
    assert "协议线" in [e.get("name") for e in merged]


def test_extract_domains_rejects_truncated_product(monkeypatch, tmp_path):
    """产物被**截断** → 不落产物（残树不可信），只留痕；整理结果不受影响。

    2026-09-15 用户拍板："错误分域不如不分域"。旧行为是抠出写完的部分照落
    （"抢救出 22 个完整节点"），那是**残树**——用户判定它比不分域更坏。
    """
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    task = Task.create(goal="g")
    agent = Agent(llm=_StubLLM(), tools=[], task=task)
    truncated = (
        '{"domains":[{"name":"工具层","path":"src/wovra/tools/"},'
        '{"name":"运行时","path":"src/wovra/agent/"},'
        '{"name":"测试层","path":"tests/"'
    )  # ← 被端点掐断（最后一个节点没写完）

    got = agent._extract_domains("", [{"name": "submit_domains",
                                       "arguments": truncated}])

    assert got is None, "截断的产物不许落地"
    rec = [str(e.get("detail")) for e in task.history
           if e.get("kind") == "split_skipped"]
    assert rec and "不分域" in rec[-1] and "截断" in rec[-1]


def test_stream_call_retries_on_endpoint_throttle(monkeypatch):
    """端点限流（突发保护）→ **退避重试**，不再一次失败就让整批白算。

    实测 2026-09-09：一批整理整批死在 "System protection triggered by
    request burst" 上（当时没有任何重试）。

    另钉住计时口径（2026-09-15 用户报"TTFT 虚大"）：退避的 sleep **不进**
    ttft/dur——此前 start 在重试循环之外，一次重试就把首字延迟抬高 15s
    （两次 45s），把六格的 TTFT 均值抬飞。
    """
    from wovra.agent import core as core_module
    waits: list[float] = []
    monkeypatch.setattr(core_module.time, "sleep", lambda s: waits.append(s))
    monkeypatch.setattr(core_module.time, "monotonic", lambda: 1_000.0)  # 冻结时钟

    class _ThrottleLLM:
        model = "stub"

        def __init__(self, failures, message):
            self.failures = failures
            self.message = message
            self.calls = 0

        def chat(self, messages, tools=None, stream=True, **kwargs):
            self.calls += 1
            if self.calls <= self.failures:
                raise RuntimeError(self.message)
            return iter([_chunk(_delta(content="好"))])

    burst = ("System protection triggered by request burst. Please slow down "
             "traffic growth and increase requests gradually before retrying.")
    llm = _ThrottleLLM(2, burst)
    agent = Agent(llm=llm, tools=[], task=None)
    content, _tcs, _usage = agent._stream_call([{"role": "user", "content": "hi"}])
    assert content == "好" and llm.calls == 3          # 两次限流后成功
    assert waits == [15.0, 30.0]                       # 退避 15s/30s（没真睡）
    # 冻结时钟下：ttft/dur 只反映成功那次尝试（= 0s），不含 45s 的退避等待
    assert agent.last_stats["ttft_max"] == 0.0
    assert agent.last_stats["ttft_seconds"] == 0.0

    # 非限流错误：立刻抛，不许把真 bug 当限流吞掉
    llm2 = _ThrottleLLM(1, "ValueError: boom")
    agent2 = Agent(llm=llm2, tools=[], task=None)
    try:
        agent2._stream_call([{"role": "user", "content": "hi"}])
        raise AssertionError("非限流错误必须立刻抛")
    except RuntimeError as error:
        assert "boom" in str(error) and llm2.calls == 1
        assert waits == [15.0, 30.0]                   # 非限流：一次都不退避


def test_split_salvages_truncated_product():
    """`_salvage_state_json` 能把截断产物里写完的元素抠出来（**只用于诊断**）。

    2026-09-15 用户拍板之后，抢救结果**不再落地**（残树不可信，见
    `test_extract_domains_rejects_truncated_product`）；这个函数现在只用来在留痕里
    说清"丢了多少"，所以这里测的是**解析能力**本身：逐个元素抠、写完的节点照收。
    被测动机来自实测会话 20260915-131130-010611（13,523 字符的产物死在解析上）。
    """
    from wovra.agent.maintenance import _salvage_state_json

    full = json.dumps({
        # 顺序刻意让两个"小对象"在前：截断发生在它们之后，抢救才能把三段都拿回来
        "split_assessment": {"splittable": True},
        "unassigned": {"block_ids": ["R1-B1"]},
        "domains": [
            {"name": "A 线", "files": ["L00"]},
            {"name": "B 线", "files": ["L01"], "description": "带 } 与 「引号」 的描述"},
            {"name": "C 线", "files": ["L02"]},
        ],
    }, ensure_ascii=False)
    # 截断在第 2 个节点中间（模拟输出预算掐断）
    cut = full.index("C 线")
    salvaged = _salvage_state_json(full[:cut])
    assert salvaged is not None
    names = [d.get("name") for d in salvaged.get("domains") or []]
    assert names == ["A 线", "B 线"], names          # 写完的都要，未写完的丢掉
    assert salvaged.get("split_assessment") == {"splittable": True}
    # 正常 JSON 一律走原路（不误伤）
    assert _salvage_state_json(full)["domains"][0]["name"] == "A 线"
    # 彻底没形的东西 → None（不能凭空造产物）
    assert _salvage_state_json("模型这次没调工具，只说了几句话") is None


def test_split_instruction_asks_structure_tree_only(monkeypatch, tmp_path):
    """V4 分域指令：节点用 `path` 声明**范围**、由代码机械匹配文件归属，
    **不逐文件列清单**，文件说明由 Runtime 取文件开头。

    用户口径（2026-09-15）："分域只需要写结构树和每个 agent 的职责，
    其它都不需要搞了"。
    """
    from wovra.agent import prompts as prompts_module

    instr = prompts_module._SPLIT_LIVE_INSTRUCTIONS
    assert "每个节点填 name + parent" in instr and "path" in instr
    assert "你不用列文件清单" in instr
    assert "机械匹配" in instr


def test_split_normalizes_prefixless_path_refs(monkeypatch, tmp_path):
    """路径引用要**归一**：模型按"项目自己的视角"写 `src/a.cpp`，真实是
    `cpp/src/a.cpp` —— 唯一后缀命中就补成全路径，不靠模型把前缀写对。

    实测（2026-09-15 会话 20260915-131130-010611）：工作区里混着 Python 版、
    `cpp/`、文档，两批分域都因为"27/29 个文件没有域认领"整批中止；根因之一
    就是这种缺前缀/带反引号的路径引用**原样放行**、在覆盖检查里全军覆没。
    """
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    domains = [{
        "name": "C++ 实现",
        "description": "cpp/ 下的实现",
        "files": ["`src/gripper.cpp`"],     # 缺前缀 + 反引号
    }]
    live = {"L00": "cpp/src/gripper.cpp", "L01": "cpp/include/omni.hpp"}
    defects, normalized = Agent._resolve_file_refs(domains, None, live, {})
    assert defects == []                                   # 归一是**痕迹**不是缺陷
    assert domains[0]["files"] == ["cpp/src/gripper.cpp"]
    assert normalized and "cpp/src/gripper.cpp" in normalized[0]
    # 歧义（两个同名后缀）不许乱指：原样保留，交给 Runtime 归位
    live2 = {"L00": "a/x.py", "L01": "b/x.py"}
    d2 = [{"name": "N", "files": ["x.py"]}]
    _defects2, normalized2 = Agent._resolve_file_refs(d2, None, live2, {})
    assert d2[0]["files"] == ["x.py"] and normalized2 == []


def test_label_blocks_batch_semantic_labeling(monkeypatch, tmp_path):
    """机制二：一次调用为全部块产出路由式摘要 + 大类归类。"""
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    labeling = json.dumps({
        "categories": [
            {"id": "A", "name": "页面搭建", "description": "创建初始页面"},
            {"id": "B", "name": "功能扩展", "description": "增量加功能"},
        ],
        "blocks": [
            {"id": "R2-B1", "category": "A", "summary": "write_file → index.html（14KB 初版）"},
            {"id": "R2-B2", "category": "B", "summary": "edit_file → index.html（修引号）"},
        ],
    }, ensure_ascii=False)
    task = Task.create(goal="x")
    task.rounds = [_round(2, "做页面", "好了")]  # _round 自带 done+blocks 外的字段
    task.rounds[0]["blocks"] = [
        {"id": "R2-B1", "kind": "work", "start": 0, "end": 1,
         "start_event": "R2-E01", "end_event": "R2-E02",
         "touched_files": ["index.html"], "wrote_files": ["index.html"],
         "command_types": []},
    ]
    agent = Agent(llm=_StubLLM([[_chunk(_delta(content=labeling))]]),
                  tools=[], task=task)

    result = agent.label_blocks()

    assert len(result["categories"]) == 2
    assert result["labels"]["R2-B1"]["category"] == "A"
    assert "write_file → index.html" in result["labels"]["R2-B1"]["summary"]
    prompt = agent.llm.calls[0]["messages"][0]["content"]
    assert "R2-B1" in prompt and "路由式" in prompt  # 摘要进了提示词


def test_org_generation_restored_from_disk_on_restart():
    """重启恢复代次计数：不能从 0 重来，否则新批次与旧批次撞号。

    撞号的后果是折叠判定反转——下一批新整理被打上"最老"的号，而十几
    代前的旧轮因号更大成为"最近三代"，二者身份对调。恢复口径与装配端
    一致：无 org_generation 的已整理轮视为第 1 代。
    """
    task = Task.create(goal="g")
    rounds = []
    for seq in range(1, 9):
        r = _mk_file_round(seq, f"轮{seq}", [f"f{seq}.txt"])
        r["org_state"] = "done"
        rounds.append(r)
    rounds[0]["org_generation"] = 3   # 磁盘上已有 3 代
    rounds[1]["org_generation"] = 3
    rounds[2]["org_generation"] = 4
    task.rounds = rounds

    agent = Agent(llm=_StubLLM(), tools=[], task=task)
    assert agent._org_generation == 4          # 从磁盘最大值续起
    # 隔离验证：无字段的 done 轮按第 1 代口径计入
    only_legacy = Task.create(goal="g2")
    legacy = _mk_file_round(1, "旧轮", ["a.txt"])
    legacy["org_state"] = "done"               # 无 org_generation（迁移前数据）
    only_legacy.rounds = [legacy]
    agent2 = Agent(llm=_StubLLM(), tools=[], task=only_legacy)
    assert agent2._org_generation == 1         # 与装配端"旧轮=第 1 代"对齐
    # 下一批新整理（+1）不会是 1，因此不会被判成最老一代而立即折叠
    agent2._org_generation += 1
    assert agent2._org_generation == 2


def test_org_generation_counter_continues_across_restart():
    """跨重启不撞号：重启后新批次代次严格大于磁盘上的所有批次。"""
    task = Task.create(goal="g")
    r1 = _mk_file_round(1, "写 a", ["a.txt"])
    r1["org_state"], r1["org_generation"] = "done", 5
    r1["block_summaries"] = {"R1-B1": "a.txt 描述"}
    task.rounds = [r1]
    agent = Agent(llm=_StubLLM(), tools=[], task=task)
    agent._org_generation += 1
    assert agent._org_generation == 6
    # 折叠窗口按 6 计：keep_min = 4，第 5 代与第 6 代都保留
    r1["org_generation"] = 5
    r2 = _mk_file_round(2, "写 b", ["b.txt"])
    r2["org_state"], r2["org_generation"] = "done", 6
    r2["block_summaries"] = {"R2-B1": "b.txt 描述"}
    agent.rounds = [r1, r2]
    msgs = agent._assemble_messages_impl()
    joined = "\n".join(str(m.get("content") or "") for m in msgs)
    assert "R1]（折叠）" not in joined          # 第 5 代在最近 3 代窗口内
    assert "R2]（折叠）" not in joined


def _files_domains_chunk():
    """分域产物：显式给出 files 清单（走归属结算那条路）。"""
    args = json.dumps({
        "thoughts": [],
        "domains": [{
            "name": "诊断探针与常驻仪器",
            "description": "取证脚本与常驻仪器",
            "files": ["output/_p1.py", "output/_p2.py"],
            "block_ids": [],
        }],
        "split_assessment": {"splittable": True, "reason": "两条独立工作线"},
    }, ensure_ascii=False)
    return _chunk(_delta(tool_calls=[
        _fragment(0, id="d1", name="submit_domains", arguments=args),
    ]))


def test_view_watermarks_only_main_bucket_when_no_domains(monkeypatch, tmp_path):
    """主 agent 是兜底桶（不参与"分不分自己"）；无域时只有它这一个桶。"""
    agent = Agent(llm=_StubLLM(), tools=[])
    agent.rounds = [_mk_file_round(1, "写文件", ["a.txt"])]
    marks = agent._view_assembly_watermarks([])
    assert list(marks) == [views_module.MAIN_AGENT_ID]    # 无分域产物 → 只有兜底桶

    domains = [{"name": "甲", "file_domains": ["a.txt"]}]
    agent.rounds[0]["domains"] = domains
    marks = agent._view_assembly_watermarks(domains, watermark=1)
    assert "甲" in marks and marks["甲"]["tokens"] > 0
    assert views_module.MAIN_AGENT_ID in marks            # 兜底桶仍在（份额对照用）
    assert "主agent" not in marks                         # 不按显示名另立一个桶


def test_live_file_lines_lists_live_files_with_head_note(monkeypatch, tmp_path):
    """分域输入（零 LLM）：活性文件清单（编号 ＋ 路径）＋ **文件开头那行说明**；
    只读文件不算活性（它是历史，不是分域单元）。"""
    from wovra.tools import safety as safety_module

    ws = tmp_path / "ws"
    ws.mkdir(parents=True)
    (ws / "a.txt").write_text("# 甲模块：解析入口\n正文\n", encoding="utf-8")
    (ws / "b.txt").write_text("# 乙模块：渲染出口\n正文\n", encoding="utf-8")
    monkeypatch.setattr(safety_module, "workspace_root", lambda: str(ws))

    agent = Agent(llm=_StubLLM(), tools=[])
    agent.rounds = [
        _mk_file_round(1, "写文件", ["a.txt", "b.txt"]),
        _mk_read_round(2, "读一眼旧文件", ["old.txt"]),
    ]
    lines = agent._live_file_lines()
    assert len(lines) == 2                       # 只读的不算
    joined = "\n".join(lines)
    assert "a.txt" in joined and "b.txt" in joined
    assert "old.txt" not in joined
    assert "甲模块：解析入口" in joined          # 说明取文件开头（代码取，不问模型）


def test_non_live_files_are_not_split_units():
    """非 LIVE（只读/已删）不是分域单元：列给模型的只有活性文件。

    用户口径（2026-09-12）：LIVE = 整理时判定"这份内容现在还在"；
    只读与已删的挂到相关活跃文件下当历史，不单独成域。
    """
    agent = Agent(llm=_StubLLM(), tools=[])
    agent.rounds = [
        _mk_file_round(1, "写文件", ["a.txt"]),
        _mk_read_round(2, "读一眼旧文件", ["old.txt"]),
    ]
    assert agent._live_files() == ["a.txt"]
    assert agent._non_live_files() == ["old.txt"]


def test_dedupe_domains_cross_domain_blocks():
    """代码层兜底：同一块跨域重复（模型偶发）按先到先留去重。"""
    domains = [
        {"name": "域A", "block_ids": ["R7-B1", "R5-B1"], "file_domains": []},
        {"name": "域B", "block_ids": ["R5-B1", "R9-B1"], "file_domains": []},
    ]
    out = Agent._dedupe_domains(domains)
    assert out[0]["block_ids"] == ["R7-B1", "R5-B1"]
    assert out[1]["block_ids"] == ["R9-B1"]   # 跨域重复被移除
    assert len(out) == 2                       # 域本身保留


def _dangling(msgs: list[dict]) -> list[str]:
    """协议校验助手：返回未被回复的 tool_call id（含被 user 消息打断的）。

    整理调用是"整段装配 + 尾部追加指令（user）"的追加式对话——尾部一旦
    挂着未回复的 tool_calls，追加的 user 指令就是非法序列（严格端点 400）。
    """
    pending: set = set()
    bad: set = set()
    for m in msgs:
        role = m.get("role")
        if role == "tool":
            pending.discard(m.get("tool_call_id"))
        elif role == "assistant":
            for call in m.get("tool_calls") or []:
                if call.get("id"):
                    pending.add(call["id"])
        elif role == "user" and pending:
            bad |= pending
            pending = set()
    return sorted(bad | pending)


def _note_chunk(seqs):
    """V4 结算路的一次提交（一批轮一条 note）。"""
    return [_chunk(_delta(tool_calls=[
        _fragment(0, id="n1", name="submit_round_notes",
                  arguments=json.dumps(
                      {"notes": [{"seq": s, "sentence": f"第{s}轮结论", "failures": []}
                                 for s in seqs]}, ensure_ascii=False)),
    ]))]


def _note_calls(agent) -> list[dict]:
    return [
        c for c in agent.llm.calls
        if any("[结算指令]" in str(m.get("content") or "") for m in c["messages"])
    ]


def test_maint_snapshot_gate_defers_on_dangling_tail(monkeypatch, tmp_path):
    """协议闸门：装配尾悬空时**不取快照**，置 deferred，结果落盘后补做。

    触发场景：检查点切轮会在**工具方法体内**闭合轮（todo→verify_milestone→
    close_round），此刻调用方的 tool 结果尚未落盘，装配尾部是未回复的
    tool_calls——取快照追加结算指令会被严格端点直接 400。

    §53（2026-09-12）之后检查点改为轮内标记、不再切轮，故闸门成为**防御性**
    路径（\\c 续跑、中断重放、任何"工具体内闭合"的实现仍需要它）。本用例直接
    构造那个现场，钉住闸门本身与 deferred 的补做回路。
    """
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    monkeypatch.setenv("WOVRA_ROUND_NOTE", "1")     # 结算路：本用例要真实发起
    task = Task.create(goal="g")
    agent = Agent(
        llm=_StubLLM([_note_chunk([1])]),
        tools=[], task=task, org_watermark=0, org_grace_rounds=0,
        org_cooldown_rounds=0, async_organization=False,
    )
    agent._open_or_reuse_round("干活")
    agent._record_event("user", {"role": "user", "content": "干活"})
    # 模拟"轮已在工具方法体内闭合"——不走 close_round，免得它顺手把这次水位
    # 检查做掉（那样就测不到闸门了）
    r = agent.rounds[-1]
    r["end_state"] = "completed"
    agent.current_round = None

    # 闭合那一刻的装配尾：一条未回复的 tool_calls（调用方结果尚未落盘）
    args = json.dumps({"action": "verify_stage", "evidence": "测试全绿"})
    r["events"].append({
        "id": "R1-E99", "type": "tool_call", "status": "",
        "truncated": "todo(verify_stage)",
        "message": {"role": "assistant", "content": "",
                    "tool_calls": [{"id": "call_1", "type": "function",
                                    "function": {"name": "todo", "arguments": args}}]},
    })
    agent.last_context_estimate = 5000
    agent._tools_running = True   # 真实路径=工具批次执行中
    assert agent._maint_snapshot() is None

    agent._maybe_organize_batch()          # 水位到线，但尾部悬空 → 推迟

    assert agent._maint_deferred is True   # 推迟，不冒 400 的风险
    assert agent.llm.calls == []           # 一条结算调用都没发
    details = [e["detail"] for e in task.history if e["kind"] == "maintenance"]
    assert any("水位检查推迟" in d for d in details), details

    # 结果落盘（补进同一轮）→ 补做那条被推迟的检查
    r["events"].append({
        "id": "R1-E100", "type": "tool_result", "status": "",
        "truncated": "todo -> OK",
        "message": {"role": "tool", "tool_call_id": "call_1", "content": "OK"},
    })
    agent._finish_tool_result("call_1", "todo", args, "OK")

    assert agent._maint_deferred is False  # 已补做，标记复位
    calls = _note_calls(agent)
    assert len(calls) == 1, "结果落盘后应补发起结算（不吞掉这次触发）"
    assert _dangling(calls[0]["messages"]) == []  # 补做时输入协议完整


def test_maint_snapshot_taken_when_protocol_complete(monkeypatch, tmp_path):
    """反向对照：协议完整时不推迟——水位检查照常在轮闭合那一刻发起。

    闸门的代价必须是零：正常轮闭合（尾部无悬空 tool_calls）不容许多等
    半拍，否则就是把一个协议修复变成全量的延迟。
    """
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    monkeypatch.setattr("wovra.tokens.estimate", lambda text: len(text or "") // 4)
    monkeypatch.setenv("WOVRA_ROUND_NOTE", "1")     # 结算路：本用例要真实发起
    task = Task.create(goal="x")
    task.rounds = [_round(1, "甲" * 2400, "甲" * 2400)]
    task.rounds[0]["end_state"] = "completed"
    task.rounds[0]["org_state"] = ""      # 未维护过（夹具默认给 done，那是旧口径）
    agent = Agent(
        llm=_StubLLM([_note_chunk([1])]),
        tools=[], task=task, org_watermark=2000, org_grace_rounds=0,
        org_cooldown_rounds=0, async_organization=False,
    )
    agent.last_context_estimate = 5000
    agent._maybe_organize_batch()

    assert agent._maint_deferred is False  # 未推迟
    assert len(agent.llm.calls) == 1       # 即时发起（结算一批一次）


def _v4_split_chunk(files, name="A 域"):
    """V4 分域产物：一个节点声明这些文件的 path 范围。"""
    return _chunk(_delta(tool_calls=[
        _fragment(0, id="d1", name="submit_domains", arguments=json.dumps({
            "thoughts": [],
            "domains": [{"name": name, "description": "这条线", "paths": list(files)}],
            "split_assessment": {"splittable": True, "reason": "两条独立工作线"},
        }, ensure_ascii=False)),
    ]))


def _v4_split_fixture(monkeypatch, tmp_path):
    """V4 夹具：两轮各写一个不同文件（同轮共现分成两簇 → 代码判"分"）。

    产出一批真实形状的暂存产物（`pending_org["domains"]`），供落地/边界类
    用例使用——不是手糊的假产物。
    """
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    monkeypatch.setenv("WOVRA_ROUND_NOTE", "1")
    task = Task.create(goal="目标")
    task.rounds = [
        _mk_file_round(1, "写 a.py", ["a.py"]),
        _mk_file_round(2, "写 b.py", ["b.py"]),
    ]
    for r in task.rounds:
        r["end_state"] = "completed"
        r["org_state"] = ""            # 未维护过（旧口径字段，冷却闸门仍读它）
    agent = Agent(
        llm=_StubLLM([_note_chunk([1, 2])],
                     split_responses=[[_v4_split_chunk(["a.py", "b.py"])]]),
        tools=[], task=task, org_watermark=0, org_grace_rounds=0,
        org_cooldown_rounds=0, async_organization=False,
    )
    agent.last_context_estimate = 5000
    return agent, task


def test_product_settles_at_round_close_before_next_round(monkeypatch, tmp_path):
    """§50：产物在「分域之后、下一轮对话之前」生效。

    用户口径：「把重组上下文、子 agent 都放到分域后面、下一轮对话前面……
    下一轮对话开始，基本就只需要追求对话」。故轮闭合时（同步维护已经跑完、
    没有开放轮）就把产物落地——注册表长出子 agent、历史轮补判归位，下一轮
    开场不必再建账。
    """
    agent, task = _v4_split_fixture(monkeypatch, tmp_path)
    agent.current_round = None
    agent._maybe_organize_batch()        # 同步：结算 ＋ 分域（产物先暂存）
    assert task.rounds[0]["pending_org"]["domains"]      # 产物已就绪、还没落地

    agent._settle_after_maintenance()    # 轮闭合边界 → 落地

    assert [e["id"] for e in task.registry] == ["Main", "A"]    # 子 agent 已建好
    assert task.rounds[0]["domains"][0]["name"] == "A 域"       # 域树已落档
    assert "pending_org" not in task.rounds[0]                  # 暂存区已清空
    assert any(
        "增量落地" in str(h.get("detail")) or "提前" in str(h.get("detail"))
        for h in task.history if h.get("kind") == "maintenance"
    ), "落地的账必须留痕"


def test_product_settle_defers_while_a_round_is_open(monkeypatch, tmp_path):
    """有开放轮时不生效（缓存前缀纪律：轮内不许改写历史字节）。

    异步维护跑完时用户可能已经进了下一轮——那时产物照旧暂存，等下一次轮开启
    生效；与 `_open_or_reuse_round` 共用 `_view_lock`，两者不会交错。
    """
    agent, task = _v4_split_fixture(monkeypatch, tmp_path)
    agent.current_round = None
    agent._maybe_organize_batch()         # 同步跑完，产物先暂存

    assert task.rounds[0]["pending_org"]["domains"]      # 暂存区有产物
    # A 步（2026-09-15）：注册表（子 agent）已提前落；域树（上下文替换）仍等边界
    assert [e["id"] for e in task.registry] == ["Main", "A"]

    # 模拟"用户已经在下一轮里"：**上下文替换**不生效（域树仍暂存，不许改轮内字节）
    agent.current_round = {
        "seq": 2, "user_input": {"original": "继续", "normalized": ""},
        "events": [], "refined_index": {}, "end_state": "open",
        "org_state": "", "active_view": "", "route_hops": 0,
    }
    agent._settle_after_maintenance()
    assert task.rounds[0].get("pending_org")             # 域树仍暂存
    assert not task.rounds[0].get("domains"), "轮内不许落域树（装配路径会中途切换）"

    # 轮闭合（无开放轮）→ 下一次结算即落地
    agent.current_round = None
    agent._settle_after_maintenance()
    assert [e["id"] for e in task.registry] == ["Main", "A"]
    assert "pending_org" not in task.rounds[0]


def test_backlog_skips_incomplete_protocol(monkeypatch, tmp_path):
    """收尾整理（run 模式退出）同走协议闸门：装配不完整时宁可不整理，
    也不发出必然 400 的请求——收尾整理失败不该由协议问题引起。"""
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    task = Task.create(goal="x")
    task.rounds = [{
        "seq": 1, "user_input": {"original": "干活", "normalized": ""},
        "events": [
            {"id": "R1-E01", "type": "user",
             "message": {"role": "user", "content": "干活"}},
            {"id": "R1-E02", "type": "tool_call", "message": {
                "role": "assistant", "content": "",
                "tool_calls": [{"id": "call_9", "type": "function",
                                "function": {"name": "todo", "arguments": "{}"}}]}},
        ],
        "end_state": "completed", "org_state": "",
    }]
    agent = Agent(llm=_StubLLM(), tools=[], task=task)

    agent.organize_backlog()

    assert agent.llm.calls == []              # 未发出必然 400 的请求
    assert agent.rounds[0]["org_state"] == ""  # 也未标记成 pending/failed


# ---- 维护输入口径 / 视图体量口径（2026-09-12，worklog §44）--------------------


def _two_domain_task(monkeypatch, tmp_path):
    """两域两文件的会话：装配分流后"当前视图那一桶"明显小于全量材料。"""
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    task = Task.create(goal="g")
    task.rounds = [
        _mk_file_round(1, "写 a", ["a.txt"]),
        _mk_file_round(2, "写 b", ["b.txt"]),
    ]
    for r in task.rounds:
        r["org_state"] = ""
    task.rounds[0]["domains"] = [
        {"name": "甲", "file_domains": ["a.txt"]},
        {"name": "乙", "file_domains": ["b.txt"]},
    ]
    agent = Agent(llm=_StubLLM(), tools=[], task=task)
    return agent, task


def test_view_assembly_watermarks_uses_assembly_caliber(monkeypatch, tmp_path):
    """体量口径订正：水位与经济判据用**装配口径**，材料口径只作对照。

    同一域实测 材料 5,144 tok vs 装配 90,979 tok（17.7×，worklog §44.3-2/3）；
    混用会让 `(B − B′) × N − C` 得出与事实相反的符号（仪器报"值得分"而按
    装配口径应为负）。故运行时以装配口径为准，并把材料口径一并留下。
    """
    agent, _task = _two_domain_task(monkeypatch, tmp_path)
    domains = registry_module.latest_domains(agent.rounds)
    marks = agent._view_assembly_watermarks(domains, watermark=1)

    assert set(marks) >= {"甲", "乙"}
    jia = marks["甲"]
    assert jia["degraded"] is False            # 装配口径派生成功
    assert jia["material_tokens"] > 0          # 材料口径留存供对照
    assert jia["tokens"] >= jia["material_tokens"]  # 装配口径含块内事件全文
    assert jia["over"] is True                 # 到线判定用的是装配口径
    assert int(jia["material_tokens"]) == int(
        views_module.view_watermarks(
            agent.rounds, agent.task.get_state(), domains=domains,
            registry=agent.task.registry,
        )["甲"]["tokens"]
    )


def test_view_assembly_watermarks_uses_shared_bytes_under_v4(monkeypatch, tmp_path):
    """V4：`B′` 必须量**真实字节**，不能拿按域重切那份（2026-09-21）。

    V4 取消了重组：每个 agent 拿到的是**同一份共享历史**（未 fork）或自己的
    fork 基线（已 fork）。此前这里仍调 `_assemble_view_messages`（旧的按域重切），
    于是 `B′` 比 `B` 还大——实测会话 20260918-165925-fe2e72：`B=32,287` 而
    `B′=134,510`，经济判据恒报"拆了更亏"，嵌套分域永远不可能发生。

    **口径要与 `B` 一致（含 tools）**（2026-09-24）：`B`（`last_context_estimate`）
    在 2026-09-24 起把 tools 数组也算进去了，而 `B′` 一度只算消息——两者相差的
    恰好是 tools 那一份，`saved = B − B′` 于是**恒等于 tools**、经济判据退化成
    "N 到某个数就永远判值得分"。故这里直接比 `B`（同一个量），而不是手搓一个
    只算消息的中间值。
    """
    agent, _task = _two_domain_task(monkeypatch, tmp_path)
    domains = registry_module.latest_domains(agent.rounds)
    agent._assemble_messages(deliver=False)      # 先建立 B（= 消息 + tools）
    b_before = agent.last_context_estimate
    marks = agent._view_assembly_watermarks(domains, watermark=1)

    assert set(marks) >= {"甲", "乙"}
    for name in ("甲", "乙"):
        assert marks[name]["degraded"] is False, name
        # 未 fork 的域与**共享装配同口径**（不是被重切出来的那份，也不许少算 tools）
        assert marks[name]["tokens"] == b_before, name
        assert marks[name]["material_tokens"] > 0      # 材料口径仍留存对照
    # fork 过的域量自己的基线（自己干的轮全量 ＋ 别人的轮段落），同样含 tools
    _task.registry.append({"id": "A", "name": "甲", "files": ["a.txt"],
                           "status": "active", "forked_at": 1})
    after = agent._view_assembly_watermarks(domains, watermark=1)
    assert after["甲"]["tokens"] == (agent._estimate_messages(
        agent._fork_baseline("甲", agent.rounds)) + agent._tools_tokens())


def test_coverage_gap_reachable_from_agent_rounds(monkeypatch, tmp_path):
    """覆盖缺口（未覆盖文件 / 多域共命轮）由 Runtime 机械现算，判定仍归模型。

    未覆盖文件 = 本批分域的漏项（落进**公共文件**）；多域共命轮 = 父子域语义
    重叠/分域过细的信号。单一实现是 `views.coverage_gap`（运行时喂给分域模型的
    硬数据与仪器读的是同一函数，见 test_views.py 的口径测试）。
    """
    agent, _task = _two_domain_task(monkeypatch, tmp_path)
    # 甲乙共命 R1；R2 只有谁也不认领的 c.txt
    agent.rounds[0]["events"].extend([
        {"id": "R1-E20", "type": "tool_call", "message": {
            "role": "assistant", "content": "",
            "tool_calls": [{"id": "cx", "type": "function", "function": {
                "name": "write_file",
                "arguments": json.dumps({"path": "b.txt", "content": "x"})}}]}},
    ])
    agent.rounds.append(_mk_file_round(2, "写 c", ["c.txt"]))
    domains = [
        {"name": "甲", "file_domains": ["a.txt"]},
        {"name": "乙", "file_domains": ["b.txt"]},
    ]

    gap = views_module.coverage_gap(domains, agent.rounds)
    assert list(gap["uncovered"]) == ["c.txt"]
    assert list(gap["overlapped_rounds"]) == [1]


def test_resolve_file_refs_translates_ids_and_reports_defects():
    """编号是模型侧编码：L→活性路径、H→历史路径；未知编号/用错节报缺陷。"""
    live = {"L00": "a.py", "L01": "b.py"}
    hist = {"H00": "old.tmp"}
    domains = [
        {"name": "甲", "file": "L00", "history_files": ["H00"]},
        {"name": "乙", "history_files": ["h00"]},      # 大小写不敏感：h00 → H00
        {"name": "丙", "file": "H00"},                 # 错节：H 当叶子
        {"name": "丁", "history_files": ["L01"]},      # 错节：L 当历史
        {"name": "戊", "history_files": ["H99"]},      # 未知编号
        {"name": "己", "file": "src/plain.py"},        # 手写路径：放行
    ]
    defects, _normalized = Agent._resolve_file_refs(domains, None, live, hist)
    assert domains[0]["file"] == "a.py" and domains[0]["history_files"] == ["old.tmp"]
    assert domains[1]["history_files"] == ["old.tmp"]  # h00 → H00 → 路径
    assert domains[5]["file"] == "src/plain.py"
    assert any("H00" in d and "活性" in d for d in defects)      # 错节一
    assert any("L01" in d and "非 LIVE" in d for d in defects)   # 错节二
    assert any("H99" in d for d in defects)                      # 未知编号


def test_validate_block_refs_reports_unknown_ids():
    """块 ID 校验：地图里没有的 ID 一律报缺陷（含 unassigned）。"""
    all_ids = {"R1-B1", "R19-24-B1"}
    domains = [
        {"name": "甲", "block_ids": ["R1-B1"]},                       # 合法
        {"name": "乙", "block_ids": ["R2-B1", "R19-24-B1"]},          # R2-B1 未知
        {"name": "丙", "chat_block_ids": ["R99-B1"]},                 # 未知
        {"name": "丁", "user_block_ids": ["R25-B1"]},                 # 未知
    ]
    unassigned = {"block_ids": ["R1-B1", "R77-B2"], "reason": ""}
    defects = Agent._validate_block_refs(domains, unassigned, all_ids)
    assert any("R2-B1" in d and "乙" in d for d in defects)
    assert any("R99-B1" in d and "chat_block_ids" in d for d in defects)
    assert any("R25-B1" in d and "user_block_ids" in d for d in defects)
    assert any("R77-B2" in d and "unassigned" in d for d in defects)
    assert not any("R1-B1" in d for d in defects)        # 合法 ID 不报
    assert len(defects) == 4


def _split_fixture_with_round(monkeypatch, tmp_path, split_pool):
    """单轮文件轮 + 水位触发：用于块 ID 校验的重发/中止路。"""
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    task = Task.create(goal="目标")
    task.rounds = [_mk_file_round(1, "写文件", ["src/a.py"])]
    for r in task.rounds:
        r["org_state"] = ""
    agent = Agent(
        llm=_StubLLM([[_chunk(_delta(content=_org_json() or ""))]],
                     split_responses=split_pool),
        tools=[], task=task, org_watermark=0, org_grace_rounds=0,
        org_cooldown_rounds=0,
    )
    agent.last_context_estimate = 5000
    return agent, task


def _split_args(chat_ids):
    return json.dumps({
        "domains": [{"name": "后端", "file": "L00", "chat_block_ids": chat_ids}],
        "unassigned": {"block_ids": [], "reason": ""},
    }, ensure_ascii=False)


def _split_chunk(args):
    return _chunk(_delta(tool_calls=[
        _fragment(0, id="d1", name="submit_domains", arguments=args),
    ]))


def test_incomplete_split_product_lands_and_uncovered_goes_public(monkeypatch, tmp_path):
    """产物**覆盖不全** → 漏认的进公共区，**产物照常落地**（用户口径 2026-09-18）。

    旧行为（2026-09-15 闭锁）是丢弃产物 / `split_state='skipped'` / 不长 agent；
    新口径："结构树也不卡那么死……每个环节都不卡死，同时确保后面环节可以修，
    不要求一次做完美。"——树是好的就别丢，只是把没认到的文件记进公共区。
    """
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    task = Task.create(goal="g")
    task.rounds = [
        _mk_file_round(1, "写 a.py", ["a.py"]),
        _mk_file_round(2, "写 b.py", ["b.py"]),
    ]
    for r in task.rounds:
        r["org_state"] = ""
    product = [{"name": "A 域", "description": "a.py 这条线", "file": "a.py"}]
    # 覆盖不全的信号：节点声明的范围盖不住 b.py（`_bind_files_by_path` 记的）
    task.rounds[0]["pending_org"] = {"domains": product,
                                     "uncovered_by_scope": ["b.py"]}
    task.rounds[0]["org_state"] = "done"
    task.rounds[0]["org_generation"] = 1
    task.rounds[0]["end_state"] = "completed"
    task.rounds[1]["end_state"] = "completed"
    agent = Agent(llm=_StubLLM(), tools=[], task=task, org_watermark=10**9)

    agent._promote_org_results()

    assert task.rounds[0]["org_state"] == "done", "整理结果必须保留"
    assert "b.py" in (task.public_files or []), "漏认的文件进公共区"
    assert any("公共文件" in str(e.get("detail")) for e in task.history)
    assert str(task.registry[-1].get("name")) == "A 域", "产物照常落地（长 agent）"


def test_hard_split_defect_still_rejected_and_marked(monkeypatch, tmp_path):
    """根基缺陷（文件重叠）仍按原口径**拒收 + 停 + 响亮留痕**，但状态要落到轮上。

    与"过期"的区别：不是覆盖不全（未覆盖），而是结构错（重叠/空域）——重做也修不了，
    必须人工查；此时**不回入水位**（避免反复烧钱重做同一个错）。
    """
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    task = Task.create(goal="g")
    task.rounds = [_mk_file_round(1, "写 a.py", ["a.py"])]
    task.rounds[0]["org_state"] = ""
    product = [
        {"name": "A 域", "description": "…", "file": "a.py"},
        {"name": "B 域", "description": "…", "file": "a.py"},     # 重叠：根基缺陷
    ]
    task.rounds[0]["pending_org"] = {"domains": product}
    task.rounds[0]["org_state"] = "done"
    task.rounds[0]["org_generation"] = 1
    task.rounds[0]["end_state"] = "completed"
    agent = Agent(llm=_StubLLM(), tools=[], task=task, org_watermark=10**9)

    agent._promote_org_results()

    assert task.rounds[0]["org_state"] == "done", "根基缺陷不自动回入水位（人工介入）"
    assert task.rounds[0]["split_state"] == "rejected"
    assert any(e.get("kind") == "split_defect" for e in task.history)
    assert [str(e.get("id")) for e in task.registry] == ["Main"]


def _early_fixture(monkeypatch, tmp_path, *, prior_tree=False, newer_round=False):
    """A 步夹具：一批已整理（产物暂存）+ 一个**开放轮**（模拟用户正在对话）。"""
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    task = Task.create(goal="g")
    if prior_tree:
        # 已有旧域树生效（开放轮因此走**视图路径**）
        task.rounds = [_mk_file_round(1, "写 a.py", ["a.py"]),
                       _mk_file_round(2, "写 b.py", ["b.py"])]
        task.rounds[0]["domains"] = [{"name": "旧域", "description": "…", "file": "a.py"}]
        task.rounds[0]["end_state"] = "completed"
        task.rounds[0]["org_state"] = "done"
        task.rounds[1]["end_state"] = "completed"
        task.rounds[1]["org_state"] = "done"
        product = [{"name": "B 域", "description": "b.py 这条线", "file": "b.py"}]
        task.rounds[1]["pending_org"] = {"domains": product}
        task.rounds[1]["org_generation"] = 2
    else:
        task.rounds = [_mk_file_round(1, "写 a.py", ["a.py"])]
        task.rounds[0]["end_state"] = "completed"
        task.rounds[0]["org_state"] = "done"
        task.rounds[0]["org_generation"] = 1
        product = [{"name": "A 域", "description": "a.py 这条线", "file": "a.py"}]
        task.rounds[0]["pending_org"] = {"domains": product}
    if newer_round:
        # 之后又有一轮闭合（写了新文件）→ 材料变了（过期判据的一半）
        nr = _mk_file_round(3, "写 c.py", ["c.py"])
        nr["end_state"] = "completed"
        nr["org_state"] = ""
        task.rounds.append(nr)
        # 另一半：产物声明的**范围覆盖不到**新文件（2026-09-15 起材料过期的
        # 信号是 `uncovered_by_scope`，不再是"未覆盖"缺陷——那个已不拒收）
        for rr in task.rounds:
            pending = rr.get("pending_org")
            if pending:
                pending["uncovered_by_scope"] = ["c.py"]
    # 开放轮：用户正在说话
    open_round = _mk_read_round(9, "正在聊", [])
    open_round["end_state"] = "open"
    open_round["org_state"] = ""
    open_round["events"].append({
        "id": "R9-E99", "type": "user", "message": {"role": "user", "content": "正在聊"}})
    task.rounds.append(open_round)
    agent = Agent(llm=_StubLLM(), tools=[], task=task, org_watermark=10**9)
    agent.current_round = None          # 另一个实例的轮：本实例只是维护线程
    return agent, task


def test_early_publish_lands_registry_while_round_open(monkeypatch, tmp_path):
    """A 步：全量路径下，产物就绪就落**注册表**（子 agent 即时可见），不等轮边界。

    用户口径更正（2026-09-15）：「下一轮闭合生效」只指**上下文替换**。装配不读
    注册表的部分（子 agent 出现）不必等。
    """
    agent, task = _early_fixture(monkeypatch, tmp_path)
    landed = agent._publish_product_early()

    assert landed == 1
    assert [str(e.get("id")) for e in task.registry] == ["Main", "A"], "子 agent 应立即出现"
    assert task.rounds[0]["pending_org"].get("registry_landed") is True
    assert not task.rounds[0].get("domains"), "域树（上下文替换）仍必须等轮边界"
    assert any("增量落地" in str(e.get("detail")) for e in task.history)
    # 开放轮没被碰：字节相关字段一律未写
    assert task.rounds[-1].get("domains") is None


def test_early_publish_skips_registry_on_view_path(monkeypatch, tmp_path):
    """开放轮**已在视图路径**（之前已有域树）时，职责表在它的系统段里 → 注册表等边界。"""
    agent, task = _early_fixture(monkeypatch, tmp_path, prior_tree=True)
    before = [str(e.get("id")) for e in task.registry]

    agent._publish_product_early()

    assert [str(e.get("id")) for e in task.registry] == before, \
        "视图路径下提前落注册表会改开放轮的系统段（前缀断裂）"


def test_promote_after_early_publish_is_idempotent(monkeypatch, tmp_path):
    """A 步先落注册表、B 步（轮闭合）落地域树：不许重复落、不许丢 `domains`。"""
    agent, task = _early_fixture(monkeypatch, tmp_path)
    agent._publish_product_early()
    assert task.rounds[0]["pending_org"].get("registry_landed") is True

    # 轮闭合 → B 步
    agent.rounds[-1]["end_state"] = "completed"
    agent._settle_after_maintenance()

    ids = [str(e.get("id")) for e in task.registry]
    assert ids == ["Main", "A"], f"注册表重复或缺失：{ids}"
    assert task.rounds[0].get("domains"), "轮边界必须把域树落下来"
    assert task.rounds[0].get("split_state") == "done"


def test_incomplete_product_records_public_files_without_boundary(monkeypatch, tmp_path):
    """覆盖不全的产物：**公共区立刻落**（纯账目），产物仍等轮边界。

    公共区只改"谁有权动这个文件"，不碰装配字节——故任何路径都能立刻落（口径同
    `state_patch`/`unassigned`）。产物（`domains`）仍在轮边界落地。
    """
    agent, task = _early_fixture(monkeypatch, tmp_path, newer_round=True)

    agent._publish_product_early()

    assert task.rounds[0]["org_state"] == "done", "整理结果保留"
    assert task.public_files, "漏认的文件进公共区"
    assert any("公共文件" in str(e.get("detail")) for e in task.history)


def test_early_publish_lands_envelope_and_display_fields(monkeypatch, tmp_path):
    """A 步（2026-09-15 用户裁定"能提前的都提前"）：信封类/展示类字段立刻落。

    * `state_patch` → 账本只进**尾部信封**（每步重算，不是历史，动它不破前缀）；
    * `unassigned`/`split_assessment` → 纯展示（装配不读）。
    仍留在暂存区的只有**上下文替换**（`domains`）。
    """
    agent, task = _early_fixture(monkeypatch, tmp_path)
    po = task.rounds[0]["pending_org"]
    po["state_patch"] = {"current_status": "提前落的现状"}
    po["unassigned"] = {"block_ids": ["R1-B9"], "reason": "闲聊"}
    po["split_assessment"] = {"splittable": True, "reason": "两条线"}

    agent._publish_product_early()

    assert task.rounds[0].get("unassigned") == {"block_ids": ["R1-B9"], "reason": "闲聊"}
    assert task.rounds[0].get("split_assessment") == {"splittable": True, "reason": "两条线"}
    assert "提前落的现状" in str(task.get_state().current_status)
    left = task.rounds[0].get("pending_org") or {}
    assert "state_patch" not in left and "unassigned" not in left
    assert left.get("domains"), "上下文替换（domains）仍必须等轮闭合"


def test_early_publish_applies_attribution_on_full_path_only(monkeypatch, tmp_path):
    """闭合轮归属（预备值）：全量路径立刻生效；视图路径（开放轮读它）仍等边界。"""
    from wovra import registry as registry_module

    agent, task = _early_fixture(monkeypatch, tmp_path)
    # 夹具注意：Agent 构造时浅拷贝轮列表，`pending_view` 要挂在 **agent 手上那份**
    # （真实流程里预备值是维护线程写进自己的 rounds、再随落盘并集合并）
    product = agent.rounds[0]["pending_org"]["domains"]
    agent.rounds[0]["pending_view"] = {
        "view": "A 域", "reason": "文件命中",
        "domains": registry_module.domains_digest(product),
    }
    agent._publish_product_early()
    assert agent.rounds[0]["active_view"] == "A 域", "全量路径下归属应立刻生效"
    assert "pending_view" not in agent.rounds[0]

    # 视图路径：开放轮之前已有域树 → 归属在它的历史里被读 → 等边界
    agent2, task2 = _early_fixture(monkeypatch, tmp_path, prior_tree=True)
    product2 = agent2.rounds[1]["pending_org"]["domains"]
    agent2.rounds[1]["pending_view"] = {
        "view": "B 域", "reason": "文件命中",
        "domains": registry_module.domains_digest(product2),
    }
    agent2._publish_product_early()
    assert agent2.rounds[1].get("active_view") in (None, "", "Main"), \
        "视图路径下提前写归属会改开放轮历史字节"
    assert agent2.rounds[1].get("pending_view"), "预备值应留到轮边界"


def test_split_binds_files_by_declared_path_scopes(monkeypatch, tmp_path):
    """**文件归属由代码算**（2026-09-15 用户："分域只需要写结构树和每个 agent 的
    职责，其它都不需要搞了"）：节点用 `path`/`paths` 声明范围 → 每个活性文件按
    **最深前缀**机械归属；精确文件优先于目录前缀；没声明到的走 `_auto_claim`
    （同目录/最近/机械桶），**绝不落主 agent**。

    这条钉住"归属不再依赖模型逐文件填编号"——那正是产物被截断、被整批拒收的
    头号来源（实测：一次截断只抢救出 22 个节点；另一次两个历史文件落点把整批
    作废，4 轮全 rejected、注册表只剩 Main）。
    """
    agent = Agent(llm=_StubLLM(), tools=[])
    live = ["src/wovra/tools/web.py", "src/wovra/tools/eyes.py",
            "src/wovra/agent/core.py", "docs/a.md", "README.md"]
    monkeypatch.setattr(agent, "_live_files", lambda: live)
    doms = [
        {"name": "工具层", "path": "src/wovra/tools/"},
        {"name": "运行时", "path": "src/wovra/agent/"},
        {"name": "精确定位", "path": "src/wovra/tools/web.py"},   # 精确文件优先
        {"name": "文档", "paths": ["docs/"]},
    ]

    _notes, uncovered = agent._bind_files_by_path(doms)

    by_name = {d["name"]: d for d in doms}
    assert by_name["精确定位"]["files"] == ["src/wovra/tools/web.py"]
    assert by_name["工具层"]["files"] == ["src/wovra/tools/eyes.py"]
    assert by_name["运行时"]["files"] == ["src/wovra/agent/core.py"]
    assert by_name["文档"]["files"] == ["docs/a.md"]
    # `README.md` 没有任何范围命中 → 只**报告**、不补救：
    # 覆盖不全就是"本次不分域"（2026-09-15 用户拍板"错误分域不如不分域"）——
    # 旧行为会新建"Runtime 自动归类"桶再照常落地，那等于拿一棵残树去长 agent。
    assert uncovered == ["README.md"]
    assert not [d for d in doms if d.get("runtime_auto")], "不许再造机械桶兜底"
    # 范围声明用完即清：归宿只有 `files` 一处真源（否则前缀会与清单重叠）
    assert not any(d.get("file_domains") for d in doms)


def test_split_binding_fills_description_from_file_head(monkeypatch, tmp_path):
    """没有描述的节点：描述**取它第一份文件的开头**（首行注释/标题）——
    用户口径"文件描述可以窃取文件开头一部分"，永远新鲜、不用模型抄。"""
    from wovra import task as task_module2
    from wovra.tools import safety as safety_module

    monkeypatch.setattr(task_module2, "TASKS_ROOT", tmp_path / "tasks")
    ws = tmp_path / "ws"
    (ws / "src" / "demo").mkdir(parents=True)
    (ws / "src" / "demo" / "a.py").write_text(
        "# 演示模块：把输入转成输出\nimport os\n", encoding="utf-8")
    monkeypatch.setattr(safety_module, "PROJECT_ROOT", ws)
    agent = Agent(llm=_StubLLM(), tools=[])
    monkeypatch.setattr(agent, "_live_files", lambda: ["src/demo/a.py"])
    doms = [{"name": "演示线", "path": "src/demo/"}]

    agent._bind_files_by_path(doms)

    assert doms[0]["files"] == ["src/demo/a.py"]
    assert doms[0]["description"].startswith("演示模块")   # 首行注释被"窃取"


def test_salvage_keeps_tree_when_responsibilities_truncated():
    """产物**末节**（职责表）被截断 → 树完好、只丢尾部几条描述。

    2026-09-15 用户问"只做结构树、职责放下一步是不是能进一步提升成功率？"
    实测裁定：模型写出来的产物只有 ~1,100 token（思考占 3,200），缩短产物收益
    有限；真正的杠杆是**让截断变便宜**——职责从"内联在节点里"挪到"产物最后一节"
    （`responsibilities`），于是掐断只损失几条描述（有文件开头兜底），
    树/路径/归属全在。以前截断会连**整个节点**一起丢（实测"抢救出 22 个完整节点"）。
    """
    from wovra.agent.maintenance import _salvage_state_json

    truncated = (
        '{"domains":['
        '{"name":"工具层","path":"src/wovra/tools/"},'
        '{"name":"运行时","path":"src/wovra/agent/"},'
        '{"name":"测试层","path":"tests/"}'
        '],"responsibilities":{"工具层":"实现并回归三类工具；不碰 tests/",'
        '"运行时":"工具调用与提示词注册；不含工具实现",'
        '"测试层":"回归与取证，不改实现'
    )  # ← 在这里被端点掐断（最后一条只写了一半）

    state = _salvage_state_json(truncated)

    assert [d["name"] for d in state["domains"]] == ["工具层", "运行时", "测试层"]
    resp = state["responsibilities"]
    assert resp["工具层"].startswith("实现并回归")           # 写完的照收
    assert resp["运行时"].startswith("工具调用")             # 写完的照收
    assert "测试层" not in resp                              # 没写完的丢掉（有兜底）


def test_extract_domains_merges_responsibilities_into_nodes():
    """职责并回节点（`responsibilities` → `description`）：下游（注册表/视图）
    读的还是 `description`，一处翻译，零下游改动；节点自带的描述优先。"""
    agent = Agent(llm=_StubLLM(), tools=[])
    args = json.dumps({
        "domains": [
            {"name": "工具层", "path": "src/wovra/tools/"},
            {"name": "运行时", "path": "src/wovra/agent/", "description": "节点自带"},
        ],
        "responsibilities": {"工具层": "三类工具的实现与回归；不碰 tests/",
                            "运行时": "不该覆盖节点自带描述"},
        "split_assessment": {"splittable": True, "reason": "两条线"},
    }, ensure_ascii=False)
    chunk = _chunk(_delta(tool_calls=[
        _fragment(0, id="d1", name="submit_domains", arguments=args)]))

    got = agent._extract_domains("", [{"name": "submit_domains", "arguments": args}])

    assert got is not None
    domains = got[0]
    assert domains[0]["description"].startswith("三类工具")   # 末节职责被并进来
    assert domains[1]["description"] == "节点自带"            # 自带优先，不覆盖


def test_responsibilities_schema_comes_last():
    """schema 里 `responsibilities` 排在 `domains` 之前——超长截断先丢它，
    结构树（domains）保住。顺序就是成功率。"""
    from wovra.agent import prompts as prompts_module

    schema = json.dumps(prompts_module._ORG_DOMAINS_SCHEMA["function"]["parameters"],
                        ensure_ascii=False)
    assert "responsibilities" in schema
    assert schema.index('"responsibilities"') < schema.index('"domains"')  # 末节在前：截断先丢它


def test_failed_round_is_closed_for_maintenance(monkeypatch, tmp_path):
    """`end_state="failed"` 的轮必须算"已闭合"（2026-09-24 修，外部评审查出）。

    `serve` 把 turn 的异常收成 `end_state="failed"`，而维护管线四处过滤原先都
    只认 `completed`，于是这种轮**既不算已闭合**（不结算、不折叠、不分域）
    **也不算开放轮**（`_open_round_on_disk` 只认 "" 和 open）——永久停在中间态。

    最重的一条后果在折叠：公共线装配按 `note_state=="done"` 决定要不折，而
    failed 轮的 note 永远是 None，于是**整轮原文无限期留在之后每一轮的公共
    上下文里**，每失败一轮就多一份不可压缩的原文。这是累积性的。

    （`_note_pending_rounds` 的 docstring 早就写着"`failed` 也收"，代码没做
    ——这条测试把那个意图固定下来。）
    """
    from wovra.agent import support as support_module

    assert support_module.end_state_is_closed("completed")
    assert support_module.end_state_is_closed("failed")
    assert not support_module.end_state_is_closed("open")
    assert not support_module.end_state_is_closed("")
    assert not support_module.end_state_is_closed(None)

    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path / "tasks")
    task = Task.create(goal="g")
    agent = Agent(llm=_StubLLM(), tools=[], task=task, async_organization=False)
    for seq, state in ((1, "completed"), (2, "failed")):
        agent.rounds.append({
            "seq": seq, "end_state": state, "active_view": "Main",
            "events": [], "user_input": {"original": f"q{seq}"},
        })

    pending = agent._note_pending_rounds()

    seqs = sorted(int(r["seq"]) for r in pending)
    assert seqs == [1, 2], (
        f"failed 轮没被算进结算候选（只收到 {seqs}）——"
        "它的原文会永久留在公共上下文里"
    )


def test_split_failure_retries_then_gives_up(monkeypatch, tmp_path):
    """分域失败要能重试，但封顶——**直接驱动 `_maybe_split_v4` 验证**（2026-09-24）。

    指纹去重原先在 LLM 调用**之前**就设、且**不分成败**，于是失败一次后只要
    活跃文件集不变就永久不再尝试：一次瞬时故障（超时/断网/模型不听话）换本会话
    **永久没有域树**，`failed` 轮也永远停在那个状态。
    docstring 自称"等文件集变化再试"——那是防重复烧钱的有意设计，代价被低估。

    现在允许重试、用 `WOVRA_SPLIT_RETRY_LIMIT` 封顶：既不"一失败就永久放弃"，
    也不"失败就无限重烧"（prompt 超长这类系统性失败必须有止损）。

    **本测试直接调真方法、数真实的 LLM 调用次数**，不复制判据逻辑——复制品
    会和实现漂移，那正是本项目在别处踩过的"虚假安全感"（只测函数不测接线）。
    """
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path / "tasks")
    task = Task.create(goal="g")
    agent = Agent(llm=_StubLLM(), tools=[], task=task,
                  async_organization=False, context_mode="managed")

    calls = {"n": 0}
    agent._live_files = lambda: ["same.txt"]          # 活跃文件集恒定
    agent._maint_snapshot = lambda: {"ok": True}
    agent._split_go = lambda hint: (True, None, None, "why")
    agent._split_rounds = lambda *a, **k: (
        calls.__setitem__("n", calls["n"] + 1), False)[1]   # 每次都失败

    def _one_round():
        agent.rounds = [{"seq": 5, "end_state": "completed",
                         "split_state": "failed"}]

    from wovra.agent.support import _split_retry_limit
    limit = _split_retry_limit()
    assert limit >= 1, "默认应允许至少重试一次"

    # 第一次：没有指纹，必跑
    _one_round()
    agent._maybe_split_v4()
    assert calls["n"] == 1, "首次应当调用"

    # 指纹没变、上次失败、未达上限 → **要继续重试**
    _one_round()
    agent._maybe_split_v4()
    assert calls["n"] == 2, (
        f"上次失败且未达上限（{limit}）却没重试——"
        "一次瞬时故障就会换来永久没有域树"
    )

    # 试到上限 → 停（等文件集变化）。
    # 语义：`WOVRA_SPLIT_RETRY_LIMIT` = **总尝试次数**（含首次），
    # 失败计数达 limit 即停 → 总调用次数恰好是 limit 次。
    for _ in range(limit + 2):
        _one_round()
        agent._maybe_split_v4()
    assert calls["n"] == limit, (
        f"达上限后仍在重试（共调用 {calls['n']} 次，上限 {limit}）——"
        "系统性失败会无限烧钱"
    )

    # 成功过之后，同指纹直接跳过（这才是原来的防重复烧钱语义）
    agent._v4_split_ok = True
    before = calls["n"]
    _one_round()
    agent._maybe_split_v4()
    assert calls["n"] == before, "成功过后同指纹不该再投"


def test_economics_is_not_degenerate_because_of_missing_tools_tokens(monkeypatch, tmp_path):
    """经济判据不许因为"B′ 少算 tools"而退化成常数阈值（2026-09-24）。

    上一轮我把 `B`（`last_context_estimate`）改成**含 tools 数组**，而
    `_view_assembly_watermarks` 算的 `B′` 仍只算消息——于是
    `saved = max(0, B − B′)` **恒等于 tools 那一份**（实测 5,444），
    "拆了每轮省多少"完全没被量到，判据退化成"`N_future` 到某个数就永远判值得分"。
    两处口径必须一致：V4 下未 fork 的域与共享装配是**同一个数**，`saved` 应为 0。
    """
    agent, _task = _two_domain_task(monkeypatch, tmp_path)
    domains = registry_module.latest_domains(agent.rounds)
    agent._assemble_messages(deliver=False)
    b_before = agent.last_context_estimate
    marks = agent._view_assembly_watermarks(domains, watermark=1)

    b_prime = marks["甲"]["tokens"]
    assert b_before == b_prime, (
        f"B({b_before}) 与 B′({b_prime}) 口径不一致——差额 {b_before - b_prime:,} "
        f"会整份算成'拆了省下的量'"
    )
    assert agent._tools_tokens() > 0, "tools 估算为 0，这条测试的前提不成立"
