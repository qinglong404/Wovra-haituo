# `src/wovra/agent/ledger.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 按行号逐行解释 Agent 工具方法（710 行），含自定义函数摊开
>
> **行号基准**：2026-09-22 工作区版本（`ledger.py` 710 行）。行内行号会随并行改动漂移，
> **以函数名与节号为准**。
>
> **这一文件的角色**：Agent 的**工具方法层**（`_LedgerMixin`）——todo（阶段/工作项计划账本）、
> notify/consult（跨 agent 通信）、route_to（回合内转交）、`update_responsibility`（改自己职责）、
> `join_with`（会合）、`submit_round_notes`/`submit_domains`（维护管线的**提交守卫**）。
> **这些方法由 core.py 注册进工具表，模型通过工具调用触发**。
>
> 配套：`jiangjie/README.md`（总纲，本篇是 C2）、`jiangjie/agent/core.md`（已读，注册与调用）。

---

## 目录

| 节 | 行号 | 内容 |
|---|---|---|
| §1 | 1–22 | import 与动作别名 |
| §2 | 25–46 | 提交守卫（submit_round_notes / submit_domains） |
| §3 | 48–300 | `todo`（阶段/工作项计划账本，核心） |
| §4 | 302–360 | 阶段锚点（`_stage_anchor`/`_backfill_stage_anchors`/`_block_id_of_event`） |
| §5 | 362–384 | 注册表查找 / `list_agents` |
| §6 | 385–505 | `route_to` / `_spawn_agent`（转交与就地新建） |
| §7 | 507–581 | `update_responsibility`（改自己职责） |
| §8 | 583–710 | 会合 / 单向 / 双向通信 |
| §9 | — | 附录：函数索引 |

---

# §1 import 与动作别名（1–22）

```python
"""Agent 账本类工具：todo（阶段/工作项）、notify/consult（跨 agent 通信）、
route_to（回合内转交）、submit_round_notes / submit_domains
（维护管线的提交守卫）。
"""                                                            # 1–4
from datetime import datetime                                    # 5
from typing import Optional                                      # 6
from .. import registry as registry_module                       # 8
from ..registry import MAIN_AGENT_ID                             # 9
from .support import MODE_MANAGED, max_route_hops                # 10

_ACTION_ALIASES = {                                              # 15
    "start_milestone": "start_stage",                            # 16
    "add_step": "add_item",                                      # 17
    "check_step": "check_item",                                  # 18
    "drop_step": "drop_item",                                    # 19
    "verify_milestone": "verify_stage",                          # 20
    "drop_milestone": "drop_stage",                              # 21
}                                                                # 22
```

**动作名 v2**（12–14 注释）：大步→**阶段**、小步→**工作项**，让"步"专指执行步数。旧名保留为**别名**
（在飞会话/旧提示词回显时仍能执行），schema 只广告新名。

---

# §2 提交守卫（25–46）

```python
class _LedgerMixin:                                              # 25
    def submit_round_notes(self, **_: object) -> str:            # 26
        """[守卫] 每轮一段话的提交工具；方法体只在工作对话误调用时跑到。"""
        return (
            "submit_round_notes 仅由水位处的结算调用消费（结算阶段捕获其调用参数，"
            "不经过工具执行）。当前处于工作对话，本次调用被忽略，无副作用。"
        )                                                        # 28–31

    def submit_domains(self, domains=None, unassigned=None, split_assessment=None) -> str:  # 33–37
        """[守卫] 分域分析的提交工具。

        整理阶段（_split_rounds）捕获其 tool_call 参数直接解析，不经
        工具执行；工作对话误调用只返回说明文本，无副作用。
        """
        return (
            "submit_domains 仅由后台分域分析消费（分析阶段捕获其调用参数，"
            "不经过工具执行）。当前处于工作对话，本次调用被忽略，无副作用。"
        )                                                        # 43–46
```

**两个提交守卫**——**常驻注册（tools 数组恒定）但方法体只在工作对话误调用时跑到**：
- `submit_round_notes`：每轮一段话的提交工具；
- `submit_domains`：分域分析的提交工具。

**为什么方法体是"守卫"**：维护管线**捕获其 tool_call 参数直接解析，不经工具执行**。工作对话误调用
只返回说明文本，无副作用。

