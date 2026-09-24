# `src/wovra/agent/maintenance.py` 逐行详解（上）

> [!IMPORTANT]
> **文档状态：现状** — 按行号逐行解释 Agent 维护管线（3343 行，含自定义函数摊开）。
> 本篇覆盖 §1–§19 全部（JSON 修复 / 结算 / 折叠 / 分域判定与落地 / 归属 / 增量演进 / promote）。
>
> **行号基准**：2026-09-22 工作区版本（`maintenance.py` 3343 行）。行内行号会随并行改动漂移，
> **以函数名与节号为准**。
>
> **这一文件的角色**：**维护管线**——水位批量结算（每轮一段话）、分域分析（画树）、折叠、回落。
> 这是 V4 的"水位到了干什么"的全部。**结算在 note.py 给锚、这里调 LLM；分域让模型画树、这里做机械落地**。
>
> 配套：`jiangjie/README.md`（总纲，本篇是 D1）、`jiangjie/agent/note.md`（已读，每轮一段话的锚/解析）。

---

## 目录（上篇）

| 节 | 行号 | 内容 |
|---|---|---|
| §1 | 1–34 | import 与提交工具名 |
| §2 | 37–51 | `_drop_domain_by_identity`（按身份删节点） |
| §3 | 54–80 | `_split_live_prompt`（V4 分域指令） |
| §4 | 83–283 | JSON 修复工具（扫描/抢救/转义/去尾逗号/候选） |
| §5 | 285–409 | 水位闸门（`_maybe_organize_batch`/`organize_backlog`） |
| §6 | 410–526 | 结算（`_note_*` 家族） |
| §7 | 528–675 | 结算调用与落地（`_settle_note_call`/`_land_note`） |
| §8 | 676–795 | 活性文件 / 同轮共现 / `_split_go` |
| §9 | 797–891 | `_maybe_split_v4`（分域入口） |
| §10 | 892–978 | 折叠（`_fold_*`） |
| §11 | 979–1128 | 后台线程 / 补齐 / 公共文件 |
| §12 | 1130–1233 | `_publish_product_early`（提前落地） |
| §13 | 1235–1451 | 预备区 / 边界生效 / 即时生效 |
| §14 | 1453–1846 | `_split_rounds`（分域分析主体） |
| §15 | 1848–2095 | 分域辅助（自动归属/文件组/编号解析/校验） |
| §16 | 2097–2362 | 增量落地（`_land_domains_incremental` 等） |
| §17 | 2364–2787 | 同轮共现 / 合并 / 路径绑定 / 活性文件 |
| §18 | 2790–2915 | 产物提取（`_extract_domains`） |
| §19 | 2918–3343 | promote / 视图体量 / 修复 / 解析 |

---

# §1 import 与提交工具名（1–34）

```python
"""Agent 维护管线：水位批量整理（organization）、分域分析（split）、
暂存与 promote、baseline 阈值压缩。整理 = 一次追加式对话，分域是它的
纯追加延续。
"""                                                            # 1–4
import json                                                         # 5
import os                                                           # 6
import re                                                           # 7
import threading                                                    # 8
import time                                                         # 9
from typing import Iterable, Optional                              # 10
from .. import blocks as blocks_module                              # 11
from .. import pathmatch as pathmatch_module                        # 12
from .. import economics as economics_module                        # 13
from .. import lifecycle as lifecycle_module                        # 14
from .. import registry as registry_module                          # 15
from .. import split_lifecycle as split_lifecycle_module            # 16
from .. import views as views_module                                # 17
from ..tools import safety as safety_module                         # 18
from . import note as note_module                                   # 19
from .support import (                                              # 20
    MODE_MANAGED, _clip_quote, maint_tools,                        # 21–23
)                                                                   # 24
from .prompts import (                                              # 25
    _FORMAT_DISCIPLINE, _ROUND_NOTE_INSTRUCTION,                   # 26–27
    _SPLIT_LIVE_INSTRUCTIONS,                                      # 28
)                                                                   # 29

_SPLIT_SUBMIT_TOOL = "submit_domains"                              # 32
_ROUND_NOTE_SUBMIT = "submit_round_notes"                          # 34
```

**两个提交工具名**：`submit_domains`（分域）、`submit_round_notes`（结算）。

---

# §2 `_drop_domain_by_identity`（37–51）

```python
def _drop_domain_by_identity(domains: list, node: dict) -> bool:    # 37
    """从 `domains` 里删掉**这一个对象**（按 `is`，不按 `==`），返回删没删到。

    为什么不用 `list.remove`（2026-09-18 实测事故的同一类隐患）：`remove` 比的是
    **相等**——产物里两个节点内容完全一样（同名、同文件）时，它会删掉**列表里第一个
    等值项**，也就是把想留下的那个删了、想删的留下了，而且**一声不响**。
    另一个坑是"删两次"：同一个对象第二次 `remove` 直接抛 ValueError，整批分域失败。
    """
    for i, d in enumerate(domains):                                 # 47
        if d is node:                                               # 48
            domains.pop(i)                                          # 49
            return True                                             # 50
    return False                                                    # 51
```

**按身份删节点**（`is` 而不是 `==`）。**为什么不用 `list.remove`**（40–45 注释）：`remove` 比**相等**——
两个节点内容完全一样时会删掉列表里第一个等值项（想留的删了）；且同对象第二次 remove 抛 ValueError
整批失败。按身份删两个坑都没有。

---

# §3 `_split_live_prompt`（54–80）——V4 分域指令

```python
def _split_live_prompt(live_lines, co_lines, domain_lines=None, focus=None) -> str:  # 54–56
    """V4 分域调用的指令文本（**生产与排练脚本共用这一份**，口径不会走岔）。

    `live_lines` = 活性文件清单（路径 ＋ 首行说明，代码取）；
    `co_lines` = 同轮共现事实（同一轮里一起被动过的文件——那是一条活）；
    `focus` = `(满的那条线, 它的文件)`：代码判"这条线要往下分"时给。
    """
    text = ("[分域结构指令]\n以上是本会话的完整上下文。\n\n"
            "[活性文件]\n" + "\n".join(live_lines) + "\n")           # 64–65
    if co_lines:                                                    # 66
        text += ("\n[同轮共现]（同一轮里一起动过的文件——那是一条活，别分成两个域）\n"
                 + "\n".join(co_lines) + "\n")                       # 67–68
    if domain_lines:                                                # 69
        text += ("\n[现有域]（**名字即身份**：这些名字原样沿用，只能新增或再分一层）\n"
                 + "\n".join(domain_lines) + "\n")                   # 70–71
    if focus and focus[0]:                                          # 72
        name, files = focus[0], list(focus[1] or [])                 # 73
        text += (f"\n[这一批往下分的线]「{name}」已到自身水位，要把它拆成两条以上：…")  # 74–77
    return text + "\n" + _FORMAT_DISCIPLINE + _SPLIT_LIVE_INSTRUCTIONS  # 80
```

**V4 分域指令**（生产与排练脚本共用）：
- `[活性文件]`：路径 + 首行说明（代码取）；
- `[同轮共现]`：同一轮里一起动过的文件（那是一条活）；
- `[现有域]`：名字即身份（原样沿用，只能新增或再分一层）；
- `[这一批往下分的线]`：代码判"要分"时给（**分不分由代码定，模型只画树**）；
- **格式纪律**（80）：`_FORMAT_DISCIPLINE` 摆在指令之前，`_SPLIT_LIVE_INSTRUCTIONS` 收尾。

---

# §4 JSON 修复工具（83–283）

## 4.1 `_scan_value_end`（83–111）——配对扫描

```python
def _scan_value_end(text: str, start: int) -> int:                 # 83
    """从 text[start]（应为 `{` 或 `[`）扫到配对收尾的下标；被截断（扫到结尾）返回 -1。

    字符串/转义感知——产物里带 `}` 的路径、JSON 里的引号都不会骗过它。
    """
    stack: list[str] = []                                          # 88
    in_str = False                                                 # 89
    esc = False                                                    # 90
    for i in range(start, len(text)):                              # 91
        ch = text[i]                                               # 92
        if in_str:                                                 # 93
            if esc: esc = False                                    # 94–95
            elif ch == "\\": esc = True                            # 96–97
            elif ch == '"': in_str = False                         # 98–99
            continue                                               # 100
        if ch == '"': in_str = True                                # 101–102
        elif ch in "{[":
            stack.append(ch)                                       # 103–104
        elif ch in "}]":                                           # 105
            if not stack: return -1                                # 106–107
            stack.pop()                                            # 108
            if not stack: return i                                 # 109–110
    return -1                                                      # 111
```

**从 `{`/`[` 扫到配对收尾**：字符串/转义感知——产物里带 `}` 的路径、JSON 里的引号都不会骗过它。
被截断（扫到结尾）返回 -1。

## 4.2 `_salvage_state_json`（114–173）——截断/坏 JSON 抢救

```python
def _salvage_state_json(text: str) -> dict | None:                 # 114
    """**截断/坏 JSON 的抢救式解析**（2026-09-15）。

    分域/整理产物动辄一两万字符，模型输出撞端点预算就被截断 → `json.loads` 失败。
    这里**逐个元素**抠：`domains` 数组里写完的节点照收、丢掉没写完的尾巴；
    `unassigned` / `split_assessment` / `responsibilities` 按对象抠。

    ⚠ **用途已变**（2026-09-15 用户拍板"错误分域不如不分域"）：抢救结果**不再**
    拿去落地——残树落下去就是错的域树与错的 agent。现在它只用来**诊断与报告**。
    """
    out: dict = {}                                                 # 128
    for key in ("domains", "unassigned", "split_assessment", "responsibilities"):  # 129
        m = re.search(r'"' + key + r'"\s*:\s*([\[{])', src)         # 130
        if not m: continue                                         # 131–132
        start = m.start(1)                                         # 133
        end = _scan_value_end(src, start)                          # 134
        if end > 0:
            try:
                out[key] = _json.loads(src[start:end + 1])         # 135–138
                continue
            except ValueError:
                pass                                               # 139–140
        if m.group(1) != "[":                                      # 141
            # 截断的**对象**：逐个抠写完整的键值对
            for pm in re.finditer(r'"…"\s*:\s*"…"', src[start:]):   # 146–147
                try:                                               # 148
                    pairs[...] = ...                               # 149–152
            if pairs: out[key] = pairs                             # 153–154
            continue                                               # 155
        items: list = []                                           # 157
        i = start + 1                                              # 158
        while i < len(src):                                        # 159
            j = src.find("{", i)                                   # 160
            if j < 0: break                                        # 161–162
            e = _scan_value_end(src, j)                            # 163
            if e < 0: break                                        # 164–165
            try:
                items.append(_json.loads(src[j:e + 1]))            # 166–169
            except ValueError:
                pass                                               # 170
            i = e + 1                                              # 171
        if items: out[key] = items                                 # 172
    return out or None                                             # 173
```

**截断/坏 JSON 的抢救式解析**：逐个元素抠——写完的节点照收、丢没写完的尾巴。**⚠ 用途已变**
（121–123）：抢救结果**不再拿去落地**（残树是错的域树），只用来诊断与报告。

## 4.3 `_requote_json`（207–251）——未转义引号补转义

```python
def _requote_json(text: str) -> str:                               # 207
    """给 JSON 串里**未转义的英文双引号**补转义（零 LLM，纯结构判据）。

    实测根因：模型在长中文叙述里直接写英文双引号，JSON 串提前结束 → 整批作废。

    判据（只看局部上下文）：一个引号若是**结构引号**，它右侧第一个非空白字符
    必是 `:`、`,`、`}`、`]`；否则视为**内容引号**，补 `\\`。
    """
    out: list[str] = []                                            # 222
    i, n = 0, len(text)                                            # 223
    in_string = False                                              # 224
    while i < n:                                                   # 225
        ch = text[i]                                               # 226
        if not in_string:                                          # 227
            out.append(ch)                                         # 228
            if ch == '"': in_string = True                         # 229–230
            i += 1                                                 # 231
            continue                                               # 232
        if ch == "\\":                      # 已有转义序列：整体复制  # 233
            out.append(text[i:i + 2])                              # 234
            i += 2                                                 # 235
            continue                                               # 236
        if ch == '"':                                              # 237
            j = i + 1                                              # 238
            while j < n and text[j] in " \t\r\n": j += 1           # 239–240
            nxt = text[j] if j < n else ""                         # 241
            if nxt in _QUOTE_CLOSERS or nxt == "":                 # 242
                out.append('"'); in_string = False                 # 243–244
            else:
                out.append('\\"')           # 内容引号：补转义        # 245–246
            i += 1                                                 # 247
            continue                                               # 248
        out.append(ch)                                             # 249
        i += 1                                                     # 250
    return "".join(out)                                            # 251
```

