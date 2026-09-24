"""pytest 共享隔离：任何测试默认都把会话数据写进临时目录。

仓库里的 tasks/ 是用户的真实对话记录——此前哪个测试忘了 monkeypatch
TASKS_ROOT，哪次 pytest 就往里面漏一个真实会话（实测发生过：每跑一轮
测试多两个碎片目录）。这里用 autouse 夹具统一重定向，测试**不可能**
再忘记；个别需要自定义路径的测试仍可自行 monkeypatch（后打的补丁
优先生效）。
"""

import pytest

from wovra import task as task_module
from wovra.tools import safety as safety_module


@pytest.fixture(autouse=True)
def _isolate_tasks_root(tmp_path, monkeypatch):
    """把 TASKS_ROOT 重定向到本测试专属的临时目录（函数级，用完即焚）。"""
    monkeypatch.setattr(task_module, "TASKS_ROOT", tmp_path / "tasks")


@pytest.fixture(autouse=True)
def _round_note_off_by_default(monkeypatch):
    """默认关掉"每轮一段话"的同步结算。

    它在**每次轮闭合**多打一次 LLM，而本套测试按脚本化响应驱动（多一次调用会
    吃掉下一个脚本项、并改变成本/步数读数）。该功能由 `tests/test_agent/test_round_note.py`
    与需要真实维护链的用例显式开启；生产默认开（`WOVRA_ROUND_NOTE`）。
    """
    monkeypatch.setenv("WOVRA_ROUND_NOTE", "0")


@pytest.fixture(autouse=True)
def _fake_api_key(monkeypatch):
    """给测试一个假密钥：`LLM()` 缺密钥时**直接抛 RuntimeError**，而不少用例要真构造
    Agent（`Agent(llm=None)` → `LLM()`）——没有它必红，且**红得不是地方**（测的是 A，
    报的是"未配置密钥"）。

    为什么以前没暴露（2026-09-23 修）：`tests/test_providers.py` 有三处**直接写
    `os.environ[...]`**（绕过 monkeypatch、测完不清理），值泄漏到后续测试文件，把这里
    本该暴露的缺失**掩盖**成了"顺序依赖"——受害者单跑必红、全套才绿。修掉泄漏后由本
    夹具统一兜住：**测试环境本就不该真调模型**，缺密钥不是被测行为。

    要测"缺密钥"本身的用例，自己 `monkeypatch.delenv("Wovra_API_KEY")` 即可
    （后打的补丁优先生效；`test_providers.py` 的 `_isolate` 就是这么做的）。
    """
    monkeypatch.setenv("Wovra_API_KEY", "test-key-not-used")
    monkeypatch.setenv("Wovra_BASE_URL", "https://test.invalid/v1")
    monkeypatch.setenv("Wovra_MODEL", "test-model")


@pytest.fixture(autouse=True)
def _isolate_workspace_binding():
    """每测试清掉**线程绑定的工作区**（thread-local 会在同线程里残留）。

    工作区现在是线程绑定（`safety.bind_workspace`，见 safety.py 模块头）：
    只要有一个测试绑过（`_build_agent` 会绑），后面的测试就会读到那份残留而
    不是自己刚 monkeypatch 的 `safety.PROJECT_ROOT`——测试间互相串味。
    这里前后各清一次，绑定只在**测试自己内部**有效。
    """
    safety_module.unbind_workspace()
    yield
    safety_module.unbind_workspace()


@pytest.fixture(autouse=True)
def _isolate_agent_binding():
    """每测试清掉**线程绑定的 agent 名**（2026-09-24 加）。

    与上面那条同一根因、同一类泄漏：`safety._AGENT` 也是 `threading.local()`，
    而它参与**文件观察快照的键**（`files._registry_key` = 工作区 + agent + 路径）。
    有测试绑过 agent（如 `test_file_notice.py`）之后**中途失败**，残留的 agent 名
    就会让后续测试的观察快照落到别人的键上——表现为"单跑绿、整套跑偶尔红"的
    顺序依赖（本套测试此前抓到过一个这类 flake）。

    处置与工作区那条对称：前后各清一次，绑定只在测试内部有效。
    """
    safety_module.bind_agent("")
    yield
    safety_module.bind_agent("")
