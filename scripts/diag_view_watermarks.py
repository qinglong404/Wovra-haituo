"""[退役] 本脚本针对的旧 org / 分裂链已随对照组删除（worklog §225）：它调的函数不存在了，重跑会 NameError。当前口径用 scripts/maint_health.py（常驻仪器）。

一次性取证：为什么 _split_view_watermarks 在测试夹具下返回空（用完保留，不删）。"""
import json
import sys

def _force_utf8_stdout() -> None:
    """把 stdout/stderr 钉成 UTF-8：Windows 默认控制台是 GBK，遇到非 GBK 字符会
    在**打印中途**抛 UnicodeEncodeError（前几行正常、后面整段丢失，实测仪器就是
    这么"崩在最后一行"的）。只影响本进程。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):  # 被重定向成非 TextIOWrapper 时跳过
            pass


_force_utf8_stdout()


# ---- 退役自报（见文件头 docstring 首行）------------------------------------
# 它调的函数已随对照组删除，**不该跑**；但也不该让人看见 AttributeError 后以为
# "脚本坏了得修"。按 AGENTS §0「脚本不删」的纪律留着，让它自己说清楚——退出码 0
# （退役不是失败）。当前口径用 `scripts/maint_health.py`（常驻仪器）。
print('[退役] 本脚本针对的旧 org / 分裂链已随对照组删除（worklog §225）：它调的函数不存在了，重跑会 NameError。当前口径用 scripts/maint_health.py（常驻仪器）。')
raise SystemExit(0)
# ---------------------------------------------------------------------------

import traceback
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from wovra import views as v  # noqa: E402
from wovra.agent import Agent  # noqa: E402
from wovra.task import Task  # noqa: E402

task = Task.create(goal="g")
task.rounds = [{
    "seq": 1,
    "user_input": {"original": "第一轮", "normalized": ""},
    "events": [
        {"id": "R1-E01", "type": "user",
         "message": {"role": "user", "content": "第一轮"}},
        {"id": "R1-E02", "type": "final_answer",
         "message": {"role": "assistant", "content": "答案"}},
    ],
    "end_state": "completed", "org_state": "",
    "domains": [{"name": "工具层", "description": "d",
                 "file_domains": ["src/wovra/tools/"]}],
}]
agent = Agent(llm=SimpleNamespace(model="stub"), tools=[], task=task)
print("latest_domains:", v.latest_domains(agent.rounds))
try:
    marks = v.view_watermarks(
        agent.rounds, task.get_state(),
        domains=v.latest_domains(agent.rounds), registry=task.registry,
        watermark=1000,
    )
    print("marks:", marks)
except Exception:
    traceback.print_exc()
print("agent 内的硬数据行:", agent._split_view_watermarks())
