"""Agent 运行时测试（自 test_agent.py 拆分，2026-09-11）。

本模块：test_streaming。"""

import json
import pytest
from wovra.agent import Agent
from wovra.tools import read_file
from wovra.task import Task

# 共享夹具/工具（_helpers.py 是原文件的公共头部）
from ._helpers import *  # noqa: F401,F403

def test_streaming_accumulates_fragmented_tool_call():
    """同一工具调用的参数 JSON 分两个分片到达，必须聚合后执行。"""

    def echo(text: str):
        """原样返回。"""
        return text

    responses = [
        # 第一次调用：工具调用分两片到达
        [
            _chunk(_delta(tool_calls=[_fragment(0, id="c1", name="echo", arguments='{"text"')])),
            _chunk(_delta(tool_calls=[_fragment(0, arguments=':"你好"}')])),
        ],
        # 第二次调用：拿到工具结果后给出最终回答
        [_chunk(_delta(content="完成"))],
    ]
    agent = _agent_with([echo], responses)

    answer = agent.run("开始")

    assert answer == "完成"
    # 回传给模型的工具结果正是聚合后的参数执行所得
    tool_msg = next(m for m in agent.messages if m["role"] == "tool")
    assert tool_msg["content"] == "你好"


def test_streaming_forwards_thinking_and_answer_deltas():
    thinking_seen, answer_seen = [], []

    responses = [[
        _chunk(_delta(reasoning="先想一下")),
        _chunk(_delta(content="最终")),
        _chunk(_delta(content="回答")),
        _chunk(usage=_usage(10, 20, 30, reasoning=8)),
    ]]
    agent = _agent_with([], responses)

    answer = agent.run(
        "问", on_thinking=thinking_seen.append, on_answer_delta=answer_seen.append
    )

    assert answer == "最终回答"
    assert thinking_seen == ["先想一下"]
    assert answer_seen == ["最终", "回答"]
    # 用量跨分块聚合，思考 token 单独记录；提示词分类各字段齐备
    assert agent.last_stats["prompt_tokens"] == 10
    assert agent.last_stats["completion_tokens"] == 20
    assert agent.last_stats["reasoning_tokens"] == 8
    assert agent.last_stats["total_tokens"] == 30
    assert set(agent.last_stats["prompt_breakdown"]) == {
        "system", "context", "tools", "user", "assistant", "tool",
    }


def test_run_always_uses_streaming():
    """run() 统一走流式——这是成本核算和实时展示的前提。"""
    responses = [[_chunk(_delta(content="hi"))]]
    agent = _agent_with([], responses)
    agent.run("问")
    assert agent.llm.calls[0]["stream"] is True


def test_empty_stream_retries_then_keeps_round_open():
    """流被端点掐断（只有思考，正文与 usage 均未到）→ 空串不是最终回答。

    自动重试至多 2 次；仍空则 raise 且轮保持开放（end_state 缺省，\\c 可续）。
    """
    responses = [
        [_chunk(_delta(reasoning="想了一半")), _chunk(_delta())],
        [_chunk(_delta(reasoning="又想了一半"))],
        [_chunk(_delta(reasoning="还是空"))],
    ]
    agent = _agent_with([], responses)
    with pytest.raises(RuntimeError, match="保持开放"):
        agent.run("第一轮")
    assert len(agent.llm.calls) == 3  # 空响应自动重试了两次
    # 轮未闭合：没有 final_answer 事件，end_state 保持 open（\c 可续）
    assert not any(e["type"] == "final_answer" for e in agent.rounds[-1]["events"])
    assert agent.rounds[-1].get("end_state") == "open"
    # 中断通知记为持久轮事件，且每轮只记一次（重试/续跑时模型都知道失败过）
    notes = [e for e in agent.rounds[-1]["events"] if e["type"] == "runtime_note"]
    assert len(notes) == 1
    assert "异常终止" in notes[0]["message"]["content"]


