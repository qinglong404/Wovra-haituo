"""Agent 运行时测试（自 test_agent.py 拆分，2026-09-11）。

本模块：test_support。"""

import json
import pytest
from wovra import task as task_module
from wovra.agent import Agent, _schema_of
from wovra.tools import read_file
from wovra.task import Task

# 共享夹具/工具（_helpers.py 是原文件的公共头部）
from ._helpers import *  # noqa: F401,F403

def test_schema_from_type_hints():
    def demo_tool(count: int, label: str = "x"):
        """工具的一句话描述。"""

    schema = _schema_of(demo_tool)
    fn = schema["function"]
    assert fn["name"] == "demo_tool"
    assert fn["description"] == "工具的一句话描述。"
    assert fn["parameters"]["properties"]["count"] == {"type": "integer"}
    assert fn["parameters"]["properties"]["label"] == {"type": "string"}
    # label 有默认值 → 非必填
    assert fn["parameters"]["required"] == ["count"]


def test_schema_without_annotation_falls_back_to_string():
    def loose_tool(anything):
        """无注解参数。"""

    props = _schema_of(loose_tool)["function"]["parameters"]["properties"]
    assert props["anything"] == {"type": "string"}


def test_schema_description_is_only_the_first_paragraph():
    """schema 的 description **只取首段**——参数说明必须写在首段里。

    这是给"改工具签名的人"钉的不变式（2026-09-24，外部评审查出）：`_schema_of`
    只取 `split("\\n\\n")[0]`，写在第二段及以后的说明**模型永远看不到**。
    实测踩过的坑：`write_file` 的 `force` 曾经只在第二段提，于是模型 schema 里
    它是个**没有任何说明的裸 boolean**——防呆拦截触发时模型不知道有这条退路，
    只能换个写法绕开。
    """
    def demo(first: str, second: str = ""):
        """首段说明：这里才是模型能看到的部分。

        后文：second 参数其实很重要，但写在这里等于没写。
        """

    desc = _schema_of(demo)["function"]["description"]
    assert desc == "首段说明：这里才是模型能看到的部分。", desc
    assert "后文" not in desc, f"第二段漏进 description 了：{desc}"
    assert "second 参数" not in desc, desc


def test_write_file_schema_tells_the_model_about_force():
    """`write_file` 的 `force` 必须在**首段**里说明（防呆拦截的退路）。

    没有这句，模型收到拦截时只看到一个裸 boolean，不知道该怎么正确重试。
    """
    from wovra.tools import write_file

    fn = _schema_of(write_file)["function"]
    assert "force" in fn["parameters"]["properties"], fn["parameters"]
    # 非必填（有默认值）——不然每次覆盖都要显式传，等于白加
    assert "force" not in fn["parameters"]["required"], fn["parameters"]["required"]
    assert "force=true" in fn["description"], f"force 没进首段：{fn['description']}"
    # 拦截条件也说清楚（模型要能预判什么时候会被拦）
    assert "缩" in fn["description"], fn["description"]


def test_unknown_tool_returns_error_text():
    agent = _agent_with([])
    agent._execute("call_1", "不存在的工具", "{}")

    last = agent.messages[-1]
    assert last["role"] == "tool"
    assert "未知工具" in last["content"]


def test_invalid_json_arguments_returns_error_text():
    def ok_tool(a: int):
        """参数一个。"""

    agent = _agent_with([ok_tool])
    agent._execute("call_1", "ok_tool", "{不是json")

    assert "合法 JSON" in agent.messages[-1]["content"]


def test_tool_exception_returns_error_text():
    def boom():
        """必然抛错。"""
        raise ValueError("炸了")

    agent = _agent_with([boom])
    agent._execute("call_1", "boom", "{}")

    assert "工具执行出错" in agent.messages[-1]["content"]
    assert "炸了" in agent.messages[-1]["content"]


def test_non_string_result_is_serialized():
    def make_list():
        """返回 list。"""
        return ["a", "b"]

    agent = _agent_with([make_list])
    agent._execute("call_1", "make_list", "{}")

    assert json.loads(agent.messages[-1]["content"]) == ["a", "b"]


def test_schema_unwraps_optional_annotation():
    """Optional[int] 参数在 schema 里应为 integer，而不是退化为 string。"""

    def demo(timeout: int | None = None):
        """带可选整数的工具。"""

    schema = _schema_of(demo)["function"]["parameters"]["properties"]
    assert schema["timeout"] == {"type": "integer"}