---

# §3 `todo`（48–300）——阶段/工作项计划账本（核心）

## 3.1 `_show_plan`（48–70）——计划渲染

```python
    @staticmethod
    def _show_plan(todo: dict, owner: str, *, mine: bool) -> str:  # 48
        """渲染一份计划（自己/别人的共用；别人的标题写明归属，只读）。"""
        todo = todo or {}                                        # 51
        milestone = todo.get("milestone")                        # 52
        steps = todo.get("steps") or []                          # 53
        head = f"本域计划（{owner}）：" if mine else f"「{owner}」的计划（只读，别改它）："  # 54
        if not milestone:                                        # 55
            hist = todo.get("history") or []                     # 56
            return head + "无进行中的阶段。" + (f"\n已验收 {len(hist)} 个阶段。" if hist else "")  # 57
        lines = [head, f"当前阶段 {milestone.get('id') or ''}：{milestone['goal']}…"]  # 58–62
        if steps:                                                # 64
            lines.append("工作项：…" )                             # 65–67
        return "\n".join(lines)                                  # 70
```

**计划渲染**（自己/别人共用）：别人的标题写明归属（"「X」的计划（只读，别改它）"）。

## 3.2 `todo` 主体（72–300）——动作分发

```python
    def todo(self, action, goal="", acceptance=None, text="", evidence="", reason="", agent="") -> str:  # 72–81
        """阶段 / 工作项计划账本（深度恒 1 的滚动计划）——**每本计划属于一个 agent**。

        动作（start_stage/add_item/check_item/drop_item/defer_check/verify_stage/drop_stage）
        只动**自己**那本；`show` 可用 `agent=名字` 读**别人**的计划（只读）。…
        """
        if self.task is None:                                    # 117
            return "todo：当前无任务绑定。"                        # 118
        action = _ACTION_ALIASES.get(str(action or ""), str(action or ""))  # 119
        me = str(self._active_view() or registry_module.MAIN_AGENT_ID)  # 123
        if action == "show" and str(agent or "").strip():        # 124
            other = str(agent).strip()                           # 125
            if other != me:                                      # 126
                return self._show_plan(self.task.plan_read(other), other, mine=False)  # 127
        todo = self.task.plan_of(me)                             # 128
        milestone = todo.get("milestone")                        # 129
        steps = todo.get("steps") or []                          # 130
        deferred = milestone.get("deferred") or [] if milestone else []  # 131

        if action == "start_stage":                              # 133
            if milestone:                                        # 134
                return ("已有进行中的阶段：…先 verify_stage 或 drop_stage，再开新阶段")  # 135–138
            if not goal.strip() or not (acceptance or []):       # 139
                return "start_stage 需要 goal 与 acceptance（验收标准必填——入口是证据不是自述）"  # 140
            if len(acceptance) > 3:                              # 141
                return ("acceptance 共 N 条，超过 3 条硬上限（1-3 条）…")  # 142–146
            todo["milestone_seq"] = int(todo.get("milestone_seq") or 0) + 1  # 147
            todo["milestone"] = {"id": f"M{todo['milestone_seq']}", "goal": …, "acceptance": …, "planned": False}  # 148–163
            todo["steps"] = []                                   # 164
        elif action == "add_item":                               # 165
            if not milestone: return "无进行中的阶段——先 start_stage。"  # 166–167
            if not text.strip(): return "add_item 需要 text。"    # 168–169
            steps.append({"text": text.strip(), "done": False})  # 170
            todo["steps"] = steps                                # 171
            todo["milestone"]["planned"] = True                  # 172
        elif action in ("check_item", "drop_item"):              # 173
            hit = next((s for s in steps if s["text"] == text.strip()), None)  # 176
            if hit is None: return f"未找到工作项：…"              # 177–181
            if action == "check_item": hit["done"] = True        # 182–183
            else: steps.remove(hit)                              # 185
            todo["steps"] = steps                                # 186
        elif action == "defer_check":                            # 187
            deferred.append(text.strip())                        # 192
            todo["milestone"]["deferred"] = deferred             # 193
        elif action == "verify_stage":                           # 199
            if not evidence.strip(): return "verify_stage 需要 evidence…禁止自述完成。"  # 202–206
            if not milestone.get("planned"):                     # 212
                return ("verify 被拒：本阶段还没有拆过工作项。…")    # 213–219
            undone = [s["text"] for s in steps if not s["done"]]  # 220
            if undone: return f"verify 被拒：还有 {len(undone)} 条未完成工作项：…"  # 221–227
            entry = f"[阶段] {milestone['goal']}（验收：{evidence.strip()}）"  # 228
            self.task.apply_state_patch({"completed": [entry]})  # 229
            if deferred:                                        # 230
                self.task.apply_state_patch({"experiments": [f"[待人工验收] {t}" for t in deferred]})  # 233–235
            anchor = self._stage_anchor(stage_id, milestone["goal"], evidence.strip())  # 237
            todo.setdefault("history", []).append({…})           # 238–245
            todo["milestone"] = None                             # 250
            todo["steps"] = []                                   # 251
            if self.current_round is not None:                   # 258
                self.current_round.setdefault("checkpoints", []).append(dict(anchor))  # 259
            return f"阶段 {stage_id} 已验收：…检查点记在 {anchor['round']} 轮内…"  # 260–267
        elif action == "drop_stage":                             # 268
            if not reason.strip(): return "drop_stage 需要 reason（作废原因…）"  # 271–272
            todo.setdefault("history", []).append({…})           # 273–279
            if deferred:                                        # 280
                self.task.apply_state_patch({"experiments": [f"[待人工验收·阶段作废遗留] {t}" for t in deferred]})  # 280–283
            todo["milestone"] = None                             # 284
            todo["steps"] = []                                   # 285
        elif action == "show":                                   # 286
            return self._show_plan(todo, me, mine=True)          # 287
        else:                                                    # 288
            return f"未知动作: {action}"                          # 289
        self.task.set_plan(me, todo)                             # 291
        self.task.save()                                         # 292
        cur = todo.get("milestone")                              # 293
        if cur:                                                  # 294
            done_n = sum(1 for s in todo.get("steps") or [] if s["done"])  # 295
            return f"OK：{action}（{cur.get('id') or ''} {cur['goal']}｜工作项 {done_n}/{len(todo['steps'])}）"  # 296–299
        return f"OK：{action}"                                    # 300
```

