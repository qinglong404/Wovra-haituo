"""探针：某一轮**思考有多重**、花在哪（2026-09-22 用户"R7 基本每步都思考个几千字……效率极其低效"）。

看三件事，都从盘上现取（零 LLM）：

* **每步思考字符数**——单步上万就是"重推"的形状（不是想细节，是把任务/现状/方案从头再列一遍）；
* **那几步在想什么**——打头 40 字，一眼看出是在重列方案还是在解题；
* **这一轮的时间与产出**——调用次数、Σ输出 tok、平均/最慢单步耗时、长思考被服务端掐断的次数
  （`empty_stream` 记录）。

用法：`uv run --no-sync python scripts/probe_round_thinking.py <会话id> [--round N]`
（不传 `--round` 就列出每一轮的读数；每轮最多打 20 行结论，不打原文。）
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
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


sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from wovra import task as task_module            # noqa: E402

_CALL = re.compile(
    r"prompt=([\d,]+) cached=([\d,]+) miss=([\d,]+) completion=([\d,]+)"
    r" ttft=([\d.]+)s dur=([\d.]+)s"
)


def _thinking(e: dict) -> str:
    m = e.get("message") or {}
    return str(m.get("reasoning") or e.get("thinking") or "")


def _round_reading(data: dict, r: dict) -> dict:
    evs = r.get("events") or []
    steps = [(i, len(_thinking(e))) for i, e in enumerate(evs) if e.get("type") == "tool_call"]
    stamps = [str(e.get("timestamp") or "") for e in evs]
    t0, t1 = (stamps[0] if stamps else ""), (stamps[-1] if stamps else "")
    calls = []
    for h in data.get("history") or []:
        if h.get("kind") != "llm_call" or not (t0 and t0 <= str(h.get("time")) <= t1):
            continue
        m = _CALL.search(str(h.get("detail")))
        if m:
            calls.append([float(x.replace(",", "")) for x in m.groups()])
    cut = sum(1 for h in data.get("history") or []
              if h.get("kind") == "empty_stream" and t0 <= str(h.get("time")) <= t1)
    return {"seq": r.get("seq"), "steps": steps, "calls": calls, "cut": cut,
            "evs": len(evs), "ev": evs}


def main() -> int:
    ap = argparse.ArgumentParser(description="看某一轮的思考有多重、花在哪")
    ap.add_argument("session_id")
    ap.add_argument("--round", type=int, default=0, metavar="N")
    args = ap.parse_args()

    tf = task_module.TASKS_ROOT / args.session_id / "task.json"
    if not tf.is_file():
        raise SystemExit(f"会话不存在：{tf}")
    data = json.loads(tf.read_text(encoding="utf-8"))
    rounds = [r for r in data.get("rounds") or []
              if not args.round or int(r.get("seq") or 0) == args.round]
    if not rounds:
        raise SystemExit("没有这一轮")
    print(f"会话 {args.session_id}｜模型 {data.get('model') or '（默认）'}"
          f"｜{len(rounds)} 轮")
    for r in rounds:
        got = _round_reading(data, r)
        steps = [n for _, n in got["steps"]]
        calls = got["calls"]
        if not steps and not calls:
            continue
        total = sum(calls[i][5] for i in range(len(calls)))
        worst = sorted(((n, i) for i, n in got["steps"]), reverse=True)[:3]
        print(f"\nR{got['seq']}（{got['evs']} 事件，{len(steps)} 步，执行方 {r.get('active_view')}）")
        print(f"  思考：合计 {sum(steps):,} 字符｜单步中位 {sorted(steps)[len(steps)//2] if steps else 0:,}"
              f"｜最高 {max(steps) if steps else 0:,}")
        if calls:
            print(f"  调用：{len(calls)} 次｜Σprompt {sum(c[0] for c in calls):,.0f}"
                  f"（命中 {sum(c[1] for c in calls)/max(1,sum(c[0] for c in calls)):.0%}）"
                  f"｜Σ输出 {sum(c[3] for c in calls):,.0f} tok")
            print(f"  时间：平均 {total/len(calls):.0f}s／步｜最慢 {max(c[5] for c in calls):.0f}s"
                  f"｜合计 {total/60:.1f} 分钟")
        if got["cut"]:
            print(f"  ⚠ 长思考被服务端掐断 {got['cut']} 次（empty_stream）")
        print("  最重三步在想什么：")
        for n, i in worst:
            head = _thinking(got["ev"][i]).replace("\n", " ")[:60]
            print(f"    {n:,} 字符 — {head}…")
    return 0


if __name__ == "__main__":
    sys.exit(main())