**给 JSON 里未转义英文双引号补转义**（纯结构判据，不需要理解语义）：结构引号右侧第一个非空白字符必是
`:`/`,`/`}`/`]`；否则视为内容引号补 `\\`。**诚实边界**（218–220）：正文里"引号紧跟逗号"会误判 →
修不好 → 解析失败 → 该候选被弃用（解析就是校验）。

## 4.4 `_strip_trailing_commas` / `_json_candidates`（254–282）

```python
def _strip_trailing_commas(text: str) -> str:                      # 254
    """去掉尾随逗号（反复到不动点：`[1,,,]` 这类连环要收敛）。"""
    prev = None                                                    # 256
    while prev != text:                                            # 257
        prev = text                                                # 258
        text = _TRAILING_COMMA.sub(r"\1", text)                    # 259
    return text                                                    # 260

def _json_candidates(raw: str):                                    # 263
    """按**最小干预优先**给出候选文本，逐个试解析（解析成功即止）。"""
    requoted = _requote_json(raw)                                  # 269
    unescaped = _BAD_ESCAPE.sub("", raw)                           # 270
    base = [                                                       # 271
        ("原样", raw),                                             # 272
        ("结构引号修复", requoted),                                  # 273
        ("非法转义修复", unescaped),                                 # 274
        ("引号+转义修复", _requote_json(unescaped)),                # 275
    ]                                                              # 276
    out = list(base)                                               # 277
    for name, text in base:                                        # 278
        fixed = _strip_trailing_commas(text)                       # 279
        if fixed != text:                                          # 280
            out.append((name + "＋尾随逗号", fixed))                 # 281
    return out                                                     # 282
```

**JSON 修复候选**（最小干预优先）：原样 → 结构引号修复 → 非法转义修复 → 两者叠加 → 各自再加尾随逗号。
**先试干预最少的**（266–267）：避免"本来能解析却被改坏"。

---

# §5 水位闸门（285–409）

## 5.1 `_maybe_organize_batch`（287–378）——水位检查

```python
    def _maybe_organize_batch(self) -> None:                       # 287
        """水位检查：当前上下文窗口体量达阈值且本轮已闭合时，批量入队整理。

        水位口径 = last_context_estimate（最近一次装配的估算，轮闭合时
        即本轮峰值）——不是未整理积压量。每次轮闭合到水位则收编**全部**
        未整理轮。本函数只负责"把产物算出来并暂存"；**生效点是轮闭合边界**。
        """
        if self.last_context_estimate < self._org_watermark:        # 298
            return                                                  # 299
        current_seq = self.rounds[-1]["seq"] if self.rounds else 0  # 304
        if current_seq <= self._org_grace:                          # 305
            return  # 宽限期：开头几轮全豁免                          # 306
        last_maintained = max(...)                                  # 307–318
        if last_maintained and current_seq - last_maintained <= self._org_cooldown:  # 319
            return  # 两次维护之间至少安静 _org_cooldown 轮           # 332
        if self.task is not None and not getattr(self.task, "notes_started", False):  # 340
            self.task.notes_started = True   # 第一次水位触发            # 342
        snapshot = self._maint_snapshot()                           # 343
        if snapshot is None:                                        # 344
            self._maint_deferred = True                             # 345
            self.task.record("maintenance", "水位检查推迟：装配尾悬空…")  # 346–353
            return                                                  # 354
        batch = self._note_pending_rounds()                         # 355
        if self.async_organization:                                 # 365
            for r in batch: self._org_inflight.add(int(r["seq"]))   # 366–367
            self._org_queue.put(("v4", batch, snapshot))            # 368
            self._ensure_worker()                                   # 369
            return                                                  # 370
        self._settle_round_notes(batch=batch)                       # 371
        self._maybe_split_v4()                                      # 372
        return                                                      # 378
```

**水位闸门**（V4 下的"水位到了干什么"）：

**三道闸**（触发条件）：
1. **水位**（298）：`last_context_estimate >= _org_watermark`；
2. **宽限**（304–306）：前 `_org_grace`（3）轮全豁免；
3. **冷却**（319–332）：两次维护至少安静 `_org_cooldown`（3）轮。

**触发后**（V4 口径，334–378）：
- **第一次水位触发**（340–342）：`notes_started = True`——此后一轮一压缩；
- **快照**（343）：协议不完整（悬空 tool_calls）→ 推迟并留痕；
- **异步**（365–370）：批次入队 `("v4", batch, snapshot)`，后台线程跑；
- **同步**（371–372）：直接结算 + 分域。

## 5.2 `organize_backlog`（379–409）——run 模式收尾

```python
    def organize_backlog(self, *, force: bool = False) -> None:     # 379
        """整理未整理轮（同步）。

        * `force=True`：**run 模式进程收尾**用——无视水位/宽限/冷却，退出前把账补齐；
        * 默认：**走与 `_maybe_organize_batch` 同一套水位闸门**。
        """
        if self.context_mode != MODE_MANAGED or self.task is None:  # 397
            return                                                  # 398
        if not force:                                               # 399
            self._maybe_organize_batch()                            # 402
            return                                                  # 403
        self._settle_round_notes()                                  # 406
        self._maybe_split_v4()                                      # 407
        self._settle_after_maintenance()                            # 408
        return                                                      # 409
```

**两种语义**：`force=True` 是 run 模式进程收尾（无视水位/宽限/冷却）；默认走同一套水位闸门。

---

# §6 结算（410–526）——`_note_*` 家族

## 6.1 `_round_note_enabled` / `_note_failed` / `_note_per_round` / `_note_pending_rounds`（410–449）

```python
    def _round_note_enabled(self) -> bool:                          # 410
        """每轮一段话（V4 §3.2 第一步）是否开启：managed ＋ 有 task ＋ 开关未关。"""
        if self.context_mode != MODE_MANAGED or self.task is None:  # 412
            return False                                            # 413
        return (os.environ.get("WOVRA_ROUND_NOTE", "1") or "1").strip().lower() not in (  # 414
            "0", "false", "no", "off")                              # 415–416

    def _note_failed(self, round_: dict, why: str) -> None:         # 418
        """结算失败：只留痕，不重发、不跨轮、不动历史字节（§155）。"""
        round_["note_state"] = "failed"                             # 424
        if self.task is not None:
            self.task.record("note", f"R{round_.get('seq')} 结算失败：{why}…")  # 425–426

    def _note_per_round(self) -> bool:                              # 428
        """结算节奏：**第一次水位触发之后 = 一轮一压缩**（用户口径 2026-09-22）。"""
        return bool(self.task is not None and getattr(self.task, "notes_started", False))  # 436

    def _note_pending_rounds(self) -> list[dict]:                   # 438
        """已闭合、还没有产物的轮（结算候选，按轮号正序）。"""
        return [r for r in self.rounds                              # 444
                if str(r.get("end_state")) == "completed"           # 446
                and str(r.get("note_state") or "") != "done"        # 447
                and int(r["seq"]) not in self._org_inflight]        # 448
```

**四个结算基础**：
- `_round_note_enabled`：开关（`WOVRA_ROUND_NOTE`，默认开）；
- `_note_failed`：结算失败只留痕（不重发、不跨轮、不动历史字节）；
- `_note_per_round`：**第一次水位触发之后 = 一轮一压缩**（判据用 `notes_started`，比"注册表有非 Main"
  更早生效）；
- `_note_pending_rounds`：已闭合、还没产物的轮（`failed` 也收——它没进过上下文）。

## 6.2 `_note_jobs` / `_note_complete`（451–470）

```python
    def _note_jobs(self, batch: list[dict]) -> list[tuple[dict, dict | None]]:  # 451
        """要写的活（轮, 分段｜None）：分域前＝每轮一条，分域后＝**每段**一条。"""
        jobs: list[tuple[dict, dict | None]] = []                   # 453
        for r in batch:                                             # 454
            if not self._note_per_round():                          # 455
                jobs.append((r, None)); continue                    # 456–457
            landed = {int(s.get("start") or 0) for s in note_module.note_segments(r)}  # 458
            for seg in note_module.executor_segments(r):            # 459
                if int(seg["start"]) not in landed:                 # 460
                    jobs.append((r, seg))                           # 461
        return jobs                                                 # 462

    def _note_complete(self, round_: dict) -> bool:                 # 464
        """这一轮的段落是不是齐了（齐了才允许折档）。"""
        if not self._note_per_round():                              # 466
            return bool(note_module.note_segments(round_))          # 467
        landed = {int(s.get("start") or 0) for s in note_module.note_segments(round_)}  # 468
        want = {int(seg["start"]) for seg in note_module.executor_segments(round_)}  # 469
        return bool(want) and want <= landed                        # 470
```

