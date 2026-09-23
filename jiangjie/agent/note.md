# `src/wovra/agent/note.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 按行号逐行解释"每轮一段话"（537 行），含自定义函数摊开
>
> **行号基准**：2026-09-22 工作区版本（`note.py` 537 行）。行内行号会随并行改动漂移，
> **以函数名与节号为准**。
>
> **这一文件的角色**：V4 §3.2 的**写侧**——把一轮压成"一句话 + 失败 + 账本增量"。
> 它只做三件事：**代码给锚**（用户发言/动作/失败候选/结论草稿，这些原本要模型从上百 K 事件里回忆）、
> **模型写一句话**（只写交班记录）、**代码盖章**（执行者/轮号，不让模型自报身份）。
> 产物先只落盘与进账本，**装配只在折档那一刻读它**（`assembly.folded_messages`）。
>
> 配套：`jiangjie/README.md`（总纲，本篇是 B2）、`jiangjie/task.md`（已读）、`jiangjie/agent/assembly.md`（已读，装配层调这里的 `folded_messages`/`render_note`）。

---

## 目录

| 节 | 行号 | 内容 |
|---|---|---|
| §1 | 1–45 | 模块 docstring 与常量 |
| §2 | 48–71 | 用户发言收集（`_user_turn_items`/`user_turns`） |
| §3 | 74–109 | 动作清单（`_actions`） |
| §4 | 112–196 | 失败候选 / 结论草稿 / 执行者分段 / 结尾原话 |
| §5 | 198–283 | 锚（`anchor_lines`/`batch_anchor_lines`） |
| §6 | 286–354 | 解析（`parse_notes`） |
| §7 | 357–431 | 账本补丁（`build_ledger_patch`） |
| §8 | 434–503 | 槽位/渲染/折叠（`user_slot`/`note_segments`/`render_note`/`folded_messages`） |
| §9 | 506–537 | 软校验（`soft_defects`） |
| §10 | — | 附录：函数索引 |

---

# §1 模块 docstring 与常量（1–45）

## 1.1 分工（1–15）

```python
"""每轮一段话：锚（机械材料）、解析与校验（V4 §3.2，第一步）。

这一步只做"写"：**水位处攒批**，一批轮一次调用，产出这批每轮一条
**每轮一段话**（一句话 ＋ 失败 ＋ 账本增量）。**不改装配、不改归因**——
产物先只落盘与进账本，装配只在折档那一刻读它。

分工（§3.2）：
* **代码给锚**：轮内用户发言、动作清单（工具×次数、读写删过的文件、非零退出）、失败候选
  （带事件 ID）、结论草稿——这些原本要模型从上百 K 事件里回忆，是纯思考；
* **模型写一句话**：只写这一轮自己那份交班记录；
* **代码盖章**：执行者（该轮 `active_view`，不让模型自报身份）。

校验分两档（§154/§155）：**硬门只剩结构**（有产物 / seq 落在批次里 / 句子非空），
**内容正确性一律软档**（只留痕）；**产物一律落地**，失败只留痕、不重发、不跨轮。
"""                                                            # 1–15
```

**这是"每轮一段话"的第一行代码，理解它就看这段分工**：

| 谁 | 做什么 |
|---|---|
| **代码给锚** | 用户发言/动作清单/失败候选/结论草稿——这些原本要模型从上百 K 事件里回忆，是**纯思考**，代码先算好 |
| **模型写一句话** | 只写这一轮自己那份**交班记录**（不是重述，是"下一个人接得上"） |
| **代码盖章** | 执行者（`active_view`，不让模型自报身份）、轮号 |

**三个纪律**（13–14）：
- 硬门只剩结构（有产物 / seq 落在批次 / 句子非空）；
- 内容正确性一律软档（只留痕，不拦）；
- **产物一律落地**，失败只留痕、不重发、不跨轮。

## 1.2 常量（26–45）

```python
_SUBMIT_TOOL = "submit_round_notes"                              # 26

_READ_LIKE = {"read_file", "page_text", "list_files", "glob_files", "search_files"}  # 30
_FAIL_SIGNS = (                                                  # 31
    ("越界拦截", re.compile(r"路径越界|只允许访问项目目录|安全层|被驳回|被拒绝")),  # 32
    ("不存在", re.compile(r"文件不存在|No such file|is not a file")),      # 33
    ("HTTP 错误", re.compile(r"HTTP\s*[45]\d\d|返回 HTTP|status[ =:]+[45]\d\d")),  # 34
    ("工具报错", re.compile(r"工具执行出错|Traceback|请求失败|连接失败|执行失败|超时")),  # 35
    ("被中止", re.compile(r"exit_code=-9|已被用户中止|中止本轮")),           # 36
    ("空/占位", re.compile(r"未找到|没有找到|占位|placeholder")),           # 37
)
_PATH_RE = re.compile(r"[\w./-]*[\w-]+\.[A-Za-z]{1,6}\b")          # 39

_MAX_HINT = 6          # 一次最多给几条失败候选                      # 41
_DRAFT_CHARS = 320     # 结论草稿取多少字符（有执行动作的条）          # 42
_DRAFT_CHARS_CHAT = 120                                            # 43
_TAIL_CHARS = 200        # 结尾原话取多少字符                        # 44
_HINT_CLIP = 90                                                   # 45
```

