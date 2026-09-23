"""[退役 2026-09-22] 本脚本原本用于"把折档线强行推到全都折成一段话"。
口径改了：一级形态（原文 → 一段话）在**轮闭合写出段落时就已经生效**（公共线随即按段落渲染），
不需要再推；二级形态（更早的轮只留用户输入）由**四成线触发 + 保留窗口**决定
（`_advance_fold_line`，见 `WOVRA_FOLD_KEEP_ROUNDS`）。重跑本脚本会 NameError。

要把某会话的窗口折叠到当前口径：用 `scripts/maint_health.py <task_id>` 看判定。
把某会话的**折档线**按现有产物推到目标形态（只用已有 note，**零 LLM**）。

## 它解决什么

折档（`folded`）在运行时**只由水位驱动**（`_advance_fold_line`：装配到
`WOVRA_ORG_WATERMARK` 才折，折到水位 ×0.6 以下就停手）。所以一个会话"该折的
都折了吗"取决于它当下的体量——而**检视一个会话的上下文形态**时，常常要的是
"假如这些轮都已整理成一段话，共享叙事长什么样"。本工具就是那个出口：

* 把水位临时压到 `--watermark`（默认 1 → 目标线 0 → **折到所有有产物的轮**）；
* 调**生产那条路**（`_advance_fold_line(with_catch_up=True)`）推进，再
  `_settle_after_maintenance()` 让产物生效；
* 不走 LLM、不改任何轮的 `note` / `note_segments`——只动 `folded` 这一个机械标志。

## 用法（项目根执行）

    .venv/bin/python scripts/refold_session.py <会话id>              # 副本演练，只打印
    .venv/bin/python scripts/refold_session.py <会话id> --apply      # 落在会话上（先备份）

`--apply` 前把 `task.json` 备份成 `task.json.bak-<时间戳>`（回滚＝把备份拷回去）。

**与运行时的关系**：正常运行时**不要**用本工具——水位是唯一触发器（用户
2026-09-18 口径："将 50 轮那个机制彻底删了"）。本工具是**检视/重构**用：
把会话摆成"全部已整理"的形态，好看清共享叙事与路由。

**活跃会话注意**：正在跑的 `wovra serve` 内存里握着旧数据，下次落盘会覆盖
`--apply` 的结果；先停/重启 serve。脚本不删（AGENTS.md §0.3）。
"""
from __future__ import annotations

import argparse
import shutil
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

import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from wovra import task as task_module                  # noqa: E402
from wovra.agent import MODE_MANAGED                   # noqa: E402
from wovra.cli import _build_agent                     # noqa: E402

COPY_ROOT = Path("/tmp/wovra-refold/tasks")


def _folded(task) -> list[int]:
    return [int(r.get("seq") or 0) for r in task.rounds or [] if r.get("folded")]


def main() -> int:
    ap = argparse.ArgumentParser(description="把会话折档线推到目标形态（零 LLM）")
    ap.add_argument("session_id")
    ap.add_argument("--apply", action="store_true",
                    help="落在会话上（默认只在副本上跑，原会话一个字节不碰）")
    ap.add_argument("--watermark", type=int, default=1, metavar="N",
                    help="临时水位（目标线 = 水位 ×0.6）：默认 1 → 折到全部有产物的轮；"
                         "调大则只折到该体量以下")
    args = ap.parse_args()

    src = task_module.TASKS_ROOT / args.session_id
    if not (src / "task.json").is_file():
        raise SystemExit(f"会话不存在：{src}")

    if args.apply:
        backup = src / f"task.json.bak-{time.strftime('%Y%m%d-%H%M%S')}"
        shutil.copy2(src / "task.json", backup)
        print(f"已备份：{backup}")
        root = task_module.TASKS_ROOT
    else:
        COPY_ROOT.mkdir(parents=True, exist_ok=True)
        dst = COPY_ROOT / args.session_id
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst)
        root = COPY_ROOT
        print(f"副本：{dst}（原会话不动）")

    task_module.TASKS_ROOT = root
    task = task_module.Task.load(args.session_id)
    agent = _build_agent(task, mode=task.mode or MODE_MANAGED,
                         async_organization=False)
    agent.rounds = task.rounds

    before = _folded(task)
    candidate = [int(r.get("seq") or 0) for r in task.rounds or []
                 if str(r.get("end_state")) == "completed"
                 and str(r.get("note_state") or "") == "done"]
    real = agent._org_watermark
    # 折档拿 `last_context_estimate` 当"折前体量"（`_fold_plan` 从它往下减）。
    # 新建的 agent 这个值是 0 → 目标线 0 → 一轮都不折（"已到目标线以下"）。
    # 故先量一次真实装配（与运行时同一把尺子），再推进折档线。
    seeded = agent._estimate_messages(agent._assemble_messages(deliver=False))
    agent.last_context_estimate = seeded
    agent._org_watermark = args.watermark
    try:
        agent._advance_fold_line(with_catch_up=True)   # 生产那条路
        agent._settle_after_maintenance()              # 产物生效（纯函数）
        agent._persist_rounds()
    finally:
        agent._org_watermark = real
    after = _folded(task)

    print(f"\n有产物、可折的轮：{candidate}")
    print(f"折档线：{before or '（无）'} → {after or '（无）'}"
          f"　新折 {sorted(set(after) - set(before)) or '（无）'}")
    print(f"临时水位 {args.watermark}（目标线 {int(args.watermark * 0.6):,}），"
          f"折前装配 {seeded:,}，已还原水位 {real:,}")
    print("\n本次维护留痕：")
    for h in (task.history or [])[-6:]:
        if str(h.get("kind")) in ("fold", "maintenance", "route"):
            print(f"  [{h.get('kind')}] {str(h.get('detail'))[:150]}")

    print("\n--- 共享装配里各轮的形态 ---")
    agent.rounds = task.rounds
    for m in agent._assemble_messages(deliver=False):
        body = str(m.get("content") or "").replace("\n", " ")
        print(f"  {m.get('role'):<9} {body[:110]}")

    if args.apply:
        task.save()
        print("\n已写回会话（task.json 已更新）")
    else:
        print("\n（副本演练：要落到会话上，加 --apply）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
