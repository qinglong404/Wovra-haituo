"""Agent 维护管线：水位批量整理（organization）、分域分析（split）、
暂存与 promote、baseline 阈值压缩。整理 = 一次追加式对话，分域是它的
纯追加延续。
"""
import json
import os
import re
import threading
import time
from typing import Iterable, Optional
from .. import blocks as blocks_module
from .. import pathmatch as pathmatch_module
from .. import economics as economics_module
from .. import lifecycle as lifecycle_module
from .. import registry as registry_module
from .. import split_lifecycle as split_lifecycle_module
from .. import views as views_module
from ..tools import safety as safety_module
from . import note as note_module
from .support import (
    MODE_MANAGED,
    _clip_quote,
    _split_retry_limit,
    end_state_is_closed,
    end_state_is_open,
    maint_tools,
)
from .prompts import (
    _FORMAT_DISCIPLINE,
    _ROUND_NOTE_INSTRUCTION,
    _SPLIT_LIVE_INSTRUCTIONS,
)


_SPLIT_SUBMIT_TOOL = "submit_domains"

_ROUND_NOTE_SUBMIT = "submit_round_notes"


def _drop_domain_by_identity(domains: list, node: dict) -> bool:
    """从 `domains` 里删掉**这一个对象**（按 `is`，不按 `==`），返回删没删到。

    为什么不用 `list.remove`（2026-09-18 实测事故的同一类隐患）：`remove` 比的是
    **相等**——产物里两个节点内容完全一样（同名、同文件）时，它会删掉**列表里第一个
    等值项**，也就是把想留下的那个删了、想删的留下了，而且**一声不响**。
    另一个坑是"删两次"：同一个对象第二次 `remove` 直接抛 ValueError，整批分域失败
    （会话 `20260918-104931-987e97` 那次就是这么炸的）。
    按身份删两个坑都没有：删不到就返回 False，由调用方决定要不要留痕。
    """
    for i, d in enumerate(domains):
        if d is node:
            domains.pop(i)
            return True
    return False


def _split_live_prompt(live_lines: list[str], co_lines: list[str],
                       domain_lines: list[str] | None = None,
                       focus: tuple[str, list[str]] | None = None) -> str:
    """V4 分域调用的指令文本（**生产与排练脚本共用这一份**，口径不会走岔）。

    `live_lines` = 活性文件清单（路径 ＋ 首行说明，代码取）；
    `co_lines` = 同轮共现事实（同一轮里一起被动过的文件——那是一条活）；
    `focus` = `(满的那条线, 它的文件)`：代码判"这条线要往下分"时给，只加一段
    落点说明（**分不分由代码定，模型只画树**）。
    """
    text = ("[分域结构指令]\n以上是本会话的完整上下文。\n\n"
            "[活性文件]\n" + "\n".join(live_lines) + "\n")
    if co_lines:
        text += ("\n[同轮共现]（同一轮里一起动过的文件——那是一条活，别分成两个域）\n"
                 + "\n".join(co_lines) + "\n")
    if domain_lines:
        text += ("\n[现有域]（**名字即身份**：这些名字原样沿用，只能新增或再分一层）\n"
                 + "\n".join(domain_lines) + "\n")
    if focus and focus[0]:
        name, files = focus[0], list(focus[1] or [])
        text += (f"\n[这一批往下分的线]「{name}」已到自身水位，要把它拆成两条以上："
                 + "、".join(files[:12]) + ("…" if len(files) > 12 else "")
                 + f"\n只动「{name}」这一支（分出来的用 `{name}-1`/`{name}-2`），"
                 "其它域的名字与范围原样沿用。\n")
    # 格式纪律摆在指令**之前**（提交那句收尾）：模型最后读到的是"调 submit_domains
    # 提交"，而畸形 JSON 的预防紧挨着它——与旧整理路同序。
    return text + "\n" + _FORMAT_DISCIPLINE + _SPLIT_LIVE_INSTRUCTIONS


def _scan_value_end(text: str, start: int) -> int:
    """从 text[start]（应为 `{` 或 `[`）扫到配对收尾的下标；被截断（扫到结尾）返回 -1。

    字符串/转义感知——产物里带 `}` 的路径、JSON 里的引号都不会骗过它。
    """
    stack: list[str] = []
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append(ch)
        elif ch in "}]":
            if not stack:
                return -1
            stack.pop()
            if not stack:
                return i
    return -1


def _salvage_state_json(text: str) -> dict | None:
    """**截断/坏 JSON 的抢救式解析**（2026-09-15）。

    分域/整理产物动辄一两万字符，模型输出撞端点预算就被截断 → `json.loads` 失败。
    这里**逐个元素**抠：`domains` 数组里写完的节点照收、丢掉没写完的尾巴；
    `unassigned` / `split_assessment` / `responsibilities` 按对象抠。

    ⚠ **用途已变**（2026-09-15 用户拍板"错误分域不如不分域"）：抢救结果**不再**
    拿去落地——残树落下去就是错的域树与错的 agent。现在它只用来**诊断与报告**
    （`_extract_domains` 数一下"抢救出几个节点"就丢弃产物、本次不分域）。
    """
    import json as _json

    src = str(text or "")
    out: dict = {}
    for key in ("domains", "unassigned", "split_assessment", "responsibilities"):
        m = re.search(r'"' + key + r'"\s*:\s*([\[{])', src)
        if not m:
            continue
        start = m.start(1)
        end = _scan_value_end(src, start)
        if end > 0:
            try:
                out[key] = _json.loads(src[start:end + 1])
                continue
            except ValueError:
                pass
        if m.group(1) != "[":
            # 截断的**对象**：职责表（`{"节点名": "职责", …}`）走这条——逐个抠
            # 写完整的键值对，丢掉没写完的尾巴。它是产物的**最后一节**，于是
            # "被截断"只损失几条描述（描述本就有文件开头兜底），树完好无损。
            pairs: dict = {}
            for pm in re.finditer(
                    r'"((?:[^"\\]|\\.)*)"\s*:\s*"((?:[^"\\]|\\.)*)"', src[start:]):
                try:
                    pairs[_json.loads('"' + pm.group(1) + '"')] = _json.loads(
                        '"' + pm.group(2) + '"')
                except ValueError:
                    continue
            if pairs:
                out[key] = pairs
            continue
        # 截断的数组：逐个抠完整的元素
        items: list = []
        i = start + 1
        while i < len(src):
            j = src.find("{", i)
            if j < 0:
                break
            e = _scan_value_end(src, j)
            if e < 0:
                break
            try:
                items.append(_json.loads(src[j:e + 1]))
            except ValueError:
                pass
            i = e + 1
        if items:
            out[key] = items
    return out or None


class SplitCoverageError(RuntimeError):
    """分域漏认领：有文件块没有任何域要它（用户口径 2026-09-13）。

    "现在如果分域完主 agent 有文件，直接给我报错，不要往下进行了。"
    这类失败**必须约束住**（不只是记一笔）：产物不 promote、本批轮回入水位下批重做，
    否则轮已被整理标 `done`、分域再也不会重跑——"主 agent 有文件"就永远留在那儿。
    """


# 分域阶段的带诊断重发要求（2026-09-11）：submit_domains 同样
# 面临超长截断（指令里明确写了"必须在单次响应内完整输出"），失败
# 只留痕、无恢复路径就是已知风险却没有第二跳。
_SPLIT_REPAIR_HINT = (
    "上一条 submit_domains 的参数不是可用产物（不是合法 JSON，或截断成空壳），"
    "本次分域分析作废，已保守按不可分处理。\n"
    "诊断：{evidence}\n\n"
    "请重新调用 submit_domains 提交（唯一出口，正文说明不采纳）。要求：\n"
    "1. 参数必须是**单个合法 JSON 对象**：严格双引号、无尾随逗号、无未转义"
    "控制字符；\n"
    "2. 文本里不要使用英文双引号——需要引用时用中文引号「」或“”；\n"
    "3. 内容与上次一致（同样的域与块归属），只修正格式；"
    "参数必须在**单次响应内完整输出**，超长截断会令整个分析作废。"
)

# 结算阶段的带诊断重发要求（2026-09-23）：submit_round_notes 与
# submit_domains 同源风险（超长截断、JSON 不合法），此前只有留痕、
# 无第二跳——与 org/split 不对称（产物整批丢弃，原文顶着等下一批）。
# 这一跳只重发一次，messages 一字不动、只追加（骑满前缀缓存）。
_NOTE_REPAIR_HINT = (
    "上一条 submit_round_notes 的参数不是可用产物（不是合法 JSON，或截断成空壳），"
    "这批结算作废，已保守按「没写成」处理。\n"
    "诊断：{evidence}\n\n"
    "请重新调用 submit_round_notes 提交（唯一出口，正文说明不采纳）。要求：\n"
    "1. 参数必须是**单个合法 JSON 对象**：严格双引号、无尾随逗号、无未转义"
    "控制字符；\n"
    "2. 文本里不要使用英文双引号——需要引用时用中文引号「」；\n"
    "3. 内容与上次一致（同样的轮与句子），只修正格式；"
    "参数必须在**单次响应内完整输出**，超长截断会令整批作废。"
)

# 轻量 JSON 修复用（见 _MaintenanceMixin._loads_lenient）
_BAD_ESCAPE = re.compile(r"\\(?![\\/\"bfnrtu])")
_TRAILING_COMMA = re.compile(r",(\s*[}\]])")
# 结构引号（串边界/键边界）右侧第一个非空白字符必属于此集合
_QUOTE_CLOSERS = frozenset(":,}]")


def _requote_json(text: str) -> str:
    """给 JSON 串里**未转义的英文双引号**补转义（零 LLM，纯结构判据）。

    实测根因（worklog-20260911.md §11.2）：模型在长中文叙述里直接写英文
    双引号（`于是"读到含'不存在'的文件"整块`），JSON 串提前结束 → 30,740
    字符的整理产物整批作废。

    判据（只看局部上下文，不需要理解语义）：一个引号若是**结构引号**，
    它右侧第一个非空白字符必是 `:`、`,`、`}`、`]`（键结尾或值结尾）；
    否则视为**内容引号**，补 `\\`。`\\` 开头的转义序列整体跳过。

    诚实边界：正文里"引号紧跟逗号"（`他说"好",然后`）会误判为结构引号 →
    修不好 → 解析失败 → 该候选被弃用（**解析就是校验**），退回带诊断重发。
    所以本函数只提高命中率，不承担正确性。
    """
    out: list[str] = []
    i, n = 0, len(text)
    in_string = False
    while i < n:
        ch = text[i]
        if not in_string:
            out.append(ch)
            if ch == '"':
                in_string = True
            i += 1
            continue
        if ch == "\\":                      # 已有转义序列：整体复制
            out.append(text[i:i + 2])
            i += 2
            continue
        if ch == '"':
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            nxt = text[j] if j < n else ""
            if nxt in _QUOTE_CLOSERS or nxt == "":
                out.append('"')             # 结构引号：正常收尾
                in_string = False
            else:
                out.append('\\"')           # 内容引号：补转义
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _strip_trailing_commas(text: str) -> str:
    """去掉尾随逗号（反复到不动点：`[1,,,]` 这类连环要收敛）。"""
    prev = None
    while prev != text:
        prev = text
        text = _TRAILING_COMMA.sub(r"\1", text)
    return text


def _json_candidates(raw: str):
    """按**最小干预优先**给出候选文本，逐个试解析（解析成功即止）。

    顺序即优先级：原样 → 结构引号修复 → 非法转义修复 → 两者叠加 →
    各自再加尾随逗号。先试干预最少的，避免"本来能解析却被改坏"。
    """
    requoted = _requote_json(raw)
    unescaped = _BAD_ESCAPE.sub("", raw)
    base = [
        ("原样", raw),
        ("结构引号修复", requoted),
        ("非法转义修复", unescaped),
        ("引号+转义修复", _requote_json(unescaped)),
    ]
    out = list(base)
    for name, text in base:
        fixed = _strip_trailing_commas(text)
        if fixed != text:
            out.append((name + "＋尾随逗号", fixed))
    return out