| 常量 | 值 | 含义 |
|---|---|---|
| `_SUBMIT_TOOL` | `"submit_round_notes"` | 结算的模型侧工具名（守卫在 ledger.py） |
| `_READ_LIKE` | 5 个读类工具 | 失败扫描时读类工具的"不存在/占位"是假阳性，跳过（但拦截/报错必须留） |
| `_FAIL_SIGNS` | 6 组 `(标签, 正则)` | 失败候选的识别规则 |
| `_PATH_RE` | 正则 | 路径识别（软校验用） |
| `_MAX_HINT` | 6 | 一次最多几条失败候选 |
| `_DRAFT_CHARS` | 320 | 有执行动作的条：结论草稿取 320 字符 |
| `_DRAFT_CHARS_CHAT` | 120 | 无工具动作的条：只给 120（草稿给多了改写就写成清单） |
| `_TAIL_CHARS` | 200 | 结尾原话取多少字符 |
| `_HINT_CLIP` | 90 | 失败候选去重的前缀截断 |

---

# §2 用户发言收集（48–71）

## 2.1 `_user_turn_items`（48–66）

```python
def _user_turn_items(round_: dict) -> list[tuple[int, str]]:       # 48
    """用户发言 ＋ 它在事件流里的位置（轮头记 `-1`），逐字、去重、排除 runtime 信封。

    轮内追加是用户中途的补充/修正（如"含网络检索的先不做"），属前提档：
    丢了它，"为什么这轮以被叫停收尾"就读不懂。
    """
    candidates: list[tuple[int, str]] = [                          # 54
        (-1, str((round_.get("user_input") or {}).get("original") or ""))  # 55
    ]
    for i, e in enumerate(round_.get("events") or []):             # 57
        if e.get("type") == "user" and (e.get("message") or {}).get("role") == "user":  # 58
            candidates.append((i, str((e.get("message") or {}).get("content") or "")))  # 59
    out: list[tuple[int, str]] = []                                # 60
    for index, text in candidates:                                 # 61
        t = text.strip()                                           # 62
        if not t or t.startswith("<runtime-reminder>") or t in [x[1] for x in out]:  # 63
            continue                                               # 64
        out.append((index, t))                                     # 65
    return out                                                     # 66
```

**收集用户发言 + 位置**：
- 轮头 `user_input.original` 记位置 `-1`（55）；
- 轮内追加（`type=="user"` 且 role 是 user）记事件下标（57–59）；
- 过滤：空、`<runtime-reminder>` 信封、重复（63）。

**为什么轮内追加重要**（52 注释）："含网络检索的先不做"这类中途补充/修正是前提档，丢了它
"为什么这轮以被叫停收尾"就读不懂。

## 2.2 `user_turns`（69–71）

```python
def user_turns(round_: dict) -> list[str]:                         # 69
    """本轮**全部**用户发言，逐字（轮头 ＋ 轮内追加）。"""
    return [text for _index, text in _user_turn_items(round_)]      # 71
```

**只要文本**（丢弃位置）。`user_slot`（§8.1）用它。

---

# §3 动作清单 `_actions`（74–109）

```python
def _actions(round_: dict, start: int = 0, end: int | None = None) -> dict:  # 74
    """动作清单：工具名×次数、读过/写过/删过的文件、非零退出的命令。

    `start`/`end` 是**事件切片**（一轮多 agent 时只算这一段干的活）。
    """
    events = round_.get("events") or []                            # 79
    end = len(events) if end is None else end                       # 80
    tools: dict[str, int] = {}                                      # 81
    files: dict[str, str] = {}                                      # 82
    nonzero: list[str] = []                                         # 83
    pending: dict[str, str] = {}                                    # 84
    for e in events[start:end]:                                     # 85
        message = e.get("message") or {}                            # 86
        for call in message.get("tool_calls") or []:                # 87
            fn = call.get("function") or {}                         # 88
            name = str(fn.get("name") or "")                        # 89
            if name:                                                # 90
                tools[name] = tools.get(name, 0) + 1                # 91
            pending[str(call.get("id") or "")] = str(fn.get("arguments") or "")  # 92
        if message.get("role") == "tool":                           # 93
            args = pending.get(str(message.get("tool_call_id") or ""), "")  # 94
            code = re.search(r"exit_code=(-?\d+)", str(message.get("content") or ""))  # 95
            if code and code.group(1) != "0":                        # 96
                cmd = re.search(r'"command"\s*:\s*"([^"]{0,50})', args)  # 97
                nonzero.append(f"{cmd.group(1) if cmd else args[:30]}(exit={code.group(1)})")  # 98
    for block in blocks_module.segment_round_by_file(round_):       # 99
        if block.get("kind") != "file" or not block.get("file"):    # 100
            continue                                                # 101
        if int(block.get("start") or 0) >= end or int(block.get("end") or 0) <= start:  # 102
            continue          # 块不与这一段相交                     # 103
        ops = {str(o.get("op")) for o in (block.get("ops") or [])}  # 104
        mark = "".join(sorted({                                      # 105
            "write": "写", "edit": "改", "read": "读", "delete": "删",  # 106
        }.get(op, "") for op in ops)) or "动"                        # 107
        files[str(block["file"])] = mark                            # 108
    return {"tools": tools, "files": files, "nonzero": nonzero}     # 109
```

**动作清单三部分**：
- `tools`：工具名 × 次数（87–91）；
- `files`：碰过的文件 → 操作标记（99–108，来自块结构）；
- `nonzero`：非零退出的命令（93–98）。

**注意 `start`/`end` 事件切片**（80 注释）：一轮多 agent 时只算**这一段**干的活（执行者分段的配套）。

**`pending`（84/92/94）**：把 `tool_call_id` → arguments 记下来，等 tool 结果回来时配对找命令。

