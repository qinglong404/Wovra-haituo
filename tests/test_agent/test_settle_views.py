"""渐近归属测试（2026-09-12 用户口径）。

背景：整理/分域在后台跑的那段时间里，用户可能又发了几轮输入；它们到达时
活跃域树还是空的（或旧的），路由只能判给主 agent。产物一生效，就必须按
同一套路由逻辑**补判**归位——只把上下文归过去，不重做活，归完再处理新一轮。

钉住六件事：
1. **补判零 LLM**——替身模型响应池为空，任何模型调用都会抛错；补判必须
   一次都不调用（纯函数、只写标记）；
2. **维护窗口轮归位**——产物生效前判主 agent 的轮，生效后按文件命中补判；
3. **顺序**——先补判、再判本轮：新一轮的粘滞必须接上补判结果；
4. **保底块跟轮走**——归域轮的纯聊天块随轮进该域视图（只归位）；
5. **环境块恒归主 agent**（R68 口径不变）；
6. **不丢块**——归属完整性仍成立（每块至少一个归宿）。
"""
import json

from wovra import registry as registry_module
from wovra import routing as routing_module
from wovra import task as task_module
from wovra import views as views_module
from wovra.agent import Agent
from wovra.task import Task

from ._helpers import *  # noqa: F401,F403


def _domains() -> list[dict]:
    return [
        {"name": "工具层", "description": "安全层与工具实现",
         "file_domains": ["src/wovra/tools/"], "block_ids": []},
        {"name": "前端", "description": "纯 HTML 演示页",
         "file_domains": ["index.html"], "block_ids": []},
    ]


def _chat_round(seq: int, user_text: str) -> dict:
    """纯聊天轮（无文件、无环境交互）→ v3 产出单个保底块。"""
    return {
        "seq": seq,
        "user_input": {"original": user_text, "normalized": ""},
        "events": [
            {"id": f"R{seq}-E01", "type": "user",
             "message": {"role": "user", "content": user_text}},
            {"id": f"R{seq}-E02", "type": "final_answer",
             "message": {"role": "assistant", "content": "好的"}},
        ],
        "end_state": "completed",
    }


def test_ownership_rules_for_block_kinds():
    """归属四条判据：环境块恒主 agent / 文件块按域 / 保底块跟轮 / 其余主 agent。"""
    domains = _domains()
    index = {
        "R1-B1": {"seq": 1, "round": {"seq": 1},
                  "block": {"kind": "environment", "file": ""}, "summary": ""},
        "R1-B2": {"seq": 1, "round": {"seq": 1},
                  "block": {"kind": "file", "file": "src/wovra/tools/safety.py"},
                  "summary": ""},
        "R1-B3": {"seq": 1, "round": {"seq": 1, "active_view": "工具层"},
                  "block": {"kind": "fallback", "file": ""}, "summary": ""},
        "R1-B4": {"seq": 1, "round": {"seq": 1},
                  "block": {"kind": "user", "file": ""}, "summary": ""},
        "R1-B5": {"seq": 1, "round": {"seq": 1},
                  "block": {"kind": "file", "file": "notes.md"}, "summary": ""},
    }
    owners = views_module.ownership(domains, index)
    assert owners["R1-B1"] == registry_module.MAIN_AGENT_ID   # 环境块恒归主 agent
    assert owners["R1-B2"] == "工具层"        # 文件命中
    assert owners["R1-B3"] == "工具层"        # 保底块跟本轮 active_view 走
    assert owners["R1-B4"] == registry_module.MAIN_AGENT_ID   # 用户块：随命中轮渲染（归属仍主 agent）
    assert owners["R1-B5"] == registry_module.MAIN_AGENT_ID   # 不属任何域的文件 → 残留桶


