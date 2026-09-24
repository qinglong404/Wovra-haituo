# `src/wovra/views.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 按行号逐行解释域视图材料层（1380 行），含自定义函数摊开
>
> **行号基准**：2026-09-22 工作区版本（`views.py` 1380 行）。行内行号会随并行改动漂移，
> **以函数名与节号为准**。
>
> **这一文件的角色**：把整理/分域产物机械展开成「每个域一份上下文材料」（纯函数、零 LLM）。
> **V4 下的状态**：`build_views`/`view_for_domain`/`human_report` 这一半（按域重组视图）
> **只被 `wovra views` 命令与体检仪器用**（V4 运行时不再按域重组）；**仍在运行时起作用**的：
> `event_owners`/`round_step_segments`（执行者分段）、`executor_index_lines`（执行者索引）、
> `files_by_domain`（路由文件命中）、`agent_ledger`/`stage_spans`/`stage_index`（账本派生）、
> `ownership`（文件归属）、`view_watermarks`（分域水位）。
>
> 配套：`jiangjie/README.md`（总纲，本篇是 E4）、`jiangjie/registry.md`（已读，归属体系）、
> `jiangjie/agent/maintenance.md`（已读，`_view_assembly_watermarks` 调这里）。

---

## 目录

| 节 | 行号 | 内容 |
|---|---|---|
| §1 | 1–82 | 模块 docstring 与常量 |
| §2 | 85–116 | 代次与折叠（`round_generation`/`view_keep_min`/`is_folded`） |
| §3 | 119–192 | 文件域条目 / 匹配 / 块索引 |
| §4 | 195–309 | 树块归属 / 后代 / `ownership` |
| §5 | 312–408 | 覆盖缺口 / 状态切片 |
| §6 | 411–555 | 块行渲染 / 视图归堆 |
| §7 | 560–674 | 事件执行方 / 步数分段 / 执行者索引 |
| §8 | 677–830 | 名册 / 阶段划分 |
| §9 | 833–924 | 轮账 / 文件地图 |
| §10 | 926–1128 | `agent_ledger` / 文件归属 / 视图水位 |
| §11 | 1131–1258 | `view_for_domain`（按域视图派生） |
| §12 | 1261–1380 | `build_views` / 完整性 / 人视图 |
| §13 | — | 附录：函数索引 |

---

# §1 模块 docstring 与常量（1–82）

## 1.1 docstring（1–57）

```python
"""域视图：把整理/分域产物机械展开成「每个域一份上下文材料」（纯函数，零 LLM）。…"""
```

**这是"装配按域分化"的材料层**（2026-09-12 之前的主链），V4 取消重组后这一半只剩 `wovra views` 在用。
**同一条纪律**（10–15）：语义归模型、体量归机制——域树已由分域判过，把块分给域是机械翻译。

**重组规则**（30–53）：**块作筛子、轮作单位**——该轮命中本视图的块 ≥1 才成段；一块都没命中整轮不出现；
非本视图的块一次都不出现（隔离第一）。**归属是纯集合判断**（文件在不在该域文件集合下，最长前缀优先）。

## 1.2 常量（71–82）

```python
GLOBAL_STATE_FIELDS = ("goal", "current_status", "escalations", "experiments")  # 75
SHARDED_STATE_FIELDS = ("decisions", "known_issues", "open_questions")          # 76
FOLD_KEEP_GENERATIONS = 3                                                       # 82
```

- `GLOBAL_STATE_FIELDS`：全局节（每轮都进每个视图——"我在干什么 / 谁在等我拍板"）；
- `SHARDED_STATE_FIELDS`：分片节（按文件域切片——域 A 的"已完成"对域 B 是纯噪声）；
- `FOLD_KEEP_GENERATIONS`：本视图保留最近 N 批整理的块细节，更早代折叠。

---

# §2 代次与折叠（85–116）