- `_note_jobs`：要写的活（轮, 分段）——分域前每轮一条，分域后每段一条；
- `_note_complete`：段落齐了才允许折档（`want <= landed`）。

## 6.3 `_settle_round_notes`（472–509）——攒批结算

```python
    def _settle_round_notes(self, batch: list[dict] | None = None) -> None:  # 472
        """水位闸门里的结算：**分域前＝攒批**（一批轮一次调用）；分域后＝**补漏**。…"""
        if not self._round_note_enabled():                          # 485
            return                                                  # 486
        pending = list(batch) if batch is not None else self._note_pending_rounds()  # 487
        if not pending:                                            # 488
            return                                                  # 489
        cap = max(1, int(self._note_batch_max))                     # 490
        if not self._note_per_round():                              # 491
            jobs = self._note_jobs(pending)                         # 492
            for start in range(0, len(jobs), cap):                  # 493
                self._settle_note_call(jobs[start:start + cap])     # 494
            self._persist_rounds()                                  # 495
            return                                                  # 496
        whole = [r for r in pending                                 # 499
                 if not note_module.note_segments(r)                # 500
                 and len(note_module.executor_segments(r)) <= 1]    # 502
        for start in range(0, len(whole), cap):                     # 504
            self._settle_note_call([(r, None) for r in whole[start:start + cap]])  # 505
        rest = [r for r in pending if r not in whole]               # 506
        for round_, segment in self._note_jobs(rest):               # 507
            self._settle_note_call([(round_, segment)])             # 508
        self._persist_rounds()                                      # 509
```

**水位闸门里的结算**：
- **分域前＝攒批**（473–476）：一批轮一次调用（每批只付一次"重读整段"）；单批上限 `_note_batch_max` 轮；
- **分域后＝补漏**（477–483）：主线是轮闭合处的 `_settle_round_notes_of_round`，这里只补上一批没写成的。

## 6.4 `_settle_round_notes_of_round`（511–526）——轮闭合处结算

```python
    def _settle_round_notes_of_round(self, round_: dict) -> None:   # 511
        """轮闭合处的结算（**分域成多 agent 之后**）：一轮一条，一轮多 agent 就每段一条。…"""
        if not self._round_note_enabled() or not self._note_per_round():  # 517
            return                                                  # 518
        if str(round_.get("end_state")) != "completed":             # 519
            return                                                  # 520
        for target, segment in self._note_jobs([round_]):           # 521
            round_["note_state"] = "pending"                        # 522
            self._settle_note_call([(target, segment)])             # 523
        if self._note_complete(round_):                             # 524
            round_["note_state"] = "done"                           # 525
        self._persist_rounds()                                      # 526
```

**轮闭合处结算**（`close_round` 调）：一轮一条，一轮多 agent 每段一条。每段一次调用（尾部追加、前缀被
本轮工作调用喂热）。

---

# §7 结算调用与落地（528–675）

## 7.1 `_settle_note_call`（528–633）——一次结算调用

```python
    def _settle_note_call(self, jobs: list[tuple[dict, dict | None]]) -> None:  # 528
        """一次结算调用：装配快照 ＋ 尾部结算指令 → `submit_round_notes`。…"""
        jobs = [(r, seg) for r, seg in jobs if r is not None]       # 538
        if not jobs: return                                         # 539–540
        rounds = [r for r, _seg in jobs]                            # 541
        segments = {int(r.get("seq") or 0): seg for r, seg in jobs if seg is not None}  # 542
        snapshot = self._maint_snapshot()                           # 543
        if snapshot is None:                                        # 544
            for r in rounds: self._note_failed(r, "装配快照不可用（尾部协议不完整）")  # 545–546
            return                                                  # 547
        if len(jobs) > 1 and all(seg is None for _r, seg in jobs):  # 548
            anchors = note_module.batch_anchor_lines(rounds)      # 分域前：逐轮 ＋ 表头  # 549
        else:                                                       # 550
            anchors = []
            for i, (r, seg) in enumerate(jobs):                     # 552
                if i: anchors.append("")                            # 554
                anchors += note_module.anchor_lines(r, seg)         # 555
        messages = list(snapshot)                                   # 556
        messages.append({"role": "user", "content": _ROUND_NOTE_INSTRUCTION + "\n\n[锚]\n" + "\n".join(anchors)})  # 557–560
        tools = maint_tools(self._stage_schemas())                  # 561
        box: dict = {}                                              # 562
        def run() -> None:                                          # 564
            try: box["out"] = self._stream_call(messages, tools=tools, purpose="note")  # 565–566
            except Exception as error:                              # 567
                box["error"] = f"{type(error).__name__}: {str(error)[:160]}"  # 568
        thread = threading.Thread(target=safety_module.workspace_bound_target(run), name="wovra-round-note", daemon=True)  # 570–573
        thread.start()                                              # 574
        thread.join(self._note_timeout)                             # 575
        if thread.is_alive():                                       # 576
            for r in rounds: self._note_failed(r, f"结算超时（{self._note_timeout:.0f}s）")  # 577–578
            return                                                  # 579
        if "error" in box:                                          # 580
            for r in rounds: self._note_failed(r, f"结算调用异常：{box['error']}")  # 581–582
            return                                                  # 583
        out = box.get("out")                                        # 584
        if not out:                                                 # 585
            for r in rounds: self._note_failed(r, "结算调用没有返回")  # 586–587
            return                                                  # 588
        _content, ordered, _usage = out                             # 589
        products, defects = note_module.parse_notes(ordered, rounds, segments)  # 590
        landed = {int(p["seq"]): p for p in products}               # 591
        for seq, product in landed.items():                         # 592
            for r in rounds:                                        # 593
                if int(r["seq"]) == seq:                            # 594
                    self._land_note(r, segments.get(seq), product)  # 595
        missing = "；".join(defects) if defects else "产物里没有这一轮"  # 596
        for r in rounds:                                            # 597
            if int(r["seq"]) not in landed:                         # 598
                self._note_failed(r, missing)                       # 599
        last_round, last_segment = jobs[-1]                         # 602
        patch, ledger_notes = note_module.build_ledger_patch(...)    # 603–609
        report = self.task.apply_state_patch(patch) if patch else {}  # 610
        self._persist_rounds()                                      # 611
        # 软档 + 留痕（614–633）…
        self.task.record("note", detail)                            # 626
```

**一次结算调用**（装配快照 + 尾部结算指令 → `submit_round_notes`）：
- 快照协议不完整 → 全部 failed（543–547）；
- 锚：分域前整批逐轮（`batch_anchor_lines`），分域后逐段（`anchor_lines(r, seg)`）；
- **线程 + 超时**（570–579）：`_note_timeout` 硬上限，超时按失败处理；
- 解析产物（`parse_notes`）→ 落地（`_land_note`）→ 账本补丁（`build_ledger_patch`）→ 软档留痕。

## 7.2 `_note_label` / `_land_note`（635–674）

```python
    def _note_label(self, jobs, rounds) -> str:                     # 635
        """留痕里的范围写法：分段写 `R5·A`，整批写 `R1–R9`。"""
        if any(seg is not None for _r, seg in jobs):                # 638
            return "／".join(f"R{r.get('seq')}·{(seg or {}).get('executor')}…")  # 639–644
        return note_module.seq_span(sorted({int(r.get("seq") or 0) for r in rounds}))  # 645

    def _land_note(self, round_: dict, segment: dict | None, product: dict) -> None:  # 647
        """落地：分域前落整轮一条（`round["note"]`），分域后落**分段**（`note_segments`）。"""
        if segment is None:                                         # 649
            round_["note"] = {key: product[key] for key in (...)}    # 650–655
        else:                                                       # 656
            round_.pop("note", None)   # 分段形态才是正解             # 659
            item = {"start": …, "end": …, "executor": …, "sentence": …, "failures": …, "awaiting_user": …}  # 660–666
            kept = [s for s in (round_.get("note_segments") or [])
                    if int(s.get("start") or 0) != item["start"]]    # 667–670
            kept.append(item)                                       # 671
            round_["note_segments"] = sorted(kept, key=lambda x: int(x.get("start") or 0))  # 672
        if self._note_complete(round_):                             # 673
            round_["note_state"] = "done"                           # 674
```

**落地**：分域前落整轮一条（`round["note"]`），分域后落分段（`note_segments`）。分段落地时整轮一条的旧产物
**作废**（657–659：它把两家的事记成一条、执行者也挂错了）。

---

# §8 活性文件 / 同轮共现 / `_split_go`（676–795）

## 8.1 `_live_file_lines` / `_cooccurrence_clusters`（676–726）

```python
    def _live_file_lines(self) -> list[str]:                        # 676
        """活性文件清单（路径 + 首行说明，代码取）——V4 分域的**全部输入**。"""
        workspace = _Path(safety_module.workspace_root())           # 680
        lines: list[str] = []                                       # 681
        for i, path in enumerate(sorted(self._live_files()), 1):    # 682
            note = ""                                               # 683
            try:
                target = workspace / path
                if target.is_file():
                    for line in target.read_text(encoding="utf-8", errors="replace").splitlines()[:12]:  # 687–688
                        text = line.strip().lstrip("#/\"'").strip()  # 689
                        if len(text) >= 6:
                            note = f"  —— {text[:60]}"; break        # 691–692
            except OSError:
                note = ""                                           # 693–694
            lines.append(f"{i}. {path}{note}")                      # 695
        return lines                                                # 696

    def _cooccurrence_clusters(self, files: Iterable[str]) -> list[set[str]]:  # 698
        """按**同轮共现**把文件连成簇（零 LLM）：同一轮里一起被动过的连起来。…"""
        pool = {str(f) for f in files if str(f)}                    # 704
        if not pool: return []                                      # 705–706
        parent = {f: f for f in pool}                               # 707
        def find(x: str) -> str:                                    # 709
            root = x                                                # 710
            while parent[root] != root: root = parent[root]         # 711–712
            while parent[x] != root:          # 路径压缩              # 713
                parent[x], x = root, parent[x]                      # 714
            return root                                             # 715
        for r in self.rounds:                                       # 717
            touched = [p for p in self._round_edited_files(r) if p in pool]  # 718
            for other in touched[1:]:                               # 719
                ra, rb = find(touched[0]), find(other)              # 720
                if ra != rb: parent[rb] = ra                        # 721–722
        groups: dict[str, set[str]] = {}                            # 723
        for f in pool:                                              # 724
            groups.setdefault(find(f), set()).add(f)                # 725
        return [groups[k] for k in sorted(groups)]                  # 726
```