def test_settle_views_reattributes_maintenance_window_rounds(monkeypatch):
    """维护窗口内到达的轮：产物生效后按文件命中补判归位，零 LLM 调用。

    场景（用户口径的场景）：后台跑整理/分域期间用户又发了 R2、R3——那时还
    没有域树，一律判给了主 agent；产物一生效，按同一套逻辑补判归位。

    （夹具注意：产物必须在构造 Agent **之前**挂到轮上——`Agent.__init__`
    浅拷贝 task.rounds，构造后新增的键 agent 手上那份看不到。真实 promote
    写在同一批内层 dict 上，故无此问题。）
    """
    stub = _StubLLM()  # 响应池为空：任何模型调用都会 IndexError
    task = Task.create(goal="g")
    task.rounds = [
        _mk_file_round(1, "写 src/wovra/tools/safety.py", ["src/wovra/tools/safety.py"]),
        _chat_round(2, "再改改 tools/shell.py 的拦截"),
        _chat_round(3, "顺手把 index.html 的字号调大"),
    ]
    task.rounds[0]["domains"] = _domains()      # 产物已生效（落到轮上）
    registry_module.merge_into(task.registry, _domains())
    for r in task.rounds:
        r["active_view"] = registry_module.MAIN_AGENT_ID   # 但当时（旧注册表下）都判主 agent
    agent = Agent(llm=stub, tools=[], task=task)
    agent.current_round = None

    settled = agent._settle_views()

    assert settled == 3                                  # R1、R2、R3 全部按同一逻辑补判
    assert task.rounds[0]["active_view"] == "工具层"      # 文件块命中
    assert task.rounds[1]["active_view"] == "工具层"      # 只提 tools/（目录尾段带斜杠）
    assert task.rounds[2]["active_view"] == "前端"
    assert stub.calls == []                              # 零 LLM：补判是纯函数
    assert any("渐近归属" in e["detail"] for e in task.history)


def test_settle_views_does_not_overturn_settled_rounds(monkeypatch):
    """已归域的轮不被反复推翻（归属只随新产物前进，避免抖动）。"""
    task = Task.create(goal="g")
    task.rounds = [_chat_round(1, "index.html 用蓝色")]
    task.rounds[0]["active_view"] = "前端"
    task.rounds[0]["domains"] = _domains()
    registry_module.merge_into(task.registry, _domains())
    agent = Agent(llm=_StubLLM(), tools=[], task=task)
    agent.current_round = None
    assert agent._settle_views() == 0
    assert task.rounds[0]["active_view"] == "前端"


def test_settle_and_route_orders_settle_before_current_round(monkeypatch):
    """顺序：先补判、再判本轮——新一轮粘滞接上补判结果。

    R1 归工具层、R2（维护窗口内到达，原先判主 agent）补判归工具层；接着
    开 R3 说一句无文件命中、无显式转交的话——它必须粘到补判后的「工具层」，
    而不是粘到 R2 原来的「主 agent」。
    """
    task = Task.create(goal="g")
    task.rounds = [
        _mk_file_round(1, "写 src/wovra/tools/safety.py", ["src/wovra/tools/safety.py"]),
        _chat_round(2, "继续弄 tools/shell.py"),
    ]
    task.rounds[0]["domains"] = _domains()
    registry_module.merge_into(task.registry, _domains())
    task.rounds[1]["active_view"] = registry_module.MAIN_AGENT_ID   # 产物生效前判的主 agent
    agent = Agent(llm=_StubLLM(), tools=[], task=task)

    agent._open_or_reuse_round("再收一收顺序")   # 新轮（暂判）
    agent._settle_and_route("再收一收顺序")      # 先补判 R2、再判本轮

    assert task.rounds[1]["active_view"] == "工具层"     # 补判（材料归位）
    # 2026-09-12 改版：**每轮恒由主 agent 起手**——规则结果只当建议给它，
    # 由主 agent 用 route_to 把原话转出去。
    assert agent.current_round["active_view"] == registry_module.MAIN_AGENT_ID
    assert agent.current_round["route_hint"]["view"] == "工具层"


def test_settle_without_domains_does_nothing(monkeypatch):
    """还没有分域产物时补判不做（无机可用，不允许瞎猜）。"""
    task = Task.create(goal="g")
    task.rounds = [_chat_round(1, "随便说句")]
    agent = Agent(llm=_StubLLM(), tools=[], task=task)
    agent.current_round = None
    assert agent._settle_views() == 0


def test_settled_round_chat_block_follows_view_and_nothing_lost(monkeypatch):
    """归域轮的保底块随轮进该域视图；完整性仍成立（不丢块）。"""
    rounds = [
        _mk_file_round(1, "写 src/wovra/tools/safety.py", ["src/wovra/tools/safety.py"]),
        _chat_round(2, "顺手聊两句 tools 的事"),
    ]
    rounds[1]["active_view"] = "工具层"
    built = views_module.build_views(rounds, None, domains=_domains())
    chat_ids = [
        bid for bid, item in built["index"].items()
        if item["block"].get("kind") == "fallback"
    ]
    assert chat_ids, "纯聊天轮应产出保底块"
    for bid in chat_ids:
        assert built["owners"][bid] == "工具层"
        assert bid in built["views"]["工具层"]["own_ids"]
    assert built["completeness"]["ok"] is True


