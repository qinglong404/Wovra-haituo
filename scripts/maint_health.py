"""维护健康体检（常驻仪器，零 LLM、只读）。

为什么常驻而不是临时脚本（2026-09-11 用户拍板，worklog §25）：同一批数字
（装配地板、折叠档成本、触发判定、缓存命中、账本体量）在会话里被反复
手写临时脚本量了十几遍，每次都重写、还常因输出过长被截断而重跑。仪器
写一次，之后一条命令出结论——这是省步数的正道：把取证固化成工具，而不是
每次重新发明。

用法：

    uv run --no-sync python scripts/maint_health.py            # 最近更新的会话
    uv run --no-sync python scripts/maint_health.py <task_id>

纪律：真实会话**只读**——先复制到临时 TASKS_ROOT 再加载，绝不改动 tasks/
（§13.2 教训：活跃会话的进程内存握着旧 rounds，手动改盘会被覆盖）。
"""

from __future__ import annotations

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

import tempfile
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from wovra import economics as economics_module  # noqa: E402
from wovra import split_lifecycle as split_lifecycle_module  # noqa: E402
from wovra import task as task_module  # noqa: E402
from wovra import tokens as tokens_module  # noqa: E402
from wovra import views as views_module  # noqa: E402
from wovra.agent import Agent  # noqa: E402
from wovra.agent.support import state_render_budget  # noqa: E402
from wovra.task import Task, _MODEL_SIDE_SECTIONS  # noqa: E402

REAL_TASKS = REPO / "tasks"


def _latest_task_id() -> str:
    cands = [
        p for p in REAL_TASKS.glob("*/task.json")
        if p.parent.name not in ("", ".")
    ]
    if not cands:
        raise SystemExit("tasks/ 下没有会话")
    return max(cands, key=lambda p: p.stat().st_mtime).parent.name


def _load_copy(task_id: str, tmp: Path) -> Task:
    src = REAL_TASKS / task_id
    if not src.exists():
        raise SystemExit(f"会话不存在: {task_id}")
    shutil.copytree(src, tmp / task_id, dirs_exist_ok=True)
    task_module.TASKS_ROOT = tmp
    return Task.load(task_id)


def _parse_llm_calls(task: Task) -> dict[str, list[int]]:
    """从 history 的 llm_call 记录里取 (prompt, cached)，按用途分组。"""
    out: dict[str, list[int]] = {}
    for h in task.history or []:
        if h.get("kind") != "llm_call":
            continue
        detail = str(h.get("detail") or "")
        purpose = detail[1:].split("]")[0] if detail.startswith("[") else "?"

        def _num(key: str) -> int:
            idx = detail.find(f"{key}=")
            if idx == -1:
                return 0
            raw = detail[idx + len(key) + 1:].split()[0].replace(",", "")
            try:
                return int(raw)
            except ValueError:
                return 0

        out.setdefault(purpose, []).append((_num("prompt"), _num("cached")))  # type: ignore[arg-type]
    return out  # type: ignore[return-value]