**这是阶段/工作项计划账本的核心**。**八个动作**：

| 动作 | 做什么 | 关键守卫 |
|---|---|---|
| `start_stage` | 开阶段（M{n}） | goal + acceptance 必填；acceptance ≤3 条 |
| `add_item` | 拆工作项 | 需要 text；置 `planned=True`（结构闸门判据） |
| `check_item` | 完成工作项 | 按 text 找 |
| `drop_item` | 删工作项 | 按 text 找 |
| `defer_check` | 挂起人工验收（非阻塞） | 阶段收尾一次性呈交 |
| `verify_stage` | 验收阶段 | **结构闸门**：没拆过工作项拒；有未完成拒 |
| `drop_stage` | 作废阶段 | 需要 reason（计划可证伪，留死亡原因） |
| `show` | 看计划 | `agent=` 读别人的（只读） |

**几个关键口径**：
- **计划按 agent 分**（120–122）：动作改的永远是**自己**那本；别人的只能 `show` 只看不改。
- **词表**（88–98）：轮（用户输入单位）→ 块（文件边界单位）→ 检查点；阶段（计划单位 M1/M2…）→
  工作项；步（执行计数，只进运行账）。
- **验收不切轮**（106–110）：阶段验收是**轮内检查点**，不是轮边界——"轮 = 一次用户输入 → 最终回答"
  永不为运行时事件分割。
- **结构闸门**（207–219）：判据用 `planned`（拆过工作项这件事）而非 `steps` 非空——后者在全部完成/
  作废后为空，会误伤正常验收。E/F 组实测 8 个阶段 0 次拆解：不加门模型会跳过拆解直接闷头做。
- **人工验收两型**（112–115）：阻塞型 = 停轮等反馈；非阻塞型 = defer_check 挂起继续干。
- **作废不搁置**（280–283）：drop_stage 作废时挂起项转 `experiments`（`[待人工验收·阶段作废遗留]`），不搁置。