- `_live_file_lines`：活性文件清单（路径 + 首行说明）——V4 分域的全部输入；
- `_cooccurrence_clusters`：**并查集**按同轮共现把文件连成簇（同一轮一起被动过的连起来）。

## 8.2 `_split_go`（728–795）——分不分由代码判

```python
    def _split_go(self, over_hint=None) -> tuple[bool, str, list[str], str]:  # 728–730
        """**这一批到底分不分**——代码说了算（2026-09-20 用户口径）。

        两条判据都在代码里算，模型只负责画树：
        1. **有谁满了**：某条工作线自己的装配体量 ≥ 水位；
        2. **分得开**：那条线名下的活性文件按**同轮共现**能连成 ≥2 簇。
        """
        live = set(self._live_files())                              # 750
        domains = registry_module.latest_domains(self.rounds)       # 751
        watermark = int(self._org_watermark or 0)                   # 752
        marks: dict = {}                                            # 753
        if domains:                                                 # 754
            try: marks = self._view_assembly_watermarks(domains, watermark)  # 756
            except Exception: marks = {}                            # 757–758
        if over_hint and str(over_hint[0] or ""):                   # 759
            view, size = str(over_hint[0]), int(over_hint[1] or 0)  # 760
            mark = dict(marks.get(view) or {})                      # 761
            mark["tokens"] = max(int(mark.get("tokens") or 0), size)  # 762
            mark["over"] = True                                     # 763
            marks[view] = mark                                      # 764
        over = {str(name): mark for name, mark in marks.items()     # 765
                if str(name) != views_module.MAIN_AGENT_ID and bool(mark.get("over"))}  # 766–768
        if domains and not over:                                    # 769
            return (False, "", [], f"没有到水位的域…")                # 770–772
        if over:                                                    # 773
            name = max(over, key=lambda n: int(over[n].get("tokens") or 0))  # 774
            entry = next((e for e in (self.task.registry or []) if ...), None)  # 775–776
            files = [str(f) for f in ((entry or {}).get("files") or [])]  # 777
        else:                                                       # 778
            if int(self.last_context_estimate or 0) < watermark:    # 781
                return (False, "", [], f"整份材料还没到水位…")          # 782–784
            name, files = "", sorted(live)                          # 785
        files = [f for f in files if f in live] or ([] if domains else sorted(live))  # 786
        clusters = self._cooccurrence_clusters(files)               # 787
        if len(clusters) < 2:                                       # 789
            return (False, name, files, f"{who}名下的活性文件总是同轮一起动…分不开")  # 790–792
        return (True, name, files, f"{who}要往下分（…{len(clusters)} 簇…）")  # 794–795
```

**分不分由代码判**（2026-09-20 用户口径）——两条判据都在代码里算，模型只画树：
1. **有谁满了**：某条工作线装配体量 ≥ 水位（759–764 `over_hint` 支持"回落触发的那一次"用替换前体量）；
2. **分得开**：那条线名下的活性文件按同轮共现 ≥2 簇。

**返回** `(分不分, 聚焦的线, 那条线的文件, 留痕原因)`。还没有域树时（第一次分域）把整份材料当一条线看。

---

# §9 `_maybe_split_v4`（797–891）——分域入口

```python
    def _maybe_split_v4(self, over_hint=None) -> None:              # 797
        """V4 分域：只产出结构树（活性文件），批次 = 尚未做过分域分析的已闭合轮。

        同一批材料只试一次（失败也留痕，等文件集变化再试）——不重发、不跨轮。
        **分不分由代码判**（`_split_go`）；判"要分"时把**满的那条线**告诉模型。
        """
        if self.task is None: return                                # 807–808
        hint = over_hint if over_hint is not None else getattr(self, "_over_hint", None)  # 809
        self._over_hint = None                                      # 810
        batch = [r for r in self.rounds
                 if str(r.get("end_state")) == "completed"
                 and str(r.get("split_state") or "") not in ("ready", "skipped")
                 and int(r["seq"]) not in self._org_inflight]       # 811–814
        forced = not batch and hint is not None                     # 818
        if not batch:                                               # 819
            if hint is None: return                                 # 820–821
            batch = [r for r in self.rounds if str(r.get("end_state")) == "completed"][-self._fold_keep_rounds():]  # 822–823
        fingerprint = "\n".join(sorted(self._live_files()))         # 824
        if not fingerprint or fingerprint == getattr(self, "_v4_split_fingerprint", ""):  # 825
            return                                                  # 826
        go, focus, focus_files, why = self._split_go(hint)          # 827
        if not go:                                                  # 828
            if not forced:
                for r in batch:
                    r["split_state"] = "skipped"; r.pop("split_note", None)  # 830–832
            self.task.record("maintenance", f"分域：不分（{why}）")     # 833
            self._persist_rounds(); return                          # 834–835
        snapshot = self._maint_snapshot()                           # 836
        if snapshot is None: return                                 # 837–838
        self._v4_split_fingerprint = fingerprint                    # 839
        ok = False                                                  # 847
        try:                                                        # 849
            ok = self._split_rounds(batch, None, snapshot, focus=(focus, focus_files))  # 850–851
        except Exception as error:                                  # 852
            reason = f"{type(error).__name__}: {str(error)[:150]}"   # 853
            self.task.record("split", f"V4 分域异常：{reason}")       # 854–855
        if not ok:                                                  # 856
            reason = (reason or self._split_pending_reason(batch) or "分域未返回可用产物…")  # 860–861
            self.task.record("split", f"V4 分域失败（…）：{reason}")    # 863–867
        if not forced:                                              # 868
            for r in batch:
                self._org_inflight.discard(int(r["seq"]))           # 869–870
                r["split_state"] = "ready" if ok else "failed"      # 871
                r["split_note"] = None if ok else reason            # 872–875
            self._persist_rounds()                                  # 876
        if ok:                                                      # 877
            self._publish_product_early()                           # 878
```

**V4 分域入口**：
- **批次**：已闭合、未做过分析、不在 in-flight 的轮；
- **指纹**（824–826）：活性文件集没变就不重试（同一批材料只试一次）；
- **`_split_go` 判**（827）：不分 → `skipped`（不付 LLM 钱）；
- **调 `_split_rounds`**（850）：`focus` = 满的那条线；
- **失败必留痕**（856–867）：原因落轮字段（`split_note`）——并发写会丢 history 行，轮字段能活过并集合并。

---

# §10 折叠（892–978）——`_fold_*`

## 10.1 `_fold_keep_rounds` / `_fold_window_plan`（892–930）

```python
    def _fold_keep_rounds(self) -> int:                             # 892
        """折叠时保留的最近轮数（`WOVRA_FOLD_KEEP_ROUNDS`，默认 50）。"""
        try: return max(1, int(self._fold_keep))                    # 894–895
        except (TypeError, ValueError): return 50                   # 896–897

    def _fold_window_plan(self, closed, total, keep) -> tuple[list[dict], int, str]:  # 899–901
        """折叠选轮：**纯函数**（不改任何状态）→ `(要折的轮, 折后估算, 停手原因)`。

        规则（用户口径 2026-09-22："折叠时机是公共上下文内容达到 40%，只保留近 50 轮数据"）：
        **只保留最近 `keep` 轮**，更早的、有产物的轮降成"只留用户输入"（二级形态）。
        """
        window = {int(r.get("seq") or 0) for r in closed[-keep:]}   # 911
        size = int(total or 0)                                      # 912
        staged: list[dict] = []                                     # 913
        for r in closed:                          # 最老的先          # 914
            if int(r.get("seq") or 0) in window: continue           # 915–916
            if str(r.get("folded") or "") == "users": continue      # 917–918
            if str(r.get("note_state")) != "done": continue         # 919–920
            size -= max(0, note_module.est_note_tokens(r) - note_module.est_user_only_tokens(r))  # 921–924
            staged.append(r)                                        # 925
        return staged, max(size, 0), why                            # 930
```

**折叠选轮（纯函数）**：只保留最近 `keep` 轮，更早的、有产物的轮降成"只留用户输入"。运行时与仪器
（`maint_health.py`）调**同一份**。

## 10.2 `_advance_fold_line`（932–977）——折叠推进

```python
    def _advance_fold_line(self, with_catch_up: bool = False) -> None:  # 932
        """公共线内容到 **40% 水位** 就折叠：**只保留最近 `keep` 轮**。…"""
        if not self._round_note_enabled(): return                   # 943–944
        closed = [r for r in self.rounds if str(r.get("end_state")) == "completed"]  # 945
        if not closed: return                                       # 946–947
        line = int(0.4 * float(self._org_watermark))                # 948
        if not with_catch_up and int(self.last_context_estimate or 0) < line:  # 949
            return                                                  # 950
        if int(closed[-1]["seq"]) <= self._org_grace: return        # 951–952
        keep = self._fold_keep_rounds()                             # 953
        staged, after, why = self._fold_window_plan(closed, int(self.last_context_estimate or 0), keep)  # 954–956
        if not staged:                                              # 957
            # 到线却一轮没折 → **必须留痕**
            self.task.record("fold", f"折叠未推进：{why}…")            # 959–964
            return                                                  # 965
        for r in staged: r["folded"] = "users"                      # 966–967
        self._persist_rounds()                                      # 968
        self.task.record("fold", f"折叠（只留用户输入）：{len(staged)} 轮…")  # 970–977
```

**折叠推进**（用户口径 2026-09-22）：**公共线内容到 40% 水位**就折叠，只保留最近 `keep` 轮。
两级形态：一级（原文→段落）在轮闭合写段落时已生效；这里做**二级**（段落→只留用户输入），
也是真正把公共线压小的那一档。**只在轮闭合处推进**（轮内冻结）；到线却一轮没折必须留痕。

---

# §11 后台线程 / 补齐 / 公共文件（979–1128）

## 11.1 `_ensure_worker` / `_org_worker` / `_run_v4_maintenance`（979–1034）