def _note_chunk(seqs):
    """V4 结算路的一次提交（一批轮一条 note）。"""
    return _chunk(_delta(tool_calls=[
        _fragment(0, id="n1", name="submit_round_notes",
                  arguments=json.dumps(
                      {"notes": [{"seq": s, "sentence": f"第{s}轮结论", "failures": []}
                                 for s in seqs]}, ensure_ascii=False)),
    ]))


def _split_chunk(args: str):
    """V4 分域路的一次提交（submit_domains 的 JSON 参数）。"""
    return _chunk(_delta(tool_calls=[
        _fragment(0, id="d1", name="submit_domains", arguments=args),
    ]))


def _async_product_fixture(monkeypatch, tmp_path):
    """一次同步维护：产物已就绪（pending_org，已落盘），尚未落地。

    走真实水位路径（`_maybe_organize_batch` 同步结算 ＋ 分域）产出暂存物，
    故下游 promote 面对的是真实形状的产物。两轮各写一个不同文件 → 同轮共现
    分成两簇，代码判"分"，分域才会真的发出。
    """
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    monkeypatch.setenv("WOVRA_ROUND_NOTE", "1")
    task = Task.create(goal="g")
    task.rounds = [
        _mk_file_round(1, "看下 index.html 演示页", ["index.html"]),
        _mk_file_round(2, "改下 app.js 脚本", ["app.js"]),
    ]
    for r in task.rounds:
        r["end_state"] = "completed"
        r["org_state"] = ""
    agent = Agent(
        llm=_StubLLM([_note_chunk([1, 2])],
                     split_responses=[[_split_chunk(json.dumps({
                         "thoughts": [],
                         "domains": [{"name": "web 演示", "description": "…",
                                      "paths": ["index.html", "app.js"]}],
                         "split_assessment": {"splittable": True, "reason": "两条线"},
                     }, ensure_ascii=False))]]),
        tools=[], task=task, org_watermark=0, org_grace_rounds=0,
        org_cooldown_rounds=0, async_organization=False,
    )
    agent.last_context_estimate = 5000
    agent._maybe_organize_batch()
    return agent, task


def test_product_never_lands_into_another_instance_running_round(monkeypatch, tmp_path):
    """§50 跨实例补丁（serve 每轮新建 agent）：轮边界纪律按**盘上**判。

    维护线程（旧实例）看不见下一轮（新实例）——它的 `current_round` 恒为
    None。若此时照旧 promote，运行中的那一轮下一次落盘（工具卡）会 rebase
    合并产物，`latest_domains` 从空变非空 → 装配在**轮中间**从全量切到视图
    路径：前缀断裂、前后步上下文不一致。故盘上有开放轮 → 不落 live，
    留痕说明推迟，等轮闭合的边界再生效。

    同时钉住"空闲直接做"（2026-09-14 用户口径）：判定不白等——维护线程
    当场把已闭合轮的归属判好、记进预备区（`pending_view`），边界只做生效。
    """
    agent, task = _async_product_fixture(monkeypatch, tmp_path)
    assert task.rounds[0]["pending_org"]["domains"]      # 产物暂存、已落盘

    # 另一个实例在跑下一轮（serve）
    other = Task.load(task.id)
    runner = Agent(llm=_StubLLM(), tools=[], task=other)
    runner._open_or_reuse_round("接着聊")
    runner._persist_rounds()
    assert other.rounds[-1]["end_state"] == "open"

    # 维护线程跑完的结算时刻：盘上有开放轮 → **上下文替换**不落 live（注册表/子
    # agent 由 A 步提前落，2026-09-15——它不碰任何开放轮的装配字节），归属判定已预备
    agent._settle_after_maintenance()
    assert [str(e["id"]) for e in task.registry] == ["Main", "A"]
    assert any("归属预判" in str(e.get("detail")) for e in task.history)
    fresh = Task.load(task.id)
    assert not any(r.get("domains") for r in fresh.rounds)
    assert fresh.rounds[0].get("pending_org")            # 上下文替换仍在暂存区
    # A 步（2026-09-15 用户裁定"能提前的都提前"）：归属**立刻生效**（装配不读
    # active_view）；仍在暂存区的是 `domains` 那笔上下文替换
    assert fresh.rounds[0]["active_view"] == "web 演示"
    assert "pending_view" not in fresh.rounds[0]

    # 运行中的轮中途落盘：产物/预备值不得影响它的装配路径
    runner._persist_rounds()
    assert not any(r.get("domains") for r in runner.rounds)
    assert not views_module.latest_domains(runner.rounds), "运行中的轮不许看见域树"

    # 轮闭合 → 边界生效：预备值落地 + 域树落地（注册表已在 A 步提前长好）
    runner.close_round()
    fresh = Task.load(task.id)
    assert [str(e["id"]) for e in fresh.registry] == ["Main", "A"]
    assert fresh.rounds[0]["domains"]
    assert fresh.rounds[0]["active_view"] == "web 演示"   # 预备归属生效
    assert "pending_view" not in fresh.rounds[0]
    assert "pending_org" not in fresh.rounds[0]