```python
def round_generation(r: dict) -> int:                              # 85
    """轮的整理代次（`done` 才有；未整理返回 0）。…"""
    if str(r.get("org_state") or "") != "done":                    # 92
        return 0                                                    # 93
    try: return int(r.get("org_generation") or 1)                  # 95
    except (TypeError, ValueError): return 1                        # 96–97

def view_keep_min(rounds: Iterable[dict]) -> Optional[int]:         # 100
    """本视图自己的分档基准：低于它的已整理轮折叠；无已整理轮时 None。…"""
    gens = [g for g in (round_generation(r) for r in rounds) if g > 0]  # 105
    if not gens: return None                                        # 106–107
    return max(gens) - (FOLD_KEEP_GENERATIONS - 1)                  # 108

def is_folded(r: dict, keep_min: Optional[int]) -> bool:            # 111
    gen = round_generation(r)                                       # 113
    if gen <= 0 or keep_min is None: return False                   # 114–115
    return gen < keep_min                                           # 116
```

**代次与折叠**：`round_generation` 读轮的整理代次；`view_keep_min` 是**本视图自己**的基准（只喂本视图
命中的轮——"按视图各自计量"）；`is_folded` 判该轮在视图里是否走折叠档。

**关键口径**（100–103 注释）：基准是**本视图自己的代次水位**，不是全局最新代次——否则别的域一整理，
本视图字节就跟着漂、冻结性失效。未整理的轮永不折叠。

---

# §3 文件域条目 / 匹配 / 块索引（119–192）

## 3.1 `_file_domain_entries`（119–156）——域的文件集合

```python
def _file_domain_entries(domains: Iterable[dict]) -> list[tuple[str, str]]:  # 119
    """(文件路径或路径前缀, 域名) 列表，按长度降序（最长匹配优先）。…"""
    out: list[tuple[str, str]] = []                                # 141
    for d in domains or []:                                        # 142
        if not isinstance(d, dict) or not d.get("name"): continue  # 143–144
        name = str(d["name"])                                      # 145
        leaf = [str(d["file"])] if d.get("file") else []   # 叶子节点  # 146
        live = leaf + list(d.get("files") or []) + list(d.get("file_domains") or [])  # 147
        hist = list(d.get("history_files") or [])                  # 148
        for raw in live + hist:                                    # 149
            path = str(raw).strip().rstrip("/")                    # 152
            if path: out.append((path, name))                      # 153–154
    out.sort(key=lambda x: len(x[0]), reverse=True)                # 155
    return out                                                     # 156
```

**域的文件集合**（判据是域的"文件集合"，不是只读 `file_domains`）：
- `files`（具体文件）+ `file_domains`（老前缀）+ `history_files`（历史）；
- **按长度降序**（155）：最长匹配优先——"具体文件"压过"目录前缀"。

**为什么必须三者并集**（122–137）：新产物只给 `files`，历史上只读 `file_domains` 会让新产物一个块都
认领不到；`history_files` 是"某域曾经拥有"的记录——仍是那个域的历史，不属于主 agent。

## 3.2 `_match_domain` / `block_index`（159–192）

```python
def _match_domain(path: str, entries: list[tuple[str, str]]) -> Optional[str]:  # 159
    """文件路径命中的域（最长条目优先）。…"""
    for prefix, name in entries:                                   # 167
        if pathmatch_module.entry_matches(path, prefix):           # 168
            return name                                            # 169
    return None                                                    # 170

def block_index(rounds: Iterable[dict]) -> dict[str, dict]:        # 173
    """全量块的索引：block_id → {seq, block, summary, round_has_summary}。…"""
    index: dict[str, dict] = {}                                    # 180
    for r in rounds or []:                                         # 181
        summaries = r.get("block_summaries") or {}                 # 184
        for b in blocks_module.segment_round_by_file(r):           # 185
            index[str(b["id"])] = {…}                              # 186–191
    return index                                                   # 192
```

- `_match_domain`：文件路径命中的域（走 `pathmatch` 三档鲁棒规则——精确→后缀→唯一同名→前缀）；
- `block_index`：全量块索引（**现场重算 v3**，唯一真相）。

---

# §4 树块归属 / 后代 / `ownership`（195–309）

## 4.1 `_tree_block_owners` / `_descendants_of`（195–247）