```python
    def _ensure_worker(self) -> None:                               # 979
        if self._org_thread is not None and self._org_thread.is_alive(): return  # 980–981
        self._org_thread = threading.Thread(
            target=safety_module.workspace_bound_target(self._org_worker),  # 985
            name="wovra-organization", daemon=True)                 # 986–987
        self._org_thread.start()                                    # 988

    def _org_worker(self) -> None:                                  # 990
        while True:                                                 # 991
            item = self._org_queue.get()                            # 992
            kind, batch, base_messages = (item if len(item) == 3 else ("org", item[0], item[1]))  # 993–994
            try:                                                    # 996
                self._run_v4_maintenance(batch)      # 队列里只剩 "v4"  # 997
            except Exception:                                       # 998
                if kind != "v4": …                                  # 999–1002
                else: for r in batch: self._note_failed(r, "后台结算异常…")  # 1003–1005
                self._persist_rounds()                              # 1006
            finally:                                                # 1007
                self._org_queue.task_done()                         # 1008
                for r in batch: self._org_inflight.discard(r["seq"])  # 1009–1010
                self._settle_after_maintenance()                    # 1013
                if kind == "v4": self._catch_up_after_maintenance()  # 1014–1015

    def _run_v4_maintenance(self, batch: list[dict]) -> None:       # 1017
        """后台跑完冻结批次：这批的结算（一次调用）＋ 分域分析（树描述现状）。…"""
        if batch: self._settle_round_notes(batch=batch)             # 1023–1024
        self._maybe_split_v4()                                      # 1025
        if self.task is not None:                                   # 1026
            self.task.record("maintenance", f"结束：v4 批次（结算 {len(batch)} 轮，分域={split_txt}）")  # 1031–1034
```

**后台维护线程**：`_org_worker` 只处理 `("v4", ...)`（对照组已删），跑完 `_settle_after_maintenance` +
`_catch_up_after_maintenance`。

## 11.2 `_catch_up_after_maintenance`（1036–1060）——阻塞补齐

```python
    def _catch_up_after_maintenance(self) -> None:                  # 1036
        """后台维护跑完后的**阻塞补齐**（2026-09-17 用户口径）。

        "触发整理期间聊的，无论多大，也将其整理了……这个时候是阻塞式的"：
        把**所有已闭合还没产物的轮**同步结算掉（**不看水位**），再把折档线
        推到目标（**只在没有开放轮时**）。
        """
        pending = self._note_pending_rounds()                       # 1046
        if pending:                                                 # 1047
            self._settle_round_notes(batch=pending)                 # 1048
            self.task.record("note", "维护期间闭合的轮已补齐：…")       # 1049–1054
        if self._open_round_on_disk() is None:                      # 1055
            self._advance_fold_line(with_catch_up=True)             # 1056
            try: self._refresh_view_observations()                  # 1057–1058
            except Exception: pass                                  # 1059–1060
```

**阻塞补齐**（维护期间聊的新轮）：把所有已闭合还没产物的轮同步结算掉（不看水位）；只在没有开放轮时推折档线。

## 11.3 `_skip_incomplete_split` / `_note_public_files`（1077–1128）

```python
    def _skip_incomplete_split(self, product_round, uncovered) -> bool:  # 1077
        """**已退役**（2026-09-18 用户口径）：覆盖不全不再闭锁，改成"漏认的进公共区"。…"""
        return False                                                # 1093

    def _note_public_files(self, pending: dict) -> list[str]:       # 1095
        """把产物里"没被任何节点认领"的活性文件记进 **`Task.public_files`**（公共区）。…"""
        uncovered = [str(p) for p in (pending.get("uncovered_by_scope") or [])]  # 1107
        if not uncovered: return []                                 # 1108–1109
        owned = {str(f) for e in (self.task.registry or []) if isinstance(e, dict) for f in (e.get("files") or [])}  # 1110–1113
        fresh = [p for p in uncovered if p not in owned]            # 1114
        current = list(getattr(self.task, "public_files", None) or [])  # 1115
        merged = current + [p for p in fresh if p not in current]   # 1118
        if merged == current: return []                             # 1119–1120
        self.task.public_files = merged                             # 1121
        self.task.record("maintenance", f"split：{len(fresh)} 个活性文件没有归类 → 进**公共文件**…")  # 1123–1127
        return fresh                                                # 1128
```

- `_skip_incomplete_split`：**已退役**（恒 False）——覆盖不全不再闭锁（漏认的进公共区）；
- `_note_public_files`：把没被认领的活性文件记进公共区（纯机械，只改权限归属不碰装配字节）。

---

# §12 `_publish_product_early`（1130–1233）——提前落地

```python
    def _publish_product_early(self) -> int:                        # 1130
        """A 步：产物就绪就**立刻**落"不碰上下文字节"的部分，不再等轮边界。

        用户口径更正（2026-09-15）：「下一轮闭合生效」指的是**上下文替换**——只有会改
        "当前开放轮正在用的装配字节"的东西才需要等边界。按这个口径拆开：
        * **注册表**（子 agent 出现）→ 全量路径的装配**不读**它；
        * **`split_state`** → 纯展示；
        * **必须等边界**的只有：`domains` ＋ 过去轮渲染用的整理字段 ＋ 闭合轮归属。
        """
        products = [r for r in self.rounds if isinstance(r.get("pending_org"), dict) and r["pending_org"].get("domains")]  # 1151–1155
        if not products: return 0                                   # 1156–1157
        view_path = False                                           # 1158
        open_round = self._open_round_on_disk()                     # 1159
        if open_round is not None:                                  # 1160
            seq = int(open_round.get("seq") or 0)                   # 1162–1164
            view_path = any(r.get("domains") for r in self.rounds if int(r.get("seq") or 0) < seq)  # 1165–1168
        landed = 0                                                  # 1169
        for r in products:                                          # 1170
            pending = r["pending_org"]                              # 1171
            domains = pending.get("domains")                        # 1172
            self._note_public_files(pending)                        # 1175
            defects = registry_module.split_defects(domains, self._live_files(), self._non_live_files())  # 1176–1178
            if defects: continue                                    # 1179–1180
            early: list[str] = []                                   # 1181
            if self.task is not None:                               # 1186
                patch = pending.pop("state_patch", None)            # 1187
                if patch: report = self.task.apply_state_patch(patch); self._record_close_report(report); early.append("账本")  # 1188–1191
                un = pending.pop("unassigned", None)                # 1192
                if un is not None: r["unassigned"] = un; early.append("未归属")  # 1193–1195
                sa = pending.pop("split_assessment", None)          # 1196
                if sa is not None: r["split_assessment"] = sa; early.append("可分域性")  # 1197–1199
            if not view_path:                                       # 1200
                if self._apply_staged_views(domains): early.append("归属")  # 1202–1204
            if view_path or pending.get("registry_landed"):         # 1205
                if early and self.task is not None:                 # 1206
                    self.task.record("maintenance", "提前生效（不碰开放轮字节）…")  # 1207–1211
                    landed += 1                                     # 1212
                continue                                            # 1213
            added, updated, settle_lines = self._land_domains_incremental(domains)  # 1218
            self._publish_landing_notes(added, updated)             # 1225
            self._absorb_ownerless_live_files(self.task.registry)   # 1227
            pending["registry_landed"] = True                       # 1228
            landed += 1                                             # 1229
        if landed: self._persist_rounds()                           # 1231–1232
        return landed                                               # 1233
```

**A 步：产物就绪就立刻落"不碰上下文字节"的部分**（不再等轮边界）。按口径拆开：
- **信封类字段**（账本/unassigned/split_assessment）→ 任何路径都能立刻落；
- **闭合轮归属**（1200–1204）→ 全量路径不读 active_view，可提前；
- **注册表落地**（1205–1229）→ **增量演进**（`_land_domains_incremental`，名字即身份）。

---

# §13 预备区 / 边界生效 / 即时生效（1235–1451）

## 13.1 `_open_round_on_disk` / `_round_is_open`（1235–1263）

```python
    def _open_round_on_disk(self) -> Optional[dict]:                # 1235
        """是否有开放轮——`current_round` 与**盘上**（跨实例）两处都算。…"""
        if self.current_round is not None: return self.current_round  # 1246–1247
        try: self._rebase_if_stale()                                # 1249
        except Exception: pass                                      # 1250–1251
        last = self.rounds[-1] if self.rounds else None             # 1252
        if last is not None and str(last.get("end_state") or "") in ("", "open"):  # 1253
            return last                                             # 1254
        return None                                                 # 1255

    def _round_is_open(self, r: dict) -> bool:                      # 1257
        if r is self.current_round: return True                     # 1259–1260
        if not self.rounds or r is not self.rounds[-1]: return False  # 1261–1262
        return str(r.get("end_state") or "") in ("", "open")        # 1263
```

**开放轮判据**（跨实例）：serve 每轮新建 agent，后台维护线程看不见下一轮——先按一次 stat 重读盘
（`_rebase_if_stale`），以盘上最后一轮为准。

## 13.2 `_prepare_settle_views`（1265–1357）——预备区

```python
    def _prepare_settle_views(self, open_round: dict) -> int:       # 1265
        """产物就绪但轮在进行中：**判定照做、先记预备区**，边界才生效。

        用户口径（2026-09-14）：「分域后重组上下文，接着干活，还是异步整理那个线程，
        将现在已经闭合的轮路由判断到对应子 agent 中，只是先添加，等到对话完才生效…
        其它环节很多都可以空闲直接做了」。
        """
        projected, _, _, _ = registry_module.project_merge(self.task.registry, domains, parent_id=entry_id, retire_id=entry_id)  # 1311–1313
        digest = registry_module.domains_digest(domains)            # 1314
        hints = views_module.files_by_domain(self.rounds, domains)  # 1315
        for r in self.rounds:                                       # 1318
            if self._round_is_open(r): continue                     # 1319–1320
            result = routing_module.route(text, projected, sticky=sticky, explicit=…, file_hints=hints)  # 1326–1329
            view = str(result.get("view") or "")                    # 1330
            if view and view != registry_module.MAIN_AGENT_ID:      # 1332
                r["pending_view"] = {"view": view, "reason": …, "domains": digest}  # 1333–1337
        return len(staged)                                          # 1357
```

**预备区**（产物就绪但轮在进行中）：判定照做、先记 `pending_view` 预备区，边界才生效。
判据用**影子注册表**（`project_merge` 纯投影）——产物还没落进注册表，判定必须按落地后的形状做。

## 13.3 `_apply_staged_views` / `_settle_after_maintenance`（1359–1451）