def test_tool_args_with_unpaired_surrogates_are_sanitized(monkeypatch, tmp_path):
    """回归（实测 2026-09-05）：模型把 emoji 拆成不成对 \\uD83D 转义时，
    参数清洗保证工具执行与落盘都不崩。"""
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    seen = {}

    def edit_file(**kwargs):
        seen.update(kwargs)
        return "已修改"

    responses = [[_chunk(_delta(content="ok"))]]
    task = Task.create(goal="g")
    agent = Agent(llm=_StubLLM(responses), tools=[edit_file], task=task)
    raw = json.dumps({"path": "a.md", "old_text": "x", "new_text": "y"})
    raw = raw[:-2] + '\ud83d"}'  # 注入不成对代理转义（json.loads 合法、UTF-8 编码非法）

    agent._execute("c1", "edit_file", raw)

    assert "\ud83d" not in str(seen)
    assert "\ufffd" in seen["new_text"]
    task.save()  # 含该工具调用事件的会话照常落盘


def test_default_max_turns_is_200():
    """默认步数上限 200（安全网而非配额；60 时代用户实测两次撞顶）。"""
    task = Task.create(goal="x")
    agent = Agent(llm=_StubLLM(), tools=[], task=task)
    assert agent.max_turns == 200


def test_read_file_blocks_escape_from_project_root():
    with pytest.raises(ValueError, match="路径越界"):
        read_file("../../etc/passwd")


def test_maint_tools_are_the_working_array_itself():
    """缓存复议（2026-09-11）：维护调用的 tools = 与工作调用**完全相同的**数组。

    tools 是请求前缀的一部分，数组一差分叉，整段前缀缓存即失效。实测收窄
    的代价是首跳命中 0.4%（≈0.6 元/批），而收益（防跑偏）不成立——维护调用
    不执行工具，漂移只让这批没产物（已有带诊断重发兜底）。原
    `WOVRA_MAINT_NARROW_TOOLS` 开关已于 2026-09-22 随对照组删除。
    """
    from wovra.agent.support import maint_tools

    schemas = [
        {"type": "function", "function": {"name": "read_file"}},
        {"type": "function", "function": {"name": "write_file"}},
        {"type": "function", "function": {"name": "submit_domains"}},
    ]
    tools = maint_tools(schemas)
    assert [t["function"]["name"] for t in tools] == [
        "read_file", "write_file", "submit_domains"
    ]
    # 是副本而非原列表（调用方改动不污染 _schemas）
    assert tools is not schemas


def test_foreign_tool_calls_recorded(monkeypatch, tmp_path):
    """漂移观测：恒定数组下模型若调用了非出口工具，留痕（无害但可查）。

    这是复议问题"恒定数组是否真引来跑偏"的取数口径。
    """
    from wovra.agent import Agent
    from wovra.task import Task

    ordered = [
        {"name": "write_file", "arguments": "{}"},
        {"name": "submit_domains", "arguments": "{}"},
    ]
    assert Agent._foreign_tool_calls(ordered, "submit_domains") == [
        "write_file"
    ]
    assert Agent._foreign_tool_calls(
        [{"name": "submit_domains"}], "submit_domains"
    ) == []


def test_limit_knobs_honour_the_panel_floor(monkeypatch):
    """限额旋钮要兑现配置面板承诺的下限（2026-09-24，外部评审查出）。

    面板的 `settings.SPECS` 给这些旋钮写了 `lo`，但那只是**面板侧的校验**——直接
    改 `.env`/环境变量能绕过。绕过后不是报错而是**静默改变行为**：实测
    `WOVRA_MAX_TURNS=0` → 主循环 `while 0 < 0` 一步都不跑，用户只看到"没反应"；
    `WOVRA_IMAGE_VIEWS_MAX=0` → 所有看图调用被硬拒。

    处置：低于下限按**默认值**处理（与"值非法"同一处置——`=abc` 本来就是这个
    行为，用户能理解）。
    """
    from wovra.agent import support as S

    # 有正下限的：0 / 负数都退回默认
    for name, fn, default in (
        ("WOVRA_MAX_TURNS", S.max_turns, 200),
        ("WOVRA_IMAGE_VIEWS_MAX", S.image_view_hard, 12),
        ("WOVRA_IMAGE_VIEWS", S.image_view_soft, 6),
        ("WOVRA_FOLD_KEEP_ROUNDS", S.fold_keep_rounds, 50),
        ("WOVRA_STATE_BUDGET", S.state_render_budget, 8000),
        ("WOVRA_CONTEXT_LIMIT", S.context_limit, 1000000),
    ):
        for bad in ("0", "-1", "-999"):
            monkeypatch.setenv(name, bad)
            assert fn() == default, f"{name}={bad} 没退回默认：{fn()}"
        # 合法值照旧生效（别把旋钮做成一堵墙）
        monkeypatch.setenv(name, str(default + 1))
        assert fn() == default + 1, f"{name} 合法值没生效"