class _MaintenanceMixin:

    def _maybe_organize_batch(self) -> None:
        """水位检查：当前上下文窗口体量达阈值且本轮已闭合时，批量入队整理。

        水位口径 = last_context_estimate（最近一次装配的估算，轮闭合时
        即本轮峰值）——不是未整理积压量（2026-09-07 用户拍板）。每次轮
        闭合到水位则收编**全部**未整理轮（2026-09-09 用户拍板：批次上限
        删除，触发只看水位；最老的先整理）。本函数只负责"把产物算出来并
        暂存"；**生效点是轮闭合边界**（`close_round` → `_settle_after_
        maintenance`，§50 用户口径：「分域之后、下一轮对话之前」就落地）。
        过程对用户静默。
        """
        if self.last_context_estimate < self._org_watermark:
            return
        # 保护机制：宽限期（3 轮全豁免）+ 冷却间隔（2026-09-09 用户拍板：
        # 双条件不认可，恢复全豁免——提出 3 轮时已考虑 229 步巨轮，巨轮
        # 在宽限期内同样豁免；代价知情：超水位推迟的整理由冷却后的批次
        # 补上）。窗口保底（紧急折叠）不在豁免范围，是独立的生存线。
        current_seq = self.rounds[-1]["seq"] if self.rounds else 0
        if current_seq <= self._org_grace:
            return  # 宽限期：开头几轮是"解释现状的最小历史"，全豁免
        last_maintained = max(
            (
                r["seq"]
                for r in self.rounds
                if r.get("org_state") == "done"
                or (
                    r.get("org_state") == "pending"
                    and r["seq"] in self._org_inflight
                )
            ),
            default=0,
        )
        if last_maintained and current_seq - last_maintained <= self._org_cooldown:
            # 最小间隔（2026-09-12 用户口径更正：**最少 N 轮内不触发**）。
            # 原实现是 `<`，即"距上次维护满 3 轮就放行"——只安静 2 轮
            # （R35 整理完 → R36 挡、R37 挡、R38 放行），与用户说的
            # "最少 3 轮内不触发"差一轮；且同一份代码里宽限用的是 `<=`
            # （R1-R3 豁免、R4 才放行），两个门不等式方向不一致本属笔误。
            # 改 `<=` 后 R35 整理完 → R36/R37/R38 都挡、R39 才放行。
            #
            # 口径只认"真正维护过"：done（完成）或本进程在飞（pending
            # 且 seq ∈ _org_inflight）。崩溃遗留的 pending（上个进程维护
            # 线程被中断的半程状态）不算已维护——否则间隔把它们当刚维护
            # 过，挡掉本次会话第一次补整理（F 组实证：6 轮 pending 续跑，
            # R7/R8 闭合被连挡，压缩迟迟不开始）。
            return  # 两次维护之间至少安静 _org_cooldown 轮，防高频
        # 写＝水位处**攒批结算**（一批轮一次调用，§6.1），水位只驱动这两件事
        # ＋ 结构树——不再跑整理那一路（org 那套成为历史）。换档在同一次轮闭合里
        # 由 `close_round` 的 `_advance_fold_line` 接手，读的就是刚写下的产物。
        #
        # **异步**（2026-09-17 用户口径："异步吧"）：触发那一刻**批次冻结**、交给后台
        # 线程，用户不必在轮闭合处干等 20–60 秒；跑完后由后台**阻塞补齐**维护期间
        # 聊过的新轮（见 `_catch_up_after_maintenance`）。
        if self.task is not None and not getattr(self.task, "notes_started", False):
            # 第一次水位触发：从今往后"一轮一压缩"（见 `_note_per_round`）
            self.task.notes_started = True
        snapshot = self._maint_snapshot()
        if snapshot is None:
            self._maint_deferred = True
            if self.task is not None:
                # 留痕：推迟要说得清是"推迟"、不是"没跑"（否则事后查不出
                # "为什么没整理"）。装配尾悬空＝工具批次执行中，此刻追加会
                # 接在未回复的 tool_calls 后面（严格端点 400）。
                self.task.record(
                    "maintenance",
                    "水位检查推迟：装配尾悬空（工具批次执行中），结果落盘后补做",
                )
            return
        batch = self._note_pending_rounds()
        if self.task is not None:
            # 与旧链路同格式的"启动/结束"对（serve.maint_state 靠它算"在跑/
            # 跑了多久/收没收尾"）——V4 之前不写，前端维护进度条在 V4 下
            # 从不亮起（2026-09-18 实测："分域炸了，前端也没有提示"）。
            self.task.record(
                "maintenance",
                ("启动：批次 R%d-R%d" % (batch[0]["seq"], batch[-1]["seq"]))
                if batch else "启动：批次（空）",
            )
        if self.async_organization:
            for r in batch:
                self._org_inflight.add(int(r["seq"]))
            self._org_queue.put(("v4", batch, snapshot))
            self._ensure_worker()
            return
        self._settle_round_notes(batch=batch)
        self._maybe_split_v4()
        if self.task is not None:
            self.task.record(
                "maintenance",
                f"结束：v4 批次（同步，结算 {len(batch)} 轮）",
            )
        return
    def organize_backlog(self, *, force: bool = False) -> None:
        """整理未整理轮（同步）。

        两种语义（2026-09-12 分岔，为一个实测缺陷）：

        * `force=True`：**run 模式进程收尾**用——无视水位/宽限/冷却，退出前把
          账补齐（TaskState 才能跟得上下一次自主推进）。一次性进程没有"下一次
          轮闭合"，所以那时唯一的时机就是退出前。
        * 默认（`force=False`）：**走与 `_maybe_organize_batch` 同一套水位闸门**
          （水位 + 宽限 + 冷却）。

        为什么要分岔（现场：会话 20260912-151325-22671f）：C4 网页输入在**每一轮
        之后**调本函数（`serve._run_turn`），而旧实现无视水位 → 网页里"只聊一轮
        就被整理并压缩"：上下文峰值 1.7 万、水位线 10 万，org+split 双调用照样
        发出去（org prompt 22,776 + split 26,310 tok，miss 19,134），且每轮都打断
        一次前缀缓存。CLI 侧的两道门（水位 + 宽限 3 轮）根本不可能在 R1 放行——
        故触发只能来自这里。默认走闸门后，`serve` 侧的调用无需改动即变安全。
        """
        if self.context_mode != MODE_MANAGED or self.task is None:
            return
        if not force:
            # 水位检查本身就是"够不够格整理"的唯一判据（含宽限与冷却），
            # 故不复制一份条件，直接委托——两处口径不可能再走岔。
            self._maybe_organize_batch()
            return
        # 绕开水位闸门，把还没结算的轮一次补齐 ＋ 补一次分域分析。
        # 仍走追加式调用（不动历史字节、不断前缀）。
        self._settle_round_notes()
        self._maybe_split_v4()
        self._settle_after_maintenance()
        return
    def _round_note_enabled(self) -> bool:
        """每轮一段话（V4 §3.2 第一步）是否开启：managed ＋ 有 task ＋ 开关未关。"""
        if self.context_mode != MODE_MANAGED or self.task is None:
            return False
        return (os.environ.get("WOVRA_ROUND_NOTE", "1") or "1").strip().lower() not in (
            "0", "false", "no", "off",
        )

    def _note_failed(self, round_: dict, why: str) -> None:
        """结算失败：只留痕，不重发、不跨轮、不动历史字节（§155）。

        产物没落地的那一轮**不折档**（原文继续顶着），下一批结算自然再收它一次
        ——它从没进过上下文，所以后来的覆盖不算"改写已读内容"（§6.3）。

        **必须同时清 `folded`**（2026-09-24）：折叠可能**先**落盘（`_advance_fold_line`
        判的时候它还是 `done`），之后这批补漏超时又把状态打回 `failed`。此时两条判据
        会打架——装配看 `note_state`（非 done → **给原文全量**，[assembly.py](../assembly.py)），
        而 `folded` 还挂着"只留用户输入"的标记。留着它有两个后果：折叠留痕里
        "公共线 X → ≈Y tok"的**省量是虚的**（实际没省），以及后续若有人按 `folded`
        取数就会读到错的。谁改状态谁负责清（清掉之后重在下一批按正常路径重新折）。
        """
        round_["note_state"] = "failed"
        if str(round_.get("folded") or "") == "users":
            round_.pop("folded", None)
            if self.task is not None:
                self.task.record(
                    "fold",
                    f"R{round_.get('seq')} 结算失败 —— 撤销它的折叠标记"
                    "（该轮退回原文全量，留着标记会让折叠省量虚高）",
                )
        if self.task is not None:
            self.task.record("note", f"R{round_.get('seq')} 结算失败：{why}（不再重发，原文继续顶着）")

    def _note_per_round(self) -> bool:
        """结算节奏：**第一次水位触发之后 = 一轮一压缩**（用户口径 2026-09-22）。

        用户口径："第一次分裂前，按水位，例如 R5 闭合；后无论是否整理完毕、是否分裂，
        都是一轮一压缩。" 判定用**机械信号** `task.notes_started`（第一次水位触发的批次
        已经发出去过）——它比"注册表里出现过非 Main"更早生效：分域失败、产物为空、
        甚至异步还没跑完，从下一轮起也照样一轮一压缩（不必等分域落地）。
        """
        return bool(self.task is not None and getattr(self.task, "notes_started", False))

    def _note_pending_rounds(self) -> list[dict]:
        """已闭合、还没有产物的轮（结算候选，按轮号正序）。

        `failed` 也收——它从没进过上下文（只在留痕里），下一批再收它一次
        不构成"改写已读内容"（§6.3）。
        （2026-09-24 修：这段 docstring 早就这么写，而代码原先只认
        `completed`——文档与实现矛盾。改用 `end_state_is_closed`。）
        """
        return [
            r for r in self.rounds
            if end_state_is_closed(r.get("end_state"))
            and str(r.get("note_state") or "") != "done"
            and int(r["seq"]) not in self._org_inflight
        ]

    def _note_jobs(self, batch: list[dict]) -> list[tuple[dict, dict | None]]:
        """要写的活（轮, 分段｜None）：分域前＝每轮一条，分域后＝**每段**一条。"""
        jobs: list[tuple[dict, dict | None]] = []
        for r in batch:
            if not self._note_per_round():
                jobs.append((r, None))
                continue
            landed = {int(s.get("start") or 0) for s in note_module.note_segments(r)}
            for seg in note_module.executor_segments(r):
                if int(seg["start"]) not in landed:
                    jobs.append((r, seg))
        return jobs

    def _note_complete(self, round_: dict) -> bool:
        """这一轮的段落是不是齐了（齐了才允许折档）。"""
        if not self._note_per_round():
            return bool(note_module.note_segments(round_))
        landed = {int(s.get("start") or 0) for s in note_module.note_segments(round_)}
        want = {int(seg["start"]) for seg in note_module.executor_segments(round_)}
        return bool(want) and want <= landed

    def _settle_round_notes(self, batch: list[dict] | None = None) -> None:
        """水位闸门里的结算：**分域前＝攒批**（一批轮一次调用）；分域后＝**补漏**。

        分域前（§6.1，用户口径："攒着一次性整理……比每轮整理省了重复的输入"）：
        这批几轮就一次写完整批——每批只付一次"重读整段"（`h×C`）。单批上限
        `_note_batch_max` 轮，超了切几次调用（切出来的每次前缀都还在缓存里，
        只多付尾部与产物），防单次产出过长顶到超时。
        分域后：主线是轮闭合处的**一轮一整理**（`_settle_round_notes_of_round`），
        这里只**补漏**——上一批没写成的那些（失败留痕过、原文顶着的那种）。补漏的
        口径是"**整轮一条都没写成的**合成一批写"（补账不是运行节奏，攒着写才不糟蹋
        输入；实测 9 轮积压逐轮补要 9 次调用 ≈ 203K prompt tok），只有**残缺**
        （某段落了、某段没落）的轮才按段补。
        """
        if not self._round_note_enabled():
            return
        pending = list(batch) if batch is not None else self._note_pending_rounds()
        if not pending:
            return
        cap = max(1, int(self._note_batch_max))
        if not self._note_per_round():
            jobs = self._note_jobs(pending)
            for start in range(0, len(jobs), cap):
                self._settle_note_call(jobs[start:start + cap])
            self._persist_rounds()
            return
        # 能整批补的：**单执行者的轮**（分域后一轮多 agent 的轮必须按段补，
        # 否则整轮一条会把两家的事写成一条、执行者也对不上）。
        whole = [
            r for r in pending
            if not note_module.note_segments(r)
            and len(note_module.executor_segments(r)) <= 1
        ]
        for start in range(0, len(whole), cap):
            self._settle_note_call([(r, None) for r in whole[start:start + cap]])
        rest = [r for r in pending if r not in whole]
        for round_, segment in self._note_jobs(rest):
            self._settle_note_call([(round_, segment)])
        self._persist_rounds()

    def _settle_round_notes_of_round(self, round_: dict) -> None:
        """轮闭合处的结算（**分域成多 agent 之后**）：一轮一条，一轮多 agent 就每段一条。

        每段一次调用（尾部追加、前缀被本轮工作调用喂热）：段落各写各的，写的是
        **自己那一段干了什么**——一轮里 A 和 B 的段落拼接起来就是这一轮的全貌。
        """
        if not self._round_note_enabled() or not self._note_per_round():
            return
        if str(round_.get("end_state")) != "completed":
            return
        for target, segment in self._note_jobs([round_]):
            round_["note_state"] = "pending"
            self._settle_note_call([(target, segment)])
        if self._note_complete(round_):
            round_["note_state"] = "done"
        self._persist_rounds()

    def _settle_note_call(self, jobs: list[tuple[dict, dict | None]]) -> None:
        """一次结算调用：装配快照 ＋ 尾部结算指令 → `submit_round_notes`。

        `jobs` 里几条锚就写几条（分域前是一批轮，分域后是一段）。形态与工作调用
        同序列化（tools 数组不因结算收窄），前缀缓存骑满，只付"指令 ＋ 锚 ＋ 产物"。
        **不改装配、不改归因**：产物只落 `round["note"]` / `round["note_segments"]` 与账本。

        纪律（§154/§155）：产物一律落地；校验只留痕；**结构不可用**时带诊断重发一次
        （内容对不上批次不重发——那是模型的语义判断，重发不解决）、不跨轮、不生成
        骨架段；历史字节一字不动（重发只在其后追加）。执行者由**代码**盖章。
        """
        jobs = [(r, seg) for r, seg in jobs if r is not None]
        if not jobs:
            return
        rounds = [r for r, _seg in jobs]
        segments = {int(r.get("seq") or 0): seg for r, seg in jobs if seg is not None}
        snapshot = self._maint_snapshot()
        if snapshot is None:
            for r in rounds:
                self._note_failed(r, "装配快照不可用（尾部协议不完整）")
            return
        if len(jobs) > 1 and all(seg is None for _r, seg in jobs):
            anchors = note_module.batch_anchor_lines(rounds)      # 分域前：逐轮 ＋ 表头
        else:
            anchors = []
            for i, (r, seg) in enumerate(jobs):
                if i:
                    anchors.append("")
                anchors += note_module.anchor_lines(r, seg)
        messages = list(snapshot)
        messages.append({
            "role": "user",
            "content": _ROUND_NOTE_INSTRUCTION + "\n\n[锚]\n" + "\n".join(anchors),
        })
        tools = maint_tools(self._stage_schemas())
        box: dict = {}

        def run() -> None:
            try:
                content, ordered, usage = self._stream_call(
                    messages, tools=tools, purpose="note"
                )
                products, defects = note_module.parse_notes(
                    ordered, rounds, segments
                )
                if not products:
                    # 与 org/split 对称：产物**结构不可用**才带诊断重发一次
                    # （此前只有留痕、无第二跳，整批产物直接丢弃）。内容对不上
                    # 批次（seq 外来、句子空）是模型的语义判断，重发不解决——
                    # 照旧逐条丢弃、诊断留痕。重发也在本线程内，整体仍受
                    # `_note_timeout` 保护。
                    _payload, structural_why = note_module.submit_payload(ordered)
                    if structural_why:
                        evidence = structural_why
                        repair = self._note_repair_messages(
                            messages, content, ordered, evidence
                        )
                        if repair is not None:
                            box["retried"] = evidence
                            again = self._stream_call(
                                repair, tools=tools, purpose="note"
                            )
                            if again:
                                content, ordered, usage = again
                                products, defects = note_module.parse_notes(
                                    ordered, rounds, segments
                                )
                                box["retry_ok"] = bool(products)
                box["parsed"] = (products, defects)
                box["out"] = (content, ordered, usage)
            except Exception as error:  # noqa: BLE001——异常带回主线程判失败
                box["error"] = f"{type(error).__name__}: {str(error)[:160]}"

        thread = threading.Thread(
            target=safety_module.workspace_bound_target(run),
            name="wovra-round-note", daemon=True,
        )
        thread.start()
        thread.join(self._note_timeout)
        if thread.is_alive():
            for r in rounds:
                self._note_failed(r, f"结算超时（{self._note_timeout:.0f}s）")
            return
        if "error" in box:
            for r in rounds:
                self._note_failed(r, f"结算调用异常：{box['error']}")
            return
        out = box.get("out")
        if not out:
            for r in rounds:
                self._note_failed(r, "结算调用没有返回")
            return
        _content, ordered, _usage = out
        products, defects = (
            box["parsed"] if "parsed" in box
            else note_module.parse_notes(ordered, rounds, segments)
        )
        if box.get("retried") and self.task is not None:
            self.task.record(
                "maintenance",
                f"结算：产物不可用，带诊断重发一次（{box['retried']}）；"
                + ("重发产物可用，结算继续" if box.get("retry_ok")
                   else "重发仍不可用，按没写成处理"),
            )
        landed = {int(p["seq"]): p for p in products}
        for seq, product in landed.items():
            for r in rounds:
                if int(r["seq"]) == seq:
                    self._land_note(r, segments.get(seq), product)
        missing = "；".join(defects) if defects else "产物里没有这一轮"
        for r in rounds:
            if int(r["seq"]) not in landed:
                self._note_failed(r, missing)
        # 账本增量：**一次调用一份**（谁都能维护）。来源戳写这条锚的轮 ＋ 执行者
        # ——分批时就是这批的末轮，分段时就是这一段自己的执行者。
        last_round, last_segment = jobs[-1]
        patch, ledger_notes = note_module.build_ledger_patch(
            next(iter(landed.values()), {}).get("ledger_append") or {},
            int(last_round.get("seq") or 0),
            str((last_segment or {}).get("executor")
                or last_round.get("active_view") or "Main"),
            {f: (getattr(self.task.get_state(), f) or []) for f in note_module._LEDGER_FIELDS},
        )
        report = self.task.apply_state_patch(patch) if patch else {}
        self._persist_rounds()
        if self.task is None:
            return
        soft: list[str] = []
        for seq, product in landed.items():
            for r in rounds:
                if int(r["seq"]) == seq:
                    soft += [f"R{seq} {x}" for x in
                             note_module.soft_defects(product, r, segments.get(seq))]
        detail = (f"{self._note_label(jobs, rounds)} 结算完成："
                  f"{len(landed)}/{len(jobs)} 条，"
                  f"{sum(len(p['failures']) for p in landed.values())} 条失败"
                  + ("；账本 " + "；".join(ledger_notes) if ledger_notes else "；账本无变化"))
        if soft:
            detail += f"；软档 {len(soft)} 条（只留痕）：{'；'.join(soft[:3])}"
        self.task.record("note", detail)
        closed = (report or {}).get("closed") or []
        if closed:
            self.task.record("note", f"结案 {len(closed)} 条：" + "；".join(
                f"{field}:{text[:40]}" for field, text in closed))
        for line in ledger_notes:
            if "被拒" in line or "未命中" in line:
                self.task.record("note", f"账本·{line}")

    def _note_label(self, jobs: list[tuple[dict, dict | None]],
                    rounds: list[dict]) -> str:
        """留痕里的范围写法：分段写 `R5·A`，整批写 `R1–R9`。"""
        if any(seg is not None for _r, seg in jobs):
            return "／".join(
                f"R{r.get('seq')}·{(seg or {}).get('executor')}"
                + (f"第{seg['index']}/{seg['total']}段" if seg and int(seg.get("total") or 1) > 1
                   else "")
                for r, seg in jobs
            )
        return note_module.seq_span(sorted({int(r.get("seq") or 0) for r in rounds}))

    def _land_note(self, round_: dict, segment: dict | None, product: dict) -> None:
        """落地：分域前落整轮一条（`round["note"]`），分域后落**分段**（`note_segments`）。"""
        if segment is None:
            round_["note"] = {
                key: product[key]
                for key in ("seq", "sentence", "failures", "awaiting_user",
                            "ledger_append", "executor")
                if key in product
            }
        else:
            # 分段落地时，整轮一条的旧产物（补漏批次可能先后写成）**作废**：
            # 它把两家的事记成一条、执行者也挂错了。分段形态才是这一轮的正解。
            round_.pop("note", None)
            item = {
                "start": int(segment["start"]), "end": int(segment["end"]),
                "executor": str(product.get("executor") or segment.get("executor") or "Main"),
                "sentence": str(product.get("sentence") or ""),
                "failures": list(product.get("failures") or []),
                "awaiting_user": str(product.get("awaiting_user") or ""),
            }
            kept = [
                s for s in (round_.get("note_segments") or [])
                if int(s.get("start") or 0) != item["start"]
            ]
            kept.append(item)
            round_["note_segments"] = sorted(kept, key=lambda x: int(x.get("start") or 0))
        if self._note_complete(round_):
            round_["note_state"] = "done"

    def _live_file_lines(self) -> list[str]:
        """活性文件清单（路径 + 首行说明，代码取）——V4 分域的**全部输入**。"""
        from pathlib import Path as _Path

        workspace = _Path(safety_module.workspace_root())
        lines: list[str] = []
        for i, path in enumerate(sorted(self._live_files()), 1):
            note = ""
            try:
                target = workspace / path
                if target.is_file():
                    for line in target.read_text(
                            encoding="utf-8", errors="replace").splitlines()[:12]:
                        text = line.strip().lstrip("#/\"'").strip()
                        if len(text) >= 6:
                            note = f"  —— {text[:60]}"
                            break
            except OSError:
                note = ""
            lines.append(f"{i}. {path}{note}")
        return lines

    def _cooccurrence_clusters(self, files: Iterable[str]) -> list[set[str]]:
        """按**同轮共现**把文件连成簇（零 LLM）：同一轮里一起被动过的连起来。

        与 `_merge_never_apart_domains` 用的是同一份事实（`_round_edited_files`，
        只读不算），方向相反：那边判"两摊活其实是一摊"，这里判"一摊活其实是几摊"。
        """
        pool = {str(f) for f in files if str(f)}
        if not pool:
            return []
        parent = {f: f for f in pool}

        def find(x: str) -> str:
            root = x
            while parent[root] != root:
                root = parent[root]
            while parent[x] != root:          # 路径压缩
                parent[x], x = root, parent[x]
            return root

        for r in self.rounds:
            touched = [p for p in self._round_edited_files(r) if p in pool]
            for other in touched[1:]:
                ra, rb = find(touched[0]), find(other)
                if ra != rb:
                    parent[rb] = ra
        groups: dict[str, set[str]] = {}
        for f in pool:
            groups.setdefault(find(f), set()).add(f)
        return [groups[k] for k in sorted(groups)]

    def _split_go(
        self, over_hint: Optional[tuple[str, int]] = None
    ) -> tuple[bool, str, list[str], str]:
        """**这一批到底分不分**——代码说了算（2026-09-20 用户口径）。

        用户原话："假如第一次分域出来 A B C，而第二次是 A 满了，其就需要判断是否需要将 A
        的工作量继续往下分。而且现在分域是由代码决定的，LLM 画的是结构树。不是其说分不分的。"

        两条判据都在代码里算，模型只负责画树：

        1. **有谁满了**：某条工作线自己的装配体量 ≥ 水位（`_view_assembly_watermarks`
           同一把尺子，与折档/回落同源）。一条都没满 → 不分——还没到要往下分的体量；
        2. **分得开**：那条线名下的活性文件按**同轮共现**能连成 ≥2 簇——从没在同一轮
           一起动过的文件是两摊活；同进同出的一簇只是"一摊活被细分"，不拆。

        还没有域树时（第一次分域）把**整份材料**当一条线看，判据不变。
        返回 `(分不分, 聚焦的线（没满/没有树时为空）, 那条线的文件, 留痕原因)`。

        **与 `economics` 的关系**（2026-09-23 补交叉引用，外部评审问过这个）：那边算的
        `(B − B′) × N_future − C_split` 是**记录仪，不是这里的闸门**——模块自述"只算
        与记，不自动分"（依据 `split-assembly-plan.md` §13.3 的两动作分离：**发现职责
        ≠ 创建 Agent**）。本函数的判据是**几何的**（体量到线 ＋ 文件分得开），与经济账
        无关；那个算式只在分域落地之后写一行 history 留痕。

        `over_hint = (线名, 当时体量)`：**某条线刚在轮闭合处到过水位**（回落触发的那一次）。
        它此刻可能已经被替换掉、体量掉回公共那份，但"到过水位"是事实——判据按当时量到的
        体量算（回落与分域是同一次到水位触发的两件事，见 `_maybe_fall_back_to_public`）。
        """
        live = set(self._live_files())
        domains = registry_module.latest_domains(self.rounds)
        watermark = int(self._org_watermark or 0)
        marks: dict = {}
        if domains:
            try:
                marks = self._view_assembly_watermarks(domains, watermark)
            except Exception:  # noqa: BLE001——体量算不出来就不拆（宁可少拆）
                marks = {}
        if over_hint and str(over_hint[0] or ""):
            view, size = str(over_hint[0]), int(over_hint[1] or 0)
            mark = dict(marks.get(view) or {})
            mark["tokens"] = max(int(mark.get("tokens") or 0), size)
            mark["over"] = True
            marks[view] = mark
        over = {
            str(name): mark for name, mark in marks.items()
            if str(name) != views_module.MAIN_AGENT_ID and bool(mark.get("over"))
        }
        if domains and not over:
            top = max((int(m.get("tokens") or 0) for m in marks.values()), default=0)
            return (False, "", [], f"没有到水位的域（最大 {top:,} tok / 水位 {watermark:,}）"
                                   "——还没到要往下分的体量")
        if over:
            name = max(over, key=lambda n: int(over[n].get("tokens") or 0))
            entry = next((e for e in (self.task.registry or [])
                          if isinstance(e, dict) and str(e.get("name")) == name), None)
            files = [str(f) for f in ((entry or {}).get("files") or [])]
        else:
            # 还没有域树 = 第一次分域：把**整份材料**当一条线看，判据不变
            # （"满了"由维护触发门（本轮装配 ≥ 水位）与这里的体量核对共同保证）
            if int(self.last_context_estimate or 0) < watermark:
                return (False, "", [],
                        f"整份材料还没到水位（{int(self.last_context_estimate or 0):,} tok"
                        f" / 水位 {watermark:,}）——还没到要分的体量")
            name, files = "", sorted(live)
        files = [f for f in files if f in live] or ([] if domains else sorted(live))
        clusters = self._cooccurrence_clusters(files)
        who = f"「{name}」" if name else "整份材料"
        if len(clusters) < 2:
            return (False, name, files,
                    f"{who}名下的活性文件总是同轮一起动（{len(files)} 个文件连成一簇）"
                    "——一摊活，分不开")
        sizes = "、".join(str(len(c)) for c in clusters[:6])
        return (True, name, files,
                f"{who}要往下分（{len(files)} 个文件按同轮共现分成 {len(clusters)} 簇：{sizes}）")

    def _maybe_split_v4(self, over_hint: Optional[tuple[str, int]] = None) -> None:
        """V4 分域：只产出结构树（活性文件），批次 = 尚未做过分域分析的已闭合轮。

        同一批材料只试一次（失败也留痕，等文件集变化再试）——不重发、不跨轮。
        产物落 `pending_org["domains"]`，落地复用既有 landing（注册表 ＋ 归属）。

        **分不分由代码判**（`_split_go`，2026-09-20 用户口径）：没到水位的线、或文件
        同进同出分不开的线，直接记"不分"并把这一批标成 `skipped`（不付 LLM 的钱）；
        判"要分"时把**满的那条线**告诉模型，让它只画那一条往下的树。
        """
        if self.task is None:
            return
        hint = over_hint if over_hint is not None else getattr(self, "_over_hint", None)
        self._over_hint = None
        batch = [r for r in self.rounds
                 if end_state_is_closed(r.get("end_state"))
                 and str(r.get("split_state") or "") not in ("ready", "skipped")
                 and int(r["seq"]) not in self._org_inflight]
        # **某条线到水位**（回落触发的那一次）也要判一次分域——即使没有新轮要分析：
        # 判据要的是"替换前"的体量（`over_hint`），批量只给画树/落地一份材料入口，
        # 且**不重写**那些老轮的 `split_state`（它们不是这一批新分析的）。
        forced = not batch and hint is not None
        if not batch:
            if hint is None:
                return
            batch = [r for r in self.rounds
                     if end_state_is_closed(r.get("end_state"))
                     ][-self._fold_keep_rounds():]
        fingerprint = "\n".join(sorted(self._live_files()))
        if not fingerprint:
            return
        if fingerprint == getattr(self, "_v4_split_fingerprint", ""):
            # 同指纹 —— 只有"上次**成功**"或"已试满上限"才真的跳过
            # （2026-09-24 修，用户拍板）：指纹原先在 LLM 调用**之前**就设、且
            # 不分成败，于是一次瞬时故障（模型超时/不听话/断网）之后，只要活跃
            # 文件集不变，**本会话永久不再尝试分域**——`failed` 轮永远停在那个
            # 状态，"一次故障换永久降级"。docstring 自称"等文件集变化再试"，
            # 那是防重复烧钱的有意设计，但代价被低估了。
            # 现在：失败可重试，但`_split_retry_limit` 次封顶——既不是"一失败
            # 就永久放弃"，也不是"无限重试烧钱"。到顶后仍跳过（等文件集变化）。
            if getattr(self, "_v4_split_ok", False):
                return
            if int(getattr(self, "_v4_split_fails", 0)) >= _split_retry_limit():
                return
        go, focus, focus_files, why = self._split_go(hint)
        if not go:
            if not forced:
                for r in batch:
                    r["split_state"] = "skipped"
                    r.pop("split_note", None)
            self.task.record("maintenance", f"分域：不分（{why}）")
            self._persist_rounds()
            return
        snapshot = self._maint_snapshot()
        if snapshot is None:
            return
        self._v4_split_fingerprint = fingerprint
        # 指纹变了 = 材料变了，失败计数从头算（上一批的重试预算不该带到新一批）
        if fingerprint != getattr(self, "_v4_split_fp_counted", ""):
            self._v4_split_fp_counted = fingerprint
            self._v4_split_fails = 0
            self._v4_split_ok = False
        if focus:
            self.task.record("maintenance", f"分域：聚焦 {focus}（{why}）")
        if not forced:
            for r in batch:
                r["split_state"] = "running"
                self._org_inflight.add(int(r["seq"]))
            self._persist_rounds()
        ok = False
        reason = ""
        try:
            ok = self._split_rounds(batch, None, snapshot,
                                    focus=(focus, focus_files))
        except Exception as error:  # noqa: BLE001——分域失败不拖垮对话
            reason = f"{type(error).__name__}: {str(error)[:150]}"
            if self.task is not None:
                self.task.record("split", f"V4 分域异常：{reason}")
        if not ok:
            # **失败必留痕、且原因落在轮字段上**（2026-09-17 实测：某轮标了 failed，
            # 但 history 里既没有"无可用产物"也没有异常记录，事后完全查不出原因——
            # 并发写会丢 history 行，而**轮字段能活过并集合并**，故原因写轮上）。
            reason = (reason or self._split_pending_reason(batch)
                      or "分域未返回可用产物（无异常、也没有留下原因记录）")
            if self.task is not None:
                self.task.record(
                    "split",
                    f"V4 分域失败（{note_module.seq_span([int(r['seq']) for r in batch])}）："
                    f"{reason}",
                )
        if not forced:
            for r in batch:
                self._org_inflight.discard(int(r["seq"]))
                r["split_state"] = "ready" if ok else "failed"
                if ok:
                    r.pop("split_note", None)
                else:
                    r["split_note"] = reason
            self._persist_rounds()
        # 记录这一批的成败，供下一次同指纹时的判据用（见 906 行那段说明）：
        # 成功 → 同指纹直接跳过；失败 → 允许重试，但 `_split_retry_limit()` 次封顶。
        self._v4_split_ok = bool(ok)
        if not ok:
            self._v4_split_fails = int(getattr(self, "_v4_split_fails", 0)) + 1
            if self._v4_split_fails >= _split_retry_limit() and self.task is not None:
                self.task.record(
                    "split",
                    f"分域连续失败 {self._v4_split_fails} 次，本批材料不再重试"
                    f"（等文件集变化；上限见 WOVRA_SPLIT_RETRY_LIMIT）",
                )
        if ok:
            self._publish_product_early()

    @staticmethod
    def _split_pending_reason(batch: list[dict]) -> str:
        """从轮上的暂存里捡失败原因（`_split_rounds` 的"无可用产物"会把原因写在那）。"""
        for r in batch:
            pending = r.get("pending_org")
            if not isinstance(pending, dict):
                continue
            assessment = pending.get("split_assessment")
            if isinstance(assessment, dict) and assessment.get("reason"):
                return str(assessment["reason"])[:200]
        return ""

    def _fold_keep_rounds(self) -> int:
        """折叠时保留的最近轮数（`WOVRA_FOLD_KEEP_ROUNDS`，默认 50）。"""
        try:
            return max(1, int(self._fold_keep))
        except (TypeError, ValueError):
            return 50

    def _fold_window_plan(
        self, closed: list[dict], total: int, keep: int
    ) -> tuple[list[dict], int, str]:
        """折叠选轮：**纯函数**（不改任何状态）→ `(要折的轮, 折后估算, 停手原因)`。

        运行时（`_advance_fold_line`）与仪器（`scripts/maint_health.py`）调**同一份**
        ——否则会出现"仪器说该折、运行时没折"，白查一圈。

        规则（用户口径 2026-09-22："折叠时机是公共上下文内容达到 40%，只保留近 50 轮数据"）：
        **只保留最近 `keep` 轮**，更早的、有产物的轮降成"只留用户输入"（二级形态）。
        轮号在这里是"保留窗口"，不是触发线（触发线是公共线内容达到 **40% 水位**）。
        """
        window = {int(r.get("seq") or 0) for r in closed[-keep:]}
        size = int(total or 0)
        staged: list[dict] = []
        for r in closed:                          # 最老的先
            if int(r.get("seq") or 0) in window:
                continue                          # 保留窗口内：不动
            if str(r.get("folded") or "") == "users":
                continue                          # 已经是最省那一档
            if str(r.get("note_state")) != "done":
                continue                          # 没产物：留原文（fail-safe）
            size -= max(
                0,
                note_module.est_note_tokens(r) - note_module.est_user_only_tokens(r),
            )
            staged.append(r)
        if staged:
            why = f"更早的 {len(staged)} 轮降到只留用户输入"
        else:
            why = f"窗口内（最近 {keep} 轮）没有可折的更早轮"
        return staged, max(size, 0), why

    def _advance_fold_line(self, with_catch_up: bool = False) -> None:
        """公共线内容到 **40% 水位** 就折叠：**只保留最近 `keep` 轮**，更早的轮降成
        "只留用户输入"（细节要时再展开）。

        用户口径（2026-09-22）："折叠时机是公共上下文内容达到 40%，只保留近 50 轮数据。"
        两级形态：一级（原文 → 一段话）在**轮闭合写段落时就已经生效**（公共线随即按段落渲染）；
        这里做的是**二级**（一段话 → 只留用户输入），也是真正把公共线压小的那一档。

        只在**轮闭合处**推进（轮内冻结，撞 AGENTS.md §2）；折一次到窗口边界，
        此后要等公共线重新涨到 40% 线以上才会再折更早的轮（天然滞后，不每轮断前缀）。
        """
        if not self._round_note_enabled():
            return
        # `failed` 也算闭合（见 `support.end_state_is_closed`）：不把它放进折叠
        # 窗口，它的原文就**永久**留在之后每一轮的公共上下文里——这是累积性的。
        closed = [r for r in self.rounds
                  if end_state_is_closed(r.get("end_state"))]
        if not closed:
            return
        line = int(0.4 * float(self._org_watermark))
        if not with_catch_up and int(self.last_context_estimate or 0) < line:
            return
        if int(closed[-1]["seq"]) <= self._org_grace:
            return
        keep = self._fold_keep_rounds()
        staged, after, why = self._fold_window_plan(
            closed, int(self.last_context_estimate or 0), keep
        )
        if not staged:
            # 到线却一轮没折 → **必须留痕**（否则"没折"和"没触发"在 history 里长得一样）
            if self.task is not None:
                self.task.record(
                    "fold",
                    f"折叠未推进：{why}（公共线 {int(self.last_context_estimate or 0):,} tok"
                    f" / 四成线 {line:,}；已闭合 {len(closed)} 轮）",
                )
            return
        for r in staged:
            r["folded"] = "users"
        self._persist_rounds()
        if self.task is not None:
            self.task.record(
                "fold",
                f"折叠（只留用户输入）：{len(staged)} 轮（R{staged[0]['seq']}"
                f"{'' if len(staged) == 1 else '、…、R' + str(staged[-1]['seq'])}）"
                f"；保留最近 {keep} 轮（公共线 "
                f"{int(self.last_context_estimate or 0):,} → ≈{after:,} tok）；"
                "细节仍可按轮号/事件号展开取回",
            )

    def _ensure_worker(self) -> None:
        if self._org_thread is not None and self._org_thread.is_alive():
            return
        self._org_thread = threading.Thread(
            # 整理线程要按**本会话的工作区**读文件（`_guess_file_note` 等），
            # 而 thread-local 不随新建线程继承——把父线程那份带进去。
            target=safety_module.workspace_bound_target(self._org_worker),
            name="wovra-organization", daemon=True,
        )
        self._org_thread.start()

    def _org_worker(self) -> None:
        while True:
            item = self._org_queue.get()
            kind, batch, base_messages = (
                item if len(item) == 3 else ("org", item[0], item[1])
            )
            try:
                self._run_v4_maintenance(batch)      # 队列里只剩 "v4"（对照组已删）
            except Exception:  # noqa: BLE001——整理失败不影响主对话
                if kind != "v4":
                    for r in batch:
                        r.pop("pending_org", None)
                        r["org_state"] = "failed"
                else:
                    for r in batch:
                        self._note_failed(r, "后台结算异常（不重发，原文继续顶着）")
                try:
                    self._persist_rounds()
                except Exception as error:  # noqa: BLE001——**绝不能让线程死掉**
                    # 落盘再失败时若放任上抛，`_org_worker` 的 while 会退出——此后
                    # **所有维护静默停摆**（没有告警、没有留痕，界面只是"再也不动了"）。
                    # 这里吞掉它、让队列继续消费；pending 还在内存里，下次轮闭合会重试。
                    if self.task is not None:
                        try:
                            self.task.record(
                                "maintenance",
                                f"维护产物落盘失败（线程继续）："
                                f"{type(error).__name__}: {error}",
                            )
                        except Exception:  # noqa: BLE001——留痕本身失败也不能再抛
                            pass
            finally:
                for r in batch:
                    self._org_inflight.discard(r["seq"])
                # 后台整理跑完：用户此刻若没在轮里（正在打字/空闲），立刻生效
                # ——子 agent 与其重组上下文在下一轮开场前就建好（§50）。
                #
                # **`task_done()` 必须放在这两步之后**（2026-09-23 外部评审抓到）：
                # `flush_organization` 等的是 `unfinished_tasks == 0`，而这两步都会写盘
                # （`_promote_org_results` → `_persist_rounds`、结算、落地留痕）。
                # 原来 `task_done()` 在最前面，等的人会在**线程仍在写**时被放行——
                # `serve` 那边"等维护跑完再放会话锁"（§257）就落了空。
                self._settle_after_maintenance()
                if kind == "v4":
                    self._catch_up_after_maintenance()
                self._org_queue.task_done()

    def _run_v4_maintenance(self, batch: list[dict]) -> None:
        """后台跑完冻结批次：这批的结算（一次调用）＋ 分域分析（树描述现状）。

        收尾写「结束：」——与 `_maybe_organize_batch` 的「启动：」成对，
        serve.maint_state 靠它判"收没收尾、上次结果是什么"。
        """
        if batch:
            self._settle_round_notes(batch=batch)
        self._maybe_split_v4()
        if self.task is not None:
            states = {str(r.get("split_state") or "") for r in batch}
            split_txt = ("ready" if "ready" in states
                         else ("failed" if "failed" in states
                               else ("skipped" if "skipped" in states else "pending")))
            self.task.record(
                "maintenance",
                f"结束：v4 批次（结算 {len(batch)} 轮，分域={split_txt}）",
            )

    def _catch_up_after_maintenance(self) -> None:
        """后台维护跑完后的**阻塞补齐**（2026-09-17 用户口径）。

        "触发整理期间聊的，无论多大，也将其整理了……这个时候是阻塞式的，防止整理期间又聊
        新的"：R1–R8 在后台整理时，R9 已闭合、R10 正在回答——这里把**所有已闭合还没产物的
        轮**同步结算掉（**不看水位**），再把折档线推到目标（**只在没有开放轮时**：改
        `folded` 会改装配字节，轮中部动它撞 AGENTS.md §2）。
        """
        if not self._round_note_enabled():
            return
        pending = self._note_pending_rounds()
        if pending:
            self._settle_round_notes(batch=pending)
            if self.task is not None:
                self.task.record(
                    "note",
                    "维护期间闭合的轮已补齐："
                    + note_module.seq_span([int(r["seq"]) for r in pending]),
                )
        if self._open_round_on_disk() is None:
            self._advance_fold_line(with_catch_up=True)
            try:
                self._refresh_view_observations()   # 折档改了共享线 → 观测跟着重算
            except Exception as error:  # noqa: BLE001
                # 留痕而不是静默（2026-09-24 修，外部评审查出）：同一个动作在
                # `core._finalize_round` 里有 `task.record(...)`，只有这里是裸 pass
                # ——不重算的话界面挂旧数，而失败原因在历史里一个字都找不到。
                if self.task is not None:
                    self.task.record(
                        "maintenance",
                        f"观测量重算失败（补齐路径，不影响闭合）："
                        f"{type(error).__name__}: {error}",
                    )

    def _product_parent_id(self, parent: str) -> str:
        """产物挂在哪条职责线下（嵌套分域时 = 被再裂的那个子域条目 id）。"""
        want = str(parent or "")
        if not want or want == registry_module.MAIN_AGENT_ID:
            return ""
        if self.task is None:
            return ""
        ent = next(
            (e for e in (self.task.registry or [])
             if isinstance(e, dict)
             and want in (str(e.get("id")), str(e.get("name")))),
            None,
        )
        return str((ent or {}).get("id") or "")

    def _skip_incomplete_split(self, product_round: dict, uncovered: list) -> bool:
        """**已退役**（2026-09-18 用户口径）：覆盖不全不再闭锁，改成"漏认的进公共区"。

        原口径（2026-09-15）："如果不行，就不分域了……不可以给我错误分域，错误分域不如
        不分域。"——那条的**目标**是防"残树长出错的 agent"（树本身是残缺的）。但实测
        形状是**树是好的、只是没盖全**（39 个活性文件里 36 个没被声明的范围覆盖），
        整批作废的代价是"一个 agent 都没长出来"，而收益只是"没落地一棵 90% 正确的树"。

        新口径（用户原话）："结构树也不卡那么死，如果又活性文件没有归类，将其放到公共
        文件中，所有 agent 都有其所有操作权，但后面第一次操作写/改的 agent 获得其所有权
        ……这样，每个环节都不卡死，同时确保后面环节可以修，不要求一次做完美。"

        故本函数**一律返回 False**（不闭锁），漏认的文件由 `_bind_files_by_path` 返回、
        再写进 `Task.public_files`（见 `_note_public_files`）。留着函数与调用点是因为它是
        一条有历史的判据，删掉会让"为什么不再闭锁"这件事在代码里无处可查。
        """
        return False

    def _note_public_files(self, pending: dict) -> list[str]:
        """把产物里"没被任何节点认领"的活性文件记进 **`Task.public_files`**（公共区）。

        用户口径（2026-09-18）："如果活性文件没有归类，将其放到公共文件中，所有 agent
        都有其所有操作权，但后面第一次操作写/改的 agent 获得其所有权……每个环节都不卡死，
        同时确保后面环节可以修，不要求一次做完美。"

        纯机械、零 LLM，改的是**权限归属**（不碰装配字节），故任何路径都能立刻落。
        已经属于某个节点的文件不进来（下一批分域把它认给节点后，这里也自然把它摘掉）。
        """
        if self.task is None:
            return []
        uncovered = [str(p) for p in (pending.get("uncovered_by_scope") or [])]
        if not uncovered:
            return []
        owned = {
            str(f) for e in (self.task.registry or []) if isinstance(e, dict)
            for f in (e.get("files") or [])
        }
        fresh = [p for p in uncovered if p not in owned]
        current = list(getattr(self.task, "public_files", None) or [])
        # 与现状取并集：**只增不删**（认给节点由 `_bind_files_by_path` 的重建来管，
        # 这里只负责把新漏认的记上）
        merged = current + [p for p in fresh if p not in current]
        if merged == current:
            return []
        self.task.public_files = merged
        shown = "、".join(fresh[:6]) + ("…" if len(fresh) > 6 else "")
        self.task.record(
            "maintenance",
            f"split：{len(fresh)} 个活性文件没有归类 → 进**公共文件**（{shown}）"
            "——所有 agent 都能先动手，谁第一次写/改就归谁",
        )
        return fresh

    def _publish_product_early(self) -> int:
        """A 步：产物就绪就**立刻**落"不碰上下文字节"的部分，不再等轮边界。

        用户口径更正（2026-09-15）：「下一轮闭合生效」指的是**上下文替换**——只有会改
        "当前开放轮正在用的装配字节"的东西才需要等边界。按这个口径拆开（读码核过）：

        * **注册表**（子 agent 出现）→ 全量路径的装配**不读**它（职责表只塞进**视图
          路径**的系统段；`assembly.py` 里 `responsibility_lines` 只有视图路径调用点）；
        * **`split_state`** → 纯展示；
        * **过期回入水位** → 纯账目；
        * **必须等边界**的只有：`domains`（装配路径的开关）＋ 过去轮渲染用的整理字段
          （summary/normalized/merged/state_patch）＋ 闭合轮归属（视图路径 judge-3 读它，
          且用户口径本就要求"到下一轮才生效"）。

        判据：开放轮**已经在视图路径**（它之前已有域树生效）时，职责表在它的系统段里
        → 注册表仍等边界；只有纯账目类（split_state / 回水位）照落。

        调用点：维护线程分域产物刚暂存好（立刻），以及"产物就绪但轮在进行中"的让路路径。
        """
        if self.task is None:
            return 0
        products = [
            r for r in self.rounds
            if isinstance(r.get("pending_org"), dict)
            and r["pending_org"].get("domains")
        ]
        if not products:
            return 0
        view_path = False
        open_round = self._open_round_on_disk()
        if open_round is not None:
            try:
                seq = int(open_round.get("seq") or 0)
            except (TypeError, ValueError):
                seq = 0
            view_path = any(
                r.get("domains") for r in self.rounds
                if int(r.get("seq") or 0) < seq
            )
        landed = 0
        for r in products:
            pending = r["pending_org"]
            domains = pending.get("domains")
            # 漏认的文件**进公共区**（2026-09-18：不再闭锁，见 `_skip_incomplete_split`）：
            # 任何路径都能立刻落——它只改"谁有权动这个文件"，不碰装配字节。
            self._note_public_files(pending)
            defects = registry_module.split_defects(
                domains, self._live_files(), self._non_live_files()
            )
            if defects:
                continue
            early: list[str] = []
            # **信封类字段：任何路径都能立刻落**（2026-09-15 用户裁定"能提前的都提前"）：
            # `state_patch` → 账本只进**尾部信封**（每步重算、不是历史，动它不破前缀）；
            # `unassigned`/`split_assessment` 纯展示（装配不读）。落完就从暂存区摘掉，
            # 边界那一步不会重复应用。
            if self.task is not None:
                patch = pending.pop("state_patch", None)
                if patch:
                    report = self.task.apply_state_patch(patch)
                    self._record_close_report(report)
                    early.append("账本")
                un = pending.pop("unassigned", None)
                if un is not None:
                    r["unassigned"] = un
                    early.append("未归属")
                sa = pending.pop("split_assessment", None)
                if sa is not None:
                    r["split_assessment"] = sa
                    early.append("可分域性")
            if not view_path:
                # **闭合轮归属（预备值）也能立刻落**：全量路径装配不读 active_view，
                # 视图路径（职责表/归属都在开放轮系统段与历史里）才必须等边界。
                if self._apply_staged_views(domains):
                    early.append("归属")
            if view_path or pending.get("registry_landed"):
                if early and self.task is not None:
                    self.task.record(
                        "maintenance",
                        "提前生效（不碰开放轮字节）：" + "、".join(early)
                        + ("；注册表/归属等视图路径安全判据" if view_path else ""),
                    )
                    landed += 1
                continue
            # **增量演进**（2026-09-17 用户口径："只有后面不得不分时才分这么细……名字即身份"）：
            # V4 不再"重划 + 两级替换"——按**名字**匹配既有条目就地更新（保留 id 与身份），
            # 新名字才发新 id（发最小空闲字母，不用位置），**不退休任何既有条目**。
            # 于是反复分域不会把 `A` 的名字/文件悄悄换给别人（路由、账本、执行者索引都认名字）。
            added, updated, settle_lines = self._land_domains_incremental(domains)
            if settle_lines:
                self.task.record(
                    "maintenance",
                    f"归属结算：{len(settle_lines)} 个文件的清单移到新域（"
                    + "；".join(settle_lines[:6]) + ("…" if len(settle_lines) > 6 else "") + "）",
                )
            self._publish_landing_notes(added, updated)
            # 落地后把无主活性文件并入公共区（2026-09-20 口径：无主 = 待认领，不是机制问题）
            self._absorb_ownerless_live_files(self.task.registry)
            pending["registry_landed"] = True
            landed += 1
            continue
        if landed:
            self._persist_rounds()
        return landed

    def _open_round_on_disk(self) -> Optional[dict]:
        """是否有开放轮——`current_round` 与**盘上**（跨实例）两处都算。

        serve 是每轮新建 agent：后台维护线程（旧实例）看不见下一轮（新实例），
        它的 `current_round` 恒为 None。只查它会让产物在别人的轮进行中落地——
        那一轮下一次落盘（工具卡）会 rebase 合并产物，`latest_domains` 从空变
        非空，装配在**轮中间**从全量切到视图路径（前缀断裂、前后步上下文不
        一致）。故先按一次 stat 重读盘（`_rebase_if_stale`：只有真被改过才读整
        份），以盘上最后一轮为准；`end_state ∈ {"", "open"}` 与
        `_open_or_reuse_round` 的可续判据同一口径。
        """
        if self.current_round is not None:
            return self.current_round
        try:
            self._rebase_if_stale()
        except Exception:  # noqa: BLE001——重读失败按自己这份判（不比原来更差）
            pass
        last = self.rounds[-1] if self.rounds else None
        if last is not None and end_state_is_open(last):
            return last
        return None

    def _round_is_open(self, r: dict) -> bool:
        """这一轮是否还开着（`current_round`，或盘上最后一轮且未闭合）。"""
        if r is self.current_round:
            return True
        if not self.rounds or r is not self.rounds[-1]:
            return False
        return end_state_is_open(r)

    def _prepare_settle_views(self, open_round: dict) -> int:
        """产物就绪但轮在进行中：**判定照做、先记预备区**，边界才生效。

        用户口径（2026-09-14）：「分域后重组上下文，接着干活，还是异步整理那个
        线程，将现在已经闭合的轮路由判断到对应子 agent 中，只是先添加，等到对话
        完才生效……其它环节很多都可以空闲直接做了，没必要等新轮生效，毕竟其又
        不会影响执行任务」。故这里把 `_settle_views` 的判定在**维护线程**里先算
        完，写进各轮的 `pending_view` 预备区：

        * 只写预备区——轮进行中装配读不到它（生效面只有 `active_view`/
          `domains`/注册表），"一轮内上下文不变"不受影响；
        * 判据用**影子注册表**（`registry_module.project_merge` 纯投影）——产物
          此刻还没落进注册表，而判定必须按落地后的形状做（域名/文件清单都在
          产物里）；
        * 只预备非主 agent 的判定（主 agent 是默认值，边界补判它近乎零成本），
          也只在预备到东西或确有产物待落地时留一条痕——"分域完了子 agent 还没
          出现"要说得清是推迟，不是没跑。
        """
        from .. import routing as routing_module

        if self.task is None:
            return 0
        products = [
            r["pending_org"] for r in self.rounds
            if isinstance(r.get("pending_org"), dict)
            and r["pending_org"].get("domains")
        ]
        if not products:
            return 0
        for rr in self.rounds:               # 状态可见：产物就绪、等轮边界
            if (str(rr.get("org_state") or "") == "done"
                    and str(rr.get("split_state") or "") in ("", "running", "ready")):
                rr["split_state"] = "deferred"
        domains = products[-1]["domains"]
        parent = str(products[-1].get("split_parent") or "")
        if not parent and self.rounds:
            parent = str(self.rounds[-1].get("active_view") or "")
        entry_id = ""
        if parent and parent != registry_module.MAIN_AGENT_ID:
            ent = next(
                (e for e in (self.task.registry or [])
                 if isinstance(e, dict)
                 and parent in (str(e.get("id")), str(e.get("name")))),
                None,
            )
            entry_id = str((ent or {}).get("id") or "")
        projected, _, _, _ = registry_module.project_merge(
            self.task.registry, domains, parent_id=entry_id, retire_id=entry_id
        )
        digest = registry_module.domains_digest(domains)
        hints = views_module.files_by_domain(self.rounds, domains)
        staged: list[str] = []
        sticky = ""
        for r in self.rounds:
            if self._round_is_open(r):
                continue                       # 开放轮不判：它闭合后走边界那套
            live = str(r.get("active_view") or "")
            if live not in ("", registry_module.MAIN_AGENT_ID):
                sticky = live                   # 已归域：粘滞链的事实来源
                continue
            text = str((r.get("user_input") or {}).get("original") or "")
            result = routing_module.route(
                text, projected, sticky=sticky,
                explicit=str(r.get("route_explicit") or ""), file_hints=hints,
            )
            view = str(result.get("view") or "")
            sticky = view
            if view and view != registry_module.MAIN_AGENT_ID:
                r["pending_view"] = {
                    "view": view,
                    "reason": str(result.get("reason") or ""),
                    "domains": digest,
                }
                staged.append(f"R{r.get('seq')}→{view}")
            else:
                r.pop("pending_view", None)     # 判定为主 agent：无需预备
        if staged:
            detail = (
                f"归属预判（异步，未生效）：{'、'.join(staged[:10])}"
                + ("…" if len(staged) > 10 else "")
                + f"——R{open_round.get('seq')} 仍在进行中，轮边界落地"
            )
        else:
            detail = (
                f"产物已就绪：R{open_round.get('seq')} 仍在进行中，按「轮边界"
                "生效」推迟——该轮闭合时立即落地（域树/子 agent/归属）"
            )
        if not any(
            str(e.get("detail")) == detail for e in (self.task.history or [])[-6:]
        ):
            self.task.record("route", detail)
            self._persist_rounds()
        return len(staged)

    def _apply_staged_views(self, domains: Optional[list] = None) -> int:
        """轮边界：把 `pending_view` 预备区一次性生效（只写 `active_view`）。

        预备值只在**所依据的产物正好是现在落地的那一版**时採用（
        `domains_digest` 核对）——产物被拒收/换了批次就丢弃，交给
        `_settle_views` 按现行材料重算。预备是省时间的加速器，不是新的
        真相来源，故任何对不上都以重算为准。
        """
        staged = [
            r for r in self.rounds if isinstance(r.get("pending_view"), dict)
        ]
        if not staged:
            return 0
        # `domains` 显式给出时用它的指纹（A 步：产物还在暂存区、尚未落档）；
        # 缺省（B 步）用"已落档的最新域树"
        live = registry_module.domains_digest(
            domains if domains is not None
            else registry_module.latest_domains(self.rounds)
        )
        applied = 0
        for r in staged:
            st = r.pop("pending_view", None) or {}
            if str(st.get("domains") or "") != live:
                continue
            view = str(st.get("view") or "")
            if not view or view == registry_module.MAIN_AGENT_ID:
                continue
            if str(r.get("active_view") or "") not in (
                "", registry_module.MAIN_AGENT_ID
            ):
                continue
            r["active_view"] = view
            applied += 1
        if applied and self.task is not None:
            self.task.record(
                "route", f"预备归属生效：{applied} 轮（异步已判好，轮边界落地）"
            )
        return applied

    def _settle_after_maintenance(self) -> None:
        """维护一跑完就让产物**立刻生效**（有开放轮时留给轮边界）。
        2026-09-12 用户口径：「把重组上下文、子 agent 都放到分域后面、下一轮
        对话前面……下一轮对话开始，基本就只需要追求对话」。旧行为把 promote
        与渐近归属一律推到下一轮开场，于是会话里看得见"分域完了但子 agent 还
        没出现"，而下一轮开场又要多做一轮建账 + 归位。

        安全性（缓存前缀纪律，AGENTS.md §2：**只有整理生效才允许破坏前缀，
        且不许在轮次中部改写历史字节**）：

        * 开放轮判据按 **`_open_round_on_disk`**（`current_round` + 盘上最后
          一轮）——serve 每轮新建 agent，维护线程看不见"下一轮"，只查自己的
          `current_round` 会让产物在别人的轮进行中泄漏落地（见该函数注释）；
        * 异步维护（chat 后台线程）：与 `_open_or_reuse_round` 共用
          `_view_lock`，两者不会交错——用户没在轮里就立刻生效，已经开始下一轮
          则照旧留给轮边界。

        生效内容是"完整的开场状态"：产物落实（精修索引/状态补丁/**域树 →
        注册表条目**）+ 渐近归属补判（各轮归到对应域，子 agent 的重组上下文
        随之可派生）。两步都是零 LLM 纯函数。

        有开放轮时**不是白等**（2026-09-14 用户口径：「其它环节很多都可以空闲
        直接做了」）：判定照做、先记预备区（`_prepare_settle_views`），轮边界
        只做一次性生效（`_apply_staged_views`）。
        """
        try:
            with self._view_lock:
                open_round = self._open_round_on_disk()
                if open_round is not None:
                    # 轮进行中：装配字节不许动（"一轮内上下文不变"），但归属
                    # 判定可以现在就做完、记进预备区；注册表等"不碰字节"的部分
                    # 也立刻落（A 步，2026-09-15——不再让子 agent 干等轮边界）
                    self._prepare_settle_views(open_round)
                    self._publish_product_early()
                    return
                # 落盘前会由 `_persist_rounds` 自动重读盘 + 并集合并（§86）：
                # 异步维护与下一轮的 agent 会同时写 task.json，两边写的都是整份
                self._promote_org_results()
                self._settle_views()
        except Exception as error:  # noqa: BLE001——即时生效失败不该拖垮会话
            if self.task is not None:
                self.task.record(
                    "maintenance",
                    f"维护产物即时生效失败（{error!r}）——留给下一轮开场补做",
                )

    def flush_organization(self, timeout: float = 10.0) -> bool:
        """等待异步整理队列清空（chat 退出限时等待；run 用同步模式无需调用）。"""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._org_queue.unfinished_tasks == 0:
                return True
            time.sleep(0.1)
        return self._org_queue.unfinished_tasks == 0

    def _split_rounds(
        self, rounds: list[dict], exchange: Optional[tuple],
        base_messages: Optional[list[dict]] = None,
        focus: Optional[tuple[str, list[str]]] = None,
    ) -> bool:
        """分域分析（串行维护管线的第二阶段，2026-09-10 用户定稿）。

        输入 = 整理对话的**纯追加延续**：org 的 messages + assistant(提交
        调用) + org 产物 + 分域指令。org 刚跑完 KV 全热——分域白得完整
        整理产物（12K+），只付自己的指令 ~1.5K（缓存友好的关键）。
        判据三步（见 _SPLIT_LIVE_INSTRUCTIONS）：保底块归属（独立思想归主
        agent）→ 按功能语义聚合文件域层级（不按路径）→ 找最浅可分层
        判分域。硬数据（活性文件清单 + 上限）由 Runtime 注入，模型只画树
        （**分不分由 `_split_go` 的代码判据决定**，见该函数）。开思考
        （用户拍板：不开思考不调工具且质量低）。
        Level 0 只分析不分域：产物暂存待查。

        `focus` = `(满的那条线, 它的文件)`（`_split_go` 判"要分"时给）：指令里
        只加一段"这一批把它往下分"，模型的活仍是"画树"。
        """
        if exchange is not None:
            org_messages, org_content, org_ordered = exchange
            messages = list(org_messages)
            if org_ordered:
                # 工具调用形态（真实路径）：重建提交对话保证结构合法
                messages.append({
                    "role": "assistant",
                    "content": org_content or None,
                    "tool_calls": [
                        {
                            "id": tc.get("id") or f"org_{i}",
                            "type": "function",
                            "function": {
                                "name": tc.get("name") or _SPLIT_SUBMIT_TOOL,
                                "arguments": tc.get("arguments") or "{}",
                            },
                        }
                        for i, tc in enumerate(org_ordered)
                    ],
                })
                messages.append({
                    "role": "tool",
                    "tool_call_id": (org_ordered[0].get("id") if org_ordered
                                     else "org_0"),
                    "content": "已收到整理产物。",
                })
            else:
                # 正文 JSON 形态（fallback）：assistant 原文即可
                messages.append({
                    "role": "assistant", "content": org_content or "",
                })
        else:
            messages = list(base_messages or [])

        # 输入只有**活性文件**（路径 ＋ 首行说明）——没有块地图、没有用户块/
        # 环境块/保底块、没有非 LIVE 挂载、没有视图水位；其余全由代码算。
        all_ids: set = set()      # V4 输入里没有块，块引用校验自然空过
        # 归属落地仍要这两张表（按路径机械绑定），但它们**不进输入**。
        live_ids, hist_ids = self._split_file_map()
        round_blocks = {}   # V4 没有块结构
        instruction = _split_live_prompt(
            self._live_file_lines(), self._live_cooccurrence_lines(rounds),
            self._existing_domain_lines(), focus=focus,
        )
        messages.append({"role": "user", "content": instruction})

        # 与 org 同策略：恒定 tools 数组（缓存复议结论，见 org 处注释）。
        # 开思考（不传 thinking disabled）：语义判断需要推理，实测
        # 不开思考不调工具、质量低（用户拍板）。
        split_tools = maint_tools(self._stage_schemas())
        content, ordered, _usage = self._stream_call(
            messages, tools=split_tools, purpose="split",
        )
        foreign = self._foreign_tool_calls(ordered, _SPLIT_SUBMIT_TOOL)
        if foreign and self.task is not None:
            self.task.record(
                "maintenance",
                f"split：模型调用了非出口工具 {foreign[:4]}，已忽略",
            )
        product = self._extract_domains(content, ordered)
        evidence = ""
        for tc in ordered or []:
            if tc.get("name") == _SPLIT_SUBMIT_TOOL:
                args = tc.get("arguments") or ""
                evidence = (f"submit_domains 参数 {len(args)} 字符："
                            f"{args[:120]!r}")
                break
        if product is None:
            # 失败即"查因 → 调整 → 再试一次"（2026-09-11：与 org 对称补齐）。
            # 此前分域只有留痕、无恢复路径，而 submit_domains 同样面临超长
            # 截断（指令明说"必须在单次响应内完整输出"）——已知风险却没有
            # 第二跳。messages 一字不动、尾部追加失败现场，只重发一次。
            if not evidence:
                evidence = f"无 submit_domains 调用；正文 {len(content or '')} 字符"
            repair = self._split_repair_messages(
                messages, content, ordered, evidence
            )
            retried = False
            if repair is not None:
                retried = True
                if self.task is not None:
                    self.task.record(
                        "maintenance",
                        f"split：产物不可用，带诊断重发一次（{evidence}）",
                    )
                content, ordered, _usage = self._stream_call(
                    repair, tools=split_tools, purpose="split",
                )
                product = self._extract_domains(content, ordered)
                if product is not None and self.task is not None:
                    self.task.record(
                        "maintenance", "split：重发产物可用，分析继续"
                    )
        if product is None:
            # 仍无可用产物：不静默落空（2026-09-11 实测：submit_domains
            # 参数截断/解析失败 → 分域无任何痕迹）——落一条**失败记录**
            # 并留痕，账本可查。失败现场一并记录（arguments 长度+头部 /
            # 正文长度），下次直接能看出是截断还是空壳还是模型没走工具出口。
            # 2026-09-14：**不再写"保守按不可分处理"这类判定**——分域与否
            # 由代码按结构树决定，模型侧没有判定字段；这里只记录"没拿到树"。
            if not evidence:
                evidence = f"无 submit_domains 调用；正文 {len(content or '')} 字符"
            reason = (
                "分域分析无可用产物（" + evidence + "），未产出结构树"
                + ("，已带诊断重发一次仍失败" if retried else "，不重试")
            )
            pending = rounds[0].setdefault("pending_org", {})
            pending["split_assessment"] = {"reason": reason}
            if self.task is not None:
                self.task.record(
                    "maintenance",
                    f"split：无可用产物（{len(rounds)} 轮批次；"
                    f"{'已带诊断重发一次仍失败；' if retried else ''}"
                    f"{evidence}）",
                )
            self._persist_rounds()
            return False
        domains, unassigned, split = product

        # **原样留档**（2026-09-22 用户："第二次调用画的新节点呢？"）：机械后处理
        # （同名归并／路径绑定／从未分开归并）会改写这份树，改完就再也答不出"模型
        # 这次到底画了什么、新增了哪些节点"。故解析成功那一刻先存一份原样（浅拷贝
        # 足够：下面只改 name/files 这类字段里的列表内容，故用深拷贝），落到批次轮上
        # ＋一条留痕写明**新节点**（注册表里没有的名字＝这次真长出来的）。
        try:
            import copy as _copy
            drawn = _copy.deepcopy([d for d in domains if isinstance(d, dict)])
            names = [str(d.get("name") or "") for d in drawn if d.get("name")]
            known = {str(e.get("name") or "") for e in (self.task.registry or [])
                     if isinstance(e, dict)} if self.task is not None else set()
            fresh = [n for n in names if n not in known]
            for r in rounds:
                r["split_drawn"] = {"nodes": names, "new": fresh}
            if self.task is not None:
                self.task.record(
                    "maintenance",
                    f"分域：这一批画出 {len(names)} 个节点"
                    + (f"，新增 {len(fresh)}（{'、'.join(fresh[:6])}）" if fresh
                       else "（都不是新节点——现有工作线复核）")
                    + f"（{'、'.join(names[:6])}{'…' if len(names) > 6 else ''}）",
                )
        except Exception:  # noqa: BLE001——留档失败不影响分域
            pass

        # **文件编号解析**（2026-09-14 用户思路：路径名太麻烦，用编号）：
        # 模型产物里只写 `L03`/`H07`，Runtime 当场翻回真路径。编号未知、
        # 或用错节（H 当叶子 / L 当历史）→ 带诊断重发一次（与解析失败同款）；
        # 仍坏则中止整批回入水位——宁可重做，不静默错挂。
        def _abort_ids(reason: str) -> None:
            pending = rounds[0].setdefault("pending_org", {})
            pending["split_assessment"] = {"reason": reason}
            if self.task is not None:
                self.task.record("maintenance", f"split：**中止**——{reason}")
            self._persist_rounds()
            raise SplitCoverageError(reason)

        for _attempt in (0, 1):
            file_defects, normalized = self._resolve_file_refs(
                domains, unassigned, live_ids, hist_ids)
            if normalized and self.task is not None:
                self.task.record(
                    "maintenance",
                    f"split：Runtime 归一了 {len(normalized)} 个文件引用"
                    f"（{normalized[0]}…）" if len(normalized) > 1
                    else f"split：Runtime 归一了文件引用（{normalized[0]}）",
                )
            id_defects = (
                file_defects
                + self._validate_block_refs(domains, unassigned, all_ids)
            )
            if not id_defects:
                break
            id_evidence = "；".join(id_defects[:6])
            if _attempt == 1:
                _abort_ids(f"产物文件编号/块 ID 不可用（{id_evidence}）")
            if self.task is not None:
                self.task.record(
                    "maintenance",
                    f"split：编号有误（文件编号或块 ID），带诊断重发一次"
                    f"（{id_evidence}）",
                )
            repair = self._split_repair_messages(
                messages, content, ordered, id_evidence
            )
            if repair is None:
                _abort_ids(f"产物编号不可用且无法重发（{id_evidence}）")
            content, ordered, _usage = self._stream_call(
                repair, tools=split_tools, purpose="split",
            )
            reproduct = self._extract_domains(content, ordered)
            if reproduct is None:
                _abort_ids(f"产物编号不可用，重发后无产物（{id_evidence}）")
            domains, unassigned, split = reproduct

        # 文件域自动归属（2026-09-11）：块的 file ∈ 某域 file_domains 时，
        # Runtime 机械归入该域——模型不必逐块列 block_ids（大幅缩小输出，
        # 防超长截断令分析作废）。模型显式声明的 block_ids 优先（跨域/
        # 例外仍可写）。
        self._auto_assign_domains(domains, round_blocks)
        # 主 agent 兜底（2026-09-10，thoughts 字段收敛后）：没被任何域
        # 认领的块 = 独立思想/零散块 → Runtime 自动归 unassigned（主
        # agent 剩余集合）。模型忘了填 unassigned 也不丢块——语义上
        # "没有域认领"与"归主 agent"等价，不需要模型再声明一次。
        # 2026-09-14：节点声明的**保底块/用户块归宿**（chat_block_ids /
        # user_block_ids）也算认领。
        covered = {
            b for d in domains if isinstance(d, dict)
            for b in ((d.get("block_ids") or []) + (d.get("chat_block_ids") or [])
                      + (d.get("user_block_ids") or []))
        }
        kept = [
            b for b in ((unassigned or {}).get("block_ids") or [])
            if b in all_ids
        ]

        # **主 agent 不许持有文件块**（2026-09-13 用户口径）现在由**构造**保证：
        # 下面 `_bind_files_by_path` 把每个活性文件机械分给某个节点（分不出去就
        # 进 Runtime 机械桶），主 agent 手里永远不会出现文件块——原来的"事后校验
        # + 抛错中止"因此可以整体退场（那也正是"每闭合一轮失败一次"的来源）。
        # 判据仍与 `views.ownership` 同源：归属看节点的 files/file_domains 并集。

        # **文件归属 = 代码算**（2026-09-15 用户口径："分域只需要写结构树和每个
        # agent 的职责，其它都不需要搞了"）：节点用 `path`/`paths` 声明**范围**，
        # 这里把**每个活性文件**按**最深路径前缀**机械分给节点——不再要求模型
        # 逐文件填编号（那是产物被截断、被拒收的头号来源：实测一次写满编号的
        # 产物截断只抢救出 22 个节点、另一次因两个历史文件落点被整批拒收）。
        # 没有节点声明到它的**活性**文件 → 进**公共文件区**（谁都能先动，首次写/改
        # 者得所有权）；**非活性**文件（只读/已删）走下面的 `_auto_claim` 挂到树上
        # 当历史记录。两者不是一类东西，别混：见 `_bind_files_by_path`。
        # **绝不落主 agent**（2026-09-13 原口径不变）。
        # **同名节点先归并**（2026-09-17 实测缺陷）：产物里同一个职责被写成两个同名顶层
        # 节点（各带一片路径）时，落地会造出**两个同名 agent**——而路由/页面/执行者索引
        # 全都按名字认人，同名即无法区分（"谁更深入了解哪一块"整张索引废掉一半）。
        # 归并是纯机械的（同名同父 → 合一，路径/文件/块取并集），不信模型自觉。
        # **机械后处理：单步失败不许拖垮整批**（2026-09-18 用户："以后如何杜绝"）。
        # 这一段（同名归并／按路径绑定／从未分开归并／历史文件挂载）全是纯代码的
        # 结构性整理，它们的产出是"更干净的 domains"，**不是**分域成立的前提——
        # 任一步抛异常就整批 failed，代价是"模型已经算出正确的树，却被我们自己
        # 的整理步骤葬掉"（实测 §193：三个节点的一条合并链上 double-remove
        # ValueError → 四轮全 failed、一个 agent 都没长出来）。故逐步护栏：
        # 出错就跳过这一步、留痕，产物照常往下走。
        def _guard(label: str, fn, *args):
            try:
                return fn(*args)
            except Exception as error:  # noqa: BLE001——机械整理出错不拖垮整批
                if self.task is not None:
                    self.task.record(
                        "maintenance",
                        f"split：{label} 出错已跳过（{type(error).__name__}: "
                        f"{str(error)[:120]}）——产物照常落地，此处只是机械整理",
                    )
                return None
        merged_notes = _guard("同名节点归并", self._merge_same_name_domains, domains)
        if merged_notes and self.task is not None:
            for n in merged_notes[:6]:
                self.task.record("maintenance", f"split：{n}")
            if len(merged_notes) > 6:
                self.task.record(
                    "maintenance",
                    f"split：{merged_notes[0]}（等 {len(merged_notes)} 条，同类的见上）",
                )
        bound = _guard("按路径绑定文件", self._bind_files_by_path, domains)
        if bound is None:
            bind_notes, uncovered_by_scope = [], []
        else:
            bind_notes, uncovered_by_scope = bound
        coupled_notes = _guard("从未分开的域归并", self._merge_never_apart_domains,
                               domains, rounds) or []
        if coupled_notes and self.task is not None:
            for n in coupled_notes[:6]:
                self.task.record("maintenance", f"split：{n}")
        if bind_notes and self.task is not None:
            for n in bind_notes[:6]:
                self.task.record("maintenance", f"split：{n}")
            if len(bind_notes) > 6:
                self.task.record(
                    "maintenance",
                    f"split：{bind_notes[0]}（等 {len(bind_notes)} 条，同类的见上）",
                )
        # 绑定按**代码**重建了各节点的 files，故 `_claimed`（模型声明 vs 轮归属）
        # 不再需要——保留下面的历史文件机械挂载即可。

        # **非 LIVE 文件机械挂载**（2026-09-14 用户口径："非 LIVE 文件也是
        # 必须填满的"——磁盘上没了不等于没用：临时测试脚本验过什么、结果如何，
        # 是后面装配上下文要用的结论）。2026-09-15 起**不再要求模型填**：
        # Runtime 按"最近的活性兄弟/同目录"挂到某个节点下，挂不上的进机械桶。
        claimed_hist = [
            str(f) for d in domains if isinstance(d, dict)
            for f in (d.get("history_files") or [])
        ]
        missing_hist = sorted(
            p for p in set(self._non_live_files())
            if not pathmatch_module.matches(p, claimed_hist)
        )
        if missing_hist:
            # 同上：Runtime 归位（非 LIVE 文件也**绝不落主 agent**——用户口径
            # 2026-09-14"必须挂满"仍成立，只是由代码来挂）
            notes = _guard("历史文件机械挂载", self._auto_claim,
                           domains, missing_hist, "history_files") or []
            if notes and self.task is not None:
                for n in notes[:6]:
                    self.task.record(
                        "maintenance", f"split：Runtime 自动归位（历史文件）——{n}")
                if len(notes) > 6:
                    self.task.record(
                        "maintenance",
                        f"split：Runtime 自动归位（历史文件）——另 {len(notes) - 6} 条",
                    )

        orphans = sorted(all_ids - covered - set(kept))
        if orphans:
            unassigned = {
                "block_ids": kept + orphans,
                "reason": (unassigned or {}).get("reason")
                or "未被任何文件域认领（独立思想/零散块），归主 agent",
                **({"topic": unassigned["topic"]} if isinstance(unassigned, dict)
                   and unassigned.get("topic") else {}),
            }
            if self.task is not None:
                self.task.record(
                    "maintenance",
                    f"split：{len(orphans)} 块未被域认领，已自动归主 agent "
                    f"{orphans[:8]}" + ("…" if len(orphans) > 8 else ""),
                )

        # **主 agent 桶物化成顶层节点**（2026-09-14 用户口径：树里
        # "主 agent（闲谈/未归属）"改名成闲聊的主题，参与顶层计数、但
        # 归属仍是主 agent）。这样"顶层 >1 就分域"的规则能把它算进去，
        # 同时又不会给它生成子 agent（registry 侧按 `main_agent` 跳过）。
        if unassigned and (unassigned.get("block_ids")):
            topic = " ".join(str(unassigned.get("topic") or "").split())[:24]
            bucket = {
                "name": topic or "闲聊（未归属）",
                "description": " ".join(
                    str(unassigned.get("reason") or "闲聊/未归属的工作线")
                    .split()
                )[:120],
                "main_agent": True,
                "chat_block_ids": list(unassigned.get("block_ids") or []),
            }
            domains.append(bucket)
            unassigned = None          # 已并入桶节点，不再重复暂存
            if self.task is not None:
                self.task.record(
                    "maintenance",
                    f"split：闲聊/未归属 {len(bucket['chat_block_ids'])} 块"
                    f"物化为顶层节点「{bucket['name']}」（归主 agent，不生成子 agent）",
                )
        # 暂存到批首轮（与 state_patch 同通道），下一轮开启随 promote 生效
        pending = rounds[0].setdefault("pending_org", {})
        pending["domains"] = domains
        # **没认全的文件进公共区**（2026-09-18 用户口径）：不再据"覆盖不全"
        # 整批闭锁，只把漏认的记下来——`_publish_product_early`/promote 会把
        # 它写进 `Task.public_files`（权限层认它 = 谁都能先动）。
        pending["uncovered_by_scope"] = list(uncovered_by_scope)
        # **分域主体**（2026-09-12，worklog §64）：这批轮里出现最多的那个视图。
        # 为什么不取"promote 那一刻的本轮视图"：异步维护可能跨轮完成，届时
        # 当前轮早已换人（甚至换成主 agent）——产物就会被登记成"主 agent 分域"
        # （A、B…），而它其实是 A 在裂（应为 A-1、A-2…）。
        view_counts: dict[str, int] = {}
        for rr in rounds:
            v = str(rr.get("active_view") or "").strip()
            if v:
                view_counts[v] = view_counts.get(v, 0) + 1
        dominant = max(view_counts, key=lambda k: view_counts[k]) if view_counts else ""
        if dominant == views_module.MAIN_AGENT_ID:
            dominant = ""
        pending["split_parent"] = dominant
        if unassigned:
            pending["unassigned"] = unassigned
        if split:
            pending["split_assessment"] = split
        self._persist_rounds()
        return True

    def _auto_assign_domains(
        self, domains: list[dict], round_blocks: dict[int, list[dict]]
    ) -> None:
        """把文件块按文件归属机械归入对应节点（零 LLM，原地修改 domains）。

        匹配规则与 `views.ownership` / 覆盖校验**同一套**：走
        `views._file_domain_entries`（并集 = files 具体清单 + 旧 file_domains
        前缀 + history_files），精确或目录前缀命中即归入。
        （2026-09-14 修：此前只认 `file_domains` 旧字段，而新产物按指令只给
        `files` —— 那条路下文件块一个都归不进去、全落进主 agent 兜底桶。）
        已显式出现在任何节点 block_ids 里的块不覆盖（尊重模型的例外声明）。
        """
        if not domains:
            return
        block_file = {
            b["id"]: b.get("file")
            for blocks in round_blocks.values() for b in blocks
            if b.get("kind") == "file" and b.get("file")
        }
        if not block_file:
            return
        claimed = {
            b for d in domains if isinstance(d, dict)
            for b in (d.get("block_ids") or [])
        }
        entries = views_module._file_domain_entries(domains)
        if not entries:
            return
        domain_by_name: dict[str, dict] = {
            d["name"]: d for d in domains
            if isinstance(d, dict) and d.get("name")
        }
        for bid, f in block_file.items():
            if bid in claimed:
                continue
            name = views_module._match_domain(str(f), entries)
            if name is None:
                continue
            target = domain_by_name.get(name)
            if target is not None:
                target.setdefault("block_ids", []).append(bid)


    def _file_groups(self) -> dict[str, dict]:
        """文件账本按**归一路径**聚合（零 LLM）。

        同一个物理文件常以多种写法入账（`t1_hello.txt` / `./t1_hello.txt` /
        `sub/../t1_hello.txt`——agent 当时就是这么访问的），不聚合会变成
        "几个不同文件"且互相歧义（2026-09-14 实测：覆盖校验因此误判漏项）。
        聚合后：
        * `state`：live（有"写过且没被删"的记账）/ dead（只被删过）/ read_only；
        * 写/读次数求和；块引用并集。
        """
        ledger = lifecycle_module.FileLedger()
        for rr in self.rounds:
            ledger.update(rr, blocks=blocks_module.segment_round_by_file(rr))
        groups: dict[str, dict] = {}
        for path, e in ledger.entries().items():
            key = pathmatch_module.norm(str(path)) or str(path)
            g = groups.setdefault(
                key, {"state": "read_only", "write": 0, "read": 0, "refs": []}
            )
            state = str(e.get("state") or "")
            write = int(e.get("write_count") or 0)
            g["write"] += write
            g["read"] += int(e.get("read_count") or 0)
            g["refs"] += [str(x) for x in (e.get("block_refs") or [])]
            if state == lifecycle_module.STATE_DEAD:
                g["dead"] = True
            elif write > 0:
                g["live_seen"] = True
        for key, g in groups.items():
            if g.get("live_seen"):
                g["state"] = "live"
            elif g.get("dead"):
                g["state"] = "dead"
            else:
                g["state"] = "read_only"
        return groups

    def _split_file_map(self) -> tuple[dict[str, str], dict[str, str]]:
        """**文件编号表**（模型侧编码，2026-09-14 用户思路）。

        用户提的问题："用路径名太麻烦，给每个文件按顺序起个简单编号"。
        采纳方式：编号**只是模型侧的引用符**——硬数据里按 `L00 = 路径` /
        `H07 = 路径` 列出，模型产物里只写编号；Runtime 在提取产物后**立刻
        翻译回真路径**，下游（注册表/视图/前端）看到的仍是路径，零兼容负担。

        * `L00…` = 活性文件（split 单元，只能出现在 file/files）
        * `H00…` = 非 LIVE 文件（只能出现在 history_files）
        前缀分节还能做**机械校验**：编号未知、或把 H 填进叶子 → 当场报错
        （带诊断重发一次），不再依赖路径字符串比对。

        排序保证确定性：同一批数据两次分析编号一致（重试/回放都可复现）。
        """
        groups = self._file_groups()
        live = sorted(k for k, g in groups.items() if g["state"] == "live")
        hist = sorted(k for k, g in groups.items() if g["state"] != "live")
        return ({f"L{i:02d}": p for i, p in enumerate(live)},
                {f"H{i:02d}": p for i, p in enumerate(hist)})

    @staticmethod
    def _resolve_file_refs(
        domains: list, unassigned, live_ids: dict[str, str],
        hist_ids: dict[str, str],
    ) -> tuple[list[str], list[str]]:
        """把产物里的文件编号翻回真路径（原地修改）；返回 (缺陷清单, 归一痕迹)。

        * `file` / `files`：必须用 L 编号（或直接给路径，兼容手写/旧产物）；
        * `history_files`：必须用 H 编号（或路径）；
        * 编号未知 / 用错节（H 当叶子、L 当历史）→ 缺陷（调用方带诊断重发）。

        **路径形态也要归一**（2026-09-15）：模型抄路径时会按"项目自己的视角"写
        （`src/a.cpp` 而真实是 `cpp/src/a.cpp`）或带反引号/引号——原先原样放行，
        于是覆盖检查里**全军覆没**（实测会话 20260915-131130-010611：两批分域、
        27/29 个文件"没有任何域认领"、烧掉 134 万 prompt tok 一个域没长出来）。
        这里做**唯一化归位**：精确命中 → 用它；唯一后缀命中 → 补成全路径
        （记一条归一痕迹，人视图可查）；对不上或歧义 → 原样保留（后面的
        Runtime 归位再兜）。
        """
        import re as _re
        id_re = _re.compile(r"^([LH])(\d+)$", _re.IGNORECASE)
        defects: list[str] = []
        normalized: list[str] = []
        pool = [p for p in list(live_ids.values()) + list(hist_ids.values()) if p]

        def canon(raw: str) -> str:
            """路径引用 → 真路径：精确 → 唯一后缀；无命中/歧义原样返回。"""
            want = pathmatch_module.norm(raw)
            if not want:
                return raw
            for p in pool:
                if pathmatch_module.norm(p) == want:
                    return p
            tail = "/" + want.lstrip("/")
            hits = [p for p in pool if pathmatch_module.norm(p).endswith(tail)]
            if len(hits) == 1:
                return hits[0]
            return raw

        def ref(v, where: str, ids: dict[str, str], other: dict[str, str],
                label: str, wrong_label: str) -> str:
            raw = str(v or "").strip()
            m = id_re.match(raw)
            if not m:
                fixed = canon(raw)
                if fixed != raw:
                    normalized.append(f"{raw} → {fixed}")
                return fixed
            key = f"{m.group(1).upper()}{int(m.group(2)):02d}"
            if key in ids:
                return ids[key]
            if key in other:
                defects.append(f"{where} 用了{wrong_label}编号 {raw}（{label}应为 "
                               f"{'L' if label == '活性文件' else 'H'} 编号）")
                return raw
            defects.append(f"{where} 引用了不存在的编号 {raw}")
            return raw

        for d in domains or []:
            if not isinstance(d, dict):
                continue
            where = f"节点「{d.get('name') or '?'}」"
            if d.get("file"):
                d["file"] = ref(d["file"], f"{where}.file", live_ids, hist_ids,
                                "活性文件", "非 LIVE 文件")
            if d.get("files"):
                d["files"] = [ref(f, f"{where}.files", live_ids, hist_ids,
                                  "活性文件", "非 LIVE 文件")
                              for f in d["files"]]
            if d.get("history_files"):
                d["history_files"] = [
                    ref(f, f"{where}.history_files", hist_ids, live_ids,
                        "非 LIVE 文件", "活性文件")
                    for f in d["history_files"]
                ]
        return defects, normalized

    @staticmethod
    def _validate_block_refs(
        domains: list, unassigned, all_ids: set
    ) -> list[str]:
        """产物引用的块 ID 必须真的在[分块地图]里（2026-09-14 用户口径）。

        此前未知块 ID 是**静默**的：那块没被认领 → 兜底归主 agent，模型把
        `R13-B1` 抄成 `R31-B1` 这类错误就藏过去了（块数对不上只能靠人看）。
        现在判错 → 带诊断重发一次 → 仍错整批回入水位。

        **没有分块地图时不做这项校验**（2026-09-24，外部评审查出）：V4 的输入
        **没有块**（调用点传的 `all_ids` 恒为空集，那行注释也写着"块引用校验自然
        空过"）——可下面的 `_check` 判的是 `raw not in all_ids`，于是**任何非空
        块 ID 都被判成缺陷**。而 `_ORG_DOMAINS_SCHEMA` 里**仍然广告着**
        `block_ids`/`chat_block_ids`/`user_block_ids` 并让模型"逐字取自[分块地图]"
        ——模型照 schema 一填，就触发缺陷 → 重发 → 仍坏 → `SplitCoverageError`
        **整批中止**，本轮拿不到任何域树。等于"照说明书做反而失败"。

        判据改成"**有地图才校验**"：`all_ids` 为空说明根本没有可比对的集合，
        此时校验是空转的（没有"不存在的块"这回事），跳过即可。
        """
        defects: list[str] = []
        if not all_ids:
            return defects          # 无地图 → 无从比对（V4 恒走这条）

        def _check(ids, where: str) -> None:
            for b in ids or []:
                raw = str(b or "").strip()
                if raw and raw not in all_ids:
                    defects.append(f"{where} 引用了不存在的块 ID {raw}")

        for d in domains or []:
            if not isinstance(d, dict):
                continue
            where = f"节点「{d.get('name') or '?'}」"
            _check(d.get("block_ids"), f"{where}.block_ids")
            _check(d.get("chat_block_ids"), f"{where}.chat_block_ids")
            _check(d.get("user_block_ids"), f"{where}.user_block_ids")
        if isinstance(unassigned, dict):
            _check(unassigned.get("block_ids"), "unassigned.block_ids")
        return defects

    @staticmethod
    def _round_edited_files(round_: dict) -> list[str]:
        """这一轮里被**改过**的文件（写入/编辑/删除）。

        **只读不算**（2026-09-17 修）：读文件说明不了归属——任何 agent 都可能读任何
        文件。实测教训：R8 只是 `read_file`/`grep` 了 `serve.py`，却因此把「现场投影」
        标成有一条独占轮，从而**阻止**了它和「附件通道」合并（那本是同一条活）。
        """
        out: list[str] = []
        for block in blocks_module.segment_round_by_file(round_):
            if block.get("kind") != "file" or not block.get("file"):
                continue
            ops = {str(o.get("op")) for o in (block.get("ops") or [])}
            if not ops & {"write", "edit", "delete"}:
                continue
            path = str(block["file"])
            if path not in out:
                out.append(path)
        return out

    @staticmethod
    def _clean_domain_name(name: str, entry: dict) -> str:
        """名字里带**主 agent 身份**的，按它实际管的文件改个机械名（原地返回新名）。

        2026-09-18 实测（会话 `20260920-135936-e115aa`）：模型在上下文里见过职责表的
        `Main（主agent）：…` 那一行，就把主 agent 当成树根，产出 `Main（主agent）-1`／
        `-2` 当两个域的名字——而**名字即身份**（路由、页面、执行者索引都按名字认人），
        这名字会被读成"主 agent 的变体"。改名取**多数文件的顶层目录**（机械、可复核），
        原名与改名都留痕。
        """
        text = str(name or "").strip()
        if not text:
            return text
        low = text.lower()
        if not any(k in low for k in ("main", "主agent", "主 agent")):
            return text
        files = [str(f) for f in (entry.get("files") or []) if str(f).strip()]
        tops = [f.split("/")[0] for f in files if "/" in f]
        if not tops:
            return text
        return max(set(tops), key=tops.count)

    def _land_domains_incremental(self, domains: list) -> tuple[list[str], list[str], list[str]]:
        """**增量落地**分域产物（V4）：名字即身份，只增不重排。

        规则（2026-09-17 用户口径"只有后面不得不分时才分这么细"＋"不许重排身份"）：

        * 新节点名字**已存在** → 就地更新那条（保留 id），文件/职责/历史文件按现状改写
          （归属结算：被新域接手的文件从旧条目清单里减掉）；
        * 新节点名字**没出现过** → 发**最小空闲字母 id**（不用位置，避免把 `A` 换个意思）；
        * **不退休任何既有条目**：这一版产物没提到它，它的文件与职责原样保留（下一批若把它并进
          别的域，走"同名并"或"从未分开"那条，而不是悄悄删人）。

        返回 `(added, updated, settle_lines)`。
        """
        # 同名即同一身份：注册表里若已累积同名（产物落地按**名字**就地更新、
        # 加载期回填按**位置**发 id，两条路径认到不同 id 就会留下两条），
        # 先当场收口——否则本批的 `by_name`（同名取最后一个）与路由的
        # `_registry_entry_for`（同名取第一个）会指向不同条目（身份分裂）。
        # 此前合并只在加载期跑，运行中产生的同名要等下次重载才收口。
        merged = registry_module.merge_same_name_entries(self.task.registry)
        if merged and self.task is not None:
            self.task.record("maintenance", "增量落地前合并同名：" + "；".join(merged))
        # 归属重建前的快照：产物没声明到的**已认领**文件，重建后要贴回原主
        # （认领由"第一次写/改"决定，与分域无关——见 `registry.reinstate_claims`）。
        before = registry_module.ownership_snapshot(self.task.registry)
        entries = registry_module.build_entries(domains, "")
        by_name = {
            str(e.get("name")): e for e in (self.task.registry or [])
            if isinstance(e, dict) and str(e.get("name") or "")
            and str(e.get("id")) != registry_module.MAIN_AGENT_ID
        }
        added: list[str] = []
        updated: list[str] = []
        for entry in entries:
            name = str(entry.get("name") or "")
            if not name:
                continue
            # 名字里带主 agent 身份 → 机械改名（见 `_clean_domain_name`）
            cleaned = self._clean_domain_name(name, entry)
            if cleaned != name:
                if self.task is not None:
                    self.task.record(
                        "maintenance",
                        f"增量落地：节点名「{name}」是主 agent 的名字/编号形态，"
                        f"按它管的文件改名为「{cleaned}」（名字即身份，不能顶主 agent 的名）",
                    )
                name = cleaned
                entry["name"] = cleaned
            existing = by_name.get(name)
            how = "名字"
            if existing is None:
                # **名字匹配不上就按文件重叠认身份**（≥50%）：模型每次跑都会改名（实测
                # 它把 `[现有域]` 的编号当名字用），只认名字会让身份跟着名字一起丢。
                # 这条是"名字即身份"的机械兜底：文件名册才是硬证据。
                mine = {str(f) for f in (entry.get("files") or [])}
                best, best_hit = None, 0
                for candidate in (self.task.registry or []):
                    if not isinstance(candidate, dict):
                        continue
                    if str(candidate.get("id")) == registry_module.MAIN_AGENT_ID:
                        continue
                    hit = len(mine & {str(f) for f in (candidate.get("files") or [])})
                    if hit > best_hit:
                        best, best_hit = candidate, hit
                if best is not None and mine and best_hit / len(mine) >= 0.5:
                    existing, how = best, "文件重叠"
            if existing is None:
                fresh = dict(entry)
                # 血缘 id（§63 的口径）：`父名-1`/`父名-2` 这类再裂出来的，沿用父域 id 作前缀
                # （`A-1` 而不是发个新字母）——**只增不重排**：既有 id 一个都不动。
                parent_name, _, suffix = name.rpartition("-")
                parent_entry = by_name.get(parent_name) if suffix.isdigit() else None
                fresh["id"] = (
                    f"{parent_entry['id']}-{suffix}" if parent_entry is not None
                    else registry_module.next_free_top_id(self.task.registry)
                )
                fresh["name_provisional"] = False
                self.task.registry.append(fresh)
                by_name[name] = fresh
                added.append(fresh["id"])
                continue
            changed = False
            old_key = str(existing.get("name") or "")
            # `name` 也在更新之列：名字是**现状**的一部分（模型改名＝现状变了），
            # 而**身份是 id**——名字跟着现状走、id 不动，就是"名字变了，身份没变"。
            for key in ("name", "description", "goal", "files", "file_domains",
                        "history_files", "file_notes"):
                value = entry.get(key)
                if value in (None, "", [], {}):
                    continue
                if existing.get(key) != value:
                    existing[key] = value
                    changed = True
            if changed:
                existing.pop("name_provisional", None)
                updated.append(str(existing.get("id")))
                # `by_name` 是**本批内**的身份索引：既有条目改了名，索引键要跟着
                # 搬，否则同批里再出现旧名会配到这条已改名的条目上（同名双份）。
                new_key = str(existing.get("name") or "")
                if old_key and new_key and old_key != new_key:
                    by_name.pop(old_key, None)
                    by_name.setdefault(new_key, existing)
            if how != "名字":
                note = f"「{name}」按{how}认到 {existing.get('id')}（名字变了，身份没变）"
                if self.task is not None:
                    self.task.record("maintenance", f"增量落地：{note}")
        # 归属结算：新产物的文件全集，从**其它**条目（含主 agent）的清单里减掉
        settle = registry_module.settle_ownership(
            self.task.registry,
            [e for e in self.task.registry
             if str(e.get("id")) in set(added) | set(updated)],
        )
        # 已认领但**这批产物没盖到**的文件贴回原主（认领与分域无关）
        kept = registry_module.reinstate_claims(self.task.registry, before)
        if kept:
            self.task.record(
                "maintenance",
                f"认领保持：{len(kept)} 个已认领文件没被这批产物覆盖，仍归原主（"
                + "；".join(kept[:6]) + ("…" if len(kept) > 6 else "") + "）",
            )
        return added, updated, settle

    def _publish_landing_notes(self, added: list[str], updated: list[str]) -> None:
        """落地的留痕：新增/更新了谁（名字即身份，改了什么要说清）。"""
        if self.task is None:
            return
        if added:
            names = "、".join(
                f"{e.get('id')}（{e.get('name')}）" for e in self.task.registry
                if str(e.get("id")) in set(added)
            )
            self.task.record("maintenance", f"增量落地：新增 agent {names}")
        if updated:
            self.task.record(
                "maintenance",
                f"增量落地：更新 {len(updated)} 个既有 agent（{('、'.join(updated))}）"
                "——名字即身份，id 不变",
            )

    def _fill_spawned_agent_duties(self, round_: dict) -> None:
        """**就地新建的 agent 没自己补职责时，用它这一轮的段落补上**（机械兜底）。

        用户口径（2026-09-17）："就地新建……它做完再补上自己的职责描述＋这轮整理"。它若忘了调
        `update_responsibility`，条目就一直是占位名——这里在轮闭合处兜底：拿它这一轮的段落
        （有产物的那条）当职责，并留痕写明这是**自动补的**（它自己没写）。

        **顺带把 `status` 校准**（2026-09-24，外部评审查出）：`_spawn_agent` 建条目时
        写死 `status="active"`，而**唯一会改它的** `split_lifecycle.apply_status` 只处理
        "分域产物里点到名的域"——就地新建的 agent 不在其中。于是**它若此后一轮都没干
        （路由没走它），条目永远停在 `active`**：自称在干活、实际什么也没做（实测复现）。
        判据与 `apply_status` 同一条：**该域名下有命中轮 → active，否则 dormant**
        （`split_lifecycle` 模块 docstring 明写"材料事实"）——这里只是把同一条判据用到
        被漏掉的那条创建路径上。
        """
        if self.task is None or not round_:
            return
        seq = int(round_.get("seq") or 0)
        for entry in self.task.registry or []:
            if not isinstance(entry, dict) or not entry.get("name_provisional"):
                continue
            if int(entry.get("spawned_at") or 0) > seq:
                continue
            # **status 校准**（先做，与有没有段落无关）：按"它名下有没有轮"重算。
            # 有轮 = 它真接着活干过 → active；没有 = 建了没派上用场 → dormant。
            # 这与 apply_status 同判据，故两边不会给出不同答案。
            view_id = str(entry.get("id") or "")
            has_round = any(
                str((r or {}).get("active_view") or "") == view_id
                for r in (self.rounds or [])
            )
            want = "active" if has_round else "dormant"
            if view_id and entry.get("status") != want:
                was = entry.get("status")
                entry["status"] = want
                self.task.record(
                    "maintenance",
                    f"新建域状态校准：{view_id} {was} → {want}"
                    f"（{'名下有轮' if has_round else '名下没有任何轮'}）",
                )
            sentence = str((note_module.note_segments(round_) or [{}])[0].get("sentence") or "")
            if not sentence:
                continue
            entry["description"] = sentence[:120]
            entry.pop("name_provisional", None)
            self.task.record(
                "maintenance",
                f"自动补职责：{entry.get('id')}（它没自己写）——用 R{seq} 的段落",
            )

    def _maybe_fall_back_to_public(self, round_: dict) -> None:
        """子 agent 到水位 ＝ **回落**，不是自己折（V4 §3.8，2026-09-17 用户口径）。

        "子 agent 上下文达到水位，那其就替换为公共上下文即可。然后激活时划分职责即可。"
        以及"其它子 agent 水位再满的时会与主 agent 同步，这个时候判断，如果当前公共上下文
        占用 40% 的水位，也就是 40K，那就折叠早期的内容"。

        做法：把自己的 `forked_at` 推到**当前轮**（＝重新从"当前公共上下文 ＋ 自己的职责"
        起一段新前缀）——**在轮闭合那一刻生效**（2026-09-22 用户："就是 R7 闭合时就生效，
        不是 R8 生效的"），并在公共那条线已占 **40% 水位**时先折一次早期内容（给它留余量）。
        """
        if self.task is None or self._registry_entry_for is None:
            return
        view = str((round_ or {}).get("active_view") or "")
        if not view or view == registry_module.MAIN_AGENT_ID:
            return                               # 主 agent 不 fork、也不回落
        entry = self._registry_entry_for(view)
        if entry is None or int(entry.get("forked_at") or 0) <= 0:
            return
        size = int(entry.get("ctx_cur") or 0)
        if size < self._org_watermark:
            return
        public = self._registry_entry_for(registry_module.MAIN_AGENT_ID) or {}
        if int(public.get("ctx_cur") or 0) >= 0.4 * float(self._org_watermark):
            # 公共那条线也满了 → **先整理早期内容**再让它回落（用户口径的 40% 线）
            self._advance_fold_line(with_catch_up=True)
            self.task.record(
                "fold",
                f"回落前先整理：公共上下文已占 40% 水位（{int(public.get('ctx_cur') or 0):,}"
                f" / {int(0.4 * self._org_watermark):,}）",
            )
        seq = int((round_ or {}).get("seq") or 0)
        # **到水位 = 两件事**（用户口径 2026-09-22："A 触发替换也要触发分域机制"）：
        # ①分域判定（它那条线要不要再往下分）②替换（回落）。①必须在②**之前**、并且用
        # **替换前的体量**做判据——替换之后这条线就"看不见"了（`_split_go` 是当场测量）。
        # 走与维护同一条队列（异步时不在轮闭合处干等）。
        try:
            snapshot = self._maint_snapshot()
            if snapshot is not None:
                # 判据按**域名**索引（`_view_assembly_watermarks` 的键是域名字）
                self._over_hint = (str(view), int(size))
                if self.async_organization:
                    self._org_queue.put(("v4", [], snapshot))
                    self._ensure_worker()
                else:
                    self._maybe_split_v4()
        except Exception:  # noqa: BLE001——分域判定失败不该挡住回落
            pass
        # **在轮闭合那一刻生效**：把"到这一轮为止"的全文一起替换掉（这一轮也在被替换的
        # 全量里），新前缀从**下一轮**起——下一轮开始时它就是已完成的状态（用户口径 2026-09-22）。
        entry["forked_at"] = seq + 1
        entry["ctx_cur"] = 0
        entry["ctx_peak"] = 0
        self.task.record(
            "route",
            f"回落：{entry.get('id')} 到水位（{size:,}）→ 在 R{seq} 闭合时替换掉"
            f"到 R{seq} 为止的全部全文，重建为「当前公共上下文 ＋ 自己的职责」"
            f"（新前缀从 R{seq + 1} 起）",
        )
        self._persist_rounds()

    def _existing_domain_lines(self) -> list[str]:
        """`[现有域]`：把当前注册表里的域摆给模型，**名字即身份**（增量演进的一半）。

        为什么必须给：模型每次分域都会**重新起名**（两次跑下来名字都不一样），名字一变，
        "按名字匹配既有条目"就匹配不上，身份照样重排。故把现有域连文件清单一起摆出来，
        并要求原样沿用——机械那半在 `_land_domains_incremental`。
        """
        lines: list[str] = []
        for entry in (self.task.registry if self.task is not None else None) or []:
            if not isinstance(entry, dict):
                continue
            if str(entry.get("id") or "") == registry_module.MAIN_AGENT_ID:
                continue
            files = [str(f) for f in (entry.get("files") or [])]
            shown = "、".join(files[:6]) + ("…" if len(files) > 6 else "")
            # **名字在前、id 只当附注**：实测把 id 写在行首，模型会把 id 当成名字用
            # （产出两个叫 "A"/"B" 的节点，名字匹配全落空）。
            lines.append(
                f"「{entry.get('name')}」（内部编号 {entry.get('id')}，"
                f"管 {len(files)} 个文件）：{shown or '暂无文件'}"
            )
        return lines

    def _absorb_ownerless_live_files(self, registry: list) -> list[str]:
        """**无主活性文件自动进公共区**（2026-09-20 用户统一口径）。

        用户口径："无主文件，任何人可写，第一个写/改的人自动成为其主，后面 agent 就
        不可操作了"——**无主 = 公共 = 待认领**，不是机制问题。旧行为（2026-09-17）
        把"有活性文件无人管"报成 ⛔ 机制问题叫人，与 2026-09-18 起的公共区机制重复
        （同样的事实，一处显示"谁都能先动手"、一处报"请报告"）——这正是用户说的
        "新老机制混杂"。现在统一：无主活性文件**并入公共文件区**（谁都能先动手，
        第一次写/改的 agent 得所有权），权限层 `owner_of_file` 判 None 即视为公共。

        "无人管"用的是**权限层同一把尺子**（`registry.owner_of_file`）。分域前不算
        （那时主 agent 全权，P4）。返回本次并入公共区的文件（留痕用）。
        """
        if self.task is None:
            return []
        public = list(getattr(self.task, "public_files", None) or [])
        orphans = [
            str(p) for p in self._live_files()
            if registry_module.owner_of_file(registry, str(p), public) is None
        ]
        if not orphans:
            return []
        fresh = [p for p in orphans if p not in public]
        if not fresh:
            return []
        self.task.public_files = public + fresh
        shown = "、".join(fresh[:8]) + ("…" if len(fresh) > 8 else "")
        self.task.record(
            "maintenance",
            f"无主活性文件自动进公共区（{len(fresh)} 个：{shown}）——谁都能先动手，"
            "第一次写/改的 agent 得所有权（2026-09-20 口径：无主不是机制问题）",
        )
        self.task.save()
        return fresh

    def _live_cooccurrence_lines(self, rounds: list[dict]) -> list[str]:
        """**同轮共现**的机械事实：哪些活性文件在同一轮里一起被动过。

        为什么给模型看（2026-09-17 用户："A-F 有些过分分域了"）：一轮里一起被改的
        文件就是**一条活**（实测 R7 一轮同时改 attachments.py ＋ assembly.py ＋
        serve.py ＋ webui/index.html ＋ worklog——那是"加附件通道"这一件事，被拆成
        四个域了）。这是**事实**，判断仍归模型；代码侧的兜底见 `_merge_never_apart_domains`。
        """
        live = set(self._live_files())
        lines: list[str] = []
        for r in rounds[-12:]:                     # 最多看最近 12 轮，别把输入撑大
            paths = [p for p in self._round_edited_files(r) if p in live]
            if len(paths) >= 2:                    # 单个文件谈不上"共现"
                lines.append(f"R{r.get('seq')}：{'、'.join(paths[:8])}")
        return lines

    def _merge_never_apart_domains(self, domains: list, rounds: list[dict]) -> list[str]:
        """**从未分开过的两个顶层域 → 合成一个**（零 LLM 兜底，原地改 domains）。

        判据（机械、保守）：两个顶层节点各自的活跃轮集合（按它们名下的文件在哪些轮
        被**改过**算，只读不算）**互相包含且都非空**——也就是说，从没有哪一轮只动了其中一个。
        "从没单独出现过"的两摊活不是两条工作线，是一条。

        两条护栏（都是实测吃出来的，见函数体里的注释）：

        * **共现 ≥2 轮**才算证据——一轮共现只是"它们一起出现过"，一个样本分不出
          "一条活"与"这轮正好都碰了"；
        * **两个都是既有 agent 就不并**——名字即身份，老身份只能由人（或它们自己）
          重划，机械判据不许因为"这一批只跑过一轮"把一条工作线吞掉。
        返回留痕。
        """
        tops = [d for d in domains
                if isinstance(d, dict) and d.get("name")
                and not str(d.get("parent") or "").strip()
                and not d.get("main_agent") and not d.get("runtime_auto")]
        if len(tops) < 2:
            return []
        touched: dict[int, set] = {
            int(r.get("seq") or 0): set(self._round_edited_files(r))
            for r in rounds
        }
        touched = {seq: paths for seq, paths in touched.items() if paths}
        # 活跃轮按**位置**索引：合并会改名（名字拼起来），拿名字当键会在下一次
        # 迭代里扑空（实测 KeyError：'附件与装配＋前端'）。
        active: list[set[int]] = []
        for node in tops:
            files = {str(f) for f in (node.get("files") or [])}
            active.append({seq for seq, paths in touched.items() if files & paths})
        notes: list[str] = []
        # **既有 agent 不许被这样并掉**（2026-09-20 用户报障后立）：这条"从未分开"的判据
        # 是给**新提出来的一批节点**做瘦身用的（防"同一摊活被拆成两三个域"），可它按
        # **本批轮的活跃集合**判定——一批只含 1 轮时，那一轮碰到过的两个**老 agent**
        # 看起来也"从未分开"，于是两条既有的工作线被拼成一个名字（实测会话
        # 20260918-165925-fe2e72：11:06「项目说明与工作日志」并进「视觉眼睛与看图预算」，
        # 09:49 连「webui 前端页面」一起并成三段名，注册表留下一同名空壳，界面成了
        # "B 未激活（零成本待命）"）。名字即身份：老身份只能由人（或它们自己）重划，
        # 不能因为"这一批只跑过一轮"被机械吞掉。
        existing_names = {
            str(e.get("name")) for e in (self.task.registry or [])
            if isinstance(e, dict) and str(e.get("name") or "")
        } if self.task is not None else set()
        merged_into: set[int] = set()
        for i, a in enumerate(tops):
            if i in merged_into:
                continue
            for j in range(i + 1, len(tops)):
                if j in merged_into:
                    continue
                b = tops[j]
                ra, rb = active[i], active[j]
                if not ra or not rb:
                    continue
                if (str(a.get("name") or "") in existing_names
                        and str(b.get("name") or "") in existing_names):
                    notes.append(
                        f"同轮从未分开的域**不并**：「{a.get('name')}」与「{b.get('name')}」"
                        "都是既有 agent（名字即身份，机械判据不重划老身份）"
                    )
                    continue
                # 判据（2026-09-17 用户口径："除非这个节点的活性文件，可以不查阅其它节点的
                # 活性文件完成大部分工作"）：**自足度低就并**——
                # ① 两者的活跃轮完全相同（谁都没单独出现过）；或
                # ② 共现 ≥2 轮且共现占比 ≥60%（"大部分活都得跟对方一起干"）。
                # 下限不能松：试过更松的"子集即并"，一个只在单轮出现的域会被**任何**同轮域
                # 包含，5 个域当场并成 2 个。
                #
                # **共现要 ≥2 轮才算数**（2026-09-20 改）：一轮共现只是**一个样本**——
                # "它们一起出现过"和"它们没分开过"在这一轮里是同义的（凡是这轮碰过的
                # 域，两两都"从未分开"）。实测会话 20260918-165925-fe2e72 就是这样被
                # 反复吞并的：batch R1-R4 时「视觉眼睛」与「工作日志」活跃集合都是 {R3}
                # （各只碰过一次），batch 只剩 R6 时更多域都是 {R6}——两次分域各吞掉一条
                # 工作线，最后拼出三段名。样本不足就**不并**，留痕写清为什么。
                shared = ra & rb
                ratio = len(shared) / max(1, min(len(ra), len(rb)))
                if len(shared) < 2:
                    if ra == rb:
                        notes.append(
                            f"同轮从未分开的域**不并**：「{a.get('name')}」与"
                            f"「{b.get('name')}」只有 {'、'.join('R%d' % s for s in sorted(shared))}"
                            " 一轮共现（一个样本不算证据）"
                        )
                    continue
                if ra != rb and ratio < 0.6:
                    continue
                gone_name = ""
                # 留哪个名字：**文件多的那个**（它更像这条活的主名，如「附件」含 3 个
                # 文件、「上下文装配」只有 1 个），其次看描述长短
                keep, gone = sorted(
                    (a, b),
                    key=lambda n: (-len(n.get("files") or []),
                                   -len(str(n.get("description") or ""))),
                )
                # **被并掉的那一方不再参与后续配对**（它已经不是一个域了）——书签
                # 记在**被并掉**的头上；保留方继续参与（还可以跟别人并）。
                # 2026-09-18 实测（会话 20260918-104931-987e97）：这里原先记的是**保留**
                # 方的索引，被并掉的索引下一对照样进来——同一个对象 remove 两次 →
                # `ValueError: list.remove(x): x not in list` → 整批分域失败。
                # 若被并掉的是**外层**节点，本外轮就此打住（它已经不在 domains 里了）。
                if gone is a:
                    merged_into.add(i)
                else:
                    merged_into.add(j)
                keep.setdefault("files", [])
                for f in gone.get("files") or []:
                    if f not in keep["files"]:
                        keep["files"].append(f)
                if not keep.get("description"):
                    keep["description"] = str(gone.get("description") or "")
                # **名字也要如实**：合并后的节点名下多了原来那摊活，名字要跟着说清
                # （名字是路由与执行者索引的身份，"前端页面"里揣着 attachments.py
                # 会把人骗到）。拼不下（太长）就保留主名，留痕里说明。
                keep_name, gone_name = str(keep.get("name") or ""), str(gone.get("name") or "")
                composed = f"{keep_name}＋{gone_name}"
                if len(composed) <= 30 and gone_name not in keep_name:
                    keep["name"] = composed
                _drop_domain_by_identity(domains, gone)
                notes.append(
                    f"同轮从未分开的域合并：「{gone_name}」→「{keep.get('name')}」"
                    f"（活跃轮 {'、'.join('R%d' % s for s in sorted(ra | rb))}）"
                )
                if gone is a:
                    break
        return notes

    @staticmethod
    def _merge_same_name_domains(domains: list) -> list[str]:
        """**同名同父的节点合成一个**（原地改 `domains`，零 LLM）。

        动机（2026-09-17 实测）：产物里「上下文装配与附件注入」出现两次（各带一片路径），
        落地造出两个同名 agent（A/B），职责表按名字合并 → 两条拿到同一段描述、文件各拿
        一半，而名字是路由与执行者索引的唯一身份。语义上"一个职责多条路径"本就该用一个
        节点写（`paths` 数组），故这里按 (父, 名) 归并：路径/文件/块/描述取并集。

        返回留痕（每条一句）。
        """
        groups: dict[tuple[str, str], list[dict]] = {}
        for node in domains:
            if not isinstance(node, dict) or not node.get("name"):
                continue
            groups.setdefault(
                (str(node.get("parent") or ""), str(node.get("name"))), []
            ).append(node)
        notes: list[str] = []
        for (parent, name), nodes in groups.items():
            if len(nodes) < 2:
                continue
            keep = nodes[0]
            paths: list[str] = []
            for node in nodes:
                for value in ([node.get("path")]
                              + list(node.get("paths") or [])):
                    text = str(value or "").strip()
                    if text and text not in paths:
                        paths.append(text)
            if paths:
                if len(paths) == 1:
                    keep["path"] = paths[0]
                    keep.pop("paths", None)
                else:
                    keep["paths"] = paths
                    keep.pop("path", None)
            for field in ("files", "history_files", "file_domains",
                          "block_ids", "chat_block_ids", "user_block_ids"):
                union: list[str] = []
                for node in nodes:
                    for value in node.get(field) or []:
                        if value not in union:
                            union.append(value)
                if union:
                    keep[field] = union
            descriptions = [
                str(n.get("description") or "").strip() for n in nodes
            ]
            keep["description"] = max(descriptions, key=len) if descriptions else ""
            for node in nodes[1:]:
                _drop_domain_by_identity(domains, node)
            text = f"同名节点归并：「{name}」×{len(nodes)} → 1"
            if paths:
                text += f"（路径 {'、'.join(paths)}）"
            notes.append(text)
        return notes

    def _bind_files_by_path(self, domains: list) -> list[str]:
        """把**每个活性文件**按节点声明的 `path`/`paths` 机械归属（最深前缀优先）。

        2026-09-15 用户口径："分域只需要写结构树和每个 agent 的职责，其它都不
        需要搞了"——模型给**范围**，代码算**归宿**：

        * 节点可用 `path`（一个目录前缀或具体文件）或 `paths`（多个）声明范围；
          兼容字段 `file`/`files`（路径或已翻译成路径的 L 编号）与旧
          `file_domains`（目录前缀）同样当范围用；
        * 每个文件取**匹配最深**的范围（`src/wovra/tools/` 优先于 `src/`）；
          同深度时按节点声明顺序取前一个（确定性，不随机）；
        * 命中不了的：**已有主的**（首次写/改认领过的）仍归原主——认领与分域无关
          （2026-09-20 口径）；**没人认领的**进 **公共文件区**（`Task.public_files`）：
          所有 agent 全权，谁**第一次写/改**它所有权就归谁。不再是"覆盖不全
          就整批不分域"——错树比如不分域更坏，但**漏认一两个文件**不是错树，
          那只是"这一批没认全"，后面环节能修；
        * 各节点的 `files` 由本函数**重建**（不再信模型手抄的清单）——因此
          "重叠/未覆盖"这两类缺陷在构造上不可能出现，`split_defects` 相应的
          拒收路径随之退场；
        * 没有描述的节点，描述取**它第一份文件的开头**（`_guess_file_note`：
          首行注释/标题/docstring）——"文件描述窃取文件开头一部分"，永远新鲜、
          不需要模型抄。

        返回 `(留痕行, 进公共区的文件)`。
        """
        live = sorted(set(self._live_files()))
        if not live:
            return [], []          # 返回值是二元组：调用方按 (留痕, 未命中) 解包

        def scopes_of(node: dict) -> list[str]:
            raw: list[str] = []
            for key in ("path", "paths", "file", "files", "file_domains"):
                value = node.get(key)
                if isinstance(value, str):
                    raw.append(value)
                elif isinstance(value, (list, tuple)):
                    raw.extend(str(x) for x in value)
            out: list[str] = []
            for item in raw:
                norm = pathmatch_module.norm(str(item)).strip("/")
                if not norm or norm == ".":
                    continue
                # 目录形态（末段没有扩展名）统一成前缀，按前缀匹配；具体文件
                # 精确匹配（`webui/index.html` 不该吞掉 `webui/index.html.bak`）。
                is_file = "." in norm.rsplit("/", 1)[-1]
                out.append(norm if is_file else norm + "/")
            return out

        nodes = [d for d in (domains or []) if isinstance(d, dict) and d.get("name")]
        # **先把范围算出来**（`file_domains`/`files`/`file` 都可能是范围声明的载体），
        # 再清空这些字段——顺序反了就会把范围源清掉、所有文件都掉进机械桶
        # （实测：整批被误判"材料过期"回退，工作流空转一轮）。
        node_scopes = {id(node): scopes_of(node) for node in nodes}
        for node in nodes:
            node["files"] = []
            # 旧字段 `file_domains`（目录前缀/文件路径）是**范围声明**，不是归宿：
            # 已经当 scope 用过了，这里清掉——否则 `views._file_domain_entries` 的
            # 并集会让"前缀"与"重建后的具体清单"在两个节点上同时命中同一个文件
            # （F2 重叠又回来了）。归宿现在只有一处真源：上面的 `files`。
            node["file_domains"] = []
        notes: list[str] = []
        unmatched: list[str] = []
        for path in live:
            norm = pathmatch_module.norm(path)
            best: tuple[int, int, dict] | None = None   # (深度, 节点序, 节点)
            for order, node in enumerate(nodes):
                for scope in node_scopes[id(node)]:
                    if scope.endswith("/"):
                        if not norm.startswith(scope):
                            continue
                        depth = scope.count("/")
                    else:
                        if norm != scope:
                            continue
                        depth = 1000                       # 精确文件：最高优先
                    if best is None or (depth, -order) > (best[0], -best[1]):
                        best = (depth, order, node)
            if best is None:
                unmatched.append(path)
                continue
            best[2]["files"].append(norm)
        for node in nodes:
            if node["files"] and not str(node.get("description") or "").strip():
                note = self._guess_file_note(node["files"][0])
                if note:
                    node["description"] = note
        # **未命中范围的文件**分两种（2026-09-20 用户口径："第一次写/改的 agent
        # 得所有权……有人认领就摘，跟分域没关系"）：**已有主的**只是"这批没盖到"，
        # 仍归原主（`reinstate_claims` 会把它贴回原主清单）；**没人认领的**才进
        # 公共区（谁都能先动，首次写者得所有权）。旧行为是整批闭锁不分域
        # （"错误分域不如不分域"）——那条的目标是防"残树长出错的 agent"，而漏认
        # 一两个文件不是残树：树本身是好的，只是没盖全。
        owned = {
            str(f) for e in (getattr(self.task, "registry", None) or [])
            if isinstance(e, dict) for f in (e.get("files") or [])
        }
        to_public = [p for p in unmatched if p not in owned]
        kept_by_owner = len(unmatched) - len(to_public)
        notes.append(
            f"文件归属按路径机械绑定（{len(live)} 个活性文件 → "
            f"{sum(1 for n in nodes if n['files'])} 个节点"
            + (f"，{len(unmatched)} 个没被范围命中（{kept_by_owner} 个已有主仍归原主，"
               f"{len(to_public)} 个进公共区）" if unmatched else "")
            + "）"
        )
        return notes, unmatched

    @staticmethod
    def _auto_claim(domains: list, paths: list[str], field: str,
                    hints: dict[int, list[str]] | None = None) -> list[str]:
        """**Runtime 机械归位**：把没人认领的文件挂到最近的节点下（原地修改）。

        2026-09-15 用户授权（"你看着按最好的来，我只要效果，可以和之前冲突的方法
        实现"）——原先"文件没域认领 → 整批中止"的口径（2026-09-13）让管道在
        "每闭合一轮再失败一次"上空转（实测会话 20260915-131130-010611：两批分域
        27/29 个文件全未认领、烧掉 134 万 prompt tok 与约 7 分钟 LLM 时间、一个域
        都没长出来）。归位的判据仍是**代码算**（模型给关系、代码算归宿），只是从
        "拒收整批"改成"最近的节点接手 + 留痕"：

        1. 该文件所在目录已有同节点的文件 → 挂那个节点（最像）；
        2. 否则取**最长公共目录前缀**的节点（至少同一顶层目录）；
        3. 全都不沾边 → 新建 Runtime 节点（按顶层目录聚合，名字写明
           "Runtime 自动归类"）——下一批分域可以把它细分。

        返回留痕行（谁被自动挂到哪）；文件**绝不会**落到主 agent 名下。
        """
        if not paths:
            return []

        hint_map = hints or {}

        def claimed_of(d: dict) -> list[str]:
            # 节点"已认领的文件"= 它声明过的**全部**文件形态（与
            # `views._file_domain_entries` 同一并集：files/单文件 file/
            # 旧目录前缀 file_domains/history_files）——只读 files 会漏掉
            # 用旧字段声明的节点，归位就会挑错邻居。
            out: list[str] = list(hint_map.get(id(d), []))   # 调用方已知的声明范围
            for key in ("files", "file_domains", "history_files"):
                out += [str(x) for x in (d.get(key) or [])]
            if d.get("file"):
                out.append(str(d["file"]))
            return out

        def shared_dirs(a: str, b: str) -> int:
            pa = pathmatch_module.norm(a).split("/")[:-1]
            pb = pathmatch_module.norm(b).split("/")[:-1]
            n = 0
            for x, y in zip(pa, pb):
                if x != y:
                    break
                n += 1
            return n

        def score(path: str, d: dict) -> int:
            best = 0
            pd = pathmatch_module.norm(path).rsplit("/", 1)[0] if "/" in pathmatch_module.norm(path) else ""
            for f in claimed_of(d):
                s = shared_dirs(path, f)
                if s <= 0:
                    continue
                if pathmatch_module.norm(f).rsplit("/", 1)[0] == pd:
                    s += 100                     # 同目录：几乎肯定就是这个节点
                best = max(best, s)
            return best

        notes: list[str] = []
        strays: list[str] = []
        for path in sorted(paths):
            cands = [(score(path, d), i) for i, d in enumerate(domains)
                     if isinstance(d, dict) and d.get("name")]
            cands = [c for c in cands if c[0] > 0]
            if cands:
                _, i = max(cands)
                domains[i].setdefault(field, [])
                if path not in domains[i][field]:
                    domains[i][field].append(path)
                notes.append(f"{path} → 节点「{domains[i].get('name')}」（同目录/最近）")
            else:
                strays.append(path)
        # 全都不沾边的：按顶层目录聚合，新建 Runtime 节点
        groups: dict[str, list[str]] = {}
        for path in strays:
            norm = pathmatch_module.norm(path)
            top = norm.split("/")[0] if "/" in norm else "根目录"
            groups.setdefault(top, []).append(path)
        for top, files in sorted(groups.items()):
            name = f"{top}（Runtime 自动归类）"
            node = {"name": name, "description":
                    "Runtime 自动归类：**只读/已删**的历史文件先挂这里当记录"
                    "（本会话没写过它们，谁都不给写）；**活性文件**没人认领时进的是"
                    "**公共文件区**（谁都能先动手），不在这里。",
                    # **不生成 agent**（2026-09-15）：它是机械桶、不是语义工作线——
                    # `registry.build_entries` 见到这个标记就跳过（实测：不作限制时
                    # 4 个这样的桶各占一个子 agent，把用户满意的"不过分分域"破坏）。
                    "runtime_auto": True,
                    "files": [], "history_files": []}
            node[field] = list(files)
            domains.append(node)
            notes.append(f"{'、'.join(files)} → 新建节点「{name}」")
        return notes

    def _live_files(self) -> list[str]:
        """**分域单元** = 现有文件（Q1 口径：只读与已删的算历史，不做分域单元）。

        用户口径（2026-09-12）：LIVE = 整理时判定"这份内容现在还在"（被写过、
        没被删/重构）；`read_only`（只读过）与 `dead`（被删/被取代）都挂到最
        相关 LIVE 块下面当历史，**不单独作为分域单元**。
        """
        return sorted(k for k, g in self._file_groups().items()
                      if g["state"] == "live")

    def _non_live_files(self) -> list[str]:
        """**非 LIVE 文件**（只读过的 + 被删/被取代的）——全部，不看磁盘。

        用户口径（2026-09-14）：它们和活性文件一样**必须挂满**——虽然磁盘上
        可能已经不存在了，但**早期工作的结论**（临时测试脚本验了什么、结果
        如何）后面要装配进上下文，所以必须有落点（挂在相关叶子下面当
        历史记录）。"还在盘上才列"的旧口径已废（那会让已删的临时脚本
        从树里消失，后面装配时找不到它验过什么）。
        """
        return sorted(k for k, g in self._file_groups().items()
                      if g["state"] != "live")


    def _extract_domains(self, content: str, ordered: list):
        """从分域分析响应提取产物：优先 submit_domains 调用参数，回退
        正文 JSON。返回 (domains, unassigned, split_assessment) 或 None。

        空 domains 是合法结果（判不可分/全链单子时域列表为空），不能当
        失败丢弃——2026-09-11 实测：合法的"不可分"响应被当无产物，分域
        静默落空。只有解析不出任何 dict 状态才算无产物。
        """
        state = None
        salvaged = None
        for tc in ordered or []:
            if tc.get("name") != "submit_domains":
                continue
            raw = tc.get("arguments") or "{}"
            try:
                state = json.loads(raw)
            except json.JSONDecodeError:
                # **截断 → 本次不分域**（2026-09-15 用户拍板，口径变更）：
                # "不可以给我错误分域，错误分域不如不分域"——截断的产物是**残树**，
                # 落下去就是错的域树与错的 agent（实测"抢救出 22 个完整节点"正是
                # 这种残树）。故只**记录**，不落产物：整理结果照常生效，这一批
                # 不产生域树，等下一次水位满时再判断要不要分域。
                # （旧口径是抠出写完的部分让"至少能落地"——用户判定那是更坏的结果。）
                salvaged = _salvage_state_json(raw) or {}
                state = None
            if isinstance(state, dict):
                break
            state = None
        if state is None:
            parsed = _MaintenanceMixin._parse_state_json(content)
            if not isinstance(parsed, dict) and content:
                salvaged = salvaged or _salvage_state_json(content) or {}
                parsed = None
            state = parsed
        if not isinstance(state, dict):
            if salvaged and self.task is not None:
                n = len(salvaged.get("domains") or [])
                self.task.record(
                    "split_skipped",
                    f"分域产物被截断（抢救出 {n} 个节点也不可信）——**本次不分域**："
                    f"保留整理后的结构，等下一次水位再判断是否分域"
                    f"（用户口径：错误分域不如不分域）",
                )
                if self.on_progress:
                    self.on_progress(
                        "⏸ 分域产物被截断 → 本次不分域（保留整理结果，下批再判断）")
            return None
        # **空壳判定**（2026-09-11）：截断到只剩 {} 的 arguments 能解析成功，
        # 但产物键一个都没有——那不算"空域合法"，是无产物。
        if not any(
            k in state for k in ("domains", "unassigned", "split_assessment",
                                 "responsibilities")
        ):
            return None
        domains = _MaintenanceMixin._dedupe_domains(state.get("domains") or [])
        # **职责表合并**（2026-09-15 用户口径："分域只需要写结构树和每个 agent 的
        # 职责"）：职责写在产物的**最后一节**（`responsibilities: {节点名: 职责}`），
        # 树在前、职责在后——流被端点掐断时只丢尾部几条描述（有文件开头兜底），
        # 树与路径完好。以前描述内联在节点里，截断会**连整棵树的那个节点一起丢**。
        merged = _MaintenanceMixin._merge_responsibilities(domains, state)
        if merged and self.task is not None:
            # 留痕：确认产物真的按"末节职责表"写（1,100 tok 的产物里职责占 ~700，
            # 它是"截断只丢描述"这条保证的落点；模型若仍内联，这里就看不到）
            self.task.record(
                "maintenance",
                f"split：职责表合并 {merged} 条（产物末节 `responsibilities`）",
            )
        return (
            domains,
            state.get("unassigned") or {},
            state.get("split_assessment") or {},
        )

    @staticmethod
    def _merge_responsibilities(domains: list, state: dict) -> int:
        """把产物末节的职责并回各节点（原地改）；节点自己写了描述就不覆盖。

        容错三种写法：字典 `{节点名: 职责}`、数组 `[{name, description}]`、
        以及模型把职责直接写在节点上的老写法（不动）。
        """
        resp = state.get("responsibilities")
        pairs: dict[str, str] = {}
        if isinstance(resp, dict):
            pairs = {str(k).strip(): str(v).strip()
                     for k, v in resp.items() if str(v).strip()}
        elif isinstance(resp, list):
            for item in resp:
                if isinstance(item, dict):
                    name = str(item.get("name") or item.get("node") or "").strip()
                    text = str(item.get("description") or item.get("responsibility")
                               or "").strip()
                    if name and text:
                        pairs[name] = text
        if not pairs:
            return 0
        merged = 0
        for d in domains or []:
            if not isinstance(d, dict):
                continue
            if str(d.get("description") or "").strip():
                continue                      # 节点自带描述优先（老写法）
            name = str(d.get("name") or "").strip()
            text = pairs.get(name) or pairs.get(f"{name}（Runtime 自动归类）")
            if text:
                d["description"] = text
                merged += 1
        return merged

    @staticmethod
    def _dedupe_domains(domains: list) -> list:
        """代码层兜底（2026-09-10）：同块跨域重复（模型偶发）按先到先留
        去重——子上下文拼装时同块出现在两个域会浪费且引起归属歧义。
        域名单保持原顺序；重复只从后续域移除。"""
        seen: set = set()
        for d in domains:
            if not isinstance(d, dict):
                continue
            ids = d.get("block_ids") or []
            kept = []
            for bid in ids:
                if bid in seen:
                    continue
                seen.add(bid)
                kept.append(bid)
            d["block_ids"] = kept
        return domains


    def _promote_org_results(self) -> None:
        """把暂存的整理产物落进正式视图（轮闭合边界 / 新 Round 开启时调用）。

        产物为什么不直写：轮进行中改装配会破坏缓存前缀（AGENTS.md §2）；
        故维护只写各轮的 `pending_org` 暂存区，由**没有开放轮的时刻**落地
        ——`close_round` 边界的 `_settle_after_maintenance`（§50 即时生效，
        主流路径），以及新 Round 开启时的兜底（异步维护跑完时用户已经进了
        下一轮，产物只能等下一次轮开启）。崩溃安全：`pending_org` 随 rounds
        一起持久化，重启后第一次开新轮时补生效。
        """
        changed = False
        for r in self.rounds:
            pending = r.pop("pending_org", None)
            if not pending:
                continue
            changed = True
            if pending.get("normalized"):
                r["user_input"]["normalized"] = pending["normalized"]
            if pending.get("key_constraints"):
                r["user_input"]["key_constraints"] = pending["key_constraints"]
            if pending.get("blocks") and not r.get("blocks"):
                r["blocks"] = pending["blocks"]  # 旧轮补块结构
            if pending.get("block_summaries"):
                r["block_summaries"] = pending["block_summaries"]
            if pending.get("refined_index"):
                r.setdefault("refined_index", {}).update(pending["refined_index"])
            # 合并组标记（连续纯聊天轮合并显示）：组首 anchor，非组首 skip
            if pending.get("merged_anchor"):
                r["merged_anchor"] = pending["merged_anchor"]
            if pending.get("merged_skip"):
                r["merged_skip"] = pending["merged_skip"]
            # 分域分析产物（Level 1：落档 + 落实为注册表条目）
            if pending.get("domains"):
                # **入口校验**（2026-09-12 用户口径，worklog §62）：F2 一个文件
                # 只能一个域、F3 现有文件必须 100% 分完。不过就**拒收**——不落
                # 注册表、不写 `r["domains"]`、不留 `pending`，并落一条醒目错误。
                # 为什么不静默兜底：用户原话"有些错误是根基，其错了，我下面
                # 测试无意义"，静默吸进主 agent 桶正是把这类根基错误藏起来。
                # 2026-09-14：活性文件必须 100% 分完；**非 LIVE 文件也必须
                # 挂满**（用户口径：磁盘上没了不等于没用——早期结论后面要
                # 装配进上下文），由 split_defects 的 F3-历史检查兜底。
                # **材料过期判定**（不拒收、但仍要识别）：产物声明的范围覆盖
                # 不到当前材料 + 有更新轮次 → 本批回水位，下批带新材料重做。
                # 2026-09-18：覆盖不全**不再闭锁**（`_skip_incomplete_split` 恒 False），
                # 漏认的文件进公共区（谁都能先动，首次写者得所有权）。
                self._note_public_files(pending)
                defects = registry_module.split_defects(
                    pending["domains"], self._live_files(), self._non_live_files()
                )
                if defects:
                    r.pop("domains", None)
                    self._split_defects = defects
                    # **材料过期 ≠ 根基缺陷**（2026-09-15 修，会话 20260914-181519-0d3875
                    # 实测）：产物是对**某一批材料**做的；之后又有轮闭合（新文件/新改动）
                    # 时，产物必然覆盖不全。旧行为把这判成"根基缺陷"拒收，而那批轮留在
                    # `org_state=done`——它们再也不会被选进整理批次，于是会话永久没有可用
                    # 域树（实测就卡在这里：R1-R6 done、产品被拒、R7 另起一批也覆盖不全）。
                    # 判据：① 缺陷**全是"未覆盖"**（覆盖不全，非 F2 重叠/空域这类结构错）；
                    # ② 存在**不属于本批**的已闭合轮（材料确实变了）→ 回入水位，下批重整。
                    for rr in self.rounds:
                        if (str(rr.get("org_state") or "") == "done"
                                and rr.get("org_generation") == r.get("org_generation")):
                            rr["split_state"] = "rejected"
                    if self.task is not None:
                        self.task.record(
                            "split_defect",
                            "分域产物被拒收（根基缺陷，需人工查整理/分域/重组）："
                            + "；".join(defects[:8]),
                        )
                    if self.on_progress:
                        self.on_progress(
                            "⛔ 分域产物被拒收：" + "；".join(defects[:3])
                        )
                    continue
                # **落点预演**（2026-09-13，worklog §78）：产物内部合规 ≠ 落进
                # 注册表后合规。`split_defects` 只看新域树自己，看不见注册表里
                # 早已据着同一批文件的旧条目——实测曾把 F2 破坏（一个文件同时
                # 挂在主 agent 与子域名下）静默合并进注册表。故这里先做纯投影：
                # 结算归属 + 跑**跨条目**互斥体检，不通过就与内部缺陷同等拒收。
                parent = str(pending.get("split_parent") or "")
                if not parent:
                    parent = str((self.current_round or {}).get("active_view") or "")
                parent_id = self._product_parent_id(parent)
                projected: list[dict] = []
                added: list[str] = []
                updated: list[str] = []
                settle_lines: list[str] = []
                if self.task is not None:
                    projected, added, updated, settle_lines = (
                        registry_module.project_merge(
                            self.task.registry, pending["domains"],
                            parent_id=parent_id, retire_id=parent_id,
                        )
                    )
                    cross = registry_module.registry_defects(projected)
                    if cross:
                        r.pop("domains", None)
                        self._split_defects = cross
                        if self.task is not None:
                            self.task.record(
                                "split_defect",
                                "分域产物被拒收（落点会造成跨条目 F2 违反）："
                                + "；".join(cross[:6]),
                            )
                        if self.on_progress:
                            self.on_progress(
                                "⛔ 分域产物被拒收（归属重叠）：" + "；".join(cross[:3])
                            )
                        continue
                r["domains"] = pending["domains"]
                for rr in self.rounds:
                    if (str(rr.get("org_state") or "") == "done"
                            and rr.get("org_generation") == r.get("org_generation")):
                        rr["split_state"] = "done"
                # 组织层落地点（2026-09-11 用户拍板 A：Level 1 视图分化）：
                # 域树 → 注册表条目是**机械翻译**（语义归模型、体量归机制）。
                # 幂等合并：崩溃补做/重启重放只更新既有条目。注册表在此
                # 才第一次长出主 agent 之外的条目——此前永远只有 A。
                if self.task is not None:
                    # 已在 A 步（产物就绪即落）提前落过 → 不重复落/记账；
                    # `domains` 仍等边界（见 `_publish_product_early`）。
                    # 生命周期记录**恒跑**：它描述的是域树本身，与落在哪一步无关。
                    if not pending.get("registry_landed"):
                        registry_module.land(self.task.registry, projected)
                        if settle_lines:
                            self.task.record(
                                "maintenance",
                                f"归属结算：{len(settle_lines)} 个文件的清单从旧条目"
                                "移到新域（" + "；".join(settle_lines[:6])
                                + ("…" if len(settle_lines) > 6 else "") + "）",
                            )
                        if added or updated:
                            detail = []
                            if added:
                                detail.append(f"新增 {len(added)}（{'、'.join(added)}）")
                            if updated:
                                detail.append(
                                    f"更新 {len(updated)}（{'、'.join(updated)}）"
                                )
                            self.task.record(
                                "maintenance",
                                "registry：分域产物落实为注册表条目——"
                                + "，".join(detail),
                            )
                    self._record_split_lifecycle(pending["domains"])
            if pending.get("unassigned"):
                r["unassigned"] = pending["unassigned"]
            if pending.get("split_assessment"):
                r["split_assessment"] = pending["split_assessment"]
            patch = pending.get("state_patch")
            if patch and self.task is not None:
                report = self.task.apply_state_patch(patch)
                self._record_close_report(report)
        applied = self._apply_staged_views()
        if changed or applied:
            self._persist_rounds()


    def _view_assembly_watermarks(
        self, domains: list, watermark: Optional[int] = None
    ) -> dict[str, dict]:
        """各视图的**装配口径**体量（另存材料口径）+ 是否到自身水位。

        口径订正（2026-09-12，worklog §44.3-3）：`views.view_watermarks` 给的是
        **材料口径**（块的一行式重建），而水位与经济判据里的 `B` 是**装配口径**
        （`last_context_estimate`，含块内事件全文）——二者实测差 12–17.7×。
        混用的后果是同一份材料给出方向相反的两个结论（仪器报"值得分"，按装配
        口径应为负）。故此处以装配口径为准：逐视图量**真实字节**（零 LLM、
        毫秒级；与 `maint_health` 的 A/B 行同一函数、同一算法）。

        派生失败时退回材料口径并在 `degraded` 标出——宁可标注"口径降级"，
        也不静默换一个不同源的数（§40.2 教训：仪器给错数比没数更糟）。

        **V4 口径**（2026-09-21 修）：V4 取消了按域重组，每个 agent 实际拿到的是
        **同一份共享历史**（未 fork）或**自己的 fork 基线**（已 fork）——`B` 与
        `B′` 于是是**同一个数**，"拆了之后比拆前更大"的旧读数（`_assemble_view_messages`
        按域重切，实测 B=32,287 → B′=134,510）是**一条运行时不再走的路**，拿它进
        经济判据只会恒报"不分"。故 V4 下按真实字节量：未 fork 者量共享装配，
        已 fork 者量其 fork 基线。
        """
        material = views_module.view_watermarks(
            self.rounds,
            self.task.get_state() if self.task is not None else None,
            domains=domains,
            registry=(self.task.registry if self.task is not None else None),
        )
        # **量体量会顺手改写水位判据量，故先存后恢复**（2026-09-24，外部评审查出）：
        # 下面 `self._assemble_messages(deliver=False)` 会**就地写**
        # `self.last_context_estimate`（`assembly._assemble_messages` 的赋值点），
        # 而那是**水位判据**（`_maybe_organize_batch` 拿它比 `org_watermark`）、
        # 折叠线（`_advance_fold_line`）、`context=` 落账、`economics` 的 B 值
        # 共用的量。量完不还回去，后面读到的就是"最后一个视图的体量"而不是
        # "本轮真实装配体量"（实测闭合后 30,836 → 803，**−97.4%**）。
        #
        # `core._refresh_view_observations` 的同款调用**是有**存/恢复的
        # （它那段注释还专门写着"水位判定依赖它"）——同源不同命，这里补齐。
        saved_estimate = self.last_context_estimate
        try:
            out = self._view_watermarks_inner(domains, material, watermark)
        finally:
            self.last_context_estimate = saved_estimate
        return out

    def _view_watermarks_inner(self, domains, material, watermark):
        """`_view_assembly_watermarks` 的实体（拆出来只为让存/恢复包住整段）。"""
        out: dict[str, dict] = {}
        for name, mark in material.items():
            item = dict(mark)
            base = int(mark.get("tokens") or 0)
            item["material_tokens"] = base
            item["tokens"] = base
            item["degraded"] = True
            # **B′ 必须与 B 同口径**（2026-09-24，外部评审查出——这是我上一轮
            # 自己引入的退化）：`B`（`last_context_estimate`）现在含
            # `_tools_tokens()`，而这里只算 `_estimate_messages`——于是
            # `saved = max(0, B − B′)` **恒等于 tools 那一份**（实测 5,444），
            # 经济判据退化成"`N_future` 到某个数就永远判值得分"，与它想量的
            # "拆了之后每轮省多少内容"**毫无关系**。两处都补上 tools。
            tools_tokens = self._tools_tokens()
            try:
                msgs = self._fork_baseline(name, self.rounds)
            except Exception:  # noqa: BLE001——派生失败退回材料口径（带标注）
                msgs = None
            if msgs:
                item["tokens"] = int(self._estimate_messages(msgs)) + tools_tokens
                item["degraded"] = False
            else:
                # 未 fork 的 agent → 与共享装配逐字节相同（不是"派生失败"）
                try:
                    item["tokens"] = int(self._estimate_messages(
                        self._assemble_messages(deliver=False))) + tools_tokens
                    item["degraded"] = False
                except Exception:  # noqa: BLE001
                    # 刻意静默（2026-09-24 核实）：这条是**材料口径的降级路径**，
                    # 失败时 `item["tokens"]` 保持上面的 `material_tokens`、
                    # `degraded` 保持 True——读者看得出来"这是退化的数"。
                    # 不在这里留痕是因为它跑在每次体量核算的高频路径上，
                    # 留痕会把噪声灌进历史；出口已由 `degraded` 给出。
                    pass
            if watermark is not None:
                item["over"] = item["tokens"] >= int(watermark)
            out[str(name)] = item
        return out

    def _record_split_lifecycle(self, domains: list) -> None:
        """分域生命周期动作 + 经济判据（机械算式，零 LLM，2026-09-12）。

        依据 plan §13.2/§13.3：四动作里第一版只做 split / no split，
        且「发现职责」与「创建 Agent」是两个动作——故这里只**算与记**：
        * 每个域一个动作（注册表里没有 = 本批发现的职责 → split；
          已有 = 延续 → no split）；
        * status 按材料事实落（该域名下有命中轮 → active，否则 dormant）；
        * 经济判据 `(B − B′) × N_future − C_split` 逐域给读数，
          为负者只记录不分（不是错误，是"现在还不值得分"）。

        `B` 取本轮装配体量实测值（`last_context_estimate`）；`B′` 取该域视图
        **装配口径**体量（与 `B` 同源；2026-09-12 订正前用材料口径，二者实测差
        12–17.7×，见 worklog §44.3-3）；`N_future` 取该域活跃轮数（保守下界：
        它已被用了这么多轮，未来至少还会用这么多）。
        """
        if self.task is None:
            return
        try:
            marks = self._view_assembly_watermarks(domains)
        except Exception as error:  # noqa: BLE001——记账失败不能拖垮 promote
            self.task.record(
                "maintenance", f"分域生命周期：视图体量不可用（{error!r}），跳过记账"
            )
            return
        actions = split_lifecycle_module.plan(
            domains, self.task.registry, marks,
            b_before=int(self.last_context_estimate or 0),
        )
        changed = split_lifecycle_module.apply_status(self.task.registry, actions)
        if changed:
            self.task.record(
                "maintenance",
                f"registry：运行时状态更新（{len(changed)} 条）——"
                + "、".join(changed),
            )
        assessed = economics_module.assess_from_watermarks(
            int(self.last_context_estimate or 0), marks
        )
        for line in economics_module.format_lines(assessed):
            self.task.record("maintenance", line)
        for line in split_lifecycle_module.summary_lines(actions):
            self.task.record("maintenance", line)

    def _record_close_report(self, report: dict) -> None:
        """结案报告的留痕（结案是删除操作，必须可见）。

        为什么必须留痕：结案会把条目从状态账本里**删掉**——模型下一轮
        就看不到了。history 是唯一能回答"这条什么时候、被谁（哪次整理）
        结掉的"的地方；也是误删时人工恢复的唯一线索。
        未匹配片段同样留痕——它说明模型认为该结案但机制找不到，
        是提示词质量或片段表述的信号（找到 0 条或多条一律不动，见
        `TaskState.close_items` 的注释：宁可留化石，不可错删活账）。
        """
        if self.task is None or not report:
            return
        closed = report.get("closed") or []
        unmatched = report.get("unmatched") or []
        if closed:
            detail = "；".join(f"{field}：{_clip_quote(text, 60)}" for field, text in closed)
            self.task.record(
                "maintenance", f"state：结案 {len(closed)} 条——{detail}",
            )
        if unmatched:
            detail = "；".join(f"{field}：{_clip_quote(text, 60)}" for field, text in unmatched)
            self.task.record(
                "maintenance",
                f"state：结案片段未匹配（不动，原样保留）——{detail}",
            )

    def _read_full_event(self, event_id: str) -> str:
        """按事件 ID 返回完整原文，不做内容截断。

        旧会话数据可能带分离的 full 字段（旧版安全截断的产物），
        一并返回保证可读；新数据 message 即全文。
        """
        for r in self.rounds:
            for e in r["events"]:
                if e["id"] == event_id:
                    message = e["message"]
                    parts = [f"[{event_id}] {e['type']}"]
                    if message.get("tool_calls"):
                        parts.append(
                            "调用: "
                            + json.dumps(message["tool_calls"], ensure_ascii=False)
                        )
                    parts.append(message.get("content") or "")
                    if e.get("full"):
                        parts.append("[完整原文]\n" + e["full"])
                    return "\n".join(parts)
        return f"未找到事件: {event_id}"

    @staticmethod
    def _loads_lenient(raw: str) -> tuple[Optional[dict], str]:
        """尽量解析模型给出的 JSON，返回 (状态字典, 生效策略名)。

        逐个试候选（最小干预优先，见 `_json_candidates`），每档再试
        严格/宽松两种解析——宽松档 `strict=False` 容忍字符串里的裸控制
        字符（长中文段落夹裸换行是常见畸形）。

        诚实边界：**不保证能修**（正文里"引号紧跟逗号"这类真歧义修不了），
        但**保证不会误判成功**——解析通过才算数，这就是校验。修不了时
        返回 (None, "")，由调用方带诊断重发（§11.5）。
        策略名回传供留痕：能看出模型产物有多脏、哪种修复在起作用。
        """
        if not (raw or "").strip():
            return None, ""
        for name, text in _json_candidates(raw):
            for strict in (True, False):
                try:
                    state = json.loads(text, strict=strict)
                except json.JSONDecodeError:
                    continue
                if isinstance(state, dict):
                    return state, name
        return None, ""

    @staticmethod
    def _split_repair_messages(
        messages: list[dict], content: str, ordered: list, evidence: str
    ) -> Optional[list]:
        """分域阶段的"带诊断重发"输入（与 org 对称，2026-09-11 补齐）。"""
        return _MaintenanceMixin._repair_messages(
            messages, content, ordered, evidence,
            _SPLIT_SUBMIT_TOOL, _SPLIT_REPAIR_HINT,
        )

    @staticmethod
    def _note_repair_messages(
        messages: list[dict], content: str, ordered: list, evidence: str
    ) -> Optional[list]:
        """结算阶段的"带诊断重发"输入（与 org/split 对称，2026-09-23 补齐）。"""
        return _MaintenanceMixin._repair_messages(
            messages, content, ordered, evidence,
            note_module._SUBMIT_TOOL, _NOTE_REPAIR_HINT,
        )

    @staticmethod
    def _repair_messages(
        messages: list[dict], content: str, ordered: list, evidence: str,
        tool_name: str, hint: str,
    ) -> Optional[list]:
        """构造"带诊断的重发"输入：把失败原因回给模型，只让它重发修正后的提交。

        两条路（取决于上一跳有没有工具调用可回复）：
          * 有该工具的调用（主路）→ 重建 assistant(tool_call) + tool 结果
            （内容 = 失败现场 + 修正要求）。严格端点要求 tool 消息必须紧跟
            其 assistant 调用，不能插别的消息。
          * 模型压根没调工具（跑偏/只写正文）→ assistant 正文 + user 追问
            （没有 tool_call_id 可回，只能走 user 角色）。

        messages 一字不动，只在其后追加——这次调用因此骑满前缀缓存。
        org/split 两阶段共用本实现（2026-09-11 泛化：分域此前只有留痕、
        无恢复路径，与 org 不对称）。
        """
        fixed = list(messages)
        submit = next(
            (tc for tc in (ordered or []) if tc.get("name") == tool_name),
            None,
        )
        if submit is not None:
            call_id = submit.get("id") or "repair"
            fixed.append({
                "role": "assistant",
                "content": content or None,
                "tool_calls": [{
                    "id": call_id,
                    "type": "function",
                    "function": {
                        "name": tool_name,
                        "arguments": submit.get("arguments") or "{}",
                    },
                }],
            })
            fixed.append({
                "role": "tool",
                "tool_call_id": call_id,
                "content": hint.format(evidence=evidence),
            })
            return fixed
        if content:
            fixed.append({"role": "assistant", "content": content})
        fixed.append({
            "role": "user",
            "content": (
                f"你刚才没有调用 {tool_name} 提交产物（它是唯一出口，"
                "正文里的说明不会被采纳）。\n"
                f"诊断：{evidence}\n"
                + hint.format(evidence="（同上）")
            ),
        })
        return fixed

    @staticmethod
    def _foreign_tool_calls(ordered: list, submit_name: str) -> list[str]:
        """维护调用里出现的**非出口**工具名（漂移的观测口径）。

        恒定 tools 数组下模型偶尔仍会调工作工具——维护阶段不执行任何工具，
        这些调用无害（产物只从 submit_* 取），但留痕能回答"恒定数组是否
        真的引来漂移"这个复议问题。
        """
        return [
            str(tc.get("name") or "")
            for tc in (ordered or [])
            if tc.get("name") and tc.get("name") != submit_name
        ]

    @staticmethod
    def _parse_state_json(text: str) -> Optional[dict]:
        """从整理输出里解析 JSON；容忍围栏与前后说明文字。"""
        raw = (text or "").strip()
        if not raw:
            return None
        if raw.startswith("```"):
            raw = raw.strip("`")
        start, end = raw.find("{"), raw.rfind("}")
        if start == -1 or end <= start:
            return None
        try:
            state = json.loads(raw[start:end + 1])
        except json.JSONDecodeError:
            return None
        return state if isinstance(state, dict) else None