```python
def _tree_block_owners(domains: Iterable[dict]) -> dict[str, str]:  # 195
    """树里**显式挂载的块** → 归属视图名（零 LLM）。…"""
    for d in domains or []:                                        # 207
        target = MAIN_AGENT_ID if d.get("main_agent") else str(d["name"])  # 210
        for key in ("block_ids", "chat_block_ids", "user_block_ids"):  # 211
            for b in d.get(key) or []: …                            # 212–215
    return out                                                     # 216

def _descendants_of(domains: Iterable[dict]) -> dict[str, set[str]]:  # 219
    """节点名 → 它的**全部后代**节点名（零 LLM，环/重名安全）。…"""
    kids: dict[str, list[str]] = {}                                # 226
    for d in domains or []:                                        # 227
        parent = str(d.get("parent") or "").strip()                # 230
        kids.setdefault(parent, []).append(str(d["name"]))         # 231
    out: dict[str, set[str]] = {}                                  # 232
    def walk(name: str, acc: set[str], seen: set[str]) -> None:    # 234
        for child in kids.get(name, []):                           # 235
            if child in seen: continue          # 环保护             # 236–237
            seen.add(child); acc.add(child); walk(child, acc, seen)  # 238–240
    for d in domains or []: …                                      # 242–246
    return out                                                     # 247
```

- `_tree_block_owners`：树里显式挂载的块 → 归属视图（模型给关系，代码翻译成归宿）；
- `_descendants_of`：节点名 → 全部后代（**子树聚合**——注册的 agent 是树上某节点，叶子层挂的块要
  折进它的视图，否则谁都看不到）。

## 4.2 `ownership`（250–309）——块归属映射

```python
def ownership(domains, index) -> dict[str, str]:                   # 250–252
    """块 → 域名 的归属映射（机械、确定性；每个块恰有一个归宿）。…"""
    entries = _file_domain_entries(domains)                        # 281
    tree = _tree_block_owners(domains)      # 判据 0                  # 282
    for bid, item in index.items():                                # 284
        if bid in tree: out[bid] = tree[bid]; continue              # 287–291
        if kind == "environment": out[bid] = MAIN_AGENT_ID; continue  # 292–294
        round_view = str((item.get("round") or {}).get("active_view") or "")  # 295
        name = _match_domain(path, entries) if path else None       # 297
        if name: out[bid] = name; continue                          # 298–300
        if kind == "file": out[bid] = round_view or MAIN_AGENT_ID; continue  # 301–304
        if kind == "fallback": out[bid] = round_view or MAIN_AGENT_ID; continue  # 305–307
        out[bid] = MAIN_AGENT_ID                                   # 308
    return out                                                     # 309
```

**块 → 域的归属映射**（判据按序，每个块恰有一个归宿）：

| 判据 | 块 | 归属 |
|---|---|---|
| 0 | 树里显式挂载的块 | 树说的那个节点（2026-09-14） |
| 1 | 环境块 | 主 agent（环境准备不是任何域的活） |
| 2 | 文件块（文件在域集合里） | 该域（最长匹配优先） |
| 2' | 文件块匹配不到 | **跟本轮 `active_view` 走**（轮的归属早就定了） |
| 3 | 保底块（纯聊天/结论） | 跟本轮 `active_view` 走 |
| 4 | 其余（用户块等） | 主 agent |

**注意 301–304**（2026-09-13 用户口径）：文件块匹配不到时**跟本轮归属走**——原先一律丢主 agent，
于是实测 32 块文件史全堆在主 agent 桶里。

---

# §5 覆盖缺口 / 状态切片（312–408）

## 5.1 `coverage_gap`（312–364）——覆盖缺口事实

```python
def coverage_gap(domains, rounds=None, index=None, owners=None) -> dict:  # 312–317
    """分域的**覆盖缺口**事实（零 LLM）——喂回分域分析的硬数据。…"""
    uncovered: list[str] = []                                      # 335
    for bid, item in index.items():                                # 336
        if kind != "file": continue                                # 337–339
        if not path or _match_domain(path, entries): continue      # 341–342
        if owners.get(bid) != MAIN_AGENT_ID: continue  # 已被接管    # 343–344
        if path not in uncovered: uncovered.append(path)           # 345–346
    by_round: dict[int, set[str]] = {}                             # 347
    for bid, owner in owners.items():                              # 348
        if owner == MAIN_AGENT_ID: continue                        # 349–350
        by_round.setdefault(seq, set()).add(str(owner))            # 354–358
    return {"uncovered": sorted(uncovered), "overlapped_rounds": …, "round_domain_counts": …}  # 360–364
```