def test_resume_after_empty_stream_sees_interruption_note():
    """重试耗尽 → \\c 续跑：中断通知在轮事件里，续跑调用的输入带 steering，
    模型不再盲目从头重想 13 分钟。"""
    responses = [
        [_chunk(_delta(reasoning="想了一半"))],
        [_chunk(_delta(reasoning="又想了一半"))],
        [_chunk(_delta(reasoning="还是空"))],
    ]
    agent = _agent_with([], responses)
    with pytest.raises(RuntimeError, match="保持开放"):
        agent.run("第一轮")
    agent.llm.responses = [[_chunk(_delta(content="续上了"))]]
    assert agent.resume() == "续上了"
    last_messages = agent.llm.calls[-1]["messages"]
    assert any(
        "runtime-reminder" in str(m.get("content"))
        and "压缩思考" in str(m.get("content"))
        for m in last_messages
    )


def test_empty_stream_retry_recovers_and_closes_round():
    """第一次空响应重试后拿到正文 → 正常闭合轮次。"""
    responses = [
        [_chunk(_delta(reasoning="断了"))],
        [_chunk(_delta(content="好了"))],
    ]
    agent = _agent_with([], responses)
    assert agent.run("问") == "好了"
    assert agent.rounds[-1]["end_state"] == "completed"


def test_empty_stream_with_length_finish_raises_without_retry():
    """finish_reason=length（输出上限）：重试必再撞上限，不重试直接上报。"""
    responses = [[_chunk(_delta(reasoning="想多了"), finish_reason="length")]]
    agent = _agent_with([], responses)
    with pytest.raises(RuntimeError, match="length"):
        agent.run("第一轮")
    assert len(agent.llm.calls) == 1


def test_midstream_api_error_retries_then_keeps_round_open():
    """服务端流中途报错（APIError 非 RuntimeError 家族）→ 转 LLMStreamError
    并入空响应护栏：重试至多 2 次，仍错则 raise 且轮保持开放，进程不崩。"""
    agent = _agent_with([], [_boom_stream(), _boom_stream(), _boom_stream()])
    with pytest.raises(RuntimeError, match="保持开放"):
        agent.run("第一轮")
    assert len(agent.llm.calls) == 3
    assert not any(e["type"] == "final_answer" for e in agent.rounds[-1]["events"])
    assert agent.rounds[-1].get("end_state") == "open"


def test_midstream_api_error_retry_recovers():
    """第一次流中途报错、重试拿到正文 → 正常闭合轮次。"""
    responses = [_boom_stream(), [_chunk(_delta(content="恢复"))]]
    agent = _agent_with([], responses)
    assert agent.run("问") == "恢复"
    assert agent.rounds[-1]["end_state"] == "completed"


@pytest.mark.parametrize("text", [
    "502 Bad Gateway",
    "503 Service Unavailable",
    "504 Gateway Timeout",
    "Request timeout",
    "Read timed out",
    "HTTPConnectionPool: Read timed out. (read timeout=180)",
    "Connection reset by peer",
    "Connection aborted",
    "overloaded_error",
    "upstream connect error",
    "The server had an error while processing your request",
    # 限流那组照旧要能重试（原有 8 个关键词）
    "System protection triggered by request burst",
    "rate limit exceeded",
    "429 Too Many Requests",
])
def test_transient_errors_are_retryable(text):
    """**瞬时故障必须可重试**（2026-09-24 修，外部评审查出）。

    原先重试只认 8 个**限流**关键词，而最常见的瞬时故障全都不匹配——实测
    `502`/`503`/`504`/超时/连接重置一律判"不可重试"、**直接上抛**。后果是
    "跑了几小时的轮凭一次网关抖动白干"，而这恰恰最不该发生：重试一次几乎总能过。
    """
    from wovra.agent.core import _is_retryable_error

    assert _is_retryable_error(Exception(text)), f"{text} 应该可重试"


@pytest.mark.parametrize("text", [
    "400 invalid_request_error: bad param",
    "401 Unauthorized",
    "invalid api key",
    "model does not exist",
    "unsupported model",
    "context length exceeded",
    "max_tokens must be positive",
    "your request timeout setting is invalid",   # 带 timeout 但是**参数错**
])
def test_permanent_errors_are_not_retried(text):
    """参数/鉴权类错误**不该重试**（重试必再撞，只让用户多等几十秒）。

    特别注意最后一条：它文案里有 `timeout`，会被瞬时表误命中——故永久表里必须
    有 `invalid` 这类**参数错**的通用措辞先把它挡掉。
    """
    from wovra.agent.core import _is_retryable_error

    assert not _is_retryable_error(Exception(text)), f"{text} 不该重试"


