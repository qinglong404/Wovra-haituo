"""重跑某个会话的**分域**并替换结果（真跑一次 LLM ＋ 走生产落地）。

## 它解决什么

分域产物不对（过分分域、同名重复、域树过期）时，光改代码不会让**已经落地的**
那份结果变好——注册表里的子 agent 与轮上的域树都还挂着旧产物。本工具把旧产物
清掉（轮上的 `split_state`/`domains` 与注册表里的子 agent），然后让**生产代码**
重新跑一次分域分析并落地，于是"改完机制立刻看到新结果"。

走的是生产那条路（`agent._maybe_split_v4` → `_split_rounds` → 落地），所以输入的
指令、机械归并（同名合并 / 留痕域降级 / 从未分开的域合并）与线上逐字一致。

## 用法（项目根执行）

    uv run --no-sync python scripts/resplit_session.py <会话id>           # 副本上跑，只打印
    uv run --no-sync python scripts/resplit_session.py <会话id> --apply   # 落在会话上（先备份 task.json）

**删掉一轮重测**（`--drop-round N`）：`/undo` 只撤"开放中"的轮（闭合轮一律 409
`已闭合轮不可撤`），而"这一轮结果不对、我要重发一遍"是常态需求——本模式就是那个出口：

    uv run --no-sync python scripts/resplit_session.py <会话id> --drop-round 5
    uv run --no-sync python scripts/resplit_session.py <会话id> --drop-round 5 --apply

删轮时一并做的收尾：把"以该轮为 fork 轮"的注册表盖章（`forked_at == N`）清零——
否则那个盖章指向一条已经不存在的轮；历史（`history`）不动（它是流水，不是事实来源）。

`--apply` 前会把 `task.json` 备份成 `task.json.bak-<时间戳>`（回滚＝把备份拷回去）。

**活跃会话注意**：正在跑的 `wovra serve` 内存里握着旧数据，它下一次落盘会把
`--apply` 的结果覆盖回去。要么先让它停下/结束该会话的轮，要么重启 serve 后再用。
脚本不删（§0.3）。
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

from wovra.agent import MODE_MANAGED                    # noqa: E402
from wovra.cli import _build_agent                      # noqa: E402
from wovra import registry as registry_module           # noqa: E402
from wovra import task as task_module                   # noqa: E402

COPY_ROOT = Path("/tmp/wovra-resplit/tasks")


def _set_tree(task, args, *, apply: bool) -> int:
    """**手工给定域树**，走生产路径落地（`build_entries` → `backfill` → settle）。

    JSON 形态：`{"round": 1, "domains": [{"name": "...", "description": "...",
    "files": [...], "history_files": [...]}, ...]}`（`round` 可省，默认挂到最近一个
    带域树的轮；没有就挂最后一轮）。`files` 不写时按 `path` 范围机械分活性文件。

    用途：① 机械归并把树吞掉之后手工恢复正确结构；② 复现某个结构做验收。
    默认先**清掉子 agent**（id 按位置重发，A/B/C…），`--keep-agents` 则按名字就地更新。
    """
    import json as _json

    payload = _json.loads(Path(args.set_tree).read_text(encoding="utf-8"))
    domains = payload.get("domains") or []
    if not domains:
        raise SystemExit("--set-tree 里没有 domains")
    rounds = task.rounds or []
    seq = int(payload.get("round") or args.tree_round or 0)
    if not seq:
        tree_rounds = [int(r.get("seq") or 0) for r in rounds if r.get("domains")]
        seq = (tree_rounds or [int(r.get("seq") or 0) for r in rounds])[-1]
    target = next((r for r in rounds if int(r.get("seq") or 0) == seq), None)
    if target is None:
        raise SystemExit(f"第 {seq} 轮不存在。现有轮：{[r.get('seq') for r in rounds]}")
    if args.keep_agents:
        print("保留现有注册表（按名字就地更新）")
    else:
        rounds_n, dropped = _reset_split_state(task, keep_agents=False)
        print(f"清掉旧产物：{rounds_n} 轮标记、注册表子 agent {dropped or '（无）'}")
    # **只动目标那一轮**（2026-09-22 修）：早先这里连带把**其它轮**的域树也清了
    # （`_reset_split_state` 会 pop 每一轮的 `domains`）——于是"恢复第一次分域"时
    # 第二次分域的树被顺手抹掉，面板上只剩一次分域（用户："不是两次分域吗？"）。
    # 现在：目标轮的树按给定内容替换，其它轮的树原样保留。
    kept_trees = [int(r.get("seq") or 0) for r in rounds
                  if r is not target and r.get("domains")]
    target["domains"] = domains
    target["split_state"] = "ready"
    if kept_trees:
        print(f"保留其它轮的域树：{['R%d' % s for s in kept_trees]}")
    for r in rounds:
        if int(r.get("seq") or 0) > seq and not r.get("domains"):
            r.pop("pending_org", None)
    agent = _build_agent(task, mode=task.mode or MODE_MANAGED,
                         async_organization=False)
    agent.rounds = task.rounds
    # 生产路径落地：注册表（位置发 id）＋ 各轮归属（装配/面板都读它）
    added, updated = registry_module.backfill(task.registry, task.rounds)
    print(f"注册表回填：新增 {added or '（无）'}　更新 {updated or '（无）'}")
    agent._settle_views()
    # 运行时状态按**材料事实**落（该域名下有命中轮 → active）——与分域落地同一条路
    agent._record_split_lifecycle(domains)
    # fork 盖章（`{"fork": {"域名": 轮号}}`）：清掉子 agent 后重发 id 会丢这个事实，
    # "它在这一轮首次激活"要能复原（状态栏按它区分"各自一份"与"共用共享历史"）
    for name, seq in (payload.get("fork") or {}).items():
        entry = next((e for e in task.registry if isinstance(e, dict)
                      and str(e.get("name")) == str(name)), None)
        if entry is not None:
            entry["forked_at"] = int(seq)
            print(f"fork 盖章：{name} ← R{seq}")
    task.record("maintenance",
                f"手工置入域树（R{seq}）：{[d.get('name') for d in domains]}"
                "——走生产路径落地（--set-tree）")
    if apply:
        agent._persist_rounds()
        task.save()
        print("已落盘。")
    else:
        print("（演练：要落到会话上，加 --apply）")
    _print_tree(task)
    _print_registry(task)
    return 0


def _print_tree(task) -> None:
    print("\n=== 轮上的域树 ===")
    for r in task.rounds or []:
        doms = r.get("domains") or []
        if not doms:
            continue
        print(f"  R{r.get('seq')}：")
        for d in doms:
            print(f"    {d.get('name')}｜文件 {len(d.get('files') or [])}"
                  f"｜历史 {len(d.get('history_files') or [])}")


def _reset_split_state(task, keep_agents: bool = False) -> tuple[int, list[str]]:
    """清掉旧分域产物：轮上的 split_state/domains ＋ 注册表里的子 agent。

    返回 (清掉的轮数, 清掉的 agent id)。
    """
    rounds = 0
    for r in task.rounds or []:
        if not isinstance(r, dict):
            continue
        if r.get("split_state") or r.get("domains") or r.get("pending_org"):
            rounds += 1
        r["split_state"] = ""
        r.pop("domains", None)
        r.pop("pending_org", None)
    dropped: list[str] = []
    if keep_agents:
        return rounds, dropped
    keep = []
    for entry in task.registry or []:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("id")) == registry_module.MAIN_AGENT_ID:
            keep.append(entry)
            continue
        dropped.append(str(entry.get("id")))
    task.registry[:] = keep
    return rounds, dropped


def _print_registry(task) -> None:
    print("\n=== 落地后的注册表 ===")
    for entry in task.registry or []:
        if not isinstance(entry, dict):
            continue
        files = [str(f) for f in (entry.get("files") or [])]
        print(f"  {entry.get('id')}｜{entry.get('name')}｜status={entry.get('status')}"
              f"｜文件 {len(files)}")
        for path in files[:8]:
            print(f"      - {path}")
        if len(files) > 8:
            print(f"      …另 {len(files) - 8} 个")
        print(f"      职责：{str(entry.get('description') or '')[:110]}")


def _drop_round(task, seq: int, *, apply: bool) -> int:
    """删掉第 `seq` 轮（含它的事件/段落/域树），并把指向它的盖章收尾。

    与 `serve._undo_round` 同一套语义（弹轮 ＋ `_persist_rounds`），只是**不限于开放轮**
    ——`/undo` 对闭合轮一律 409，而"这轮结果不对、重发一遍"是常态。
    一并做的收尾：
    * 注册表里 `forked_at == seq` 的条目清零（那个盖章指的是"在这一轮首次激活"，
      轮没了它就指向虚空；重发后 `route_to` 会重新盖）；
    * `history` 不动（流水账，不是事实来源；`/undo` 也不动它）。
    """
    rounds = task.rounds or []
    seqs = [int(r.get("seq") or 0) for r in rounds]
    if seq not in seqs:
        print(f"第 {seq} 轮不存在。现有轮：{seqs}")
        return 2
    target = rounds[seqs.index(seq)]
    print(f"将删：R{seq}（{len(target.get('events') or [])} 事件，"
          f"end_state={target.get('end_state')!r}，"
          f"note={'有' if (target.get('note') or target.get('note_segments')) else '无'}）")
    if not apply:
        print("（演练：要真删，加 --apply）")
        return 0
    rounds.pop(seqs.index(seq))
    task.rounds = rounds
    cleared = []
    for entry in (task.registry or []):
        if not isinstance(entry, dict):
            continue
        if int(entry.get("forked_at") or 0) == seq:
            entry["forked_at"] = 0
            cleared.append(str(entry.get("id")))
    if cleared:
        task.record("maintenance",
                    f"删轮 R{seq}：清零以它为 fork 轮的盖章 {cleared}（重发后会重新盖）")
    task.record("maintenance", f"删轮 R{seq}（{len(target.get('events') or [])} 事件）——"
                               "重测用；/undo 只撤开放轮，闭合轮走本工具")
    task.save()
    print(f"已删 R{seq}。剩 {[int(r.get('seq') or 0) for r in rounds]} 轮"
          + (f"；清零 fork 盖章：{cleared}" if cleared else ""))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="重跑会话的分域并替换结果")
    ap.add_argument("session_id")
    ap.add_argument("--apply", action="store_true",
                    help="落在会话上（默认只在副本上跑，原会话一个字节不碰）")
    ap.add_argument("--drop-round", type=int, default=0, metavar="N",
                    help="删掉第 N 轮并收尾（/undo 只撤开放轮，闭合轮用这个）")
    ap.add_argument("--keep-agents", action="store_true",
                    help="**保留现有注册表**，只清 split_state——验『增量演进』（名字即身份、"
                         "只增不重排）时用；默认是全量重置（清掉子 agent 再重跑）")
    ap.add_argument("--set-tree", default="", metavar="FILE",
                    help="**手工给定域树**（JSON：{\"round\": N?, \"domains\": "
                         "[{name, description, files|path, history_files?}]}），走生产路径"
                         "落地（build_entries → backfill → settle → 落盘）。用于修复被"
                         "机械归并吞掉的树、或复现某个结构；默认先清掉子 agent 再落地")
    ap.add_argument("--tree-round", type=int, default=0, metavar="N",
                    help="配 --set-tree：树挂到第 N 轮（默认挂到最近一个带域树的轮）")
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

    if args.drop_round:
        return _drop_round(task, args.drop_round, apply=args.apply)
    if args.set_tree:
        return _set_tree(task, args, apply=args.apply)
    rounds_n, dropped = _reset_split_state(task, args.keep_agents)
    print(f"清掉旧产物：{rounds_n} 轮标记、注册表子 agent {dropped or '（无）'}")

    agent = _build_agent(task, mode=task.mode or MODE_MANAGED,
                         async_organization=False)
    agent.rounds = task.rounds
    if not agent._live_files():
        raise SystemExit("没有活性文件——分域无从谈起")
    print(f"活性文件 {len(agent._live_files())} 个，跑分域…", flush=True)

    before = len(task.history or [])
    agent._maybe_split_v4()
    # **域树也要落到轮上**：注册表由"提前落实"即时可见，而 `domains`（树面板 / 过去轮
    # 渲染字段）等轮边界——这里没有开放轮，故顺手把边界那一步跑掉，否则页面上的树
    # 还是旧的那份（本工具刚把它清掉了）。
    agent._settle_after_maintenance()
    agent._persist_rounds()

    print("\n=== 本次维护留痕 ===")
    for h in (task.history or [])[before:]:
        if str(h.get("kind")) in ("maintenance", "split", "ownership"):
            print(f"  [{h.get('kind')}] {str(h.get('detail'))[:150]}")
    states = {int(r["seq"]): r.get("split_state") for r in task.rounds or []}
    tree_rounds = [int(r["seq"]) for r in task.rounds or [] if r.get("domains")]
    print(f"\n轮上的 split_state：{states}")
    print(f"带域树的轮：{tree_rounds or '（无——树没落到轮上）'}")
    _print_registry(task)
    if args.apply:
        task.save()
        print("\n已写回会话（task.json 已更新）")
    else:
        print("\n（副本演练：要落到会话上，加 --apply）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