**覆盖缺口事实**（喂回分域分析）：`uncovered`（有文件却不落在任何域下）+ `overlapped_rounds`（被 ≥2 个
非主 agent 域命中的轮——父子重叠/多域共命）。

## 5.2 `slice_state`（367–408）——按文件域切片账本

```python
def slice_state(state, file_domains, *, exclude=False) -> dict[str, list[str]]:  # 367–369
    """按文件域切片状态账本（机械匹配，零 LLM）。…"""
    paths = [str(f).strip().strip("/") for f in (file_domains or []) if str(f).strip()]  # 385
    needles = set()                                                # 386
    for p in paths:
        needles.add(p); needles.add(p.rsplit("/", 1)[-1])  # 文件名形态  # 388–389
    for field in GLOBAL_STATE_FIELDS:                              # 391
        out[field] = [str(value)] if isinstance(value, str) else list(value)  # 399
    for field in SHARDED_STATE_FIELDS:                             # 400
        kept = [str(x) for x in items if any(n and n in str(x) for n in needles) != exclude]  # 402–405
    return out                                                     # 408
```

**按文件域切片账本**：全局节原样保留（"我在干什么 / 谁在等我拍板"）；分片节只留**提到本域文件**的条目
（按路径/文件名机械命中）。`exclude=True`：主 agent 视图用（拿不属于任何域的补集）。

---

# §6 块行渲染 / 视图归堆（411–555）

## 6.1 `_terse_block` / `_round_lines` / `_file_lines_and_count`（411–487）

```python
def _terse_block(line_prefix, bid, item, ledger) -> str:           # 411
    """一个块的一行重建（有整理描述用描述，没有则用机械 digest）。…"""
    body = item["summary"] or blocks_module.block_digest(item["round"], b)  # 425
    return f"{line_prefix}{bid}（R{item['seq']}｜{target}{state}）: {body}"  # 426

def _round_lines(r: dict) -> list[str]:                            # 429
    """轮头（轮号 + 用户原文 / 意图 / 关键约束）。…"""
    return lines                                                   # 441

def _file_lines_and_count(pairs, ledger) -> list[str]:             # 444
    """折叠档的块行：文件名清单 + 块 ID + 「N 块已折叠」。…"""
    return lines                                                   # 479
```

- `_terse_block`：块一行重建（描述优先，digest 兜底）；
- `_round_lines`：轮头（👤/🎯/📌）；
- `_file_lines_and_count`：折叠档（文件名清单 + 块 ID 保留——`expand_history` 的锚，体量极小）。

## 6.2 `view_blocks_by_round`（490–555）——视图命中轮归堆

```python
def view_blocks_by_round(rounds, domains, view_name, index=None, owners=None) -> dict[int, dict]:  # 490–496
    """某视图的「命中轮」归堆（供装配用）。…"""
    main = str(view_name) == MAIN_AGENT_ID                         # 512
    subs = set() if main else _descendants_of(domains).get(str(view_name), set())  # 515
    for bid, owner in owners.items():                              # 517
        if main:
            if owner != MAIN_AGENT_ID: continue                    # 521–523
        elif owner != view_name and owner not in subs: continue    # 524–525
        if kind == "user": continue      # 用户块走第二遍            # 528–529
        rec = out.setdefault(seq, {"round": item["round"], "own_ids": [], "user_ids": []})  # 534–536
        rec["own_ids"].append(str(bid))                            # 538
    for bid, item in index.items():       # 第二遍：用户块随命中轮进  # 542
        if kind != "user": continue                                # 543–544
        rec = out.get(seq)                                         # 549
        if rec is not None: rec["user_ids"].append(str(bid))       # 550–551
    return out                                                     # 555
```