---

# §4 阶段锚点（302–360）

## 4.1 `_stage_anchor`（302–321）

```python
    def _stage_anchor(self, stage_id: str, goal: str, evidence: str) -> dict:  # 302
        """阶段验收的锚点：`{id, goal, evidence, round, event, block, at}`。

        `round`/`event` 验收当场就有；`block` 要等**轮闭合、块按文件切分完成**
        后才能确定，由 `_backfill_stage_anchors()` 回填。
        """
        r = self.current_round or {}                             # 310
        events = r.get("events") or []                           # 311
        event_id = str((events[-1] or {}).get("id") or "") if events else ""  # 312
        return {"id": stage_id, "goal": goal, "evidence": evidence,  # 313–316
                "round": int(r.get("seq") or 0), "event": event_id,  # 317–318
                "block": "", "at": datetime.now().isoformat(timespec="seconds")}  # 319–321
```

**阶段锚点**：`{id, goal, evidence, round, event, block, at}`。`block` 留空，等轮闭合后回填。

## 4.2 `_backfill_stage_anchors` / `_block_id_of_event`（323–360）

```python
    def _backfill_stage_anchors(self) -> None:                   # 323
        """轮闭合后回填阶段锚点的 `block`（块切分完成才有答案）。…"""
        r = self.current_round                                    # 329
        if r is None: return                                     # 330–331
        anchors: list[dict] = list(r.get("checkpoints") or [])    # 332
        if self.task is not None:                                # 333
            for entry in (self.task.todo or {}).get("history") or []:  # 334
                if isinstance(entry.get("anchor"), dict):        # 335
                    anchors.append(entry["anchor"])              # 336
        for anchor in anchors:                                   # 337
            if not isinstance(anchor, dict) or anchor.get("block"):  # 338
                continue                                         # 339
            event_id = str(anchor.get("event") or "")            # 340
            if not event_id: continue                            # 341–342
            anchor["block"] = self._block_id_of_event(r, event_id)  # 343

    @staticmethod
    def _block_id_of_event(r: dict, event_id: str) -> str:       # 345
        """事件落在哪个块（块由文件边界切分，事件 → 块是机械可算的）。"""
        for b in r.get("blocks") or []:                          # 348
            if not isinstance(b, dict): continue                 # 349–350
            ids = b.get("events") or []                          # 351
            if ids:                                              # 352
                if event_id in [str(i) for i in ids]:            # 353
                    return str(b.get("id") or "")                # 354
                continue                                         # 355
            start = str(b.get("start_event") or "")              # 356
            end = str(b.get("end_event") or "")                  # 357
            if start and end and start <= event_id <= end:       # 358
                return str(b.get("id") or "")                    # 359
        return ""                                                # 360
```

**回填 `block`**：轮闭合后块切分完成，把每个锚点的 `block` 从空补上（事件 → 块机械可算）。
**两个消费者**（325–328）：轮上的 `checkpoints`（人视图/仪器）与 `todo.history`（阶段账本）——同一份事实，
一次回填两处。

---

# §5 注册表查找 / `list_agents`（362–384）

```python
    def _registry_entry(self, ref: str) -> Optional[dict]:        # 362
        """按 id 或名称查注册表条目。"""
        registry = (self.task.registry if self.task is not None else None) or []  # 364
        for entry in registry:                                   # 365
            if entry.get("id") == ref or entry.get("name") == ref:  # 366
                return entry                                     # 367
        return None                                              # 368

    def list_agents(self) -> str:                                # 370
        """拉取全部 agent 的职责划分（注册表机械渲染，零 LLM）。…"""
        if self.task is None: return "list_agents：当前无任务绑定。"  # 376–377
        from ..routing import responsibility_lines               # 378
        lines = responsibility_lines(self.task.registry)         # 380
        if not lines: return "注册表为空（尚未分域）。…"           # 381–382
        return "[agent 职责表]\n" + "\n".join(lines)             # 383
```

**`_registry_entry`**：按 id 或名称查注册表条目。**`list_agents`**：拉全部 agent 职责（隔离生效后这是
**唯一的跨 agent 公共信息面**——主 agent 与任何子 agent 都只看得到"谁负责什么"，看不到彼此的内容）。

