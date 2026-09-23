"""探针：**公共文件的认领能不能活过"下一批分域 / 下一次加载"**（2026-09-20 用户口径）。

用户口径：「公共文件是后面第一次写/改的 agent 得所有权……有人认领来就摘，不管是否
下次分域结果，其和分域没有关系。」——测两条独立的重建路径会不会把认领吃掉：

1. **下一批分域**：产物按 `path` 重建各节点 `files`，认领的文件没被任何范围命中时，
   它还算谁的吗？
2. **下一次加载**（`Task.load` → `registry.backfill`）：树是权威，回填用树重建
   `files`，运行时写进注册表的那份认领还在吗？

两条都"在"才算这条口径成立。造两个假会话在临时目录里跑，不碰真实会话数据。

用法：uv run --no-sync python scripts/probe_claim_durability.py
"""
from __future__ import annotations

import json
import pathlib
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

import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from wovra import registry as registry_module        # noqa: E402
from wovra import task as task_module                # noqa: E402
from wovra.task import Task                          # noqa: E402
from tests.test_agent._helpers import (              # noqa: E402
    _StubLLM, _chunk, _delta, _fragment, _mk_file_round,
)


def _write_round(seq: int, paths: list[str]) -> dict:
    return _mk_file_round(seq, "写文件", paths)


def _claim_survives_load(tmp: pathlib.Path) -> bool:
    """写认领 → 存盘 → 加载：树里没声明的认领还在不在原主清单里。"""
    task_module.TASKS_ROOT = tmp
    task = Task.create(goal="加载探针")
    task.rounds = [_write_round(1, ["output/x.txt"])]
    task.rounds[0]["domains"] = [{"name": "甲", "files": ["src/a.py"],
                                  "history_files": [], "description": "甲"}]
    task.rounds[0]["org_state"] = "done"
    task.registry = [
        {"id": "Main", "name": "主agent", "status": "active",
         "files": [], "history_files": []},
        {"id": "A", "name": "甲", "status": "active",
         "files": ["src/a.py", "output/x.txt"], "history_files": []},
    ]
    task.public_files = []
    task.save()
    back = Task.load(task.id)
    return "output/x.txt" in (back.registry[1].get("files") or [])


def _claim_survives_split(tmp: pathlib.Path) -> bool:
    """写认领 → 下一批分域（产物范围盖不到它）：认领还在不在。"""
    task_module.TASKS_ROOT = tmp
    task = Task.create(goal="分域探针")
    (tmp / "output").mkdir(exist_ok=True)
    (tmp / "output" / "x.txt").write_text("甲写的\n", encoding="utf-8")
    task.rounds = [_write_round(1, ["output/x.txt", "src/a.py"])]
    task.rounds[0]["org_state"] = ""
    task.registry = [
        {"id": "Main", "name": "主agent", "status": "active",
         "files": [], "history_files": []},
        {"id": "A", "name": "甲", "status": "active",
         "files": ["output/x.txt"], "history_files": []},
    ]
    task.public_files = []
    args = json.dumps({
        "domains": [{"name": "甲", "description": "甲", "path": "src/",
                     "block_ids": []}],
        "unassigned": {"block_ids": [], "reason": ""},
        "split_assessment": {"splittable": True, "reason": "可拆"},
    }, ensure_ascii=False)
    agent = _agent(task, tmp, args)
    agent._maybe_organize_batch()
    agent._promote_org_results()
    owner = registry_module.owner_of_file(
        task.registry, "output/x.txt", task.public_files)
    return bool(owner) and owner == "A（甲）"


def _agent(task: Task, tmp: pathlib.Path, args: str):
    from wovra.agent import Agent
    from wovra.tools import safety as safety_module
    chunk = _chunk(_delta(tool_calls=[_fragment(0, id="d1",
                                                name="submit_domains",
                                                arguments=args)]))
    agent = Agent(llm=_StubLLM([[ _chunk(_delta(content="{}")) ]],
                               split_responses=[[chunk]]),
                  tools=[], task=task, org_watermark=0, org_grace_rounds=0,
                  org_cooldown_rounds=0)
    agent.last_context_estimate = 5000
    safety_module.bind_workspace(str(tmp))
    return agent


def main() -> int:
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="wovra-claim-probe-"))
    (tmp / "load").mkdir()
    (tmp / "split").mkdir()
    survives_load = _claim_survives_load(tmp / "load")
    survives_split = _claim_survives_split(tmp / "split")
    print("认领耐久性（公共文件：第一次写/改的 agent 得所有权）")
    print(f"  · 活过下一次加载（Task.load 的树回填）：{'在' if survives_load else '没了'}")
    print(f"  · 活过下一批分域（产物范围没盖到它）：{'在' if survives_split else '没了'}")
    ok = survives_load and survives_split
    print("结论：" + ("认领与分域无关——两条重建路径都不吃掉它"
                    if ok else "认领会被重建吃掉（上面标了'没了'的那条）"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