**视图命中轮归堆**（供装配用；与 `view_for_domain` 同一套筛法）：返回 `{seq: {round, own_ids, user_ids}}`，
只含命中轮。**主 agent 也走这一套**（它的桶 = 补集）。**祖先视图 = 子树材料**（515：叶子层挂的块折进祖先）。

---

# §7 事件执行方 / 步数分段 / 执行者索引（560–674）

## 7.1 `event_owners`（568–598）——逐事件执行方

```python
def event_owners(r: dict, lookup=None) -> list[str]:               # 568
    """轮内**逐事件的执行方**（与 `round_step_segments` 同一套判据）。…"""
    cur = str(lookup.get(str(r.get("route_explicit") or "").strip()) or MAIN_AGENT_ID)  # 577
    out: list[str] = []                                            # 578
    for event in r.get("events") or []:                            # 579
        out.append(cur)                                            # 580
        if _tool_call_names(message) != ["route_to"]: continue     # 586
        for call in message.get("tool_calls") or []:               # 588
            target = str((json.loads(arguments) or {}).get("agent") or "")  # 591
            if target: cur = str(lookup.get(target) or target)     # 597
    return out                                                     # 598
```

**轮内逐事件的执行方**：换手点在 `route_to` 的**工具调用事件之后**（调用者执行了那次调用）。
**查表认名字与 ID 两种写法**；查不到就照原名认账。

## 7.2 `round_step_segments`（601–630）——步数分段

```python
def round_step_segments(r: dict, lookup=None) -> list[tuple[str, int]]:  # 601–602
    """一轮里「谁执行了几步」的分段（走事件流，零 LLM）。…"""
    owners = event_owners(r, lookup)                               # 618
    for owner, event in zip(owners, r.get("events") or []):        # 620
        if role != "assistant": continue                           # 624–625
        if segs and segs[-1][0] == owner: segs[-1] = (owner, segs[-1][1] + 1)  # 626–627
        else: segs.append((owner, 1))                              # 628–629
    return segs                                                    # 630
```

**谁执行了几步**：**步 = 一条 assistant 事件**（与 `steps_used` 同一件东西）；转交点 = `route_to` 工具调用
事件（调用者执行了它，从下一条归接手方）。**归的是执行步；轮的归属是另一件事**（按落点 `active_view`）。

## 7.3 `executor_index_lines`（633–674）

```python
def executor_index_lines(rounds=None, *, limit_rounds=40, limit_files=6, limit_seqs=6) -> list[str]:  # 633–639
    """`[执行者索引]`（**事实态**）：谁实际碰过哪些文件、在哪些轮。…"""
    per: dict = {}                                                 # 648
    for r in list(rounds or [])[-limit_rounds:]:                   # 649
        owners = event_owners(r)                                   # 653
        for block in blocks_module.segment_round_by_file(r):       # 655
            who = owners[start] if 0 <= start < len(owners) else fallback  # 659
            mark = "改" if ops & {"write", "edit", "delete"} else "读"  # 661
    return lines                                                   # 674
```

**执行者索引**（事实态，与职责表声明态互补）：谁实际碰过哪些文件、在哪些轮。**不采信模型的说法**——
执行者取事件流分段，文件取分块。`改` = 有写入/编辑/删除；只读过标 `读`。

---

# §8 名册 / 阶段划分（677–830）

## 8.1 `_ledger_roster`（677–719）——agent 名册

```python
def _ledger_roster(domains, registry) -> tuple[list[dict], dict[str, str]]:  # 677–679
    """agent 名册 + 「视图串 → 名册名」查表（名字与 ID 两种写法都认）。…"""
    main_display = MAIN_AGENT_ID                                   # 688
    for e in registry or []:                                       # 689
        if str(e.get("id") or "") == MAIN_AGENT_ID:                # 690
            main_display = str(e.get("name") or main_display)      # 691
    roster.append({"id": MAIN_AGENT_ID, "name": MAIN_AGENT_ID, "view": MAIN_AGENT_ID, "display": main_display})  # 692–695
    ...
    return roster, lookup                                          # 719
```