---

# §6 `route_to` / `_spawn_agent`（385–505）

## 6.1 `route_to`（385–456）——回合内转交（唯一转交工具）

```python
    def route_to(self, agent: str, reason: str) -> str:          # 385
        """回合内转交（**唯一的转交工具**，2026-09-12 用户拍板）。

        与已删除的 `switch_view` 的区别：agent **不能决定下一轮归谁**——所有权
        只由"这一轮实际是谁在做"产生（轮上的 `active_view`）。故本工具只作用于
        **本回合**：目标接手把活干完，用户不必等两个回合才看到结果。…
        """
        if self.task is None: return "route_to：当前无任务绑定。"  # 402–403
        if str(agent or "").strip().lower() in ("new", "@new", "新", "新的"):  # 404
            return self._spawn_agent(note_hint=str(reason or ""))  # 405
        entry = self._registry_entry(agent)                      # 406
        if entry is None:
            return f"未找到 agent：{agent}。现存：{known}"         # 407–411
        target = str(entry.get("name") or entry.get("id"))       # 412
        if str(entry.get("id")) == MAIN_AGENT_ID or target == MAIN_AGENT_ID:  # 413
            return "route_to：目标就是主 agent（你自己）…"          # 414–417
        current = self.current_round or {}                       # 418
        now_id = str((self._registry_entry(str(current.get("active_view") or "")) or {}).get("id") or "")  # 424–425
        if now_id and now_id == str(entry.get("id")):            # 426
            return f"route_to：本轮已经由 {target} 接手，不要再转给自己。"  # 427
        hops = int(current.get("route_hops") or 0)               # 428
        cap = max_route_hops()                                   # 429
        if hops >= cap:                                          # 430
            return f"route_to：本回合已转交 {hops} 次（上限 {cap}）…"  # 431–434
        note = str(reason or "").strip()                         # 435
        self._pending_route = target                             # 436
        if self.current_round is not None:                       # 437
            self.current_round["route_handoff"] = {"from": …, "to": target, "reason": note}  # 440–444
        entry.setdefault("inbox", []).append({...})              # 445–448
        self.task.save()                                         # 449
        return f"已转交 {entry.get('id')}（{target}）：它在本回合内直接接手…**就此停手**…"  # 452–456
```

**回合内转交（唯一转交工具）**：
- **只作用于本回合**（388–392）：目标接手把活干完，用户不必等两个回合才看到结果，主 agent 也不必替目标复述。
- **工具方法体只登记意图**（394–396）：`_pending_route`，实际换视图由 `_work_loop` 在工具批次跑完后执行。
- **跳数上限**（398–400/428–434）：`route_hops` 记在轮上，两个域互相踢皮球的链必须收口。
- **"按 id 比是不是转给自己"**（419–427）：`active_view` 存的是名字，而入参 id/名字任一种写法都收——
  直接比字符串会漏（实测会话 R5：A 接手轮里 active_view 是名字，模型再调 `route_to(agent="A")` 没被拦下，
  轮上留下自转记录，活没人干）。统一折算成 id 再比。

## 6.2 `_spawn_agent`（458–505）——就地新建 agent

```python
    def _spawn_agent(self, note_hint: str = "") -> str:          # 458
        """**就地新建一个 agent**（2026-09-17 用户口径：无主的活当场起一个）。

        与"分域"的区别：**不跑全量分域分析**（那是一次 20–30 秒、重扫全部活性文件的调用），
        也不重排注册表——只发一个新 id、建一条空条目，就把本回合交给它。…
        """
        if self.context_mode != MODE_MANAGED or self.task is None:  # 468
            return "route_to(new)：当前不是托管会话，无法新建 agent。"  # 469
        provisional = " ".join(str(note_hint or "").split())[:16]  # 473
        entry = {"id": registry_module.next_free_top_id(self.task.registry),  # 475
                 "name": provisional or f"新域{…}", "name_provisional": True,  # 476–477
                 "description": "", "files": [], "file_domains": [],  # 478–480
                 "history_files": [], "status": "active", "inbox": [],  # 481–483
                 "spawned_at": int((self.current_round or {}).get("seq") or 0)}  # 484–485
        self.task.registry.append(entry)                         # 486
        self._pending_route = entry["id"]                        # 487
        ...
        return f"已就地新建 {entry['id']}（暂名「{entry['name']}」…）"  # 501–505
```