```python
    def _apply_staged_views(self, domains=None) -> int:             # 1359
        """轮边界：把 `pending_view` 预备区一次性生效（只写 `active_view`）。

        预备值只在**所依据的产物正好是现在落地的那一版**时採用（`domains_digest` 核对）。"""
        live = registry_module.domains_digest(domains if domains is not None else registry_module.latest_domains(self.rounds))  # 1374–1377
        for r in staged:                                            # 1379
            st = r.pop("pending_view", None) or {}                  # 1380
            if str(st.get("domains") or "") != live: continue       # 1381–1382
            if str(r.get("active_view") or "") not in ("", registry_module.MAIN_AGENT_ID): continue  # 1386–1389
            r["active_view"] = view                                 # 1390
        return applied                                              # 1396

    def _settle_after_maintenance(self) -> None:                    # 1398
        """维护一跑完就让产物**立刻生效**（有开放轮时留给轮边界）。…"""
        try:                                                        # 1423
            with self._view_lock:                                   # 1424
                open_round = self._open_round_on_disk()             # 1425
                if open_round is not None:                          # 1426
                    self._prepare_settle_views(open_round)          # 1430
                    self._publish_product_early()                   # 1431
                    return                                          # 1432
                self._promote_org_results()                         # 1435
                self._settle_views()                                # 1436
        except Exception as error:                                  # 1437
            self.task.record("maintenance", f"维护产物即时生效失败（{error!r}）…")  # 1438–1442
```

**`_apply_staged_views`**：预备值只在所依据产物正好是现在落地那一版时采用（`domains_digest` 核对）。
**`_settle_after_maintenance`**：维护一跑完就让产物立刻生效（有开放轮时留给轮边界——判据用
`_open_round_on_disk`，与 `_open_or_reuse_round` 共用 `_view_lock`）。

---

# §14 `_split_rounds`（1453–1846）——分域分析主体

## 14.1 输入组装（1453–1525）

```python
    def _split_rounds(self, rounds, exchange=None, base_messages=None, focus=None) -> bool:  # 1453–1457
        """分域分析（串行维护管线的第二阶段）。…"""
        if exchange is not None:                                    # 1473
            # 旧链路：重建提交对话（工具调用形态）
            messages = list(org_messages)                           # 1475
        else:                                                       # 1504
            messages = list(base_messages or [])                    # 1505
        live_ids, hist_ids = self._split_file_map()                 # 1511
        instruction = _split_live_prompt(                            # 1513
            self._live_file_lines(), self._live_cooccurrence_lines(rounds),
            self._existing_domain_lines(), focus=focus,             # 1514–1515
        )
        messages.append({"role": "user", "content": instruction})   # 1517
        split_tools = maint_tools(self._stage_schemas())            # 1522
        content, ordered, _usage = self._stream_call(messages, tools=split_tools, purpose="split")  # 1523–1525
```

**分域分析主体**：输入只有活性文件（`_split_live_prompt`），模型画树，返回产物。

## 14.2 失败重发 / 原样留档（1526–1615）

```python
        product = self._extract_domains(content, ordered)           # 1532
        if product is None:                                         # 1540
            # 失败即"查因 → 调整 → 再试一次"
            repair = self._split_repair_messages(messages, content, ordered, evidence)  # 1547–1549
            if repair is not None:                                  # 1551
                content, ordered, _usage = self._stream_call(repair, tools=split_tools, purpose="split")  # 1558–1560
                product = self._extract_domains(content, ordered)   # 1561
        if product is None:                                         # 1566
            reason = ("分域分析无可用产物（" + evidence + "），未产出结构树…")  # 1575–1578
            pending = rounds[0].setdefault("pending_org", {})       # 1579
            pending["split_assessment"] = {"reason": reason}        # 1580
            return False                                            # 1589
        domains, unassigned, split = product                        # 1590
        # **原样留档**（2026-09-22 用户："第二次调用画的新节点呢？"）
        drawn = _copy.deepcopy([d for d in domains if isinstance(d, dict)])  # 1599
        names = [str(d.get("name") or "") for d in drawn if d.get("name")]  # 1600
        fresh = [n for n in names if n not in known]                # 1603
        for r in rounds: r["split_drawn"] = {"nodes": names, "new": fresh}  # 1604–1605
```

**失败重发**（1540–1565）：查因 → 调整 → 再试一次。**原样留档**（1592–1615）：机械后处理会改写树，
先存一份原样（`split_drawn`）——答得出"模型这次到底画了什么、新增了哪些节点"。

## 14.3 文件编号校验（1617–1665）

```python
        def _abort_ids(reason: str) -> None:                        # 1621
            pending = rounds[0].setdefault("pending_org", {})       # 1622
            pending["split_assessment"] = {"reason": reason}        # 1623
            self.task.record("maintenance", f"split：**中止**——{reason}")  # 1625
            raise SplitCoverageError(reason)                        # 1627
        for _attempt in (0, 1):                                     # 1629
            file_defects, normalized = self._resolve_file_refs(domains, unassigned, live_ids, hist_ids)  # 1630–1631
            id_defects = file_defects + self._validate_block_refs(domains, unassigned, all_ids)  # 1639–1642
            if not id_defects: break                                # 1643–1644
            if _attempt == 1: _abort_ids("产物文件编号/块 ID 不可用…")  # 1646–1647
            repair = self._split_repair_messages(...)               # 1654–1656
```

**文件编号校验**（2026-09-14 用户思路）：模型产物写 `L03`/`H07`，Runtime 翻回真路径。编号未知/用错节 →
带诊断重发一次 → 仍坏则 `_abort_ids`（整批回入水位，宁可重做不静默错挂）。

## 14.4 机械后处理（1667–1846）

```python
        def _guard(label: str, fn, *args):                          # 1714
            try: return fn(*args)                                  # 1715–1716
            except Exception as error:                              # 1717
                self.task.record("maintenance", f"split：{label} 出错已跳过…")  # 1718–1723
                return None                                        # 1724
        merged_notes = _guard("同名节点归并", self._merge_same_name_domains, domains)  # 1725
        bound = _guard("按路径绑定文件", self._bind_files_by_path, domains)  # 1734
        coupled_notes = _guard("从未分开的域归并", self._merge_never_apart_domains, domains, rounds) or []  # 1739–1740
        missing_hist = sorted(p for p in set(self._non_live_files()) if not pathmatch_module.matches(p, claimed_hist))  # 1763–1766
        if missing_hist:                                            # 1767
            notes = _guard("历史文件机械挂载", self._auto_claim, domains, missing_hist, "history_files") or []  # 1770–1771
        orphans = sorted(all_ids - covered - set(kept))             # 1782
        if unassigned and (unassigned.get("block_ids")):            # 1802
            bucket = {"name": topic or "闲聊（未归属）", "main_agent": True, "chat_block_ids": …}  # 1804–1813
            domains.append(bucket); unassigned = None               # 1813–1814
        pending = rounds[0].setdefault("pending_org", {})           # 1822
        pending["domains"] = domains                                # 1823
        pending["uncovered_by_scope"] = list(uncovered_by_scope)    # 1827
        view_counts: dict[str, int] = {}                            # 1832
        for rr in rounds:                                           # 1833
            v = str(rr.get("active_view") or "").strip()            # 1834
            if v: view_counts[v] = view_counts.get(v, 0) + 1        # 1835–1836
        dominant = max(view_counts, key=lambda k: view_counts[k]) if view_counts else ""  # 1837
        pending["split_parent"] = dominant                          # 1840
        return True                                                 # 1846
```

**机械后处理**（模型画树 → 代码整理，每步 `_guard` 保护——单步失败不拖垮整批）：
1. 同名节点归并；2. 按路径绑定文件；3. 从未分开的域归并；4. 历史文件机械挂载；5. 主 agent 桶物化顶层节点。
**`split_parent`**：这批轮里出现最多的视图（异步维护可能跨轮完成，届时当前轮早已换人）。

---

# §15 分域辅助（1848–2095）

## 15.1 `_auto_assign_domains`（1848–1888）

```python
    def _auto_assign_domains(self, domains, round_blocks) -> None:  # 1848–1849
        """把文件块按文件归属机械归入对应节点（零 LLM，原地修改 domains）。…"""
        block_file = {b["id"]: b.get("file") for blocks in round_blocks.values() for b in blocks if b.get("kind") == "file" and b.get("file")}  # 1862–1866
        claimed = {b for d in domains if isinstance(d, dict) for b in (d.get("block_ids") or [])}  # 1869–1872
        for bid, f in block_file.items():                           # 1880
            if bid in claimed: continue                             # 1881–1882
            name = views_module._match_domain(str(f), entries)      # 1883
            if target is not None: target.setdefault("block_ids", []).append(bid)  # 1887–1888
```

**文件块按文件归属机械归入对应节点**（零 LLM）。匹配规则与 `views.ownership` 同一套（files 具体清单 +
file_domains 前缀 + history_files 并集）。

## 15.2 `_file_groups` / `_split_file_map`（1891–1947）

```python
    def _file_groups(self) -> dict[str, dict]:                      # 1891
        """文件账本按**归一路径**聚合（零 LLM）。…"""
        ledger = lifecycle_module.FileLedger()                      # 1901
        for rr in self.rounds: ledger.update(rr, blocks=blocks_module.segment_round_by_file(rr))  # 1902–1903
        return groups                                               # 1926

    def _split_file_map(self) -> tuple[dict[str, str], dict[str, str]]:  # 1928
        """**文件编号表**（模型侧编码，2026-09-14 用户思路）。…"""
        return ({f"L{i:02d}": p for i, p in enumerate(live)},       # 1946
                {f"H{i:02d}": p for i, p in enumerate(hist)})       # 1947
```

- `_file_groups`：文件账本按归一路径聚合（同一物理文件的多种写法合并），标出 live/dead/read_only；
- `_split_file_map`：**文件编号表**（`L00`=活性、`H00`=非 LIVE）。

## 15.3 `_resolve_file_refs`（1949–2024）

