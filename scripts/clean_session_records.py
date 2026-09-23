"""清掉会话里**与现行机制口径不统一**的记录（2026-09-22 用户"将现在不统一的数据记录删了，
我重新聊，看是否可以继续跟着节点画域"）。

清什么（只清**机制流水**，不动对话与账目）：

* `history` 里 kind ∈ {maintenance, fold, note, ownership, route} 且文本带旧措辞（分裂/拆）
  的行——它们是改名前的机制留痕，或者我手工修数据时留下的注解；混在时间线上就是"两块牌子"；
* 轮上与注册表里我手工写进说明文字的旧措辞（`domains[].description` 等）。

**不清**：对话（user_input / tool_call / tool_result / final_answer / file_change）、
账单（llm_call / usage）、结构（轮上的域树、注册表、public_files）——那三样是"要继续跟着
节点画域"要用的东西。工具结果里引用旧文档出现的"分裂"字样属于对话原文，保留。

用法（项目根执行）：

    uv run --no-sync python scripts/clean_session_records.py <会话id>           # 只打印会删什么
    uv run --no-sync python scripts/clean_session_records.py <会话id> --apply    # 落在会话上（先备份）

`--apply` 前把整份 `task.json` 备份成 `task.json.bak-<时间戳>`，并把整目录拷进
`tasks/.archive/<会话id>-<时间戳>/`（`tasks/.archive/` 不在会话扫描路径上）。
脚本不删（§0.3）。
"""
from __future__ import annotations

import argparse
import json
import pathlib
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

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from wovra import task as task_module            # noqa: E402

STALE_WORDS = ("分裂", "拆")
MECH_KINDS = {"maintenance", "fold", "note", "ownership", "route", "summary"}


def _stale(line: dict) -> bool:
    if str(line.get("kind")) not in MECH_KINDS:
        return False
    detail = str(line.get("detail") or "")
    return any(w in detail for w in STALE_WORDS)


def _fix_text(text: str) -> str:
    out = str(text or "").replace("分裂", "分域")
    for a, b in (("拆不拆", "分不分"), ("不拆", "不分"), ("裂一层", "分一层"),
                 ("裂出来", "分出来")):
        out = out.replace(a, b)
    return out


def _scrub_domains(rounds: list) -> int:
    """轮上域树与注册表里**说明文字**的旧措辞（名字/路径/状态一个字不动）。"""
    n = 0
    for r in rounds:
        for d in (r.get("domains") or []):
            if not isinstance(d, dict):
                continue
            for k in ("description",):
                v = str(d.get(k) or "")
                if v and _fix_text(v) != v:
                    d[k] = _fix_text(v)
                    n += 1
    return n


def _align_split_state(rounds: list) -> list[int]:
    """把 `split_state` 对齐回"这一轮在哪一批里被分析过"（原地改，返回被改的轮号）。

    机制事实：分域是**按批次**做的（闸门＝水位；一批 = 当时**所有还没分析过的已闭合轮**），
    产物是一棵**整套材料的树**、只记在**落树的那一轮**上——所以"某几轮没有 `domains`"
    是正常的（树不是每轮一棵），但那几轮的 `split_state` 必须是 `ready`（它们就在那批材料里）。
    手工重建（`resplit_session --set-tree`）会把没碰到的轮清成空——看着就像"分析了两头、
    不管中间"（用户 2026-09-22 报）。这里按"落树最晚那一轮及之前都算分析过"恢复。
    """
    tree_seqs = [int(r.get("seq") or 0) for r in rounds if r.get("domains")]
    if not tree_seqs:
        return []
    upto = max(tree_seqs)
    changed = []
    for r in rounds:
        seq = int(r.get("seq") or 0)
        if seq <= upto and str(r.get("split_state") or "") != "ready":
            r["split_state"] = "ready"
            changed.append(seq)
    return changed


