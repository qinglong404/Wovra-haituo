"""运行限制护栏（2026-09-23）：单段的 wall-clock 与输入预算。

外部评审（`docs/agent-architecture-review-20260923.md` §1）指出运行循环缺 wall-clock
超时与成本上限。两者都**按段**算，与步数预算同款——续跑是人重新拍板，不是机器自己续。
超了抛错、**轮保持开放**（与步数用尽同款，不是把轮关掉）。

时长给了默认值（与模型单价无关）；token 预算默认关（依赖单价，差 50 倍）。
"""

import time

import pytest

from ._helpers import _agent_with


def _agent(monkeypatch, **env):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    agent = _agent_with([])
    agent.current_round = {"seq": 1}
    return agent


def test_wall_clock_limit_stops_the_segment(monkeypatch):
    """跑过时长上限就停，且说明轮仍开放（可续跑）。"""
    agent = _agent(monkeypatch, WOVRA_TURN_TIMEOUT="10")

    with pytest.raises(RuntimeError) as exc:
        agent._check_run_limits(time.monotonic() - 11, 0)

    assert "WOVRA_TURN_TIMEOUT" in str(exc.value)
    assert "轮保持开放" in str(exc.value)


def test_wall_clock_within_limit_passes(monkeypatch):
    """没超就放行。"""
    agent = _agent(monkeypatch, WOVRA_TURN_TIMEOUT="3600")

    agent._check_run_limits(time.monotonic(), 0)      # 不抛


def test_token_budget_stops_the_segment(monkeypatch):
    """输入累计到预算就停。"""
    agent = _agent(monkeypatch, WOVRA_TURN_TOKEN_BUDGET="1000")

    with pytest.raises(RuntimeError) as exc:
        agent._check_run_limits(time.monotonic(), 1000)

    assert "WOVRA_TURN_TOKEN_BUDGET" in str(exc.value)
    assert "轮保持开放" in str(exc.value)


def test_token_budget_is_off_by_default(monkeypatch):
    """token 预算默认关（依赖模型单价）：烧再多也不拦。"""
    monkeypatch.delenv("WOVRA_TURN_TOKEN_BUDGET", raising=False)
    agent = _agent(monkeypatch)

    agent._check_run_limits(time.monotonic(), 10 ** 9)   # 不抛


def test_both_knobs_zero_turn_them_off(monkeypatch):
    """两个旋钮都设 0 = 全关。"""
    agent = _agent(monkeypatch, WOVRA_TURN_TIMEOUT="0",
                   WOVRA_TURN_TOKEN_BUDGET="0")

    agent._check_run_limits(time.monotonic() - 10 ** 6, 10 ** 9)   # 不抛


def test_defaults(monkeypatch):
    """时长有默认值（与单价无关），token 预算没有（依赖单价）。"""
    from wovra.agent import support

    monkeypatch.delenv("WOVRA_TURN_TIMEOUT", raising=False)
    monkeypatch.delenv("WOVRA_TURN_TOKEN_BUDGET", raising=False)

    assert support.turn_timeout() == 7200
    assert support.turn_token_budget() == 0