**agent 名册 + 查表**：主 agent 的名册名恒为哨兵 ID `Main`（机器键要稳定）；显示名另放 `display`。

## 8.2 `stage_plan` / `stage_index` / `stage_spans`（729–830）——阶段划分

```python
def stage_plan(rounds=None) -> dict:                               # 729
    """阶段划分的两个机械信号。…"""
    return {"boundaries": sorted(gens), "carriers": sorted(carriers)}  # 752

def stage_index(r, plan) -> int:                                   # 755–757
    """该轮属于哪个阶段：0 = **分域前**，i≥1 = 第 i 次分域生效之后。…"""
    if seq and seq in carriers: return carriers.index(seq)         # 774–775
    g = _round_generation_of(r)                                    # 776
    if g > 0: return sum(1 for b in boundaries if b < g)           # 778
    return len(boundaries) if boundaries else (1 if carriers else 0)  # 779

def stage_spans(rounds=None, domains=None) -> list[dict]:          # 782–784
    """按**阶段**给轮分组（用户口径：显示按阶段分）。…"""
    return out                                                     # 830
```

**阶段划分**（前端"按阶段显示"的判据）：
- **阶段 0「分域前」**：第一次分域生效之前——整段记一个数、**不归任何 agent**；
- **阶段 i≥1「第 i 次分域后」**：按落点归 agent。

**恒等式**：Σ各阶段轮数 = 总轮数。

---

# §9 轮账 / 文件地图（833–924）

## 9.1 `round_account`（833–865）

```python
def round_account(rounds=None, domains=None, registry=None) -> dict:  # 833–837
    """会话级轮账：总轮数 = 最大 R 号 = 各阶段轮数之和（按阶段分组）。…"""
    return {"total": total, "stages": stages, "presplit": …, "attributed": live, "balanced": counted == total}  # 856–865
```

**会话级轮账**：总轮数 = 最大 R 号 = 各阶段轮数之和。**只记新轮**——被压缩掉的旧轮不进 per-agent 活账。

## 9.2 `_file_line` / `file_map_lines`（868–923）——文件地图

```python
def file_map_lines(rounds=None, registry=None) -> tuple[list[str], str]:  # 879–881
    """**文件地图**：每个文件一句话 + 签名（零 LLM）。…"""
    desc: dict[str, str] = {}                                      # 894
    for e in registry or []:                                       # 895
        desc.update({str(k): str(v) for k, v in (e.get("file_notes") or {}).items()})  # 897
    for r in rounds or []:                                         # 899
        for b in blocks_module.segment_round_by_file(r):           # 903
            if file not in desc: desc[file] = …                    # 906–908
    sig = hashlib.sha1("\n".join(lines).encode()).hexdigest()[:12]  # 922
    return lines, sig                                              # 923
```

**文件地图**（2026-09-12 用户口径"变了才注入"）：每个文件一句话 + 签名。描述优先取 agent 写下的
`file_notes`，没有退回块摘要，一律截 30 字。

---

# §10 `agent_ledger` / 文件归属 / 视图水位（926–1128）

## 10.1 `agent_ledger`（926–1048）——每 agent 名下活轮

```python
def agent_ledger(rounds=None, domains=None, registry=None) -> dict[str, dict]:  # 926–930
    """每个 agent 名下的**分域后活轮**（按落点）+ 步（按执行者）——派生，不落盘。…"""
    for r in rounds:                                               # 988
        segs = round_step_segments(r, lookup)                      # 993
        for name, count in segs:                                   # 996
            rec_for(name)["steps"] += count                        # 997
        if stage_index(r, plan) == 0: continue                     # 1004–1005
        landing = str(r.get("active_view") or "").strip()          # 1006
        if not landing: unassigned.append(seq); continue           # 1007–1009
        rec_for(str(lookup.get(landing) or landing))["seqs"].append(seq)  # 1010
    for entry in roster:                                           # 1029
        rec["ctx_cur"] = cur; rec["ctx_peak"] = …; rec["share"] = (cur / window) if window else 0.0  # 1034–1037
        out[entry["name"]] = rec                                   # 1038
        out[str(entry["id"])] = rec       # 双键（名字 + id）        # 1040
    return out                                                     # 1048
```