```python
    @staticmethod
    def _resolve_file_refs(domains, unassigned, live_ids, hist_ids) -> tuple[list[str], list[str]]:  # 1949–1953
        """把产物里的文件编号翻回真路径（原地修改）；返回 (缺陷清单, 归一痕迹)。…"""
        def canon(raw: str) -> str:                                 # 1974
            want = pathmatch_module.norm(raw)                       # 1976
            for p in pool:
                if pathmatch_module.norm(p) == want: return p       # 1979–1981
            tail = "/" + want.lstrip("/")                           # 1982
            hits = [p for p in pool if pathmatch_module.norm(p).endswith(tail)]  # 1983
            if len(hits) == 1: return hits[0]                       # 1984–1985
            return raw                                              # 1986
        def ref(v, where, ids, other, label, wrong_label) -> str:   # 1988
            key = f"{m.group(1).upper()}{int(m.group(2)):02d}"      # 1997
            if key in ids: return ids[key]                          # 1998–1999
            if key in other: defects.append(...); return raw        # 2000–2003
            defects.append(...); return raw                         # 2004–2005
        return defects, normalized                                  # 2024
```

**编号翻回真路径**：`L` 只能进 `file`/`files`，`H` 只能进 `history_files`；编号未知/用错节 → 缺陷。
**路径形态归一**（1960–1966）：唯一化归位（精确命中 → 唯一后缀命中 → 补全；对不上原样保留）。

## 15.4 `_validate_block_refs` / `_round_edited_files` / `_clean_domain_name`（2026–2095）

```python
    @staticmethod
    def _validate_block_refs(domains, unassigned, all_ids) -> list[str]:  # 2026–2029
        """产物引用的块 ID 必须真的在[分块地图]里。…"""
        return defects                                              # 2053

    @staticmethod
    def _round_edited_files(round_: dict) -> list[str]:             # 2056
        """这一轮里被**改过**的文件（写入/编辑/删除）。**只读不算**。…"""
        return out                                                  # 2073

    @staticmethod
    def _clean_domain_name(name: str, entry: dict) -> str:          # 2076
        """名字里带**主 agent 身份**的，按它实际管的文件改个机械名。…"""
        return max(set(tops), key=tops.count)                       # 2095
```

- `_validate_block_refs`：块 ID 必须真的在分块地图里；
- `_round_edited_files`：这一轮被改过的文件（只读不算）；
- `_clean_domain_name`：名字带主 agent 身份的机械改名。

---

# §16 增量落地（2097–2362）

## 16.1 `_land_domains_incremental`（2097–2201）——增量演进

```python
    def _land_domains_incremental(self, domains: list) -> tuple[list[str], list[str], list[str]]:  # 2097
        """**增量落地**分域产物（V4）：名字即身份，只增不重排。…"""
        before = registry_module.ownership_snapshot(self.task.registry)  # 2112
        entries = registry_module.build_entries(domains, "")        # 2113
        by_name = {str(e.get("name")): e for e in (self.task.registry or []) if ...}  # 2114–2118
        for entry in entries:                                       # 2121
            cleaned = self._clean_domain_name(name, entry)          # 2126
            existing = by_name.get(name); how = "名字"               # 2136–2137
            if existing is None:                                    # 2138
                # **名字匹配不上就按文件重叠认身份**（≥50%）
                if best is not None and mine and best_hit / len(mine) >= 0.5:  # 2152
                    existing, how = best, "文件重叠"                 # 2153
            if existing is None:                                    # 2154
                fresh = dict(entry)                                 # 2155
                fresh["id"] = (f"{parent_entry['id']}-{suffix}" if parent_entry is not None
                               else registry_module.next_free_top_id(self.task.registry))  # 2160–2163
                self.task.registry.append(fresh); added.append(fresh["id"])  # 2165–2167
                continue                                            # 2168
            for key in ("name", "description", "goal", "files", "file_domains", "history_files", "file_notes"):  # 2172–2173
                ...
            settle = registry_module.settle_ownership(self.task.registry, [...])  # 2188–2192
        return added, updated, settle                               # 2201
```

**增量落地（V4 核心）**：名字即身份，只增不重排——新节点名字已存在就地更新（保留 id）；没出现过发最小
空闲字母 id；**不退休任何既有条目**；名字匹配不上按文件重叠认身份（≥50%，模型每次跑都会改名）。

## 16.2 `_publish_landing_notes` / `_fill_spawned_agent_duties`（2203–2243）

```python
    def _fill_spawned_agent_duties(self, round_: dict) -> None:     # 2220
        """**就地新建的 agent 没自己补职责时，用它这一轮的段落补上**（机械兜底）。…"""
        for entry in self.task.registry or []:                      # 2230
            if not isinstance(entry, dict) or not entry.get("name_provisional"): continue  # 2231–2232
            if int(entry.get("spawned_at") or 0) > seq: continue     # 2233–2234
            sentence = str((note_module.note_segments(round_) or [{}])[0].get("sentence") or "")  # 2235
            if not sentence: continue                               # 2236–2237
            entry["description"] = sentence[:120]; entry.pop("name_provisional", None)  # 2238–2239
            self.task.record("maintenance", f"自动补职责：{entry.get('id')}…")  # 2240–2243
```

**自动补职责**（就地新建的 agent 忘了调 `update_responsibility` 时）：用它这一轮的段落当职责。

## 16.3 `_maybe_fall_back_to_public`（2245–2304）——回落

```python
    def _maybe_fall_back_to_public(self, round_: dict) -> None:     # 2245
        """子 agent 到水位 ＝ **回落**，不是自己折（V4 §3.8）。…"""
        view = str((round_ or {}).get("active_view") or "")         # 2258
        if not view or view == registry_module.MAIN_AGENT_ID: return  # 2259–2260
        entry = self._registry_entry_for(view)                      # 2261
        if entry is None or int(entry.get("forked_at") or 0) <= 0: return  # 2262–2263
        size = int(entry.get("ctx_cur") or 0)                       # 2264
        if size < self._org_watermark: return                       # 2265–2266
        public = self._registry_entry_for(registry_module.MAIN_AGENT_ID) or {}  # 2267
        if int(public.get("ctx_cur") or 0) >= 0.4 * float(self._org_watermark):  # 2268
            self._advance_fold_line(with_catch_up=True)             # 2270
        try:                                                        # 2281
            snapshot = self._maint_snapshot()                       # 2282
            if snapshot is not None:                                # 2283
                self._over_hint = (str(view), int(size))            # 2285
                if self.async_organization: self._org_queue.put(("v4", [], snapshot)); self._ensure_worker()  # 2286–2288
                else: self._maybe_split_v4()                        # 2290
        except Exception: pass                                      # 2291–2292
        entry["forked_at"] = seq + 1; entry["ctx_cur"] = 0; entry["ctx_peak"] = 0  # 2295–2297
        self.task.record("route", f"回落：{entry.get('id')} 到水位（{size:,}）→ 在 R{seq} 闭合时替换…")  # 2298–2303
        self._persist_rounds()                                      # 2304
```

**子 agent 到水位 = 回落**（不是自己折）：判据 `forked_at > 0` 且 `ctx_cur >= 水位`；公共线 ≥40% 水位先折；
**到水位 = 两件事**（分域判定用替换前体量 + 替换回落）；在轮闭合那一刻生效（`forked_at = seq + 1`）。

## 16.4 `_existing_domain_lines` / `_absorb_ownerless_live_files`（2306–2362）

```python
    def _existing_domain_lines(self) -> list[str]:                  # 2306
        """`[现有域]`：把当前注册表里的域摆给模型，**名字即身份**。…"""
        lines.append(f"「{entry.get('name')}」（内部编号 {entry.get('id')}，管 {len(files)} 个文件）：{shown or '暂无文件'}")  # 2323–2326
        return lines                                                # 2327

    def _absorb_ownerless_live_files(self, registry: list) -> list[str]:  # 2329
        """**无主活性文件自动进公共区**（2026-09-20 用户统一口径）。…"""
        return fresh                                                # 2362
```

- `_existing_domain_lines`：现有域摆给模型（名字在前、id 只当附注）；
- `_absorb_ownerless_live_files`：无主 = 公共 = 待认领——无主活性文件自动进公共区。

---

# §17 同轮共现 / 合并 / 路径绑定 / 活性文件（2364–2787）

## 17.1 `_live_cooccurrence_lines` / `_merge_never_apart_domains`（2364–2506）

```python
    def _live_cooccurrence_lines(self, rounds) -> list[str]:        # 2364
        """**同轮共现**的机械事实：哪些活性文件在同一轮里一起被动过。…"""
        for r in rounds[-12:]:                                      # 2374
            paths = [p for p in self._round_edited_files(r) if p in live]  # 2375
            if len(paths) >= 2: lines.append(f"R{r.get('seq')}：{'、'.join(paths[:8])}")  # 2376–2377
        return lines                                                # 2378

    def _merge_never_apart_domains(self, domains, rounds) -> list[str]:  # 2380
        """**从未分开过的两个顶层域 → 合成一个**（零 LLM 兜底，原地改 domains）。…"""
        tops = [d for d in domains if isinstance(d, dict) and d.get("name")
                and not str(d.get("parent") or "").strip()
                and not d.get("main_agent") and not d.get("runtime_auto")]  # 2395–2398
        existing_names = {str(e.get("name")) for e in (self.task.registry or []) ...}  # 2421–2424
        for i, a in enumerate(tops):                                # 2426
            for j in range(i + 1, len(tops)):                       # 2429
                if (str(a.get("name") or "") in existing_names and str(b.get("name") or "") in existing_names):  # 2436–2437
                    notes.append("同轮从未分开的域**不并**：…都是既有 agent…")  # 2438–2442
                    continue                                        # 2442
                shared = ra & rb; ratio = len(shared) / max(1, min(len(ra), len(rb)))  # 2456–2457
                if len(shared) < 2:                                 # 2458
                    notes.append("…只有 1 轮共现（一个样本不算证据）")   # 2459–2465
                    continue                                        # 2465
                if ra != rb and ratio < 0.6: continue               # 2466–2467
                keep, gone = sorted((a, b), key=lambda n: (-len(n.get("files") or []), -len(str(n.get("description") or ""))))  # 2471–2475
                _drop_domain_by_identity(domains, gone)             # 2499
        return notes                                                # 2506
```

**从未分开的两个顶层域 → 合成一个**。两条护栏：**共现 ≥2 轮**才算证据（一个样本分不出"一条活"与"这轮正好
都碰了"）；**两个都是既有 agent 就不并**（名字即身份，老身份只能由人重划）。

## 17.2 `_merge_same_name_domains`（2508–2564）

```python
    @staticmethod
    def _merge_same_name_domains(domains: list) -> list[str]:       # 2509
        """**同名同父的节点合成一个**（原地改 `domains`，零 LLM）。…"""
        for (parent, name), nodes in groups.items():                # 2527
            if len(nodes) < 2: continue                             # 2528–2529
            keep = nodes[0]                                         # 2530
            for field in ("files", "history_files", "file_domains", "block_ids", "chat_block_ids", "user_block_ids"):  # 2545–2546
                ...
            keep["description"] = max(descriptions, key=len) if descriptions else ""  # 2557
            for node in nodes[1:]: _drop_domain_by_identity(domains, node)  # 2558–2559
        return notes                                                # 2564
```

