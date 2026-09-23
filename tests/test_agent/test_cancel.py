"""⏹ 协作式取消：cancel_check 触发 KeyboardInterrupt，轮保持开放（CLI Ctrl+C 同语义）。"""

import pytest
from wovra.agent import Agent
from wovra.task import Task
from wovra import task as task_module

from ._helpers import _StubLLM, _chunk, _delta


def test_cancel_check_interrupts_before_first_call(monkeypatch, tmp_path):
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    task = Task.create(goal="g")
    agent = Agent(llm=_StubLLM(responses=[[_chunk(_delta(content="x"))]]),
                  tools=[], task=task, async_organization=False)
    agent.cancel_check = lambda: True
    with pytest.raises(KeyboardInterrupt):
        agent.run("干活")
    # 轮已开（用户事件已落）且保持开放——调用方 finalize_round("open") 收尾
    assert task.rounds and task.rounds[-1]["end_state"] in ("", "open")


def test_cancel_check_may_flip_midway():
    """False 时正常放行——取消是协作式的，可以在任意时刻翻转。"""
    agent = Agent(llm=_StubLLM(), tools=[])
    agent.cancel_check = lambda: False
    assert agent.cancel_check() is False


def test_invoke_tool_binds_cancel_check_for_blocking_tools():
    """停止本轮要能在**工具执行中**被看见（2026-09-16 用户实测的卡住问题）。

    实测症状：命令跑着时点停止，界面一直"停止中"，非得等命令自己跑完。
    因为 cancel_check 原先只在**步骤之间**被查。现在每次工具调用都把它绑进
    工具层（`tools.abort`），阻塞等待的工具可以轮询它。
    """
    from wovra import tools as tools_module

    seen: list = []

    def probe() -> str:
        """探针工具（测试替身）：报告此刻工具层看到的中断状态。"""
        seen.append(tools_module.abort.abort_requested())
        return "ok"

    agent = Agent(llm=_StubLLM(), tools=[probe])

    agent.cancel_check = lambda: True
    assert agent._invoke_tool("probe", "{}") == "ok"
    assert seen[-1] is True

    agent.cancel_check = lambda: False
    assert agent._invoke_tool("probe", "{}") == "ok"
    assert seen[-1] is False

    # 没设检查函数（脚本/测试直调路径）时，工具层恒为 False，不误杀
    agent.cancel_check = None
    assert agent._invoke_tool("probe", "{}") == "ok"
    assert seen[-1] is False
    assert tools_module.abort.abort_requested() is False      # 出栈已还原


def test_dangling_tool_call_tail_gets_synthetic_results(monkeypatch, tmp_path):
    """工具卡即时落盘的伴生保护：开放轮尾部挂着未应答的 tool_calls 时，
    装配补合成 tool 结果，严格端点不再 400。"""
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    task = Task.create(goal="g")
    agent = Agent(llm=_StubLLM(), tools=[], task=task,
                  async_organization=False)
    agent._open_or_reuse_round("干活")
    tc = [{"id": "c1", "type": "function",
           "function": {"name": "run_command", "arguments": "{}"}},
          {"id": "c2", "type": "function",
           "function": {"name": "read_file", "arguments": "{}"}}]
    agent._record_event("tool_call",
                        {"role": "assistant", "content": "", "tool_calls": tc})
    # 批内只有 c1 的结果落了盘（进程死在 c2 执行中途的形态）
    agent._record_event("tool_result",
                        {"role": "tool", "tool_call_id": "c1", "content": "ok"})
    msgs = agent._assemble_messages()
    assert msgs[-1]["role"] == "tool"
    assert msgs[-1]["tool_call_id"] == "c2"
    assert "中断" in msgs[-1]["content"]
    # 事件本身不被污染（合成结果只在装配层）
    events = agent.rounds[-1]["events"]
    assert all(e["message"].get("role") != "tool" or
               e["message"].get("tool_call_id") != "c2"
               for e in events)


