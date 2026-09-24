# `src/wovra/routing.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 按行号逐行解释路由模块（293 行，纯函数、零 LLM）
>
> **行号基准**：2026-09-22 工作区版本（`routing.py` 293 行）。行内行号会随并行改动漂移，
> **以函数名与节号为准**。
>
> **这一文件的角色**：路由——**这一轮该由谁接**（Level 1 第三步，纯函数、零 LLM）。
> 隔离生效后，主 agent **看不到**子域的内容，于是路由不可能靠"读一读哪份材料更像"，
> 唯一允许的输入是**分域时写下的职责**（name/description/goal/file_domains）。
> 本模块把"这一轮的用户消息"与职责表对上，产出 `view` 名字。
>
> 配套：`jiangjie/README.md`（总纲，本篇是 E3）、`jiangjie/agent/core.md`（已读，`_rule_view` 调这里）。

---

## 目录

| 节 | 行号 | 内容 |
|---|---|---|
| §1 | 1–34 | 模块 docstring 与 import |
| §2 | 37–58 | 条目查找（`_entries`/`_find`/`resolve_agent`） |
| §3 | 61–122 | 文件命中（`_needles`/`match_domains`） |
| §4 | 125–183 | `route`（判定顺序） |
| §5 | 186–212 | `responsibility_lines`（全局职责表） |
| §6 | 215–293 | `identity_card`（身份与约束段） |
| §7 | — | 附录：函数索引 |

---

# §1 模块 docstring（1–34）

```python
"""路由：这一轮该由谁接（Level 1 第三步，纯函数、零 LLM）。

## 路由的输入只有职责表（2026-09-12 用户拍板：隔离第一）

隔离生效后，主 agent **看不到**子域的内容——连模糊的大概都看不到。于是
路由不可能靠"读一读哪份材料更像"，唯一允许的输入是**分域时写下的职责**
（domain 的 name/description/goal/file_domains，机械翻译进注册表条目）。
本模块把"这一轮的用户消息"与这张职责表对上，产出 `view` 名字。

## 判定顺序（先定后判，逐步降级）

…（12–15 引用块省略："预约下一轮"入口已删等）

1. **历史显式意志**（老数据才有）：那一轮当初被预约给谁，补判时沿用；
2. **文件命中**：用户消息里出现某域 `file_domains` 的路径或文件名 → 交给它；
   命中多个域（一句话跨两摊活）→ 交主 agent，由它挑**关联最大**的转出…；
3. **粘滞**：都没命中时留在上一轮的视图里——同一摊活连着干是常态，
   每轮重判只会让前缀反复断裂…；
4. **兜底主 agent**：环境准备、纯讨论、跨域闲聊天然归它。

## 误路由是可以纠正的（不是一次判死的分类）

路由准确率不必 99%：接手方发现"这不是我的活"时，用 `route_to` 在本回合内
把它转给更相关方…。只付一跳的代价——故规则宁可精，不必贪全。
"""                                                            # 1–31（非逐字：12–15 引用块、19–21/23/29 括注已省略）
```

**三个核心口径**：
1. **路由输入只有职责表**（3–8）：隔离生效后主 agent 看不到子域内容，唯一允许的输入是分域时写下的职责。
2. **判定顺序**（10–24）：历史显式意志 → 文件命中 → 粘滞 → 兜底主 agent。
3. **误路由可纠正**（26–30）：路由准确率不必 99%——接手方发现"不是我的活"时用 `route_to` 转走，只付一跳代价。

**重要**（12–15）：**没有任何"预约下一轮"的入口**——`switch_view` 工具已删。规则只产出**起手建议**
（`route_hint`），真正定归属的是"这一轮实际是谁在做"（轮上的 `active_view`）。

---

# §2 条目查找（37–58）

```python
def _entries(registry: Optional[Iterable[dict]]) -> list[dict]:    # 37
    return [e for e in (registry or []) if isinstance(e, dict) and e.get("name")]  # 38

def _find(registry: Optional[Iterable[dict]], ref: str) -> Optional[dict]:  # 41
    """按 id 或名字查注册表条目（路由产物统一给**名字**，与域树口径一致）。"""
    want = str(ref or "").strip()                                 # 43
    if not want:                                                  # 44
        return None                                               # 45
    for entry in _entries(registry):                              # 46
        if want in (str(entry.get("id") or ""), str(entry.get("name") or "")):  # 47
            return entry                                          # 48
        if want.lower() == str(entry.get("id") or "").lower():    # 49
            return entry                                          # 50
    return None                                                   # 51

def resolve_agent(registry: Optional[Iterable[dict]], ref: str) -> Optional[dict]:  # 54–56
    """按 id 或名字解析注册表条目（显式转交的落点判定，公开入口）。"""
    return _find(_entries(registry), ref)                         # 58
```

