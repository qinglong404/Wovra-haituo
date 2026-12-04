"""用 Wovra 自己的 Task.load 读取海拓导出的任务包，验证格式同构。

用法：python verify_wovra_compat.py <wovra/src 路径> <tasks 根目录> <task id>
"""
import json
import os
import sys

src, root, task_id = sys.argv[1], sys.argv[2], sys.argv[3]
os.environ["WOVRA_TASKS_ROOT"] = root
sys.path.insert(0, src)

from wovra.task import Task  # noqa: E402

before = json.load(open(os.path.join(root, task_id, "task.json"), encoding="utf-8"))
task = Task.load(task_id)
print("load OK:", task.id, "| status:", task.status, "| history:", len(task.history))
print("goal:", task.goal)
state = task.get_state()
print("escalations:", state.escalations, "| decisions:", state.decisions)
print("plan line:", task.todo_summary_line())
dropped = getattr(task, "unknown_keys", {})
print("unknown keys kept:", sorted(dropped) if dropped else "none")
task.save()
after = json.load(open(os.path.join(root, task_id, "task.json"), encoding="utf-8"))
lost = [k for k in before if k not in after]
print("keys lost on round-trip:", lost or "none")
same_history = before["history"] == after["history"][: len(before["history"])]
print("history preserved:", same_history)
report = open(os.path.join(root, task_id, "report.md"), encoding="utf-8").read()
print("--- Wovra 重新渲染的 report.md（前 18 行）---")
print("\n".join(report.splitlines()[:18]))