def test_history_survives_cross_instance_save(monkeypatch):
    """serve 跨实例：维护线程写的 history 不许被轮的保存覆盖（2026-09-15 修）。

    serve 每轮新建 agent：维护跑在上一轮实例的后台线程，两边都写**整份**
    `task.json`。`_rebase_if_stale` 原先只并集合并 rounds/registry，`history`
    是"后写覆盖先写"——维护线程写的"结束/超时/失败"会被正在跑的轮的下一次保存
    静默抹掉（实测会话 20260914-181519-0d3875：只有"启动"活着，split 的
    结束/失败全没了，用户问"为什么没有留痕"）。
    """
    task = Task.create(goal="g")
    task.rounds = [_round(1, "第一轮", "答案")]
    task.save()

    # B：轮实例（已加载；它手上那份**没有**下面这条维护记录）
    other = Task.load(task.id)
    round_agent = Agent(llm=_StubLLM(), tools=[], task=other)

    # A：维护线程记录"结束"并落盘
    task.record("maintenance", "结束：org=True split=False（超时返回，挂起阶段随守护线程终结）")
    task.save()

    # B 之后照常保存（它不知道自己错过了什么）
    round_agent._persist_rounds()

    fresh = Task.load(task.id)
    assert any("结束：org=True" in str(e.get("detail")) for e in (fresh.history or [])), \
        "维护线程写的记录被轮的保存覆盖了（history 没并集合并）"


def test_rebase_fills_missing_keys_but_keeps_deliberate_clears(monkeypatch):
    """并集合并的两面（2026-09-24，外部评审查出后收窄判据）。

    正面（**必须继续成立**）：我这边**压根没有**那个键 → 用盘上的补上。维护产物
    （`pending_org`、`note_state`）就是这样活下来的。

    反面（**原先做不到**）：我这边**故意置空**某个键（删除语义）→ 不许用盘上旧值
    填回来。原判据把 `r.get(key) in (None, "", [], {})` 也算"我这边空"，于是字段级
    删除**永远不可能生效**。提出人做了代码普查 + 真实 task.json 抽检证明那半个条件
    纯冗余（维护产物写入点全是非空字面量、删字段走 `pop`），故收窄成 `key not in r`。
    """
    task = Task.create(goal="g")
    task.rounds = [_round(1, "第一轮", "答案")]
    task.save()

    # B：轮实例**先**加载（它手上那份没有下面的维护产物）
    other = Task.load(task.id)
    round_agent = Agent(llm=_StubLLM(), tools=[], task=other)
    assert "pending_org" not in round_agent.rounds[0]

    # A：维护线程往这一轮上写产物（非空字典，键存在）并落盘
    task.rounds[0]["pending_org"] = {"domains": ["维护域"]}
    task.rounds[0]["note_state"] = "done"
    task.save()

    # B **故意删掉** `note_state`（先让它有，再置空 = 删除语义）
    round_agent.rounds[0]["note_state"] = ""
    round_agent._persist_rounds()

    fresh = Task.load(task.id)
    # 正面：缺失的键被盘上补上（维护产物活着）
    assert fresh.rounds[0].get("pending_org") == {"domains": ["维护域"]}, \
        "缺失的键没被并集填上——维护产物丢了"
    # 反面：故意置空的**不许**被填回
    assert fresh.rounds[0].get("note_state") == "", \
        f"故意清空的字段被盘上旧值复活了：{fresh.rounds[0].get('note_state')!r}"