**就地新建 agent**（`route_to(agent="new")`）：**不跑全量分域分析**，只发新 id、建空条目，把本回合交给它。
**名字先给占位**（470–472）：名字是路由/账本/归属的唯一身份，空名字会让 `owner_of_file` 直接跳过它。
**上下文从哪来**（465–466）：当前这份公共历史就是它的基线（V4 没有按域重组，所有 agent 共用同一份字节）。

---

# §7 `update_responsibility`（507–581）——改自己职责

```python
    def update_responsibility(self, description="", goal="", add_files="", remove_files="", file_notes="", note="") -> str:  # 507–509
        """更新**自己**的职责与文件清单——**干完立马生效**（2026-09-12 用户口径）。

        为什么要它：分域时写下的职责是**当时的现状**；活干着干着就长出新的文件
        与新的产出目标。没有它，新文件在**下一次分域批次**之前不属于任何域——路由
        匹配不到、材料归属也认不出。
        """
        entry = self._registry_entry_for(self._active_view())     # 525
        if entry is None: return "update_responsibility：找不到你自己的注册表条目。"  # 526–527
        changed: list[str] = []                                  # 528
        if str(description or "").strip(): entry["description"] = …  # 529–531
        if str(goal or "").strip(): entry["goal"] = …            # 532–534
        files = list(registry_module.entry_files(entry))         # 535
        mine = f"{entry.get('id')}（{entry.get('name')}）"         # 536
        for raw in str(add_files or "").split(","):              # 537
            owner = registry_module.owner_of_file(self.task.registry, rel)  # 541
            if owner and owner != mine:                          # 542
                return f"update_responsibility：{rel} 已经属于 {owner}——归属不能抢…"  # 543–544
            files.append(rel); changed.append(f"+{rel}")         # 545–546
        entry["files"] = files                                   # 552
        notes = dict(entry.get("file_notes") or {})              # 556
        for pair in str(file_notes or "").split(","):            # 557
            if "=" not in pair: continue                         # 558–559
            path, _, text = pair.partition("=")                  # 560
            notes[path] = text[:30]                              # 565
        entry["file_notes"] = notes                              # 570
        self.task.save()                                         # 577
        return f"已更新 {entry.get('id')}（{entry.get('name')}）的{detail}，立即生效…"  # 580–581
```

**更新自己的职责与文件清单（干完立马生效）**：
- **只能改自己那条**（517–519）：`add_files` 不许抢别人的文件（已属其它域 → 拒）；
- **文件一句话描述**（553–555）：第一次由分域产物自带，之后**每轮由干活的 agent 自己改**；硬截断 30 字
  （光写"请写短"没用）。

---

# §8 会合 / 单向 / 双向通信（583–710）

## 8.1 `join_with`（583–633）——会合

```python
    def join_with(self, agent: str, task: str) -> str:           # 583
        """**会合**：把目标排进本轮的参与者队列（2026-09-12 用户口径）。

        用户模型：对齐谈定之后「A、B 各自干各自的，**都干完这一轮才算闭合**，
        最终回答就是 A、B 各自的回答，不汇总」。当前是**串行交棒**。
        """
        entry = self._registry_entry(agent)                      # 595
        target = str(entry.get("name") or entry.get("id"))       # 601
        me = self._active_view()                                 # 604
        if target == me: return "join_with：目标就是你自己…"       # 605–606
        rounds = self.current_round or {}                        # 608
        rounds.setdefault("participants", []).append({"agent": target, "task": task_text})  # 609–611
        self.task.chat.append({...})                             # 612–618
        entry.setdefault("inbox", []).append({"from": me, "message": f"[会合] 你要做的那一份：{task_text}"})  # 621–624
        return f"已排队：本轮参与者加上 {entry.get('id')}（{target}）。…"  # 628–633
```

**会合**：把目标排进本轮的参与者队列——「A、B 各自干各自的，**都干完这一轮才算闭合**，最终回答就是
各自回答，不汇总」。当前是**串行交棒**（`_relay_to_next_participant`）。