def main() -> int:
    ap = argparse.ArgumentParser(description="清掉与现行机制口径不统一的会话记录")
    ap.add_argument("session_id")
    ap.add_argument("--apply", action="store_true", help="落在会话上（默认只打印）")
    ap.add_argument("--align-split-state", action="store_true",
                    help="只把 split_state 对齐回『这一轮在哪一批里分析过』（不动 history）")
    args = ap.parse_args()

    src = task_module.TASKS_ROOT / args.session_id
    tf = src / "task.json"
    if not tf.is_file():
        raise SystemExit(f"会话不存在：{src}")
    data = json.loads(tf.read_text(encoding="utf-8"))

    if args.align_split_state:
        rounds = data.get("rounds") or []
        will = [int(r.get("seq") or 0) for r in rounds
                if int(r.get("seq") or 0) <= max(
                    [int(x.get("seq") or 0) for x in rounds if x.get("domains")] or [0])
                and str(r.get("split_state") or "") != "ready"]
        print(f"会话 {args.session_id}")
        print(f"  落树最晚的轮：R{max([int(x.get('seq') or 0) for x in rounds if x.get('domains')] or [0])}"
              f"；要对齐成 ready 的轮：{will or '（无）'}")
        if not args.apply:
            print("（演练：要真改，加 --apply）")
            return 0
        stamp = time.strftime("%Y%m%d-%H%M%S")
        shutil.copy2(tf, src / f"task.json.bak-{stamp}")
        print(f"已备份：{src / f'task.json.bak-{stamp}'}")
        changed_seqs = _align_split_state(rounds)
        data.setdefault("history", []).append({
            "time": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "kind": "maintenance",
            "detail": "记录对齐："
                      + "、".join(f"R{s}" for s in changed_seqs)
                      + " 的分域状态恢复为 ready（它们本来就在落树那一批的材料里，"
                        "前面的手工重建误清成空）",
        })
        tf.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已对齐：{changed_seqs or '（无）'}")
        return 0

    stale = [h for h in (data.get("history") or []) if _stale(h)]
    print(f"会话 {args.session_id}")
    print(f"  history 共 {len(data.get('history') or [])} 条，其中机制流水带旧措辞/手工注解 "
          f"{len(stale)} 条要清：")
    for h in stale[:8]:
        print(f"    · {h.get('time', '')[-8:]} [{h.get('kind')}] {str(h.get('detail'))[:90]}")
    if len(stale) > 8:
        print(f"    · …另 {len(stale) - 8} 条")
    desc_hits = sum(
        1 for r in (data.get("rounds") or []) for d in (r.get("domains") or [])
        if isinstance(d, dict) and _fix_text(str(d.get("description") or ""))
        != str(d.get("description") or "")
    )
    print(f"  轮上域树说明文字里的旧措辞：{desc_hits} 处（改成新措辞，名字与结构不动）")
    print(f"  保留：对话/账单/结构（轮上域树 {sum(1 for r in data.get('rounds') or [] if r.get('domains'))} 轮"
          f"、注册表 {len(data.get('registry') or [])} 条）")
    if not args.apply:
        print("（演练：要真清，加 --apply）")
        return 0

    stamp = time.strftime("%Y%m%d-%H%M%S")
    shutil.copy2(tf, src / f"task.json.bak-{stamp}")
    arc = task_module.TASKS_ROOT / ".archive" / f"{args.session_id}-{stamp}"
    arc.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, arc)
    print(f"已备份：{src / f'task.json.bak-{stamp}'}")
    print(f"已归档整目录：{arc}")

    data["history"] = [h for h in (data.get("history") or []) if not _stale(h)]
    desc_n = _scrub_domains(data.get("rounds") or [])
    for e in (data.get("registry") or []):
        if isinstance(e, dict):
            v = str(e.get("description") or "")
            if v and _fix_text(v) != v:
                e["description"] = _fix_text(v)
    tf.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已清 {len(stale)} 条机制流水；域树/注册表说明文字改了 {desc_n} 处")
    return 0


if __name__ == "__main__":
    sys.exit(main())