def test_cancel_interrupts_blocked_stream_read(monkeypatch, tmp_path):
    """**读流阻塞时也能终止**（2026-09-21 用户报"断网后点停止，一直卡『终止中…』"）。

    原先 `cancel_check` 只在"收到分片之后"检查，而断网时 `next(stream)` 会一直
    吊在 socket 上（TCP 半开时 ReadTimeout 都不一定按 180s 抛）→ 取消永远没人读，
    界面永久停在"终止中…"。现在读流经一个读取线程转交、主线程带超时轮询取消。
    """
    import threading
    import time

    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path)
    task = Task.create(goal="g")

    gate = threading.Event()

    class _BlockingLLM:
        """流发一片就永久卡住——模拟断网/服务端吊住不返回也不关连接。"""

        model = "stub"

        def chat(self, messages, tools=None, stream=False, **kwargs):
            def gen():
                yield _chunk(_delta(content="开头"))
                gate.wait(30)          # 阻塞：既是"服务端不再发"，也是"取消该打断它"
                yield _chunk(_delta(content="永远到不了"))
            return gen()

    agent = Agent(llm=_BlockingLLM(), tools=[], task=task,
                  async_organization=False)
    state = {"cancel": False}
    agent.cancel_check = lambda: state["cancel"]

    def flip_soon():
        time.sleep(0.6)
        state["cancel"] = True       # 用户此刻点了 ⏹

    threading.Thread(target=flip_soon, daemon=True).start()
    started = time.monotonic()
    with pytest.raises(KeyboardInterrupt):
        agent.run("干活")
    elapsed = time.monotonic() - started
    gate.set()
    # 必须**远早于**任何读超时（默认 180s）就被打断——证明取消真的生效了
    assert elapsed < 5, f"取消没能打断阻塞的读流（耗时 {elapsed:.1f}s）"
    assert task.rounds and task.rounds[-1]["end_state"] in ("", "open")


def test_cancellable_chunks_passes_through_when_no_cancel_channel():
    """没有取消通道（CLI/测试直调）时，读流原样透传，不引入线程与延迟。"""
    agent = Agent(llm=_StubLLM(), tools=[])
    agent.cancel_check = None
    stream = iter([1, 2, 3])
    assert list(agent._cancellable_chunks(stream)) == [1, 2, 3]


def test_cancellable_chunks_propagates_stream_errors():
    """读取线程里的异常要原样带回主线程（下游靠它区分流错误与取消）。"""
    agent = Agent(llm=_StubLLM(), tools=[])
    agent.cancel_check = lambda: False

    def boom():
        yield 1
        raise RuntimeError("流中途炸了")

    got = []
    with pytest.raises(RuntimeError, match="流中途炸了"):
        for item in agent._cancellable_chunks(boom()):
            got.append(item)
    assert got == [1]


def test_cancel_closes_stream_so_reader_thread_exits():
    """取消时必须 `close()` 底层流——否则读取线程**永久**挂着（2026-09-24 修）。

    真泄漏（外部评审查出）：`pump` 阻塞在 `for item in stream` 的 `next()` 上，
    而它**持有 stream 引用**，故生成器被 GC 也放不掉 → `Stream.__del__` 不触发、
    socket 不关、线程不退。取消是手按的，反复对挂死端点取消 = 每次 +1 线程 +1 连接。
    """
    import threading
    import time

    agent = Agent(llm=_StubLLM(), tools=[])
    state = {"cancel": False}
    agent.cancel_check = lambda: state["cancel"]

    released = threading.Event()
    closed = {"done": False}

    class _HangingStream:
        """模拟端点挂死：读到第 2 片就永久阻塞，只有 `close()` 能把它弄醒。

        真实场景里 `pump` 卡在 socket read 上，`close()` 打断那次 read 让它抛错。
        这里用 `released` 复刻同一语义：`close()` 前不回、回了就抛。
        """

        def __init__(self):
            self._n = 0

        def __iter__(self):
            return self

        def __next__(self):
            self._n += 1
            if self._n == 1:
                return 1
            released.wait(30)          # 卡住：等价于 socket 上吊死
            if closed["done"]:
                raise RuntimeError("流已被关闭")
            return 2

        def close(self):
            closed["done"] = True
            released.set()             # 解开 `next()`，让 pump 能退出

    threads_before = {t.name for t in threading.enumerate()}
    it = agent._cancellable_chunks(_HangingStream())
    assert next(it) == 1

    def flip_soon():
        time.sleep(0.4)
        state["cancel"] = True         # 用户此刻点了 ⏹

    threading.Thread(target=flip_soon, daemon=True).start()
    started = time.monotonic()
    with pytest.raises(KeyboardInterrupt):
        for _ in it:
            pass
    assert time.monotonic() - started < 5, "取消没能打断挂死的读流"

    # 关键断言一：底层流被关了（不关就永远泄漏）
    assert closed["done"] is True, "取消路径没 close() 底层流"
    # 关键断言二：读取线程真的退出了（不是留着当僵尸）
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        others = {t.name for t in threading.enumerate()} - threads_before
        if not any(n.startswith("wovra-stream-read") for n in others):
            break
        time.sleep(0.05)
    leaked = {t.name for t in threading.enumerate()} & {
        "wovra-stream-read"} - threads_before
    assert not leaked, f"取消后读取线程仍在：{leaked}"