def test_zero_means_off_knobs_can_still_be_set_to_zero(monkeypatch):
    """`lo=0` 的旋钮**必须仍能设 0**——它们的语义是"关掉"，不是"非法"。

    这条是上一条的反向保险：给所有限额一律加下限会把这些"0 = 关"的开关做坏
    （`WOVRA_REPEAT_SOFT=0` 表示不提示、`WOVRA_TURN_TIMEOUT=0` 表示不限时、
    `WOVRA_ROUTE_HOPS=0` 表示不许转交——都是有意义的值）。
    """
    from wovra.agent import support as S

    monkeypatch.setenv("WOVRA_REPEAT_SOFT", "0")
    assert S.repeat_soft() == 0
    monkeypatch.setenv("WOVRA_TOOL_FAIL_LIMIT", "0")
    assert S.tool_fail_limit() == 0
    monkeypatch.setenv("WOVRA_TURN_TIMEOUT", "0")
    assert S.turn_timeout() == 0.0
    monkeypatch.setenv("WOVRA_TURN_TOKEN_BUDGET", "0")
    assert S.turn_token_budget() == 0
    monkeypatch.setenv("WOVRA_ROUTE_HOPS", "0")
    assert S.max_route_hops() == 0
    monkeypatch.setenv("WOVRA_ORG_GRACE_ROUNDS", "0")
    assert S.org_grace_rounds() == 0


def test_maintenance_buckets_carry_cached_tokens():
    """维护账本必须记 `cached`（2026-09-24，外部评审查出）。

    原先桶只有 prompt/completion/total，累加分支又提前 return——维护调用在账面
    上**永远"全部未命中"**。而维护恰恰是缓存命中最多的那一路（骑在工作对话的
    前缀上）：实测 split 一次 5000 prompt / 4500 命中，记账按等效输入算成 5000，
    真实是 `500 + 4500/50 = 590`——**夸大 8.5 倍**，`/stats` 的命中率也被拉成 0%。
    """
    from wovra.agent import Agent

    agent = Agent(llm=_StubLLM(), tools=[], task=None)
    for key in ("organization", "split", "note"):
        assert "cached" in agent._maint_usage[key], \
            f"{key} 桶没有 cached 键——维护成本会被算成全额未命中"

    # 累加：命中数要真的进去
    class _U:
        prompt_tokens = 5000
        completion_tokens = 100
        total_tokens = 5100
        completion_tokens_details = None
        prompt_tokens_details = type("D", (), {"cached_tokens": 4500})()

    # 直接调累加分支（它按 purpose 分流到维护账本）
    agent._accumulate_usage(_U(), "split")
    bucket = agent._maint_usage["split"]
    assert bucket["prompt"] == 5000 and bucket["cached"] == 4500, bucket


def test_maintenance_row_reports_the_real_equivalent_input():
    """维护落账行的**等效输入**要反映真实命中（2026-09-24）。

    这条从消费者一侧钉住：行里必须带命中数，否则 `parse_usage_row` 算出
    `cached=0` → 等效输入 = 全额 prompt（夸大 8.5 倍）。
    """
    from wovra import serve
    from wovra.cli.session import maintenance_usage_detail

    detail = maintenance_usage_detail({
        "split": {"prompt": 5000, "cached": 4500, "completion": 100, "total": 5100},
    })
    assert "cached=4,500" in detail, detail
    assert "缓存命中 4,500 tok" in detail, detail
    parsed = serve.parse_usage_row(f"[managed] round=7 {detail}")
    assert parsed is not None, detail
    assert parsed["cached"] == 4500 and parsed["miss"] == 500, parsed
    # 等效输入 = miss + cached/rate；rate 默认 50
    equivalent = parsed["miss"] + parsed["cached"] / 50
    assert abs(equivalent - 590) < 1, equivalent