**三个查找函数**：
- `_entries`：过滤出有 name 的条目；
- `_find`：按 id 或名字查（路由产物统一给**名字**）；
- `resolve_agent`：公开入口（显式转交的落点判定）。

---

# §3 文件命中（61–122）

## 3.1 `_needles`（61–90）——文件域 → 可找的串

```python
def _needles(file_domains: Iterable[str], extra_files: Iterable[str] = ()) -> list[str]:  # 61
    """文件域 → 可在用户消息里直接找的串。

    取三种形态（都在"能指向一处"的前提下尽量宽松）：
    * **完整路径**（`src/wovra/tools/`）——最精确；
    * **目录尾段带斜杠**（`tools/`）——用户常说「tools 里那个」；
    * **带扩展名的文件名**（`safety.py`）——来自 `file_domains` 里的具体
      文件，或材料侧给的 `extra_files`。

    **不收**裸的无扩展名目录末段（`tools`）：中文对话里太容易误命中。
    """
    out: list[str] = []                                           # 74
    def _add(token: str) -> None:                                 # 76
        if token and token not in out:                            # 77
            out.append(token)                                     # 78
    for raw in list(file_domains or []) + list(extra_files or []):  # 80
        path = str(raw).strip().strip("/").replace("\\", "/")     # 81
        if not path: continue                                    # 82–83
        _add(path)                                                # 84
        tail = path.rsplit("/", 1)[-1]                            # 85
        if "." in tail:                                           # 86
            _add(tail)                     # 具体文件：文件名形态    # 87
        elif len(tail) >= 3:                                      # 88
            _add(tail + "/")               # 目录：尾段带斜杠      # 89
    return out                                                    # 90
```

**文件域 → 可在用户消息里直接找的串**，取三种形态：
- **完整路径**（`src/wovra/tools/`）——最精确；
- **目录尾段带斜杠**（`tools/`）——用户常说"tools 里那个"；只在目录名长度 ≥3 时收录（`src/`、`tests/`
  这类泛目录仍可能误伤）；
- **带扩展名的文件名**（`safety.py`）。

**不收裸的无扩展名目录末段**（`tools`）：中文对话里太容易误命中。

## 3.2 `match_domains`（93–122）

```python
def match_domains(text: str, registry=None, file_hints=None) -> list[str]:  # 93–97
    """用户消息文件命中的域名列表（保序、去重；多命中由调用方处置）。

    `file_hints` = 域 → 该域名下**真实出现过的文件**（材料侧机械统计）；
    它让「safety.py 加个白名单」这种只提文件名、不写路径的说法也能命中。
    """
    flat = str(text or "").replace("\\", "/")                     # 104
    if not flat:                                                  # 105
        return []                                                 # 106
    hints = file_hints or {}                                      # 107
    hits: list[str] = []                                          # 108
    for entry in _entries(registry):                              # 109
        if str(entry.get("id")) == MAIN_AGENT_ID:                 # 110
            continue  # 主 agent 的文件域是"别人的补集"，不参与命中  # 111
        needles = _needles(entry.get("file_domains") or [],       # 112
                           hints.get(str(entry.get("name"))) or [])  # 113–114
        for needle in needles:                                    # 116
            if needle and needle in flat:                         # 117
                name = str(entry["name"])                         # 118
                if name not in hits:                              # 119
                    hits.append(name)                             # 120
                break                                             # 121
    return hits                                                   # 122
```

**用户消息文件命中的域名列表**（保序、去重）。`file_hints`（域 → 真实出现过的文件）让"只提文件名"的说法
也能命中。**主 agent 不参与命中**（110–111）：它的文件域是"别人的补集"。

---

# §4 `route`（125–183）——判定顺序