def report(task_id: str) -> None:
    with tempfile.TemporaryDirectory(prefix="wovra-health-") as td:
        tmp = Path(td)
        task = _load_copy(task_id, tmp)
        agent = Agent(llm=SimpleNamespace(model="stub"), tools=[], task=task)
        from wovra.agent import note as note_module

        # 分桶（V4 口径，2026-09-22 改）：装配里只有三种历史字节——段落档
        # （`note`：用户原话逐字 ＋ 一句话）、没写成段落的轮原文、以及尾部信封。
        # 旧链路那套"包住 `_render_compact`/`_render_collapsed` 记账"随对照组删除
        # 一并取消：那两个渲染器已无调用点，包装它只会数出恒为 0 的桶。
        sizes = {"notes": 0}
        rounds = {"notes": 0}
        # 系统人设（真实口径：cli.prompt 的 managed 提示词 + 工作区 AGENTS.md）
        try:
            from wovra.cli.prompt import _system_prompt
            agent.system_prompt = _system_prompt("managed")
        except Exception:  # noqa: BLE001
            pass
        msgs = agent._assemble_messages()
        # 分桶直接量装配输出本身（不靠估计反推）——把每条消息按角色/来源归类
        import os as _os
        if _os.environ.get("WOVRA_HEALTH_DEBUG"):
            ranked = sorted(
                ((Agent._estimate_messages([m]), m) for m in msgs),
                key=lambda x: -x[0],
            )
            print(f"[debug] 消息数 {len(msgs)}")
            for est, m in ranked[:8]:
                head = str(m.get("content") or "")[:70].replace("\n", " ")
                print(f"[debug]   {est:>7,} tok  {m.get('role')}  {head}")

        total = agent.last_context_estimate
        system_tok = tokens_module.estimate(agent.system_prompt or "")
        # V4（2026-09-22）：装配只有一份（所有 agent 共用的共享历史），不再有
        # "主 agent 只看到自己那桶"那回事——`total` 就是装配全量。旧的"临时关掉
        # 开关再装一次拿全量基线"随之取消（开关本身已随对照组删除）。
        legacy_total = total
        past = [r for r in task.rounds if r is not agent.current_round]
        # **V4 口径**（2026-09-22 改）：装配里只有三种历史字节——段落档（note）、
        # 没写成段落的轮原文、尾部信封。判据与装配逐字一致：
        #   * `end_state == "open"` 的轮**不进任何视图的历史**（只算进正在干的那个
        #     agent 的当前轮）；
        #   * `note_state == "done"` 且（`folded` 或本视图就是主 agent）→ 按段落进
        #     （主 agent 只做路由，写成 note 就提前按段落渲染，不等折档）；
        #   * 其余轮原文全量（分辨率损失只允许来自整理，不来自装配）。
        # 段落档用 `note.est_note_tokens` 估（＝用户原话逐字 ＋ 一句话）——"用户原文"
        # 这一桶已在其中，不再单列（单列就是重复计数）。
        view_name = agent._active_view()
        router_only = str(view_name or "") == views_module.MAIN_AGENT_ID
        note_rounds, raw_rounds, open_rounds = [], [], []
        for r in past:
            if str(r.get("end_state") or "") == "open":
                open_rounds.append(r)
            elif (str(r.get("note_state") or "") == "done"
                    and (r.get("folded") or router_only)):
                note_rounds.append(r)
            else:
                raw_rounds.append(r)
        for r in note_rounds:
            sizes["notes"] += note_module.est_note_tokens(r)
            rounds["notes"] += 1
        raw_msgs = [e["message"] for r in raw_rounds for e in r["events"]]
        raw_tok = Agent._estimate_messages(raw_msgs) if raw_msgs else 0
        # 当前开放轮（轮内赦免的追加消息）
        cur_tok = Agent._estimate_messages(agent._current_round_messages()) if agent.current_round else 0

        # 信封直接量两桶（账本 ＋ todo）；文件地图 V4 不注入（见装配注释），
        # 身份卡/职责表/执行者索引/路由依据/传话取件量少且随状态变，
        # 归入下面的"信封差额"一起看。
        state_tok = tokens_module.estimate(
            task.get_state().render(state_render_budget(), sections=_MODEL_SIDE_SECTIONS)
        )
        todo_tok = tokens_module.estimate("\n".join(agent._todo_tail_lines()))
        envelope = state_tok + todo_tok
        floor = total - raw_tok

        watermark = agent._org_watermark
        grace = agent._org_grace
        seq = task.rounds[-1]["seq"] if task.rounds else 0
        # 上次换档落地的轮：V4 只认 `folded`（`org_state` 那套已停用）
        last_fold = max(
            (int(r["seq"]) for r in task.rounds
             if r.get("folded") and r.get("seq")),
            default=0,
        )
        below = total < watermark
        in_grace = seq <= grace
        if below:
            verdict = f"不触发（未达线，还差 {watermark - total:,}）"
        elif in_grace:
            verdict = f"不触发（宽限期内，R{grace} 前全豁免）"
        else:
            verdict = "**到线 → 下一轮闭合即换档**（换档不设冷却：只在到线时发生）"
            # 旧链路的"最小间隔"随整理那一路停用，口径见 `_advance_fold_line`

        state = task.get_state()
        model_side = state.render(state_render_budget(), sections=_MODEL_SIDE_SECTIONS)
        counts = {f: len(getattr(state, f) or []) for f in _MODEL_SIDE_SECTIONS}

        # 自洽性校验（**仪器给错数比没数更糟**）：分项之和不得超出装配总量——
        # 超出就是漏项或重复计数（旧链路就踩过"段落被数两遍"）。差额是尾部那些
        # 没单列的东西：身份卡/职责表/执行者索引/路由依据/传话/附件/眼睛图片。
        parts = system_tok + sizes["notes"] + raw_tok + cur_tok + envelope
        gap = total - parts
        flag = "OK" if gap >= 0 else f"**分项之和超出装配 {abs(gap):,} tok——口径有漏项或重复计数**"

        print(f"会话 {task_id}　轮 {seq}（未整理原文 {len(raw_rounds)} 轮）　"
              f"org 代次 {agent._org_generation}")
        print("── 触发判定 ──")
        print(f"本轮装配口径（active_view {view_name}）{total:,} / "
              f"触发线 {watermark:,}　→ {verdict}")
        print(f"宽限 {grace} 轮　上次换档 R{last_fold or '-'}")
        print("── 地板构成（装配总估算拆分）──")
        print(f"合计 {total:,}　system {system_tok:,}　"
              f"段落档 {sizes['notes']:,}（{rounds['notes']} 轮）　"
              f"未整理原文 {raw_tok:,}（{len(raw_rounds)} 轮）")
        print(f"信封 {envelope:,}（账本 {state_tok:,} / todo {todo_tok:,}）"
              f"　其他尾部 {max(gap, 0):,}　{flag}")
        # **逐轮明细**（2026-09-17 加）：用户问"整理完怎么还这么大"时，答案永远在
        # "哪一轮没折"上——给出未折轮的原文体量与它折成段落后的大小（差额就是
        # 整理能省下的量），比只有总数好查。
        if raw_rounds:
            print(f"── 未整理轮的体量（{len(raw_rounds)} 轮；整理压的就是这些）──")
            ranked = sorted(
                raw_rounds,
                key=lambda r: -Agent._estimate_messages(
                    [e.get("message") or {} for e in r.get("events") or []]
                ),
            )
            for r in ranked[:6]:
                raw = Agent._estimate_messages(
                    [e.get("message") or {} for e in r.get("events") or []]
                )
                seg = note_module.est_note_tokens(r)
                share = raw / max(total, 1)
                note = "（没产物，不折）" if str(r.get("note_state") or "") != "done" else ""
                print(f"  R{r.get('seq')}：原文 {raw:,} → 段落 {seg:,}"
                      f"　占上下文 {share:.0%}{note}")
            if len(ranked) > 6:
                print(f"  …另 {len(ranked) - 6} 轮（其余都小）")
        print(f"当前开放轮 {cur_tok:,}（{'进行中' if agent.current_round else '无'}）"
              + (f"　另有 {len(open_rounds)} 个开放轮不进历史（别人的在飞工作）"
                 if open_rounds and not agent.current_round else ""))
        # ── 折叠判定（2026-09-22 改口径：四成线触发、只保留近 N 轮）──
        # 直接调运行时那份 `_fold_window_plan`（纯函数、不改状态）——**同一份代码**，
        # 不会出现"仪器说该折、运行时没折"。用户问"为什么还没折叠"时答案就在这行。
        folded_line = int(0.4 * watermark)
        keep = agent._fold_keep_rounds()
        closed = [r for r in task.rounds
                  if str(r.get("end_state")) == "completed"]
        if closed:
            staged, after, why = agent._fold_window_plan(closed, total, keep)
            print("── 折叠判定（四成线触发；折叠＝更早的轮只留用户输入）──")
            print(f"触发：{'四成线' if total >= folded_line else '无'}"
                  f"（公共线 {total:,} / 四成线 {folded_line:,}＝水位 × 40%）")
            print(f"保留窗口：最近 {keep} 轮（`WOVRA_FOLD_KEEP_ROUNDS`）")
            if staged:
                seqs = "、".join(f"R{int(r['seq'])}" for r in staged[:8])
                more = "" if len(staged) <= 8 else f"…（共 {len(staged)} 轮）"
                print(f"会折叠：{seqs}{more}（只留用户输入）")
                print(f"折叠后 ≈{after:,}（省 {max(total - after, 0):,}）；{why}")
            else:
                print(f"**不会折叠**：{why}")
        # 地板＝装配总量 − 未整理原文（"不管料多少都固定背着的那坨"）。
        # V4 下装配只有一份（共享历史），故分母就是 `total`（旧"材料口径"取消）。
        print(f"地板（装配 {legacy_total:,} − 未整理原文）= {floor:,}"
              f"　占触发线 {floor / watermark:.0%}")
        print("── 缓存命中（全历史 llm_call）──")
        calls = _parse_llm_calls(task)
        if not calls:
            print("（无 llm_call 记账）")
        for purpose, pairs in sorted(calls.items()):
            p = sum(x[0] for x in pairs)
            c = sum(x[1] for x in pairs)
            rate = f"{c / p:.1%}" if p else "—"
            print(f"{purpose}: {len(pairs)} 次　prompt {p:,}　cached {c:,}　命中 {rate}")
        print("── 模型侧账本 ──")
        print(f"render {len(model_side):,} 字符（预算 {state_render_budget():,}）"
              f"　分片保留 {counts}")
        all_counts = {
            f: len(getattr(state, f) or [])
            for f in ("goal", "current_status", "completed", "decisions", "known_issues",
                      "open_questions", "escalations", "experiments", "constraints")
        }
        print(f"全量条目 {all_counts}")
        print("── 域视图 ──")
        try:
            built = views_module.build_views(
                task.rounds, task.get_state(), registry=task.registry
            )
            verify = built.get("completeness") or {}
            views = built.get("views") or {}
            sizes_tok = [v.get("est_tokens", 0) for v in views.values()]
            span = f"{min(sizes_tok):,}–{max(sizes_tok):,}" if sizes_tok else "—"
            print(f"域 {len(views)}　块 {len(built.get('index') or {})}　"
                  f"归属完整 {verify.get('ok')}　缺归属 {len(verify.get('missing') or [])}　"
                  f"视图体量 {span} tok")
            # 逐层分域的机械判据（各视图自身体量 + 是否到自己的水位）
            marks = views_module.view_watermarks(
                task.rounds, task.get_state(), registry=task.registry,
                watermark=watermark,
            )
            # 分档前/后对照（同一份材料的 A/B：临时关掉折叠再派生一次）——
            # 跨会话比数没有意义（域树与轮数都会变），必须同一材料两次派生。
            real_is_folded = views_module.is_folded
            try:
                views_module.is_folded = lambda r, k: False
                raw = views_module.view_watermarks(
                    task.rounds, task.get_state(), registry=task.registry,
                )
            finally:
                views_module.is_folded = real_is_folded
            raw_sizes = [int(m.get("tokens") or 0) for m in raw.values()]
            raw_span = (f"{min(raw_sizes):,}–{max(raw_sizes):,}"
                        if raw_sizes else "—")
            total_now = sum(int(m.get("tokens") or 0) for m in marks.values())
            total_raw = sum(raw_sizes)
            saved = total_raw - total_now
            pct = (saved / total_raw) if total_raw else 0.0
            print(f"视图体量（分档前 {raw_span} tok → 分档后 {span} tok）："
                  f"合计 {total_raw:,} → {total_now:,}（省 {saved:,}，{pct:.1%}）")
            # 逐视图明细 + 主 agent 份额（2026-09-12 加）：此前只打区间，主 agent
            # 落在区间哪里看不见，读者会把「区间」读成「份额」——用户追问
            # 「刚分域完主 agent 一定最小，现在是咋回事」正是这么来的。
            # 口径提醒：这是**材料层**份额；装配层主 agent 仍走全量（§38.4-2）。
            detail = "｜".join(
                f"{n} {int(m.get('tokens') or 0):,}"
                for n, m in sorted(
                    marks.items(), key=lambda x: -int(x[1].get("tokens") or 0)
                )
            )
            main_tok = int(
                (marks.get(views_module.MAIN_AGENT_ID) or {}).get("tokens") or 0
            )
            main_share = (main_tok / total_now) if total_now else 0.0
            print(f"逐视图（材料口径）：{detail}")
            print(f"主 agent 份额（材料口径）：{main_tok:,} / {total_now:,} = {main_share:.1%}")
            # 主 agent 桶构成（2026-09-12 加，用户追问「刚分域完主 agent 一定最小，
            # 现在是咋回事」）：桶里装的到底是什么？口径上它应只收「环境准备 +
            # 独立思想（保底块）+ 用户块 + 不属于任何域的文件块」。若"未覆盖
            # 文件"占大头，说明涨的不是主 agent 的定位，而是**分域的覆盖不全**。
            main_view = views.get(views_module.MAIN_AGENT_ID) or {}
            _idx = built.get("index") or {}
            _ent = views_module._file_domain_entries(built.get("domains") or [])
            buckets = {"环境": 0, "用户": 0, "保底": 0, "未覆盖文件": 0, "其他": 0}
            for bid in main_view.get("own_ids") or []:
                item = _idx.get(str(bid))
                if item is None:
                    buckets["其他"] += 1
                    continue
                b = item["block"]
                kind = str(b.get("kind") or "")
                path = str(b.get("file") or "")
                if kind == "environment":
                    buckets["环境"] += 1
                elif kind == "user":
                    buckets["用户"] += 1
                elif kind == "fallback":
                    buckets["保底"] += 1
                elif kind == "file" and not views_module._match_domain(path, _ent):
                    buckets["未覆盖文件"] += 1
                else:
                    buckets["其他"] += 1
            print("主 agent 桶构成：" + "｜".join(
                f"{k} {v} 块" for k, v in buckets.items() if v
            ))
            # 覆盖缺口改成单一口径来源（`views.coverage_gap`，与运行时喂给分域
            # 模型的硬数据同一函数）——仪器与机制不再各算一份（worklog §44）。
            gap = views_module.coverage_gap(
                built.get("domains"), task.rounds,
                index=_idx, owners=built.get("owners"),
            )
            pub = [str(p) for p in (getattr(task, "public_files", None) or [])]
            if pub:
                print(f"公共文件 {len(pub)} 个（**活性**文件没有归属：谁都能先动手，"
                      "第一次写/改的 agent 得所有权）："
                      + "、".join(pub[:12]) + ("…" if len(pub) > 12 else ""))
            uncovered = list(gap.get("uncovered") or [])
            if uncovered:
                print(f"未覆盖文件 {len(uncovered)} 个（未落在任何域 file_domains 下）："
                      + "、".join(uncovered[:12])
                      + ("…" if len(uncovered) > 12 else ""))
            ol = gap.get("overlapped_rounds") or []
            if ol:
                counts = gap.get("round_domain_counts") or {}
                print(f"多域共命轮 {len(ol)} 轮（≥2 域同时命中同一轮，"
                      "父子域重叠/分域过细的信号）："
                      + "、".join(f"R{s}({counts.get(s, 0)}域)" for s in ol[:12]))
            # 水位与经济判据一律用**装配口径**——与运行时同一函数、同一算法
            # （`Agent._view_assembly_watermarks`）：材料口径只用于上面那行对照。
            # 2026-09-12 订正：此前这里用材料口径，于是同一份材料打出"值得拆"
            # 而按装配口径应为负（worklog §44.3-3）。
            try:
                asm_marks = agent._view_assembly_watermarks(
                    built.get("domains") or [], watermark
                )
            except Exception as error:  # noqa: BLE001——退回材料口径并标注
                print(f"（装配口径派生失败，退回材料口径：{error!r}）")
                asm_marks = marks
            asm_detail = "｜".join(
                f"{n} {int(m.get('tokens') or 0):,}"
                + ("（降级）" if m.get("degraded") else "")
                for n, m in sorted(
                    asm_marks.items(), key=lambda x: -int(x[1].get("tokens") or 0)
                )
            )
            print(f"逐视图（装配口径）：{asm_detail}")
            over = [n for n, m in asm_marks.items()
                    if m.get("over") and n != views_module.MAIN_AGENT_ID]
            print(f"视图水位（阈值 {watermark:,}）："
                  f"{len(marks)} 个视图，到自身水位 {len(over)} 个"
                  + (f"——{'、'.join(over)}（考虑在内部再分一层）" if over else ""))
            # 经济判据（零 LLM 机械算式，plan §13.3）
            assessed = economics_module.assess_from_watermarks(total, asm_marks)
            for line in economics_module.format_lines(assessed):
                print(line)
            actions = split_lifecycle_module.plan(
                views_module.latest_domains(task.rounds), task.registry, asm_marks,
                b_before=total,
            )
            for line in split_lifecycle_module.summary_lines(actions):
                print(line)
            # 路由粘滞率（active_view 落盘序列；开关关闭时全为 A，等于零信息）
            seq_views = [
                str(r.get("active_view") or views_module.MAIN_AGENT_ID)
                for r in task.rounds
            ]
            switches = sum(
                1 for a, b in zip(seq_views, seq_views[1:]) if a != b
            )
            sticky = (len(seq_views) - switches) / len(seq_views) if seq_views else 0.0
            print(f"active_view 序列 {len(seq_views)} 轮　切换 {switches} 次　"
                  f"粘滞率 {sticky:.1%}（目标 >80%）")
            # 视图装配 A/B：各 agent 的**真实字节**（未 fork 量共享装配、已 fork 量
            # 自己的基线），分母＝装配总量（V4 只有一份），两边都扣当前轮。
            base = max(legacy_total - cur_tok, 1)
            rows = []
            for name in sorted(
                views, key=lambda n: -int((views[n] or {}).get("est_tokens") or 0)
            ):
                if len(rows) >= 5:
                    break
                try:
                    view_msgs = (agent._fork_baseline(name, agent.rounds)
                                 or agent._assemble_messages(deliver=False))
                except Exception as error:  # noqa: BLE001
                    rows.append(f"{name}：派生失败 {error!r}")
                    continue
                if not view_msgs:
                    rows.append(f"{name}：无产物降级")
                    continue
                tok = max(Agent._estimate_messages(view_msgs) - cur_tok, 0)
                rows.append(f"{name} {tok:,}（{tok / base:.0%}）")
            if rows:
                print(f"视图装配 A/B（分子=各 agent 真实字节；装配总量"
                      f"{base:,} tok ＝100%，已扣当前轮）：" + "　".join(rows))
            # 隔离否定断言（真实会话材料，步 2 验收第 2 条的后半句）：
            # **每个视图**（含主 agent）字节里，非本视图的块 ID、块描述、
            # 轮号零出现；本视图块 ID 保留（expand_history 的锚）。
            index = built.get("index") or {}
            leaks: list[str] = []
            kept = 0
            for name, view in views.items():
                text = str(view.get("text") or "")
                own = {str(b) for b in (view.get("own_ids") or [])}
                kept += len(own & {str(b) for b in index})
                for bid, item in index.items():
                    if str(bid) in own:
                        continue
                    # **按渲染形态**判，不用裸子串：`R1-B1` 是 `R1-B10` 的
                    # 子串，裸包含会报出一堆假泄漏（本仪器第一版就踩了：
                    # 64 条"泄漏"里绝大多数是这种前缀假阳性）。
                    # 块在视图里的渲染形态恒为 `▸ {bid}（…`。
                    if f"{bid}（" in text:
                        leaks.append(f"{name} 泄漏块 ID {bid}")
                        continue
                    summary = str(item.get("summary") or "")
                    if len(summary) >= 8 and summary in text:
                        leaks.append(f"{name} 泄漏块描述 {bid}")
                # 非本域轮号：本视图的命中轮号集合之外，不应出现轮头行。
                # **行锚定**判定：轮头在视图里的渲染形态是**独占一行**的
                # `[R{seq}]`（或合并组锚点 `[R1-2]`）。不能用裸包含——块描述
                # 文本里可能引用字面 `[R2]`（instrument 第一版就报出一条
                # 假泄漏：R70-B20 的描述里引用了测试断言原文）。
                hit_seqs = {
                    int(item["seq"]) for bid, item in index.items()
                    if str(bid) in own and item.get("seq")
                }
                head_lines = {
                    line.strip() for line in text.splitlines()
                    if line.strip().startswith("[R")
                }
                for r in task.rounds:
                    seq = r.get("seq")
                    if not seq or int(seq) in hit_seqs:
                        continue
                    if f"[R{seq}]" in head_lines:
                        leaks.append(f"{name} 泄漏轮头 R{seq}")
            print(f"隔离否定断言：子视图 {len(views) - 1} 个，"
                  f"泄漏 {len(leaks)} 条"
                  + ("　" + "；".join(leaks[:4]) if leaks else "（干净）")
                  + f"　本域块 ID 保留 {kept} 个")
        except Exception as error:  # noqa: BLE001——体检不该因某节不可用而失败
            print(f"（域视图不可用：{error!r}）")


def main() -> int:
    args = sys.argv[1:]
    task_id = args[0] if args else _latest_task_id()
    report(task_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