**文件操作标记**（105–107）：从块 `ops` 里取出 `写/改/读/删` 合并成字符串（如 `"读写"`）；都没有就标 `动`。

---

# §4 失败候选 / 结论草稿 / 执行者分段 / 结尾原话（112–196）

## 4.1 `failure_hints`（112–144）

```python
def failure_hints(round_: dict, limit: int = _MAX_HINT,
                  start: int = 0, end: int | None = None) -> list[tuple[str, str]]:  # 112–113
    """失败候选（事件 ID, 文本）：把"回忆失败"降级成"核对候选"。切片同 `_actions`。"""
    events = round_.get("events") or []                            # 115
    end = len(events) if end is None else end                       # 116
    out: list[tuple[str, str]] = []                                 # 117
    calls: dict[str, str] = {}                                      # 118
    for e in events[start:end]:                                     # 119
        message = e.get("message") or {}                            # 120
        for call in message.get("tool_calls") or []:                # 121
            calls[str(call.get("id") or "")] = str((call.get("function") or {}).get("name") or "")  # 122
        if message.get("role") != "tool":                           # 123
            continue                                                # 124
        name = calls.get(str(message.get("tool_call_id") or ""), "")  # 125
        text = str(message.get("content") or "")                    # 126
        if name in _READ_LIKE:                                      # 127
            if not re.search(r"路径越界|只允许访问|工具执行出错|被驳回|被拒绝", text):  # 128
                continue                                            # 129
        elif name.startswith(("run_command", "run_background")):    # 130
            code = re.search(r"exit_code=(-?\d+)", text)            # 131
            if not code or code.group(1) == "0":                    # 132
                continue                                            # 133
        flat = text.replace("\n", " ")                              # 134
        for label, pattern in _FAIL_SIGNS:                          # 135
            hit = pattern.search(flat)                              # 136
            if not hit:                                             # 137
                continue                                            # 138
            snippet = flat[max(0, hit.start() - 20):hit.end() + 50].strip()  # 139
            item = (str(e.get("id") or ""), f"{label}：{snippet}")   # 140
            if item[1][:_HINT_CLIP] not in {x[1][:_HINT_CLIP] for x in out}:  # 141
                out.append(item)                                    # 142
            break                                                   # 143
    return out[:limit]                                              # 144
```

**把"回忆失败"降级成"核对候选"**（114 注释）：模型不用从上百 K 事件里回忆失败，只需核对代码给的候选。

**三个特判**（避免假阳性）：
- **读类工具**（127–129）：正文里"不存在/占位"是假阳性，跳过——**但拦截/报错必须留**（正则里保留"路径越界/被驳回"等）。
- **命令类**（130–133）：只看 `exit_code != 0`（0 不是失败）。
- 其余按 `_FAIL_SIGNS` 六个正则匹配（135–143）。

**去重**（141）：按前缀 90 字符去重。**上限**（144）：`_MAX_HINT`=6 条。

## 4.2 `conclusion_draft`（147–156）——结论草稿（开头）

```python
def conclusion_draft(round_: dict, limit: int = _DRAFT_CHARS,
                     start: int = 0, end: int | None = None) -> str:  # 147–148
    """结论草稿：这一段里的最终回答首段（模型改写，不照抄）。"""
    events = round_.get("events") or []                             # 150
    end = len(events) if end is None else end                        # 151
    for e in reversed(events[start:end]):                            # 152
        if e.get("type") == "final_answer":                          # 153
            text = str((e.get("message") or {}).get("content") or "").replace("\n", " ").strip()  # 154
            return text[:limit] + ("…" if len(text) > limit else "")  # 155
    return ""                                                       # 156
```

**取最终回答的开头**（倒序找 `final_answer`）。模型改写，不照抄。

## 4.3 `executor_segments`（159–177）——执行者分段

```python
def executor_segments(round_: dict, lookup: dict | None = None) -> list[dict]:  # 159
    """本轮的执行者分段（**机械派生**，判据复用 `views.event_owners`）。

    一轮由多家执行时（`route_to` 换手），谁是哪一段由事件流本身给出——不必在轮上
    另存交接锚点（§views）。返回 `[{executor, start, end, index, total}]`。
    """
    owners = views_module.event_owners(round_, lookup or {})         # 166
    out: list[dict] = []                                            # 167
    for i, owner in enumerate(owners):                               # 168
        name = str(owner or "Main")                                  # 169
        if out and out[-1]["executor"] == name:                      # 170
            out[-1]["end"] = i + 1                                   # 171
        else:                                                        # 172
            out.append({"executor": name, "start": i, "end": i + 1})  # 173
    total = len(out)                                                # 174
    for i, seg in enumerate(out, 1):                                 # 175
        seg["index"], seg["total"] = i, total                        # 176
    return out                                                      # 177
```

**一轮多 agent 时谁是哪一段由事件流给出**（162–164 注释）——机械派生，判据复用 `views.event_owners`，
不必在轮上另存交接锚点。**同一执行方连续的事件合成一段**（170–171）；换手前的那次 `route_to` 算前一段的。

## 4.4 `conclusion_tail`（180–195）——结尾原话