```python
def route(user_input: str, registry=None, *, sticky="", explicit="", file_hints=None) -> dict:  # 125–132
    """给这一轮定一个视图。返回 `{"view", "reason", "matched"}`。

    `view` 恒为注册表里的名字（兜底 `"A"` = 主 agent）；`reason` 是给
    history 留痕的一句话。
    """
    entries = _entries(registry)                                  # 138
    if not entries:                                               # 139
        return {"view": MAIN_AGENT_ID, "reason": "无注册表条目，交主 agent", "matched": []}  # 140
    # 1. 显式转交
    target = _find(entries, explicit)                             # 143
    if target is not None:                                        # 144
        return {"view": str(target["name"]), "reason": f"显式转交 → …", "matched": []}  # 145–149
    # 2. 文件命中
    hits = match_domains(user_input, entries, file_hints)         # 152
    if len(hits) == 1:                                            # 153
        entry = _find(entries, hits[0])                           # 154
        return {"view": str(entry["name"]), "reason": f"文件命中：{hits[0]}", "matched": hits}  # 155–159
    if len(hits) > 1:                                             # 160
        # 多域命中不猜 → 交主 agent，由它挑关联最大的转出            # 161–164
        return {"view": MAIN_AGENT_ID, "reason": f"多域命中（…）→ 交主 agent…", "matched": hits}  # 165–171
    # 3. 粘滞
    stay = _find(entries, sticky)                                 # 174
    if stay is not None and str(stay.get("id")) != MAIN_AGENT_ID:  # 175
        return {"view": str(stay["name"]), "reason": f"粘滞：延续上一轮视图 …", "matched": []}  # 176–180
    # 4. 兜底
    return {"view": MAIN_AGENT_ID, "reason": "无命中，交主 agent", "matched": []}  # 183
```

**给这一轮定视图**，返回 `{"view", "reason", "matched"}`。**判定顺序**（逐步降级）：

| 顺序 | 判据 | 结果 |
|---|---|---|
| 1 | 显式转交（`explicit`，只服务历史数据） | 转给目标 |
| 2 | 文件命中（单个） | 转给命中域 |
| 2' | 文件命中（多个） | **交主 agent**，由它挑关联最大的转出 |
| 3 | 粘滞（上一轮视图） | 留在上一轮 |
| 4 | 兜底 | 主 agent |

**注意 135 注释**：`view` 恒为注册表里的**名字**（注释里写"兜底 `"A"`"是旧口径笔误——代码是 `MAIN_AGENT_ID` = `"Main"`）。

---

# §5 `responsibility_lines`（186–212）——全局职责表

```python
def responsibility_lines(registry: Optional[Iterable[dict]]) -> list[str]:  # 186（非逐字：192–196 渲染口径段省略）
    """全局职责表（注册表机械渲染，一行一条；零 LLM）。

    这是**跨 agent 的唯一公共信息**：路由只读它，主 agent 也只看得到它
    （隔离第一）。故它必须自足——id、名字、**具体文件**、一句话职责、状态。
    …（192–196 渲染口径段省略，见下文要点）
    """
    lines: list[str] = []                                          # 198
    for entry in _entries(registry):                               # 199
        files = [str(f) for f in (entry.get("files") or []) if str(f).strip()]  # 200
        if files:                                                  # 201
            shown = "、".join(files[:8]) + ("…" if len(files) > 8 else "")  # 202
            fds = f"{shown}（共 {len(files)} 个）" if len(files) > 1 else shown  # 203
        else:                                                      # 204
            fds = "、".join(str(f) for f in (entry.get("file_domains") or [])) or "未划定"  # 205
        desc = str(entry.get("description") or "").strip()         # 206
        status = str(entry.get("status") or "dormant")             # 207
        lines.append(                                              # 208
            f"- {entry.get('id')}（{entry.get('name')}）：{desc or '（无描述）'}"
            f"｜维护文件：{fds}｜状态：{status}"                      # 209–210
        )                                                          # 211
    return lines                                                   # 212
```

**全局职责表**（跨 agent 唯一公共信息）：路由只读它，主 agent 也只看得到它——故必须自足（id/名字/具体文件/一句话职责/状态）。

**渲染口径（2026-09-13 收紧）**（192–196）：文件清单取**新口径 `files`**，只为老产物退回 `file_domains`
前缀。此前只渲染 `file_domains`，而新分域产物把它留空 → 表上写"未划定" → **主 agent 看不到各域到底管
哪些文件**，路由判断缺一半依据。

---

# §6 `identity_card`（215–293）——身份与约束段

## 6.1 主 agent 分支（215–251）