**每个 agent 名下的分域后活轮 + 步**（派生，不落盘）。口径：
- **轮**：R 号会话级唯一；分域前整段记不归 agent；分域后按落点（`active_view`）归；
- **步**：按执行者（一轮可多家）；该轮的步不因后来被压缩而改（谁花的手是事实）；
- `ctx_cur`/`ctx_peak`/`window` 是**观测**不是投影，从注册表条目读。

## 10.2 `files_by_domain`（1051–1077）

```python
def files_by_domain(rounds, domains, index=None, owners=None) -> dict[str, list[str]]:  # 1051–1056
    """域名 → 该域名下**真实出现过**的文件（机械统计，零 LLM）。…"""
    return out                                                     # 1077
```

**域名 → 真实出现过的文件**（路由的文件命中判据）：职责表的 `file_domains` 常写目录，用户提问常只提文件名
——把材料里真实归属过该域的文件收进来，路由才不至于只有写全路径时才命中。

## 10.3 `view_watermarks`（1080–1128）——视图材料水位

```python
def view_watermarks(rounds, state=None, domains=None, registry=None, watermark=None) -> dict[str, dict]:  # 1080–1086
    """每个视图自身的材料体量与「是否到自己的水位」（逐层分域的机械判据）。…"""
    built = build_views(rounds, state, domains=domains, registry=registry)  # 1112
    out[str(name)] = {"tokens": tokens_, "blocks": …, "rounds": …, "over": (watermark is not None and tokens_ >= int(watermark))}  # 1117–1127
    return out                                                     # 1128
```

**视图材料水位**：每个视图自身的材料体量与是否到自身水位。**口径提醒**（1097–1110）：本函数的 `tokens`
是**材料口径**（一行式重建），与装配口径差 17.7×——凡与经济判据/水位比较必须用装配口径
（`Agent._view_assembly_watermarks` 覆写）。

---

# §11 `view_for_domain`（1131–1258）——按域视图派生

```python
def view_for_domain(name, domains, index, owners, state, *, id_of=None, ledger=None) -> dict:  # 1131–1140
    """派生一个域的视图（纯数据，不装配）。…"""
    card: list[str] = [f"[职责域] {name}（{path_id}）"]              # 1156
    if node: …                                                      # 1157–1169
    subs = _descendants_of(domains).get(str(name), set())           # 1175
    per_seq: dict[int, dict] = {}                                   # 1176
    for bid, owner in owners.items():                              # 1177
        rec = per_seq.setdefault(seq, {"round": item["round"], "hit": [], "users": []})  # 1185
        if kind == "user": rec["users"].append((str(bid), item))   # 1187–1188
        elif owner == name or owner in subs: rec["hit"].append(...)  # 1189–1190
    keep_min = view_keep_min(...)                                   # 1197
    for seq in sorted(per_seq):                                    # 1198
        if not rec["hit"]: continue   # 非本视图的轮：整轮不出现      # 1200–1201
        lines = _round_lines(rec["round"])                         # 1203
        for bid, item in sorted(rec["users"], ...): …               # 1205–1206
        if is_folded(rec["round"], keep_min): …折叠                 # 1207–1209
        else: for bid, item in sorted(rec["hit"], ...): …           # 1211–1212
        history.extend(lines)                                       # 1221
    if state is None: sharded = {}                                 # 1226–1227
    elif node is None: sharded = slice_state(state, [p for p, _n in entries], exclude=True)  # 1229
    else: sharded = slice_state(state, node.get("file_domains") or [])  # 1231
    return {"name", "path_id", "card", "history", "own_ids", "sharded", "counts", "est_tokens", "text"}  # 1248–1258
```

**派生一个域的视图**（纯数据，不装配）——V4 下只被 `wovra views` 命令用：
- 逐轮筛（该轮有本视图块才成段，一块都没命中整轮不出现）；
- 用户块不折叠（与轮头用户原文同规则），只折本域块描述；
- 账本分片（子域按自己的 file_domains，主 agent 拿补集）。

---

# §12 `build_views` / 完整性 / 人视图（1261–1380）