## 8.2 `notify`（635–652）——单向通信

```python
    def notify(self, agent: str, message: str) -> str:           # 635
        """单向通信（机制五）：转交/通知/交接，只发不等——落目标收件箱，
        对方下次被激活（consult/路由）时送达。"""
        entry = self._registry_entry(agent)                      # 640
        entry.setdefault("inbox", []).append({"from": "主agent", "message": message.strip()})  # 646–648
        self.task.save()                                         # 649
        return f"已单向送达 {entry.get('name')} 的收件箱（只发不等，对方激活时收到）。"  # 652
```

**单向通信**：只发不等——落目标收件箱，对方下次被激活（consult/路由）时送达。

## 8.3 `consult`（654–710）——双向通信

```python
    def consult(self, agent: str, question: str) -> str:         # 654
        """双向通信（机制五）：发并等回——切到目标职责视角回答一次，
        回复打标签直接流式进用户窗口（不回路由主 agent 转述），同时返回给调用方。"""
        if entry.get("id") == MAIN_AGENT_ID:                     # 666
            return "不要 consult 主 agent（那就是你自己）…"         # 667
        system = (f"你是 {entry.get('name')}（{entry.get('id')}）——{entry.get('description', '')}。…")  # 669–675
        msgs: list[dict] = [{"role": "system", "content": system}]  # 676
        for item in entry.get("inbox") or []:                    # 677
            msgs.append({"role": "user", "content": f"[收件箱·来自{item.get('from')}] {item.get('message')}"})  # 678–681
        if entry.get("inbox"): entry["inbox"] = []  # 已送达       # 682–683
        state = self.task.get_state()                            # 684
        if state.goal or state.current_status:                   # 685
            msgs.append({"role": "user", "content": f"[任务背景] 目标：{state.goal}；现状：{state.current_status}"})  # 686–689
        msgs.append({"role": "user", "content": question.strip()})  # 690
        label = f"[{entry.get('name')}]"                         # 695
        first = [True]                                           # 696
        def sub_answer(text: str) -> None:                       # 698
            if answer_cb:                                        # 699
                if first[0]: answer_cb("\n" + label + " "); first[0] = False  # 700–702
                answer_cb(text)                                  # 703
        reply, _ordered, _usage = self._stream_call(msgs, tools=None, purpose="working", on_thinking=think_cb, on_answer_delta=sub_answer)  # 705–708
        return f"{entry.get('name')} 的回复：{reply.strip()}"      # 710
```

**双向通信**：发并等回——**切到目标职责视角回答一次**（system 换成目标 agent 的身份/职责/文件域），
回复打标签直接流式进用户窗口（不回路由主 agent 转述）。**收件箱随激活送达**（677–683）：consult 时
把它收件箱里的消息一起带上（像聊天软件——只看到"谁交来的 + 内容"，看不到对方历史）。

---

# §9 【附录 A】函数索引

| 函数 | 定义处 | 摊开节 | 一句话 |
|---|---|---|---|
| `submit_round_notes` | 26 | §2 | 每轮一段话提交守卫 |
| `submit_domains` | 33 | §2 | 分域提交守卫 |
| `_show_plan` | 48 | §3.1 | 计划渲染（自己/别人） |
| `todo` | 72 | §3.2 | 阶段/工作项计划账本（8 动作） |
| `_stage_anchor` | 302 | §4.1 | 阶段验收锚点 |
| `_backfill_stage_anchors` | 323 | §4.2 | 回填块锚点 |
| `_block_id_of_event` | 345 | §4.2 | 事件 → 块 |
| `_registry_entry` | 362 | §5 | 注册表查找 |
| `list_agents` | 370 | §5 | 拉职责表 |
| `route_to` | 385 | §6.1 | 回合内转交 |
| `_spawn_agent` | 458 | §6.2 | 就地新建 agent |
| `update_responsibility` | 507 | §7 | 改自己职责 |
| `join_with` | 583 | §8.1 | 会合 |
| `notify` | 635 | §8.2 | 单向通信 |
| `consult` | 654 | §8.3 | 双向通信 |