```python
def identity_card(name: str, registry: Optional[Iterable[dict]]) -> list[str]:  # 215
    """本视图的身份与约束段（第 3 段；只含自己的职责，不含别人的内容）。

    **主 agent 先判**（2026-09-12 修正）：注册表里恒有 `A` 条目，若先查
    注册表，主 agent 会拿到与子域同款的通用卡片——它的路由纪律（本职是
    转发不是干活）就永远下发不出去，等于机制在、纪律缺席。
    """
    if str(name) == MAIN_AGENT_ID:                                 # 222
        return [
            …（224–227 注释省略：旧文案"路由器 + 兜底执行者"与现行机制相反）
            f"[当前身份] {MAIN_AGENT_ID}（主agent）：**只做路由，不干活**。…"  # 228–250（非逐字）
        ]
```

**主 agent 先判**（218–221）：注册表里恒有 `A` 条目，若先查注册表，主 agent 会拿到与子域同款的通用卡片——
它的路由纪律（本职是转发不是干活）就永远下发不出去。

**主 agent 的四条纪律 + 一条总纲**（228–250）：
- 总纲：**只做路由，不干活**（2026-09-17 用户口径："主 agent 不可以干任何活，除了路由，不然会污染上下文"）；
- 0. **先看关联**（续说优先沿用上一轮的域）；
- 1. 落得到 → `route_to` 把**用户原话**转给它，然后就此停手；
- 2. **读也算活**（要动某域文件哪怕读一眼也转交）；
- 3. **没有主的新活** → `route_to(agent="new")` 就地起一个；
- 4. **只有一类留给你**：完全不碰文件的对话。

## 6.2 子 agent 分支（252–293）

```python
    entry = _find(registry, name)                                  # 252
    if entry is None:                                              # 253
        return [f"[当前身份] {name}（注册表无此条目——请核对分域产物）"]  # 254
    …（255–260 注释省略：归属读 `files` 口径，见下文要点）             # 255–260
    owned = [str(f) for f in (entry.get("files") or []) if str(f).strip()]  # 261
    if not owned:                                                  # 262
        owned = [str(f) for f in (entry.get("file_domains") or []) if str(f).strip()]  # 263
    fds = "、".join(owned) or "未划定"                               # 264
    lines = [f"[当前身份] {entry.get('id')}（{entry.get('name')}）：{entry.get('description') or '（无描述）'}"]  # 265–268
    if entry.get("goal"):                                          # 269
        lines.append(f"目标：{entry['goal']}")                      # 270
    lines.append(f"**你的文件**（这几个文件你能读写改删，别人的只读）：{fds}")  # 271
    …（272–275 注释省略：V4 上下文为全体共享一份，见下文要点）         # 272–275
    lines.append("上下文纪律：历史是**全体共享的一份**…按职责域分的只有**文件归属**…")  # 276–279（非逐字）
    lines.append("**接活判据（只看交付物落在哪…）**：…")              # 281–292（非逐字）
    return lines                                                   # 293
```

**子 agent 的身份卡**：
- **归属读 `files`**（255–260 注释）：V4 落地把归宿写在 `files` 里（`file_domains` 是旧链路前缀式口径）。
  此前只读 `file_domains` → 身份卡永远显示"未划定"，已归域的 agent 会把自己活转出去（实测 R5：主 agent
  转给 A，A 又转了一次，转完就收尾，**没人干活**）。
- **上下文纪律**（272–280）：V4 的历史是**全体共享的一份**——按职责域分的只有**文件归属**。
- **接活判据**（281–292）：只看交付物落在哪：①产出主要在**我的**文件域 → 就地干；②产出**整个**落在
  别人域 → 一上手就转；③拿不准 → 就地干（转走一轮是一整轮时间，留错地方只是体量记录偏一点）。

---

# §7 【附录 A】函数索引

| 函数 | 定义处 | 摊开节 | 一句话 |
|---|---|---|---|
| `_entries` | 37 | §2 | 过滤有 name 的条目 |
| `_find` | 41 | §2 | 按 id/名字查 |
| `resolve_agent` | 54 | §2 | 公开解析入口 |
| `_needles` | 61 | §3.1 | 文件域 → 可找的串 |
| `match_domains` | 93 | §3.2 | 用户消息文件命中 |
| `route` | 125 | §4 | 判定顺序（四步） |
| `responsibility_lines` | 186 | §5 | 全局职责表 |
| `identity_card` | 215 | §6 | 身份与约束段 |