## 12.1 `build_views`（1261–1310）

```python
def build_views(rounds, state, domains=None, registry=None, ledger=None) -> dict:  # 1261–1267
    """派生**全部**域视图 + 完整性对账（纯函数）。…"""
    domains = list(domains) if domains is not None else latest_domains(rounds)  # 1275
    index = block_index(rounds)                                    # 1276
    owners = ownership(domains, index)                             # 1277
    views = {nm: view_for_domain(nm, domains, index, owners, state, id_of=id_of, ledger=ledger) for nm in names}  # 1295–1300
    return {"views", "index", "owners", "domains", "completeness", "ledger", "account"}  # 1301–1310
```

**派生全部域视图 + 完整性对账**。主 agent 视图恒定存在（独立思想与未归属块的归宿——"不丢块"兜底）。

## 12.2 `verify_completeness` / `human_report`（1313–1380）

```python
def verify_completeness(index, owners, views) -> dict:             # 1313–1315
    """块归属完整性对账：每个块**至少**落进一个视图。…"""
    return {"total", "owned", "missing", "dropped_from_views", "ok"}  # 1327–1333

def human_report(built, registry=None) -> list[str]:               # 1336–1337
    """域视图的人视图摘要（零 LLM；`wovra report` / `wovra maint` 共用）。…"""
    return lines                                                   # 1369
```

- `verify_completeness`：每个块至少落进一个视图（"彻底消失"是红色）；
- `human_report`：域视图人视图摘要（`wovra report`/`wovra maint` 共用）——一律按总轮（R 号）显示。

---

# §13 【附录 A】函数索引

| 函数 | 定义处 | 摊开节 | 一句话 |
|---|---|---|---|
| `round_generation` | 85 | §2 | 轮的整理代次 |
| `view_keep_min` | 100 | §2 | 本视图分档基准 |
| `is_folded` | 111 | §2 | 是否折叠档 |
| `_file_domain_entries` | 119 | §3.1 | 域的文件集合（三者并集） |
| `_match_domain` | 159 | §3.2 | 路径命中域 |
| `block_index` | 173 | §3.2 | 全量块索引 |
| `_tree_block_owners` | 195 | §4.1 | 树挂载块归属 |
| `_descendants_of` | 219 | §4.1 | 节点后代（子树聚合） |
| `ownership` | 250 | §4.2 | **块归属映射** |
| `coverage_gap` | 312 | §5.1 | 覆盖缺口事实 |
| `slice_state` | 367 | §5.2 | 按文件域切账本 |
| `_terse_block` | 411 | §6.1 | 块一行重建 |
| `_round_lines` | 429 | §6.1 | 轮头 |
| `_file_lines_and_count` | 444 | §6.1 | 折叠档块行 |
| `view_blocks_by_round` | 490 | §6.2 | 视图命中轮归堆 |
| `_tool_call_names` | 560 | §7.1 | 工具调用名 |
| `event_owners` | 568 | §7.1 | **逐事件执行方** |
| `round_step_segments` | 601 | §7.2 | **步数分段** |
| `executor_index_lines` | 633 | §7.3 | **执行者索引** |
| `_ledger_roster` | 677 | §8.1 | agent 名册 |
| `stage_plan` | 729 | §8.2 | 阶段信号 |
| `stage_index` | 755 | §8.2 | 轮属阶段 |
| `stage_spans` | 782 | §8.2 | 按阶段分组 |
| `round_account` | 833 | §9.1 | 会话轮账 |
| `_file_line` | 868 | §9.2 | 文件地图一行 |
| `file_map_lines` | 879 | §9.2 | 文件地图 |
| `agent_ledger` | 926 | §10.1 | **每 agent 活轮账** |
| `files_by_domain` | 1051 | §10.2 | 域内真实文件 |
| `view_watermarks` | 1080 | §10.3 | 视图材料水位 |
| `view_for_domain` | 1131 | §11 | 按域视图派生 |
| `build_views` | 1261 | §12.1 | 全部域视图 |
| `verify_completeness` | 1313 | §12.2 | 完整性对账 |
| `human_report` | 1336 | §12.2 | 人视图摘要 |