```python
def conclusion_tail(round_: dict, limit: int = _TAIL_CHARS,
                    start: int = 0, end: int | None = None) -> str:  # 180–181
    """这一段最终回答的**结尾**（最后 limit 字）——"我最后跟用户说了什么/问了他什么"。

    为什么单独给（2026-09-17 用户口径："注意处理好这种的前面连续性问题，防止脱节"）：
    结论草稿只取**开头**，而"等用户拍板"的话在**结尾**；取不到它，下一轮就接不上上一轮的话头
    （实测：结尾问"要不要让 B 合进去？"，下一轮却当成新活重新查）。
    """
    events = round_.get("events") or []                             # 188
    end = len(events) if end is None else end                        # 189
    for e in reversed(events[start:end]):                            # 190
        if e.get("type") != "final_answer":                          # 191
            continue                                                 # 192
        text = str((e.get("message") or {}).get("content") or "").replace("\n", " ").strip()  # 193
        return text[-limit:]                                         # 194
    return ""                                                       # 195
```

**取最终回答的结尾**（最后 `_TAIL_CHARS`=200 字）。**为什么单独给**（184–186 注释）：结论草稿只取**开头**，
而"等用户拍板"的话在**结尾**；取不到它，下一轮就接不上上一轮的话头（实测：结尾问"要不要让 B 合进去？"，
下一轮却当成新活重新查）——这是"连续性"的防脱节机制。

---

# §5 锚（198–283）

## 5.1 `anchor_lines`（198–249）——给结算调用的锚

```python
def anchor_lines(round_: dict, segment: dict | None = None) -> list[str]:  # 198
    """给结算调用的锚（逐行，喂进指令尾部）。

    `segment` 给定时只写**这一段**：动作清单、失败候选、结论草稿都只算这一段的事件
    （一轮多 agent 时，每段各自的交班记录）。
    """
    seq = int(round_.get("seq") or 0)                               # 204
    events = round_.get("events") or []                             # 205
    start = int((segment or {}).get("start") or 0)                   # 206
    end = (segment or {}).get("end")                                # 207
    end = len(events) if end is None else int(end)                   # 208
    executor = str((segment or {}).get("executor") or round_.get("active_view") or "Main")  # 209
    head = f"R{seq}（执行者：{executor}）"                            # 210
    if segment is not None and int(segment.get("total") or 1) > 1:   # 211
        head += (f"　本回合第 {segment.get('index')}/{segment.get('total')} 段"
                 f"（事件 {_event_span(events, start, end)}）——只写这一段")  # 212–213
    lines = [head]                                                  # 214
    for index, extra in _user_turn_items(round_):                    # 217
        if index < 0 or (segment is not None and not (start <= index < end)):  # 218
            continue                                                 # 219
        lines.append(f"  轮内用户追加：{extra[:200]}")                 # 220
    actions = _actions(round_, start, end)                           # 221
    if not actions["tools"]:                                         # 222
        lines.append("  无工具动作——一两句说完谈了什么、得出什么（不列清单、不抄草稿）")  # 223
    else:                                                            # 224
        lines.append("  工具：" + "、".join(                           # 225
            f"{name}×{count}" for name, count in sorted(actions["tools"].items())  # 226
        ))                                                           # 227
        if actions["files"]:                                         # 228
            lines.append("  文件：" + "；".join(                       # 229
                f"{mark} {path}" for path, mark in list(actions["files"].items())[:12]  # 230
            ))                                                       # 231
        if actions["nonzero"]:                                       # 232
            lines.append("  非零退出：" + "；".join(actions["nonzero"][:3]))  # 233
        hints = failure_hints(round_, start=start, end=end)          # 234
        if hints:                                                    # 235
            lines.append("  失败候选（逐条核对，同类可合并）：")         # 236
            lines += [f"    - 〔{eid}〕{text}" for eid, text in hints]  # 237
    draft = conclusion_draft(                                        # 240
        round_, limit=_DRAFT_CHARS if actions["tools"] else _DRAFT_CHARS_CHAT,  # 241
        start=start, end=end,                                       # 242
    )                                                                # 243
    if draft:                                                        # 244
        lines.append(f"  结论草稿（改写成一句话，别照抄）：{draft}")     # 245
    tail = conclusion_tail(round_, start=start, end=end)             # 246
    if tail:                                                         # 247
        lines.append(f"  结尾原话（若在等用户拍板，写进 awaiting_user）：{tail}")  # 248
    return lines                                                     # 249
```

**这是"给模型看的锚"**——喂进结算指令尾部，模型照着改写成交班记录。

**结构**（逐行）：
1. 头：`R{seq}（执行者：{executor}）`，多段时加"第 x/y 段（事件 R5-E12–R5-E20）"（204–214）；
2. 轮内用户追加（217–220）；
3. 动作：无工具 → 一句"谈了什么"；有 → 工具×次数 + 文件 + 非零退出 + 失败候选（221–237）；
4. 结论草稿（240–245）；
5. 结尾原话（246–248）——"若在等用户拍板，写进 awaiting_user"。

**几个口径**：
- 轮头那句用户原话**不进锚**（215–216 注释）：原话由代码逐字摆在装配里，写进来容易招复述。
- 草稿长度分两档（240–243）：有工具动作给 320 字，无工具只给 120（238–239 注释：闲聊轮的 320 字草稿直接被铺成一张清单）。

## 5.2 `_event_span` / `seq_span`（252–270）

```python
def _event_span(events: list, start: int, end: int) -> str:         # 252
    """事件区间的 ID 写法（`R5-E12–R5-E20`）；空区间给"（无事件）"。 """
    window = events[start:end]                                      # 254
    if not window:                                                  # 255
        return "无事件"                                              # 256
    first = str(window[0].get("id") or "")                          # 257
    last = str(window[-1].get("id") or "")                          # 258
    return first if first == last else f"{first}–{last}"             # 259

def seq_span(seqs: list[int]) -> str:                               # 262
    """轮号区间的人读写法：`R1–R8` / `R1、R3、R5`。"""
    if not seqs:                                                     # 264
        return "（空批）"                                            # 265
    if len(seqs) == 1:                                               # 266
        return f"R{seqs[0]}"                                         # 267
    if seqs == list(range(seqs[0], seqs[-1] + 1)):                   # 268
        return f"R{seqs[0]}–R{seqs[-1]}"                             # 269
    return "、".join(f"R{s}" for s in seqs)                          # 270
```