**同名同父节点合成一个**：路径/文件/块/描述取并集（同名即两个 agent，路由/页面/执行者索引都按名字认人）。

## 17.3 `_bind_files_by_path`（2566–2671）

```python
    def _bind_files_by_path(self, domains: list) -> list[str]:      # 2566
        """把**每个活性文件**按节点声明的 `path`/`paths` 机械归属（最深前缀优先）。…"""
        live = sorted(set(self._live_files()))                      # 2591
        def scopes_of(node: dict) -> list[str]:                     # 2595
            for key in ("path", "paths", "file", "files", "file_domains"):  # 2597
                ...
        node_scopes = {id(node): scopes_of(node) for node in nodes}  # 2618
        for path in live:                                           # 2628
            norm = pathmatch_module.norm(path)                      # 2629
            best = None   # (深度, 节点序, 节点)                       # 2630
            for order, node in enumerate(nodes):                    # 2631
                for scope in node_scopes[id(node)]:                 # 2632
                    if best is None or (depth, -order) > (best[0], -best[1]):  # 2641
                        best = (depth, order, node)                 # 2642
            if best is None: unmatched.append(path); continue       # 2643–2645
            best[2]["files"].append(norm)                           # 2646
        owned = {str(f) for e in (getattr(self.task, "registry", None) or []) ...}  # 2658–2661
        to_public = [p for p in unmatched if p not in owned]        # 2662
        return notes, unmatched                                     # 2671
```

**按路径绑定文件**（2026-09-15 用户口径：分域只需要写结构树和每个 agent 的职责）：节点用 `path`/`paths`
声明范围，代码算归宿（最深前缀优先）；未命中：已有主的仍归原主，没人认领的进公共文件区。

## 17.4 `_auto_claim` / `_live_files` / `_non_live_files`（2673–2787）

```python
    @staticmethod
    def _auto_claim(domains, paths, field, hints=None) -> list[str]:  # 2673–2675
        """**Runtime 机械归位**：把没人认领的文件挂到最近的节点下（原地修改）。…"""
        for path in sorted(paths):                                  # 2733
            cands = [(score(path, d), i) for i, d in enumerate(domains) if ...]  # 2734–2736
            if cands: domains[i].setdefault(field, []).append(path)  # 2737–2741
            else: strays.append(path)                               # 2744
        for top, files in sorted(groups.items()):                   # 2751
            node = {"name": f"{top}（Runtime 自动归类）", "runtime_auto": True, ...}  # 2752–2762
            domains.append(node)                                    # 2763
        return notes                                                # 2765

    def _live_files(self) -> list[str]:                             # 2767
        """**分域单元** = 现有文件（只读与已删的算历史）。"""
        return sorted(k for k, g in self._file_groups().items() if g["state"] == "live")  # 2774–2775

    def _non_live_files(self) -> list[str]:                         # 2777
        """**非 LIVE 文件**（只读过的 + 被删/被取代的）——全部，不看磁盘。"""
        return sorted(k for k, g in self._file_groups().items() if g["state"] != "live")  # 2786–2787
```

- `_auto_claim`：Runtime 机械归位（挂到最近节点；全不沾边 → 新建 Runtime 节点，`runtime_auto=True` 不生成 agent）；
- `_live_files`/`_non_live_files`：活性与非 LIVE 文件清单。

---

# §18 产物提取（2790–2915）

```python
    def _extract_domains(self, content: str, ordered: list):        # 2790
        """从分域分析响应提取产物：优先 submit_domains 调用参数，回退正文 JSON。…"""
        for tc in ordered or []:                                    # 2800
            if tc.get("name") != "submit_domains": continue         # 2801
            try: state = json.loads(raw)                            # 2804–2805
            except json.JSONDecodeError:                            # 2806
                # **截断 → 本次不分域**（2026-09-15 用户拍板）
                salvaged = _salvage_state_json(raw) or {}           # 2813
                state = None                                        # 2814
        if not isinstance(state, dict):                             # 2824
            if salvaged and self.task is not None:                  # 2825
                self.task.record("split_skipped", "分域产物被截断…本次不分域…")  # 2827–2832
            return None                                             # 2836
        if not any(k in state for k in ("domains", "unassigned", "split_assessment", "responsibilities")):  # 2839–2843
            return None                                             # 2843
        domains = _MaintenanceMixin._dedupe_domains(state.get("domains") or [])  # 2844
        merged = _MaintenanceMixin._merge_responsibilities(domains, state)  # 2849
        return (domains, state.get("unassigned") or {}, state.get("split_assessment") or {})  # 2857–2861
```

**从分域分析响应提取产物**：优先 `submit_domains` 参数，回退正文 JSON。**截断 → 本次不分域**
（错误分域不如不分域）；空壳判定（2839–2843：截断到只剩 `{}` 不算"空域合法"，是无产物）。

---

# §19 promote / 视图体量 / 修复 / 解析（2918–3343）

## 19.1 `_promote_org_results`（2918–3073）

```python
    def _promote_org_results(self) -> None:                         # 2918
        """把暂存的整理产物落进正式视图（轮闭合边界 / 新 Round 开启时调用）。…"""
        for r in self.rounds:                                       # 2929
            pending = r.pop("pending_org", None)                    # 2930
            if not pending: continue                                # 2931–2932
            if pending.get("domains"):                              # 2950
                self._note_public_files(pending)                    # 2963
                defects = registry_module.split_defects(pending["domains"], self._live_files(), self._non_live_files())  # 2964–2966
                if defects: r.pop("domains", None); self._split_defects = defects; continue  # 2967–2991
                projected, added, updated, settle_lines = registry_module.project_merge(...)  # 3006–3011
                cross = registry_module.registry_defects(projected) # 3012
                if cross: r.pop("domains", None); self._split_defects = cross; continue  # 3013–3026
                r["domains"] = pending["domains"]                   # 3027
                if not pending.get("registry_landed"):              # 3040
                    registry_module.land(self.task.registry, projected)  # 3041
                    self.task.record("registry：分域产物落实为注册表条目…")  # 3057–3061
                self._record_split_lifecycle(pending["domains"])    # 3062
        applied = self._apply_staged_views()                        # 3071
        if changed or applied: self._persist_rounds()               # 3072–3073
```

**落地暂存产物**：入口校验（F2/F3）→ 落点预演（`project_merge` + `registry_defects` 跨条目互斥）→ 通过才落地。

## 19.2 `_view_assembly_watermarks` / `_record_split_lifecycle` / `_record_close_report`（3076–3199）

```python
    def _view_assembly_watermarks(self, domains, watermark=None) -> dict[str, dict]:  # 3076–3078
        """各视图的**装配口径**体量（另存材料口径）+ 是否到自身水位。…"""
        material = views_module.view_watermarks(self.rounds, ..., domains=domains, ...)  # 3098–3103
        for name, mark in material.items():                         # 3105
            try: msgs = self._fork_baseline(name, self.rounds)      # 3112
            except Exception: msgs = None                           # 3113–3114
            if msgs: item["tokens"] = int(self._estimate_messages(msgs)); item["degraded"] = False  # 3115–3117
            else:
                try: item["tokens"] = int(self._estimate_messages(self._assemble_messages(deliver=False)))  # 3121–3122
                except Exception: pass                              # 3124–3125
        return out                                                  # 3129

    def _record_split_lifecycle(self, domains: list) -> None:       # 3131
        """分域生命周期动作 + 经济判据（机械算式，零 LLM，2026-09-12）。…"""
        try: marks = self._view_assembly_watermarks(domains)        # 3150
        except Exception: self.task.record("maintenance", "视图体量不可用，跳过记账"); return  # 3151–3155
        actions = split_lifecycle_module.plan(domains, self.task.registry, marks, b_before=int(self.last_context_estimate or 0))  # 3156–3159
        changed = split_lifecycle_module.apply_status(self.task.registry, actions)  # 3160
        if changed: self.task.record("maintenance", f"registry：运行时状态更新（{len(changed)} 条）…")  # 3161–3166
        assessed = economics_module.assess_from_watermarks(int(self.last_context_estimate or 0), marks)  # 3167–3169
        for line in economics_module.format_lines(assessed): self.task.record("maintenance", line)  # 3170–3171
        for line in split_lifecycle_module.summary_lines(actions): self.task.record("maintenance", line)  # 3172–3173
```

- `_view_assembly_watermarks`：各视图装配口径体量（V4 下未 fork 者量共享装配、已 fork 者量 fork 基线）；
- `_record_split_lifecycle`：分域生命周期动作 + 经济判据。

## 19.3 `_loads_lenient` / `_repair_messages` / `_parse_state_json`（3223–3343）

```python
    @staticmethod
    def _loads_lenient(raw: str) -> tuple[Optional[dict], str]:     # 3224
        """尽量解析模型给出的 JSON，返回 (状态字典, 生效策略名)。…"""
        for name, text in _json_candidates(raw):                    # 3238
            for strict in (True, False):                            # 3239
                try: state = json.loads(text, strict=strict)        # 3240–3242
                except json.JSONDecodeError: continue               # 3243
                if isinstance(state, dict): return state, name      # 3244–3245
        return None, ""                                             # 3246

    @staticmethod
    def _repair_messages(messages, content, ordered, evidence, tool_name, hint) -> Optional[list]:  # 3258–3262
        """构造"带诊断的重发"输入：把失败原因回给模型，只让它重发修正后的提交。…"""
        return fixed                                                # 3312

    @staticmethod
    def _parse_state_json(text: str) -> Optional[dict]:             # 3329
        """从整理输出里解析 JSON；容忍围栏与前后说明文字。"""
        start, end = raw.find("{"), raw.rfind("}")                  # 3336
        try: state = json.loads(raw[start:end + 1])                 # 3339–3340
        except json.JSONDecodeError: return None                    # 3341
        return state if isinstance(state, dict) else None           # 3343
```

- `_loads_lenient`：尽量解析模型 JSON（最小干预优先 + 严格/宽松两档）；
- `_repair_messages`：带诊断重发输入（重建 assistant(tool_call) + tool 结果；或 user 追问）；
- `_parse_state_json`：从整理输出解析 JSON（容忍围栏与前后说明文字）。
