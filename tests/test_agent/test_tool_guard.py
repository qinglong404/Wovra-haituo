"""工具调用的两个护栏（2026-09-23）：重复调用提示 ＋ 同工具连续失败提示。

护栏**只提示、不拒绝执行**——重复调用有合法场景（轮询后台任务、重读文件看
变化），硬拒会改工具语义；看图预算那条有硬线，是因为它每次真金白银注入一张图。

计数落在 `current_round` 上随轮持久化（与 `image_views` 同款），`\\c` 续跑
不重置——续跑接的是同一个回合的活。
"""

import json

from ._helpers import _agent_with


def _echo_agent(monkeypatch, **env):
    """一个只带 echo 工具的 agent ＋ 一个开着的轮（计数要落在轮上）。"""
    for key, value in env.items():
        monkeypatch.setenv(key, value)

    def echo(text: str) -> str:
        """回显。"""
        return f"echo:{text}"

    agent = _agent_with([echo])
    agent.current_round = {"seq": 1}
    return agent


def test_repeated_call_gets_a_hint_but_still_runs(monkeypatch):
    """同一调用重复到软线：结果里加提示，但**照常执行**（只提示、不拒绝）。"""
    agent = _echo_agent(monkeypatch, WOVRA_REPEAT_SOFT="3")
    args = json.dumps({"text": "同一句"}, ensure_ascii=False)

    first = agent._invoke_tool("echo", args)
    second = agent._invoke_tool("echo", args)
    third = agent._invoke_tool("echo", args)

    assert "[重复调用]" not in first
    assert "[重复调用]" not in second
    assert "[重复调用]" in third              # 第 3 次到线
    assert third.startswith("echo:同一句")     # 提示是**追加**在结果之后


def test_different_args_are_not_repeats(monkeypatch):
    """参数不同就不是重复（指纹按参数算，不是按工具名）。"""
    agent = _echo_agent(monkeypatch, WOVRA_REPEAT_SOFT="2")

    agent._invoke_tool("echo", json.dumps({"text": "甲"}))
    out = agent._invoke_tool("echo", json.dumps({"text": "乙"}))
    assert "[重复调用]" not in out


def test_key_order_does_not_matter(monkeypatch):
    """键序不同的同一组参数算重复（指纹做 JSON 归一化）。"""
    monkeypatch.setenv("WOVRA_REPEAT_SOFT", "2")

    def two(a: str, b: str) -> str:
        """两个参数。"""
        return f"{a}{b}"

    agent = _agent_with([two])
    agent.current_round = {"seq": 1}

    agent._invoke_tool("two", '{"a": "x", "b": "y"}')
    out = agent._invoke_tool("two", '{"b": "y", "a": "x"}')
    assert "[重复调用]" in out


def test_consecutive_failures_get_a_hint(monkeypatch):
    """同一工具连续失败到线 → 结果里加提示。"""
    monkeypatch.setenv("WOVRA_TOOL_FAIL_LIMIT", "2")

    def boom() -> str:
        """总失败。"""
        raise RuntimeError("炸了")

    agent = _agent_with([boom])
    agent.current_round = {"seq": 1}

    first = agent._invoke_tool("boom", "{}")
    second = agent._invoke_tool("boom", "{}")

    assert "[连续失败]" not in first
    assert "[连续失败]" in second
    assert "工具执行出错" in second             # 原错误信息照旧回传


def test_success_resets_the_failure_streak(monkeypatch):
    """成功一次就把计数清零——判的是**连续**失败，不是累计失败。"""
    monkeypatch.setenv("WOVRA_TOOL_FAIL_LIMIT", "2")
    state = {"fail": True}

    def flaky() -> str:
        """时好时坏。"""
        if state["fail"]:
            raise RuntimeError("炸了")
        return "好了"

    agent = _agent_with([flaky])
    agent.current_round = {"seq": 1}

    agent._invoke_tool("flaky", "{}")          # 失败 1
    state["fail"] = False
    agent._invoke_tool("flaky", "{}")          # 成功 → 清零
    state["fail"] = True
    out = agent._invoke_tool("flaky", "{}")    # 失败 1（不是 2）
    assert "[连续失败]" not in out