**两个"人读写法"小工具**：事件区间（`R5-E12–R5-E20`）、轮号区间（连续给范围 `R1–R8`，不连续给列表）。

## 5.3 `batch_anchor_lines`（273–283）

```python
def batch_anchor_lines(batch: list[dict]) -> list[str]:             # 273
    """**分域前**的攒批锚：一批轮逐轮列出（轮号 ＋ 执行者 ＋ 机械事实）。

    分域后不再攒批——一轮一整理、一轮多 agent 就每段一条，锚由 `anchor_lines(r, seg)`
    单条给出（见 `maintenance._settle_note_call`）。
    """
    lines = [f"这批 {len(batch)} 轮：{seq_span([int(r.get('seq') or 0) for r in batch])}"]  # 279
    for r in batch:                                                  # 280
        lines.append("")                                            # 281
        lines += anchor_lines(r)                                     # 282
    return lines                                                     # 283
```

**分域前**的攒批锚：一批轮逐轮列出。**分域后不再攒批**（276–278）——一轮一整理、一轮多 agent 就每段一条。

---

# §6 解析 `parse_notes`（286–354）

```python
def parse_notes(ordered: list, batch: list[dict],
                segments: dict[int, dict] | None = None) -> tuple[list[dict], list[str]]:  # 286–287
    """从响应里取产物并按 seq 对上批次；返回 (产物, 诊断行)。硬门只判结构。

    "条数与轮号一一对应"由条目自己保证：没对上的轮**没有产物**，由调用方按
    "没有产出"处理（原文继续顶着，下一批再收它）。诊断行只留痕。

    `segments`（seq → 分段）用于**一轮多 agent**：执行者与事件区间由代码按分段盖章
    （不让模型自报身份），产物里带上 `start`/`end` 便于分段归位。
    """
    raw = None                                                       # 296
    for call in ordered or []:                                       # 297
        if str(call.get("name") or "") != _SUBMIT_TOOL:               # 298
            continue                                                 # 299
        try:                                                         # 300
            raw = json.loads(call.get("arguments") or "")            # 301
        except (TypeError, ValueError):                              # 302
            return [], ["产物不是合法 JSON"]                          # 303
        break                                                        # 304
    if not isinstance(raw, dict):                                    # 305
        return [], [f"没有调用 {_SUBMIT_TOOL}（没有产出）"]             # 306
    items = raw.get("notes")                                         # 307
    if not isinstance(items, list):                                  # 308
        return [], ["notes 不是数组"]                                 # 309
    ledger = raw.get("ledger_append") if isinstance(raw.get("ledger_append"), dict) else {}  # 310
    by_seq = {int(r.get("seq") or 0): r for r in batch}               # 311
    out: list[dict] = []                                             # 312
    defects: list[str] = []                                          # 313
    seen: set[int] = set()                                           # 314
    for item in items:                                               # 315
        if not isinstance(item, dict):                               # 316
            defects.append("有一条产物不是对象")                        # 317
            continue                                                 # 318
        try:                                                         # 319
            seq = int(item.get("seq"))                               # 320
        except (TypeError, ValueError):                              # 321
            defects.append("有条产物的 seq 不是整数")                   # 322
            continue                                                 # 323
        round_ = by_seq.get(seq)                                     # 324
        if round_ is None:                                           # 325
            defects.append(f"产物里的 R{seq} 不在这批轮里")             # 326
            continue                                                 # 327
        if seq in seen:                                              # 328
            defects.append(f"R{seq} 有两条产物，取第一条")              # 329
            continue                                                 # 330
        sentence = str(item.get("sentence") or "").strip()           # 331
        if not sentence:                                             # 332
            defects.append(f"R{seq} 句子为空")                         # 333
            continue                                                 # 334
        seen.add(seq)                                                # 335
        failures: list[dict] = []                                    # 336
        for entry in item.get("failures") or []:                      # 337
            if isinstance(entry, dict):                              # 338
                text = str(entry.get("text") or "").strip()           # 339
                evidence = str(entry.get("evidence") or "").strip()   # 340
            else:                                                     # 341
                text, evidence = str(entry).strip(), ""               # 342
            if text:                                                  # 343
                failures.append({"text": text, "evidence": evidence})  # 344
        seg = (segments or {}).get(seq)                               # 345
        product = {"seq": seq, "sentence": sentence, "failures": failures,  # 346
                   "awaiting_user": str(item.get("awaiting_user") or "").strip(),  # 347
                   "ledger_append": ledger,                          # 348
                   "executor": str((seg or {}).get("executor")       # 349
                                   or round_.get("active_view") or "Main")}  # 350
        if seg is not None:                                          # 351
            product["start"], product["end"] = int(seg["start"]), int(seg["end"])  # 352
        out.append(product)                                          # 353
    return out, defects                                              # 354
```

**从响应取产物并按 seq 对上批次**，返回 `(产物, 诊断行)`。**硬门只判结构**（288 注释）：有产物 / seq 在批次里 / 句子非空——**内容正确性走软档**（`soft_defects`，§9）。