def test_keyboard_interrupt_is_never_retried():
    """用户按了停止就该停——重试等于无视他的操作。"""
    from wovra.agent.core import _is_retryable_error

    assert not _is_retryable_error(KeyboardInterrupt())


class _STREAM_BOOM(Exception):
    """本地异常类型：`_stream_call` 的重试判据只看 `str(error)`，故类型无关。"""


def test_gateway_error_retries_at_connect_time(monkeypatch):
    """端到端：**建连期**抛 502 → 退避重试、拿到正文、轮正常闭合。

    这条走**真路径**（`_stream_call` 的退避重试循环），不是只测判据函数——判据
    对了但没接上去等于没修。

    注意它测的是**建连期**（`_stream_request` 抛）：那种失败无副作用，可以安全
    重发。流**中途**的错误走另一条路（转 `LLMStreamError` 进空响应护栏，见
    `test_midstream_api_error_retries_then_keeps_round_open`）——两条路别混。
    """
    monkeypatch.setattr("time.sleep", lambda *_: None)   # 别真等 15/30/60 秒

    calls: list = []

    def _client_boom(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise _STREAM_BOOM("502 Bad Gateway")     # 第一次建连就失败
        return iter([_chunk(_delta(content="重试后成功"))])

    agent = _agent_with([], [[_chunk(_delta(content="不该到"))]])
    monkeypatch.setattr(agent, "_stream_request", _client_boom)
    assert agent.run("问") == "重试后成功"
    assert agent.rounds[-1]["end_state"] == "completed"
    assert len(calls) >= 2, f"应该重试过：{calls}"


def test_permanent_error_does_not_waste_a_retry(monkeypatch):
    """端到端：参数错**一次都不重试**（立即上抛，不让用户白等退避）。"""
    sleeps: list = []
    monkeypatch.setattr("time.sleep", lambda n: sleeps.append(n))

    calls: list = []

    def _client_400(*a, **k):
        calls.append(1)
        raise _STREAM_BOOM("400 invalid_request_error: bad param")

    agent = _agent_with([], [[_chunk(_delta(content="不该到"))]])
    monkeypatch.setattr(agent, "_stream_request", _client_400)
    with pytest.raises(_STREAM_BOOM, match="invalid_request_error"):
        agent.run("问")
    assert sleeps == [], f"参数错不该退避等待：{sleeps}"
    assert len(calls) == 1, f"参数错不该重试：{calls}"


def test_readonly_batch_runs_in_order(monkeypatch, tmp_path):
    """纯只读批次并发执行，结果仍按调用顺序记录（顺序是正确性契约）。"""
    from wovra import tools as tools_module

    monkeypatch.setattr(tools_module.safety, "PROJECT_ROOT", tmp_path)
    for name, text in (("a.txt", "内容A"), ("b.txt", "内容B"), ("c.txt", "内容C")):
        (tmp_path / name).write_text(text, encoding="utf-8")
    calls = [
        _fragment(i, id=f"c{i}", name="read_file",
                  arguments=json.dumps({"path": f"{name}.txt"}))
        for i, name in enumerate("abc")
    ]
    responses = [
        [_chunk(_delta(tool_calls=calls)), _chunk(usage=_usage(10, 5, 15))],
        [_chunk(_delta(content="ok"))],
    ]
    from wovra.tools import read_file

    # baseline：不触发整理调用，stub 响应序列刚好够用
    task = Task.create(goal="g")
    agent = Agent(llm=_StubLLM(responses), tools=[read_file], task=task,
                  context_mode="baseline")

    agent.run("读三个文件")

    results = [e["detail"] for e in task.history if e["kind"] == "tool_result"]
    assert len(results) == 3
    assert "内容A" in results[0] and "内容B" in results[1] and "内容C" in results[2]


def test_thinking_head_single_line():
    """思考单行化：折叠空白取尾部，单行展示。"""
    from wovra import ui

    long = "思路" * 200
    head = ui.thinking_head(long)
    assert head.startswith("…") and len(head) <= 102
    assert ui.thinking_line("x").startswith("💭")


def test_stream_call_retries_without_image_when_server_rejects_it():
    """图片被服务端拒（400）→ **去掉图片重发一次**，不把整轮卡死。

    2026-09-15 用户报障（会话 20260915-155432-b13727）：一张 1440×9000 的图被
    注入装配尾部后，服务端每次都 400（"unsupported image"，文案误导——图是
    合法 PNG，真实原因是每边超过 8192px），于是**这一轮之后的每一次请求都失败，
   续跑也没用**。装配层已按尺寸拦（`eyes.load_image_part`），这里是兜底。
    """
    from wovra.task import Task

    class _ImageRejectLLM:
        model = "stub"

        def __init__(self):
            self.calls: list[list[dict]] = []

        def chat(self, messages, tools=None, stream=True, **kwargs):
            self.calls.append(messages)
            if any(
                isinstance(m.get("content"), list)
                and any(isinstance(p, dict) and p.get("type") == "image_url"
                        for p in m["content"])
                for m in messages
            ):
                raise RuntimeError(
                    "Error code: 400 - {'error': {'message': "
                    "'You have uploaded an unsupported image. Please make sure your "
                    "image is valid', 'type': 'invalid_request_error'}}"
                )
            return iter([_chunk(_delta(content="好"))])

    task = Task.create(goal="g")
    llm = _ImageRejectLLM()
    agent = Agent(llm=llm, tools=[], task=task)
    messages = [
        {"role": "user", "content": "看图"},
        {"role": "user", "content": [
            {"type": "text", "text": "图在本消息之后"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
        ]},
    ]

    content, _tcs, _usage = agent._stream_call(messages)

    assert content == "好"
    assert len(llm.calls) == 2                       # 第一次带图被拒 → 第二次去图
    assert any(isinstance(p, dict) and p.get("type") == "image_url"
               for p in llm.calls[0][1]["content"])   # 第一次确实带了图
    assert not any(isinstance(p, dict) and p.get("type") == "image_url"
                   for m in llm.calls[1] if isinstance(m.get("content"), list)
                   for p in m["content"])             # 重发时图已去掉
    assert all(m is not None for m in agent.messages)  # 原 messages 未被就地改写
    assert any(isinstance(p, dict) and p.get("type") == "image_url"
               for p in messages[1]["content"])       # 原列表里的图还在
    skipped = [e for e in task.history if e.get("kind") == "image_skipped"]
    assert skipped and "unsupported image" in skipped[-1]["detail"]


def test_stream_call_does_not_swallow_real_errors_as_image_problems():
    """非图片类 400/异常不许被当成"图片问题"吞掉（否则真 bug 被静默降级）。"""

    class _BoomLLM:
        model = "stub"

        def chat(self, messages, tools=None, stream=True, **kwargs):
            raise RuntimeError("Error code: 400 - invalid_request_error: unknown field")

    agent = Agent(llm=_BoomLLM(), tools=[])
    try:
        agent._stream_call([{"role": "user", "content": "hi"}])
        raise AssertionError("非图片错误必须原样抛出")
    except RuntimeError as error:
        assert "invalid_request_error" in str(error)


def test_nonzero_usage_wins_over_an_empty_shell():
    """中间分片带**零值 usage** 时，不能被它覆盖掉真值（2026-09-24 修）。

    现场：兼容网关可能每片都带 `usage={prompt_tokens:0,...}`（早期为 0），而真值
    通常在末片。旧判据是"chunk 有没有 usage 对象"，于是真值被空壳覆盖 → 净结果
    全零 → 账本行 `prompt=0 cached=0`，用户看到"这轮不花钱"。
    """
    agent = _agent_with([], [[
        _chunk(_delta(content="答"), usage=_usage(0, 0, 0)),
        _chunk(_delta(content="案"), usage=_usage(120, 30, 150)),
        _chunk(_delta(content="")) if False else _chunk(_delta(content="！")),
    ]])
    agent.task = Task.create(goal="g")

    content, _ordered, usage = agent._stream_call([{"role": "user", "content": "hi"}])

    assert content == "答案！"
    assert usage is not None and usage.prompt_tokens == 120    # 非零那个胜出
    rows = [str(h.get("detail")) for h in agent.task.history if h.get("kind") == "llm_call"]
    assert rows and "prompt=120" in rows[-1]                   # 账本没被写成 0


def test_all_zero_usage_still_recorded():
    """全程只有空壳也留一份（字段齐全，账记 0 是**有据的** 0，不是缺失）。"""
    agent = _agent_with([], [[_chunk(_delta(content="x"), usage=_usage(0, 0, 0))]])
    agent.task = Task.create(goal="g")

    _content, _ordered, usage = agent._stream_call([{"role": "user", "content": "hi"}])

    assert usage is not None
    rows = [str(h.get("detail")) for h in agent.task.history if h.get("kind") == "llm_call"]
    assert rows and "prompt=0" in rows[-1]


def test_mid_stream_cut_still_accounts_the_usage():
    """流**中途**被掐断时，已收到的 usage 也要落账（2026-09-24 修）。

    聚合收尾原先是循环之后的一段过程代码，中途抛异常会整段跳过——已生成的 token
    在账本上完全隐身，而"失败尝试的成本不能隐身"是本项目写明的口径。
    """
    agent = _agent_with([], [])
    agent.task = Task.create(goal="g")

    # 直接打桩分片迭代器：给一片带 usage 的分片，然后抛错（模拟端点 internal error）
    def _chunks(_stream):
        yield _chunk(_delta(content="答"), usage=_usage(200, 50, 250))
        raise RuntimeError("流被端点掐断")

    # 签名必须与真实 `_stream_request` 一致（`*, purpose` 是关键字参数）——
    # 用 `lambda messages, tools` 会抛 TypeError，而它发生在聚合循环**之外**，
    # 于是断言看到"没落账"却以为是 bug（2026-09-24 踩过）。
    agent._stream_request = lambda *a, **k: iter([])              # noqa: ARG005
    agent._cancellable_chunks = _chunks

    with pytest.raises(RuntimeError, match="掐断"):
        agent._stream_call([{"role": "user", "content": "hi"}])

    rows = [str(h.get("detail")) for h in agent.task.history if h.get("kind") == "llm_call"]
    assert rows, "中途掐断时 usage 不该丢账"
    assert "prompt=200" in rows[-1]


def test_concurrent_readonly_batch_keeps_audit_trail(monkeypatch, tmp_path):
    """并发只读批次里的审计**不能丢**（2026-09-24 修，外部评审查出）。

    审计记录器是 thread-local：`Agent` 构造线程绑过它，而只读批次跑在
    `ThreadPoolExecutor` 的 worker 上——worker 从没被绑过，于是工具里的
    `safety._audit(...)` **静默 return**（不抛、不留痕）。实测后果：
    `web_fetch` 每次成功都记一条"抓了哪个 URL"，一旦与其他只读工具并发
    就整批丢失，事后审计链无声断掉。

    用 `read_file`（在 `_READ_ONLY_TOOLS` 里）触发并发路径，并从工具内部
    直接调 `_audit` 观察是否落进 task.history。
    """
    from wovra import tools as tools_module

    monkeypatch.setattr(tools_module.safety, "PROJECT_ROOT", tmp_path)
    (tmp_path / "a.txt").write_text("内容A", encoding="utf-8")
    (tmp_path / "b.txt").write_text("内容B", encoding="utf-8")

    def audited_read(path: str):
        """读文件并留一条审计（复刻 web_fetch 的"每次成功都记"）。"""
        tools_module.safety._audit(f"[probe] {path}")
        return (tmp_path / path).read_text(encoding="utf-8")

    # 名字进 _READ_ONLY_TOOLS 才会走并发批次
    audited_read.__name__ = "read_file"

    import json as _json

    calls = [
        _fragment(i, id=f"c{i}", name="read_file",
                  arguments=_json.dumps({"path": f"{n}.txt"}))
        for i, n in enumerate(("a", "b"))
    ]
    responses = [
        [_chunk(_delta(tool_calls=calls)), _chunk(usage=_usage(10, 5, 15))],
        [_chunk(_delta(content="ok"))],
    ]
    task = Task.create(goal="g")
    agent = Agent(llm=_StubLLM(responses), tools=[audited_read], task=task,
                  context_mode="baseline")

    agent.run("并发读两个文件")

    audits = [h for h in task.history if h.get("kind") == "file_change"]
    probes = [h for h in audits if "[probe]" in str(h.get("detail"))]
    assert len(probes) == 2, (
        f"并发批次丢了审计（只收到 {len(probes)}/2 条）——"
        "worker 线程没拿到 thread-local 的 recorder"
    )