def test_error_text_counts_as_a_failure(monkeypatch):
    """工具**返回错误文本**（不抛异常）也算失败——这是真实失败的主路径。

    判据用项目既有的 `status.failed`（error 与 deny 的并集）。只认抛异常的话，
    最常见的失败路径完全不触发提示，而且还会把已积累的计数反向清零。
    """
    monkeypatch.setenv("WOVRA_TOOL_FAIL_LIMIT", "2")

    def missing(path: str) -> str:
        """读不存在的文件。"""
        return f"文件不存在: {path}"

    agent = _agent_with([missing])
    agent.current_round = {"seq": 1}

    first = agent._invoke_tool("missing", '{"path": "/nope"}')
    second = agent._invoke_tool("missing", '{"path": "/nope"}')

    assert "[连续失败]" not in first
    assert "[连续失败]" in second


def test_error_text_does_not_reset_an_exception_streak(monkeypatch):
    """抛异常后接一次"返回错误文本"：仍算连续失败，**不清零**。"""
    monkeypatch.setenv("WOVRA_TOOL_FAIL_LIMIT", "2")
    state = {"raise": True}

    def mixed() -> str:
        """两种失败形态。"""
        if state["raise"]:
            raise RuntimeError("炸了")
        return "文件不存在: /nope"

    agent = _agent_with([mixed])
    agent.current_round = {"seq": 1}

    agent._invoke_tool("mixed", "{}")          # 抛异常 → 失败 1
    state["raise"] = False
    out = agent._invoke_tool("mixed", "{}")    # 错误文本 → 失败 2（到线）
    assert "[连续失败]" in out


def test_repeat_hint_fires_only_once(monkeypatch):
    """重复提示**只在恰好到线那一次**出现（与看图软线同款，不反复烧 token）。"""
    agent = _echo_agent(monkeypatch, WOVRA_REPEAT_SOFT="2")
    args = json.dumps({"text": "同"}, ensure_ascii=False)

    agent._invoke_tool("echo", args)           # 1
    second = agent._invoke_tool("echo", args)  # 2 → 到线，提示
    third = agent._invoke_tool("echo", args)   # 3 → 不再提示
    assert "[重复调用]" in second
    assert "[重复调用]" not in third


def test_knob_zero_turns_the_guard_off(monkeypatch):
    """两个旋钮设 0 = 关：重复再多次、失败再多次都不出提示，也不建计数。"""
    monkeypatch.setenv("WOVRA_REPEAT_SOFT", "0")
    monkeypatch.setenv("WOVRA_TOOL_FAIL_LIMIT", "0")

    def always_missing(path: str) -> str:
        """总失败。"""
        return f"文件不存在: {path}"

    agent = _agent_with([always_missing])
    agent.current_round = {"seq": 1}

    out = ""
    for _ in range(10):
        out = agent._invoke_tool("always_missing", '{"path": "/nope"}')

    assert "[重复调用]" not in out and "[连续失败]" not in out
    assert agent.current_round.get("tool_fails") in (None, {})   # 关了就完全不记
    assert agent.current_round.get("tool_repeats") in (None, {})


def test_no_current_round_means_no_counting(monkeypatch):
    """没有当前轮（脚本/测试直调工具）→ 不计数、不加提示、不抛错。"""
    monkeypatch.setenv("WOVRA_REPEAT_SOFT", "1")

    def echo(text: str) -> str:
        """回显。"""
        return text

    agent = _agent_with([echo])
    agent.current_round = None

    assert agent._invoke_tool("echo", '{"text": "x"}') == "x"


def test_bad_json_counts_as_a_failure(monkeypatch):
    """参数不是合法 JSON 也是一次失败：连着发坏 JSON 会触发连续失败提示。

    但拿不到参数，所以**不算重复**（判不了"同样参数"）——`tool_repeats` 不建。
    """
    monkeypatch.setenv("WOVRA_TOOL_FAIL_LIMIT", "2")
    agent = _echo_agent(monkeypatch, WOVRA_REPEAT_SOFT="2")

    first = agent._invoke_tool("echo", "{不是 JSON")
    second = agent._invoke_tool("echo", "{不是 JSON")

    assert "不是合法 JSON" in first
    assert "[连续失败]" not in first
    assert "[连续失败]" in second
    assert "[重复调用]" not in second
    assert agent.current_round.get("tool_repeats") in (None, {})
