"""把某个子 agent 的 `forked_at`（基线点）改到指定轮——**走加载器与留痕**（一次性取证/修复用）。

为什么需要它：`forked_at` 是"它从哪一轮起重建前缀"的事实（回落会自己往前推）。
设备上修数据时，直接改 task.json 是禁区（活跃会话可能被下次落盘覆盖，AGENTS.md §3），
而回落/首次激活两个写入点都只在运行时触发——装不出来的历史状态只能这样补，且必须留痕。

用法（项目根执行）：

    uv run --no-sync python scripts/set_fork_baseline.py <task_id> <agent名字或id> <轮号>
    uv run --no-sync python scripts/set_fork_baseline.py 20260918-165925-fe2e72 A 8 --apply

不带 `--apply` 只打印将要变成什么。
"""

from __future__ import annotations

import argparse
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

from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from wovra import task as task_module  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="改子 agent 的 forked_at（走加载器 + 留痕）")
    ap.add_argument("task_id")
    ap.add_argument("agent", help="注册表里的名字或 id（如 A / webui 前端页面）")
    ap.add_argument("round", type=int, help="新的基线轮号")
    ap.add_argument("--apply", action="store_true", help="真的落盘（缺省只预览）")
    args = ap.parse_args()

    task = task_module.Task.load(args.task_id)
    entry = next(
        (e for e in (task.registry or [])
         if isinstance(e, dict)
         and args.agent in (str(e.get("id") or ""), str(e.get("name") or ""))),
        None,
    )
    if entry is None:
        raise SystemExit(f"注册表里没有 {args.agent}（现存："
                         + "、".join(str(e.get("id")) for e in (task.registry or [])) + "）")
    before = int(entry.get("forked_at") or 0)
    print(f"{entry.get('id')}（{entry.get('name')}）：forked_at {before} → {args.round}")
    if not args.apply:
        print("（预览。加 --apply 落盘）")
        return 0
    entry["forked_at"] = int(args.round)
    entry["ctx_cur"] = 0
    entry["ctx_peak"] = 0
    task.record(
        "maintenance",
        f"手工置基线：{entry.get('id')} 的 forked_at {before} → {args.round}"
        f"（设备修复：基线应落在回落那一轮的下一条；观测清零等下次装配重算）",
    )
    task.save()
    print("已落盘")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