**逐步**：
1. 找 `submit_round_notes` 调用并解析 JSON（296–304）；
2. `raw`/`items` 结构校验（305–309）；
3. 逐条：seq 是整数 → 在批次里 → 没重复 → 句子非空（315–334）；
4. 失败清单（336–344）；
5. **执行者由代码盖章**（349–350）：优先分段 `executor`，其次轮 `active_view`，最后 Main——**不让模型自报身份**；
6. 多段时带 `start`/`end`（351–352）。

**"条数与轮号一一对应"由条目自己保证**（290–292）：没对上的轮**没有产物**，调用方按"没有产出"处理（原文继续顶着，下一批再收它）。

---

# §7 账本补丁 `build_ledger_patch`（357–431）

## 7.1 常量（357–359）

```python
_STAMP_RE = re.compile(r"（R(\d+)·[^）]*）\s*$")                       # 358
_LEDGER_FIELDS = ("constraints", "decisions", "known_issues", "open_questions")  # 359
```

- `_STAMP_RE`：账本条目的来源戳 `（R14·A）`——谁在哪一轮加的一目了然；去重与匹配都按**去掉戳的正文**比。
- `_LEDGER_FIELDS`：本轮产物可以写的账本字段（**注意没有 `escalations`/`experiments`/`completed`**——那些由分域/验收写，不由结算写）。

## 7.2 `core_text` / `stamp_round`（362–370）

```python
def core_text(text: str) -> str:                                    # 362
    """去掉来源戳后的正文（去重、匹配、子串结案都按它比）。"""
    return _STAMP_RE.sub("", str(text)).strip()                      # 364

def stamp_round(text: str) -> int:                                  # 367
    """从来源戳里读回合号（没有戳 → 0）。"""
    hit = _STAMP_RE.search(str(text))                                # 369
    return int(hit.group(1)) if hit else 0                           # 370
```

**两个"来源戳"工具**：`core_text` 去掉戳（去重/匹配/结案都按正文比）；`stamp_round` 读戳里的轮号。

## 7.3 `build_ledger_patch`（373–431）

```python
def build_ledger_patch(ledger_append: dict, seq: int, executor: str,
                       existing: dict) -> tuple[dict, list[str]]:   # 373–374
    """把本轮产物的账本增量变成 `apply_state_patch` 的补丁（带来源戳、按正文去重）。

    结案（`closed`）在这里先过一道**越界保护**：只能结掉**更早轮次**留下的条目
    （戳里的轮号 < 本轮）——否则本轮就会把自己或别人刚写的条目删掉。
    返回 (patch, 留痕说明)。
    """
    patch: dict = {}                                                # 381
    notes: list[str] = []                                            # 382
    merged: dict = {}                                                # 383
    for field in _LEDGER_FIELDS:                                     # 384
        items = (ledger_append or {}).get(field)                     # 385
        if not isinstance(items, list):                              # 386
            continue                                                 # 387
        have = {core_text(x) for x in (existing.get(field) or [])}    # 388
        added: list[str] = []                                        # 389
        for item in items:                                           # 390
            core = core_text(item)                                   # 391
            if not core or core in have:                             # 392
                continue                                             # 393
            have.add(core)                                           # 394
            added.append(f"{core}（R{seq}·{executor}）")              # 395
        if added:                                                    # 396
            merged[field] = added                                    # 397
    if merged:                                                       # 398
        patch.update(merged)                                         # 399
        notes.append("新增 " + "、".join(f"{k} {len(v)} 条" for k, v in merged.items()))  # 400
    wanted = (ledger_append or {}).get("closed")                     # 401
    if isinstance(wanted, list) and wanted:                          # 402
        keep: list[dict] = []                                        # 403
        for entry in wanted:                                         # 404
            if not isinstance(entry, dict):                          # 405
                continue                                             # 406
            field = str(entry.get("field") or "").strip()            # 407
            match = str(entry.get("match") or "").strip()            # 408
            if field not in _LEDGER_FIELDS or not match:              # 409
                continue                                             # 410
            hits = [x for x in (existing.get(field) or []) if match in x]  # 411
            if not hits:                                             # 412
                if any(match in x for x in merged.get(field) or []):  # 413
                    notes.append(f"结案被拒（{field}：{match[:20]}）——本轮刚新增的条目，"
                                 "不能同轮结案")                       # 414–415
                else:                                                # 416
                    notes.append(f"结案未命中（{field}：{match[:20]}）——账本里没有这一段，不动")  # 417
                continue                                             # 418
            if len(hits) > 1:                                        # 419
                notes.append(f"结案歧义（{field}：{match[:20]}）——命中 {len(hits)} 条，不动")  # 420
                continue                                             # 421
            owner_round = stamp_round(hits[0])                       # 422
            if owner_round and owner_round >= seq:                   # 423
                notes.append(f"结案被拒（{field}：{match[:20]}）——该条来自 R{owner_round}，"
                             f"不比本轮早；只允许结更早轮次的条目")       # 424–425
                continue                                             # 426
            keep.append({"field": field, "match": match})            # 427
        if keep:                                                     # 428
            patch["closed"] = keep                                   # 429
            notes.append(f"结案 {len(keep)} 条")                      # 430
    return patch, notes                                              # 431
```

**把本轮产物的账本增量变成 `apply_state_patch` 的补丁**：
- **新增**（384–400）：按 `core_text` 去重（去掉戳比），新条目加来源戳 `（R{seq}·{executor}）`。
- **结案**（401–430）：**过一道越界保护**——只能结掉**更早轮次**留下的条目（422–426 注释：戳里的轮号 < 本轮，
  否则本轮就会把自己或别人刚写的条目删掉）。

**结案的四道检查**（每道都有留痕）：
| 情况 | 处理 | 行 |
|---|---|---|
| 账本里没有这一段 | "结案未命中"（或"本轮刚新增，不能同轮结案"） | 412–418 |
| 命中多条 | "结案歧义"，不动 | 419–421 |
| 该条来自本轮或更晚 | "结案被拒——不比本轮早"，不动 | 422–426 |
| 通过 | 加入 `patch["closed"]` | 427–429 |

**"越界保护"为什么重要**（377–378 注释）：否则本轮会把自己或别人**刚写**的条目删掉。

---

# §8 槽位 / 渲染 / 折叠（434–503）

## 8.1 `user_slot`（434–441）

```python
def user_slot(round_: dict) -> str:                                 # 434
    """该轮槽位的"用户侧"内容：**全部**用户发言逐字（轮头 ＋ 轮内追加）。"""
    turns = user_turns(round_)                                      # 436
    if not turns:                                                    # 437
        return "（本轮无用户发言）"                                    # 438
    lines = [f"👤 {turns[0]}"]                                       # 439
    lines += [f"👤（轮内追加）{t}" for t in turns[1:]]                 # 440
    return "\n".join(lines)                                         # 441
```

**槽位的"用户侧"内容**：全部用户发言逐字（轮头 + 轮内追加），每行加 `👤` 前缀。**`assembly.folded_messages` 的
一级/二级形态都调它**。

## 8.2 `note_segments`（444–456）

```python
def note_segments(round_: dict) -> list[dict]:                      # 444
    """该轮已落地的段落（按事件顺序）：一轮多 agent 时每家一段。

    兼容两种形态：`note_segments`（分段落地，带 `start`/`end`）与早先的单条 `note`。
    """
    segs = round_.get("note_segments")                              # 449
    if isinstance(segs, list) and segs:                             # 450
        return sorted(                                               # 451
            [s for s in segs if isinstance(s, dict) and str(s.get("sentence") or "").strip()],  # 452
            key=lambda x: int(x.get("start") or 0),                  # 453
        )                                                           # 454
    note = round_.get("note")                                       # 455
    return [note] if isinstance(note, dict) and str(note.get("sentence") or "").strip() else []  # 456
```

**兼容两种形态**：`note_segments`（分段落地，带 `start`/`end`，按 start 排序）或早先的单条 `note`。
返回非空句子的段。

## 8.3 `render_note`（459–478）——段落档渲染

```python
def render_note(round_: dict) -> str:                               # 459
    """段落档：`[R{n}]〔执行者〕一句话` ＋ 失败行（执行者非 Main 才显示，见 §3.2）。

    一轮多 agent 时**分段拼接**：每段一行，按事件顺序。
    """
    lines: list[str] = []                                           # 464
    for seg in note_segments(round_):                                # 465
        head = f"[R{round_.get('seq')}]"                             # 466
        executor = str(seg.get("executor") or "")                    # 467
        if executor and executor != "Main":                          # 468
            head += f"〔{executor}〕"                                 # 469
        lines.append(f"{head} {seg.get('sentence') or ''}")          # 470
        awaiting = str(seg.get("awaiting_user") or "").strip()       # 471
        if awaiting:                                                 # 472
            # **等你答复**：这一轮结尾把选项摆给用户了——下一轮隔着一句"话"也要接得上（防脱节）  # 473
            lines.append(f"  ⏳ 等你答复：{awaiting}")                 # 474
        for item in seg.get("failures") or []:                       # 475
            evidence = str(item.get("evidence") or "")               # 476
            lines.append(f"  ⚠ {item.get('text')}" + (f"　〔{evidence}〕" if evidence else ""))  # 477
    return "\n".join(lines)                                          # 478
```

**段落档**：`[R{n}]〔执行者〕一句话` + 失败行。**执行者非 Main 才显示**（468）。每段一行按事件顺序。
**`⏳ 等你答复`**（473–474）：这一轮结尾把选项摆给用户了，下一轮隔着一句"话"也要接得上（防脱节）。

## 8.4 `folded_messages`（481–493）——折过的轮在上下文里的形态

```python
def folded_messages(round_: dict) -> list[dict]:                    # 481
    """折过的轮在上下文里的形态（两级）：

    * **一级**（写成了段落）：用户原话逐字（含轮内追加）＋ 一段话 ＋ 失败行；
    * **二级**（`folded = "users"`，折叠产物）：**只留用户输入**——细节要时再展开。
    """
    if str(round_.get("folded") or "") == "users":                   # 488
        return [{"role": "user", "content": user_slot(round_)}]      # 489
    return [                                                        # 490
        {"role": "user", "content": user_slot(round_)},              # 491
        {"role": "assistant", "content": render_note(round_)},       # 492
    ]                                                               # 493
```

**这是 `assembly._assemble_messages_impl` 直接调的函数**（段落档渲染）：

| 形态 | `folded` 值 | 返回 |
|---|---|---|
| **一级**（写成段落） | 非 `"users"` | `[user原话, assistant一段话]` |
| **二级**（折叠产物） | `"users"` | `[user原话]`（只留用户输入） |

## 8.5 两个体量估算（496–503）

```python
def est_user_only_tokens(round_: dict) -> int:                      # 496
    """二级形态（只留用户输入）的体量——折叠选轮时算差值用。"""
    return tokens_module.estimate(user_slot(round_))                # 498

def est_note_tokens(round_: dict) -> int:                           # 501
    """该轮折成段落后的体量估算（用户侧逐字原话 ＋ 段落）。"""
    return tokens_module.estimate(user_slot(round_)) + tokens_module.estimate(render_note(round_))  # 503
```

**折叠选轮时算差值用**：`maintenance._fold_window_plan` 用它算"折这一轮能省多少 token"。

---

# §9 软校验 `soft_defects`（506–537）

```python
def soft_defects(note: dict, round_: dict, segment: dict | None = None) -> list[str]:  # 506
    """软档：内容正确性（只留痕，不拦）。提到这一段没出现过的路径/工具、证据 ID 不存在。"""
    out: list[str] = []                                             # 508
    text = note["sentence"] + " " + " ".join(f["text"] for f in note["failures"])  # 509
    events = round_.get("events") or []                             # 510
    start = int(note.get("start", (segment or {}).get("start") or 0))  # 511
    end = int(note.get("end", (segment or {}).get("end") or len(events)))  # 512
    scope = events[start:end] if segment is not None or note.get("start") is not None else events  # 513
    allowed_paths = {                                               # 514
        m.group(0)                                                  # 515
        for m in _PATH_RE.finditer(json.dumps(scope, ensure_ascii=False))  # 516
    }                                                               # 517
    def known_path(token: str) -> bool:                             # 519
        if any(a == token or a.endswith("/" + token) for a in allowed_paths):  # 520
            return True                                             # 521
        return all(any(a == part or a.endswith("/" + part) for a in allowed_paths)  # 522
                   for part in token.split("/") if part)            # 523
    for token in {m.group(0) for m in _PATH_RE.finditer(text)}:       # 525
        if not known_path(token):                                    # 526
            out.append(f"提到本轮没出现过的路径 `{token}`")           # 527
    tools = set(_actions(round_, start, end)["tools"])               # 528
    for name in ("run_command", "write_file", "edit_file", "list_background",  # 529
                 "stop_background", "web_search", "search_files"):   # 530
        if name in text and name not in tools:                       # 531
            out.append(f"提到本轮没调用的工具 `{name}`")              # 532
    ids = {str(e.get("id") or "") for e in scope}                    # 533
    for item in note["failures"]:                                    # 534
        if item["evidence"] and item["evidence"] not in ids:          # 535
            out.append(f"证据 ID 不存在于本轮 `{item['evidence']}`")    # 536
    return out                                                      # 537
```

**软档：内容正确性（只留痕，不拦）**——三查：
1. **路径**（514–527）：`sentence` 提到的路径必须在本轮事件里出现过（`known_path`：整段匹配或逐段后缀匹配）；
2. **工具**（528–532）：提到的工具必须是本轮真调过的；
3. **证据 ID**（533–536）：失败行的 `evidence` 必须是本轮存在的事件 ID。

**和 `parse_notes` 的"硬门"配合**：硬门判结构（有产物/seq 对上/句子非空），软档判内容（只留痕不拦）。

---

# §10 【附录 A】函数索引

| 函数 | 定义处 | 摊开节 | 一句话 |
|---|---|---|---|
| `_user_turn_items` | 48 | §2.1 | 用户发言 + 位置（去重/去信封） |
| `user_turns` | 69 | §2.2 | 全部用户发言逐字 |
| `_actions` | 74 | §3 | 动作清单（工具×次数/文件/非零退出） |
| `failure_hints` | 112 | §4.1 | 失败候选（回忆→核对） |
| `conclusion_draft` | 147 | §4.2 | 结论草稿（开头） |
| `executor_segments` | 159 | §4.3 | 执行者分段（机械派生） |
| `conclusion_tail` | 180 | §4.4 | 结尾原话（防脱节） |
| `anchor_lines` | 198 | §5.1 | 给结算调用的锚 |
| `_event_span` | 252 | §5.2 | 事件区间写法 |
| `seq_span` | 262 | §5.2 | 轮号区间写法 |
| `batch_anchor_lines` | 273 | §5.3 | 分域前攒批锚 |
| `parse_notes` | 286 | §6 | 取产物按 seq 对上批次 |
| `core_text` | 362 | §7.2 | 去来源戳 |
| `stamp_round` | 367 | §7.2 | 读来源戳轮号 |
| `build_ledger_patch` | 373 | §7.3 | 账本增量 → 补丁（带越界保护） |
| `user_slot` | 434 | §8.1 | 槽位用户侧 |
| `note_segments` | 444 | §8.2 | 已落地段落 |
| `render_note` | 459 | §8.3 | 段落档渲染 |
| `folded_messages` | 481 | §8.4 | 折过的轮两级形态 |
| `est_user_only_tokens` | 496 | §8.5 | 二级形态体量 |
| `est_note_tokens` | 501 | §8.5 | 段落形态体量 |
| `soft_defects` | 506 | §9 | 内容软校验 |

---

# §11 已知问题（读代码时留意）

| # | 位置 | 问题 |
|---|---|---|
| 1 | note.py:44 | `_TAIL_CHARS` 的注释被两条注释挤在一行，读的时候容易看岔——功能正确 |
| 2 | note.py:141 | `failure_hints` 去重用 `{x[1][:_HINT_CLIP] for x in out}` 每次重建集合——O(n²)，`_MAX_HINT`=6 所以无所谓 |
| 3 | note.py:349–350 | 执行者盖章：`seg.executor` → `round_.active_view` → `Main`——**若 active_view 是 ID 而 executors 是名字，形态不一致**（与装配层"active_view 形态不统一"隐患同源，见 `jiangjie/agent/assembly.md` §17.1） |
