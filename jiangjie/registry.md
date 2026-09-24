# `src/wovra/registry.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 按行号逐行解释 agent 注册表（874 行），含自定义函数摊开
>
> **行号基准**：2026-09-22 工作区版本（`registry.py` 874 行）。行内行号会随并行改动漂移，
> **以函数名与节号为准**。
>
> **这一文件的角色**：agent 注册表 = **域树 → agent 条目的机械翻译**（零 LLM）。
> 分域分析（`maintenance._split_rounds`）让模型画树（语义归模型），这里把树翻译成
> 注册表条目（机械归机制）。**注册表是 agent 体系的真相来源**：路由、执行者索引、
> 文件归属、界面全部读它。
>
> 配套：`jiangjie/README.md`（总纲，本篇是 A2）、`jiangjie/task.md`（已读，`Task.registry` 就是
> 这里产出的条目列表）。

---

## 目录

| 节 | 行号 | 内容 |
|---|---|---|
| §1 | 1–43 | 模块 docstring 与 ID 体系 |
| §2 | 46–80 | `top_id` / `migrate_legacy_id`（ID 生成与迁移） |
| §3 | 84–154 | 查询工具（条目文件/前缀/归属） |
| §4 | 157–248 | fork 标记 / 顶层 ID / 公共文件 / 文件归属 |
| §5 | 251–309 | `split_defects`（分域产物机械校验） |
| §6 | 312–447 | `build_entries`（域树 → 条目） |
| §7 | 457–522 | `migrate_agent_ids`（ID 体系迁移） |
| §8 | 525–555 | `latest_domains` / `domains_digest` |
| §9 | 558–638 | `backfill` / `merge_same_name_entries` |
| §10 | 641–734 | 归属结算（`settle_ownership`/`reinstate_claims`） |
| §11 | 737–762 | `registry_defects`（跨条目互斥体检） |
| §12 | 765–874 | 落地（`project_merge`/`land`/`merge_into`） |
| §13 | — | 附录：函数索引 |
| §14 | — | 附录：关键概念（F2/F3/F5、两级替换） |

---

# §1 模块 docstring 与 ID 体系（1–43）

```python
"""注册表：Agent = 条目 + 上下文视图 + 路由规则（机制三）。

**为什么是纯函数、零 LLM**：`context-differentiation-runtime.md` 定调
"不是先有 Agent 再分配上下文，而是先有真实工作，从上下文的自然分化中
产生 Agent"。分域分析（`_split_rounds`）已经在做语义判断并产出域树
（`domains`）；把它们变成注册表条目是**机械翻译**——语义归模型、体量
归机制，同一条原则在组织层的落点。
"""                                                            # 1–7
```

**核心思想**：不是先有 Agent 再分配上下文，而是**先有真实工作，从上下文的自然分化中产生 Agent**。
分域让模型画树（语义归模型），注册表把树翻译成条目（机械归机制）——**这是"语义归模型、机械归机制"
在组织层的落点**。

## 1.1 ID 体系（9–30）

```python
## 路径 ID 体系（2026-09-12 用户拍板改版）

路径 ID 是**职责路径，不是管理树**：管理关系永远只有"主 agent 直管所有
子 agent"这一层，ID 只表达职责粒度。旧体系把主 agent 占成 `A`，于是第一次
分域产出的是 `A-1`、`A-2`…（看起来像"主 agent 的子目录"），再分一层成
`A-1-1` —— 与 `docs/思考内容与AI对话.md` §五（"A = 大类、A-1 = 子类"）正好
差一级。新体系：

```text
Main                     主 agent（不再占字母）
├── A   ← 第一次分域的顶层域（A、B、C…）
│    └── A-1、A-2          A 满了以后在 A 内部再分一层
└── B
     └── B-1
```

顶层域按出现顺序取字母（1→`A`、26→`Z`、27→`AA`，Excel 式无上限）；子域在
父 ID 后接 `-序号`。旧会话由 `migrate_legacy_id` + `Task.load` 的加载期迁移
一次性搬过来（见 `AGENT_ID_SCHEME`）。

幂等：同一批分域产物重复 promote（崩溃补做、重启重放）只更新既有
条目，不重复追加——注册表是"现状的投影"，不是事件流水。
"""                                                            # 9–30
```

**三个关键决定**：
1. **路径 ID 是职责路径，不是管理树**——管理关系永远只有"主 agent 直管所有子 agent"这一层，ID 只表达职责粒度。
2. **旧体系差一级**：旧把主 agent 占成 `A`，分域产物是 `A-1`/`A-2`；新体系主 agent = `Main`，顶层域 = `A/B/C…`。
3. **幂等**：同一批产物重复 promote 只更新既有条目——注册表是"现状的投影"，不是事件流水。

## 1.2 三个常量（36–43）

```python
MAIN_AGENT_ID = "Main"                                          # 36
LEGACY_MAIN_AGENT_ID = "A"                                       # 39
AGENT_ID_SCHEME = 2                                              # 43
```

| 常量 | 值 | 含义 |
|---|---|---|
| `MAIN_AGENT_ID` | `"Main"` | **哨兵 ID**（不是显示名"主agent"） |
| `LEGACY_MAIN_AGENT_ID` | `"A"` | 旧体系主 agent 标签（迁移用） |
| `AGENT_ID_SCHEME` | 2 | ID 体系版本（1 旧 / 2 新），落盘在 `Task.agent_id_scheme` |

---

# §2 ID 生成与迁移（46–80）

## 2.1 `top_id`（46–58）——Excel 式字母 ID

```python
def top_id(index: int) -> str:                                   # 46
    """顶层域的字母 ID：1→`A`、26→`Z`、27→`AA`（Excel 式，无上限）。"""
    try:                                                         # 48
        n = int(index)                                           # 49
    except (TypeError, ValueError):                              # 50
        n = 1                                                    # 51
    if n < 1:                                                    # 52
        n = 1                                                    # 53
    out = ""                                                     # 54
    while n > 0:                                                 # 55
        n, rem = divmod(n - 1, 26)                               # 56
        out = chr(ord("A") + rem) + out                          # 57
    return out                                                   # 58
```

**Excel 列号算法**：`1→A`、`26→Z`、`27→AA`（无上限）。核心是 56 行 `divmod(n-1, 26)`——**减 1 再取模**
让 `26→Z`（而不是 `A0`）。

## 2.2 `migrate_legacy_id`（61–80）——旧 ID → 新 ID

```python
def migrate_legacy_id(path_id: str) -> str:                      # 61
    """旧路径 ID → 新路径 ID（纯函数；**只能对旧体系数据调用一次**）。

    * `A`（主 agent）→ `Main`；
    * `A-<k>[-<m>…]` → `<字母 k>` + 余下的 `-m…`（`A-1-2` → `A-2`）。

    形状不认识（已经是新体系、或纯名字）时原样返回——故对同一份数据重复
    调用**不保证幂等**（`A-1` 在新体系里是"域 A 的子域 1"，再迁一次会被
    读成"域 A"），所以调用方必须先看 `Task.agent_id_scheme`。
    """
    old = str(path_id or "").strip()                             # 72
    if not old:                                                  # 73
        return old                                               # 74
    if old == LEGACY_MAIN_AGENT_ID:                              # 75
        return MAIN_AGENT_ID                                     # 76
    parts = old.split("-")                                       # 77
    if parts[0] != LEGACY_MAIN_AGENT_ID or len(parts) < 2 or not parts[1].isdigit():  # 78
        return old                                               # 79
    return "-".join([top_id(int(parts[1]))] + parts[2:])         # 80
```

**转换规则**：
- `A`（主 agent）→ `Main`（75–76）；
- `A-<k>[-<m>…]` → `<字母 k>` + 余下的 `-m…`（如 `A-1-2` → `A-2`，80）；
- 形状不认识（已是新体系/纯名字）→ 原样返回（78–79）。

**⚠ 不保证幂等**（67–70 注释）：`A-1` 在新体系里是"域 A 的子域 1"，再迁一次会被读成"域 A"。
**调用方必须先看 `Task.agent_id_scheme`**（`task.py` 的加载期迁移只在 `scheme < 2` 时做一次）。

---

# §3 查询工具（84–154）

## 3.1 `_index_by_name` / `_children_of`（84–97）

```python
def _index_by_name(domains: list[dict]) -> dict[str, dict]:       # 84
    out: dict[str, dict] = {}                                     # 85
    for d in domains:                                             # 86
        if isinstance(d, dict) and d.get("name"):                 # 87
            out[str(d["name"])] = d                               # 88
    return out                                                    # 89

def _children_of(name: str, domains: list[dict]) -> list[dict]:    # 92
    out = []                                                      # 93
    for d in domains:                                             # 94
        if isinstance(d, dict) and str(d.get("parent") or "") == name:  # 95
            out.append(d)                                         # 96
    return out                                                    # 97
```

**两个内部小工具**：按名字建索引（84–89）、按 parent 找子节点（92–97）。**注意域树的 `parent` 字段
存的是名字**（95 行 `d.get("parent")`），不是 ID。

## 3.2 三种文件清单（100–137）

```python
def entry_files(entry: dict) -> list[str]:                        # 100
    """条目维护的**具体文件清单**（2026-09-12 新口径：归属按文件，不看路径）。

    2026-09-14：也认**叶子节点**的单文件字段（`file`——树里一个文件一个叶子）。
    """
    out: list[str] = []                                           # 105
    single = str(entry.get("file") or "").strip().strip("/")      # 106
    if single:                                                    # 107
        out.append(single)                                        # 108
    for f in entry.get("files") or []:                            # 109
        rel = str(f).strip().strip("/")                           # 110
        if rel:                                                   # 111
            out.append(rel)                                       # 112
    return out                                                    # 113

def entry_prefixes(entry: dict) -> list[str]:                      # 116
    """条目上的**历史路径前缀**（老分域产物只有 file_domains，按前缀匹配）。"""
    out: list[str] = []                                           # 118
    for f in entry.get("file_domains") or []:                     # 119
        rel = str(f).strip().strip("/")                           # 120
        if rel:                                                   # 121
            out.append(rel)                                       # 122
    return out                                                    # 123

def entry_history(entry: dict) -> list[str]:                       # 126
    """条目下的**历史文件**（被重构替代/只读/已删）——不是分域单元。…"""
    out: list[str] = []                                           # 132
    for f in entry.get("history_files") or []:                    # 133
        rel = str(f).strip().strip("/")                           # 134
        if rel:                                                   # 135
            out.append(rel)                                       # 136
    return out                                                    # 137
```

**三种文件清单（注意区分）**：

| 函数 | 读哪个字段 | 语义 |
|---|---|---|
| `entry_files` | `file`（叶子单文件）+ `files` | **具体文件**（新口径，精确匹配） |
| `entry_prefixes` | `file_domains` | **历史路径前缀**（老产物，前缀匹配） |
| `entry_history` | `history_files` | **历史文件**（被取代/只读/已删，只读有主） |

**这是整个归属体系的基石**——`files` 精确清单优先，`file_domains` 是历史兼容读取。

## 3.3 `file_owned_by`（140–154）——文件归属判定

```python
def file_owned_by(entry: dict, rel: str) -> bool:                 # 140
    """这个文件是不是该条目维护的（清单优先，历史前缀兜底）。

    2026-09-14：路径匹配走 `pathmatch`（精确 → 路径边界后缀 → 唯一同名；
    目录前缀按前缀归属）——模型抄的路径形态（带工作区前缀/绝对路径/./）
    不影响归属判断。
    """
    want = str(rel or "").strip()                                 # 147
    if not want:                                                  # 148
        return False                                              # 149
    from . import pathmatch as pathmatch_module                   # 150
    if pathmatch_module.matches(want, entry_files(entry)):         # 151
        return True                                               # 152
    return any(pathmatch_module.entry_matches(want, p)            # 153
               for p in entry_prefixes(entry))                    # 154
```

**归属判定两级**：精确清单用 `pathmatch.matches`（151），历史前缀用 `entry_matches`（153）。
**为什么用 `pathmatch`**（143–146）：模型抄的路径形态（带工作区前缀/绝对路径/`./`）不影响归属判断。
**懒 import**（150）：延迟导入（源码未注明理由；pathmatch.py 不 import 任何 wovra 模块）。

---

# §4 fork / 顶层 ID / 公共文件 / 文件归属（157–248）

## 4.1 `mark_forked`（157–175）——激活标记

```python
def mark_forked(registry: Iterable[dict] | None, view: str, seq: int) -> Optional[str]:  # 157
    """把某个 agent 标成"在 R{seq} 首次激活（fork）"（零 LLM）。

    用户口径（§3.8）：**未激活的 agent 不持有自己的上下文**（它看到的就是公共上下文，零成本
    待命）；**首次激活＝fork**——公共上下文快照 ＋ 自己的职责 ＋ 本轮输入，从这一刻起只追加，
    成为它自己稳定的前缀。`forked_at` 记的就是这个时刻的轮号（0/缺失 ＝ 还没激活）。
    """
    want = str(view or "").strip()                                 # 164
    if not want:                                                   # 165
        return None                                                # 166
    for entry in registry or []:                                   # 167
        if not isinstance(entry, dict):                            # 168
            continue                                               # 169
        if want in (str(entry.get("id") or ""), str(entry.get("name") or "")):  # 170
            if int(entry.get("forked_at") or 0) <= 0:              # 171
                entry["forked_at"] = int(seq or 0)                 # 172
                return str(entry.get("id") or "")                  # 173
            return None                      # 已经 fork 过：前缀从那时起就稳定了  # 174
    return None                                                    # 175
```

**这就是"首次激活 = fork"的实现**（装配层 `_fork_baseline` 读 `forked_at`）：
- 按 id 或 name 找条目（170）；
- `forked_at <= 0`（还没激活）→ 写入当前轮号，返回条目 id（171–173）；
- **已经 fork 过 → 返回 None 不动**（174）——前缀从那时起就稳定了。

**注意 170**：`want in (id, name)`——**两种形态都认**（呼应装配文档里"active_view 形态不统一"的隐患）。

## 4.2 `next_free_top_id`（178–189）

```python
def next_free_top_id(registry: Iterable[dict] | None) -> str:      # 178
    """下一个没被占用的顶层字母 ID（`A`/`B`/…；零 LLM）。

    给"就地新建"（spawn，2026-09-17 用户口径）用：无主的活当场起一个 agent 时，它需要
    一个**稳定的身份**（名字可以后补，id 不能乱给——路由、账本、执行者索引都认它）。
    """
    used = {str(e.get("id")) for e in (registry or []) if isinstance(e, dict)}  # 184
    for i in range(1, 1000):                                       # 185
        candidate = top_id(i)                                      # 186
        if candidate not in used:                                  # 187
            return candidate                                       # 188
    return top_id(len(used) + 1)                                   # 189
```

**找下一个空闲顶层字母**：从 `A` 开始找第一个没被占用的。**给 `route_to(agent="new")` 用**——无主的活
当场起一个 agent 需要稳定身份（名字可以后补，id 不能乱给）。

## 4.3 公共文件（192–220）

```python
PUBLIC_FILE_LABEL = "公共"                                        # 192

def is_public_file(public_files: Iterable[str] | None, rel: str) -> bool:  # 195
    """这个文件是不是**公共文件**（还没被任何节点认领，谁都能先动手）。

    用户口径（2026-09-18）：结构树漏认的活性文件不再让整批分域作废，而是进
    "公共文件"区——**所有 agent 都有全权**；谁第一次写/改它，所有权就归谁。

    匹配认两种写法（与节点范围声明同口径）：**具体文件**（`docs/notes.md`，
    走 `pathmatch.matches`，容忍路径写法差异）与**目录前缀**（`output/`，
    走 `pathmatch.under`）。
    """
    from . import pathmatch as pathmatch_module                   # 205
    want = str(rel or "").strip().strip("/")                      # 206
    if not want:                                                  # 207
        return False                                              # 208
    for item in (public_files or []):                             # 209
        p = str(item or "").strip().strip("/")                    # 210
        if not p:                                                 # 211
            continue                                              # 212
        if "/" not in p.rsplit("/", 1)[-1] and "." not in p.rsplit("/", 1)[-1]:  # 213
            # 末段没有扩展名 → 目录（与 `_bind_files_by_path` 的 scopes_of 同判据）
            if pathmatch_module.under(want, p):                    # 215
                return True                                       # 216
            continue                                              # 217
        if pathmatch_module.matches(want, [p]):                   # 218
            return True                                           # 219
    return False                                                  # 220
```

**公共文件区**（2026-09-18 用户口径）：结构树漏认的活性文件不再让整批分域作废，进"公共文件"区——
**所有 agent 都有全权**；谁第一次写/改它，所有权就归谁。
**匹配认两种写法**（213）：末段没有扩展名 → 目录前缀（`pathmatch.under`）；否则具体文件（`matches`）。

## 4.4 `owner_of_file`（223–248）——文件归谁

```python
def owner_of_file(registry: Iterable[dict] | None, rel: str,
                  public_files: Iterable[str] | None = None) -> Optional[str]:  # 223–226
    """文件归谁：**精确清单优先**，其次最长前缀（历史产物），最后**公共区**。

    返回拥有者的展示串（`id（name）`）；在公共区里返回 `PUBLIC_FILE_LABEL`
    （谁都能动，首次写者得所有权）；其余无人认领返回 None。
    """
    want = str(rel or "").strip().strip("/")                      # 232
    if not want:                                                  # 233
        return None                                               # 234
    best: tuple[int, dict] | None = None                          # 235
    for entry in registry or []:                                  # 236
        if not isinstance(entry, dict) or not entry.get("name"):  # 237
            continue                                              # 238
        if want in entry_files(entry):                            # 239
            return f"{entry.get('id')}（{entry.get('name')}）"     # 240
        for prefix in entry_prefixes(entry):                      # 241
            if want == prefix or want.startswith(prefix + "/"):   # 242
                if best is None or len(prefix) > best[0]:         # 243
                    best = (len(prefix), entry)                   # 244
    if best is None:                                              # 245
        return PUBLIC_FILE_LABEL if is_public_file(public_files, want) else None  # 246
    entry = best[1]                                               # 247
    return f"{entry.get('id')}（{entry.get('name')}）"             # 248
```

**归属优先级三级**（227 注释）：
1. **精确清单**（239）——`want in entry_files(entry)` → 立即返回；
2. **最长前缀**（241–244）——历史产物 `file_domains` 前缀，取**最长**的；
3. **公共区**（245–246）——谁都能动。

**返回展示串** `id（name）`（不是纯 id）——给人看/给界面用的格式。

---

# §5 `split_defects`（251–309）——分域产物的机械校验

```python
def split_defects(domains, files, history_files=None) -> list[str]:  # 251–255
    """分域产物的**机械缺陷**（F2 互斥 / F3 完备）——有缺陷就拒收，不静默兜底。

    用户口径（2026-09-12，worklog §62）：

    * **F2**：一个文件不可能两个子 agent 共同维护——任意两个域命中同一个文件
      就是缺陷（按文件清单与历史前缀两种表达都查，前缀重叠如 `src/` 与
      `src/wovra/` 也算）；
    * **F3**：被分域者名下的文件必须 **100% 分完**——每个现有文件都得恰好一个归宿；
    * **结构**：域必须给出它维护的文件（空域 = 没说要管什么）。

    返回缺陷描述列表（空 = 通过）。调用方（promote 入口）据此**拒收 + 停 + 报错**。
    """
    entries = build_entries(domains)                                # 269
    defects: list[str] = []                                         # 270
    if not entries:                                                 # 271
        return defects                                              # 272
    domains = [d for d in (domains or [])                           # 274
               if isinstance(d, dict) and not d.get("main_agent")]  # 275
    all_files = [str(f).strip().strip("/") for f in (files or []) if str(f).strip()]  # 276
    has_children = {str(e.get("parent") or "") for e in entries if e.get("parent")}  # 280
    for entry in entries:                                           # 281
        name = f"{entry.get('id')}（{entry.get('name')}）"            # 282
        if (not entry_files(entry) and not entry_prefixes(entry)    # 283
                and str(entry.get("name") or "") not in has_children):  # 284
            defects.append(f"空域：{name} 没有给任何文件清单——不知道它维护什么")  # 285
        if len(all_files) and (entry_files(entry) or entry_prefixes(entry)):  # 287
            hits = [f for f in all_files if file_owned_by(entry, f)]  # 288
            if not hits:                                            # 289
                defects.append(f"空域：{name} 的文件清单没有命中任何现有文件")  # 290
    for path in all_files:                                          # 291
        owners = [f"{e.get('id')}（{e.get('name')}）" for e in entries  # 292
                  if file_owned_by(e, path)]                        # 293
        if len(owners) > 1:                                         # 294
            defects.append(                                          # 295
                f"重叠：{path} 同时被 " + "、".join(owners) + " 认领"
                "（一个文件只能属于一个域）"                            # 297
            )                                                       # 298
    return defects                                                  # 309
```

**这是分域产物的"根基错误直接停"门**（267 注释：用户原话"有些错误是根基，其错了，测试无意义"）：
- **F2 互斥**（291–298）：一个文件同时被两个域认领 = 缺陷（按文件清单与历史前缀都查，前缀重叠也算）。
- **F3 完备**：被分域者名下的文件必须 100% 分完。
- **结构**（281–290）：域必须给出它维护的文件（空域 = 没说要管什么）。

**注意两处"不再"**：
- 299–302：**未覆盖不再算缺陷**——`_bind_files_by_path` 已把每个活性文件机械分给某个节点，到这一步还"没人认领"只可能是调用方没走绑定（报出来只让整批白算）。
- 303–308：**非 LIVE（历史）文件的落点不再由这里判定**——历史文件是"结论的载体"，不是冲突源；Runtime 机械挂载。

---

# §6 `build_entries`（312–447）——域树 → 注册表条目

## 6.1 选层规则（312–372）

```python
def build_entries(domains, parent_id: str = "") -> list[dict]:      # 312–314
    """把分域产物翻译成注册表条目（纯函数，零 LLM）。

    **两级、分域层登记**（2026-09-12 用户拍板，worklog §63）：
    产物是一棵**架构**（LIVE 文件按相关性合并成小域→大域，叶子是文件块）。
    注册的 agent = **能形成有效分域的那一层**的节点，**平级**登记；被分域的
    那个域（`parent_id`）随之**消失**（两级替换：A 分域 → A-1、A-2，A 不再存在）。
    """
    domains = [d for d in (domains or []) if isinstance(d, dict) and d.get("name")]  # 332
    if not domains:                                                 # 333
        return []                                                   # 334
    if any(d.get("runtime_auto") for d in domains):                 # 341
        domains = [d for d in domains if not d.get("runtime_auto")]  # 342
        if not domains:                                             # 343
            return []                                               # 344
    by_name = _index_by_name(domains)                               # 345
    roots = [                                                       # 347
        d for d in domains                                          # 348
        if not str(d.get("parent") or "").strip()                   # 349
        or str(d.get("parent")).strip() not in by_name              # 350
    ]                                                               # 351
    if not roots:                                                   # 352
        roots = domains[:1]                                         # 356
    level = list(roots)                                             # 357
    seen_levels: set[str] = set()                                   # 363
    while len(level) == 1:                                          # 364
        name = str(level[0].get("name") or "")                      # 365
        if not name or name in seen_levels:                         # 366
            break                         # 环/重名：停在这里，别死转  # 367
        seen_levels.add(name)                                       # 368
        kids = _children_of(name, domains)                          # 369
        if not kids:                                                # 370
            break                                                   # 371
        level = list(kids)                                          # 372
```

**关键概念"选层"**（358–362 注释，2026-09-14 用户拍板）：
- **顶层 >1 → 在顶层分域**；
- **顶层 ==1 → 往下取第一个 >1 的层分域**；
- 最低到 LIVE 层（叶子 = 单个活性文件；链到底仍只有 1 个叶子就按它收口）。

**"两级替换"**（317–320）：注册的 agent = 能形成有效分域的那一层的节点，**平级登记**；被分域的域
（`parent_id`）随之消失（A 分域 → A-1、A-2，A 不再存在）。

**几个兜底**：
- **`runtime_auto` 桶不生成 agent**（335–344）：那是"没人认领的文件"按目录先接住的机械桶，让它们参与
  选层会**凭空多出几个子 agent**；它们的文件仍在覆盖之内。
- **parent 指向不存在的域 → 视为顶层**（346–351）：脏数据兜底。
- **没有天然根 → 取第一个**（352–356）：成环时"信息不切开、不丢块"比树形好看重要。
- **环/重名 → 停**（363–372）：别死转。

## 6.2 子树收集与条目生成（374–447）

```python
    def subtree(node: dict) -> tuple[list[str], list[str], list[str], dict]:
        """子树里的 (LIVE 文件, 历史文件, 约束, 文件描述)。"""
        files: list[str] = []                                      # 376
        hist: list[str] = []                                       # 377
        cons: list[str] = []                                       # 378
        notes: dict[str, str] = {}                                 # 379
        seen: set[str] = set()                                     # 380
        def walk(n: dict) -> None:                                 # 382
            name = str(n.get("name") or "")                        # 383
            if not name or name in seen:                           # 384
                return                        # 环/重复名截断        # 385
            seen.add(name)                                         # 386
            if n.get("file"):                 # 叶子：一个文件一个叶子（2026-09-14）  # 387
                files.append(str(n["file"]))                       # 388
            files.extend(str(f) for f in (n.get("files") or []))   # 389
            hist.extend(str(f) for f in (n.get("history_files") or []))  # 390
            cons.extend(str(c) for c in (n.get("constraints") or []))  # 391
            for k, v in (n.get("file_notes") or {}).items():       # 392
                if str(k).strip() and str(v).strip():              # 393
                    notes[str(k).strip()] = " ".join(str(v).split())[:30]  # 394
            for child in _children_of(name, domains):              # 395
                walk(child)                                        # 396
        walk(node)                                                 # 398
        uniq: list[str] = []                                       # 400
        for f in files:                                            # 401
            if f and f not in uniq:                                # 402
                uniq.append(f)                                     # 403
        ...
        return uniq, uniq_hist, cons, notes                        # 408

    entries: list[dict] = []                                       # 410
    for i, node in enumerate(level, start=1):                      # 411
        if node.get("main_agent"):                                 # 412
            continue                      # 闲聊/未归属桶：归主 agent，不建子 agent  # 413
        files, hist, cons, notes = subtree(node)                   # 414
        path_id = f"{parent_id}-{i}" if parent_id else top_id(i)   # 415
        desc = str(node.get("description") or "").strip()          # 420
        if not desc:                                               # 421
            own = [str(f) for f in (files or [])][:4]              # 422
            desc = f"{node['name']}：维护 " + "、".join(own) + (    # 423
                "…" if len(files or []) > 4 else "") if own else f"{node['name']}（结构树节点）"  # 424
        entries.append({                                           # 425
            "id": path_id,                                         # 426
            "name": str(node["name"]),                             # 427
            "description": desc,                                   # 428
            "goal": str(node.get("goal") or ""),                   # 429
            "constraints": cons,                                   # 430
            "files": files,                                        # 433
            "file_domains": [str(f) for f in (node.get("file_domains") or [])],  # 434
            "history_files": hist,                                 # 435
            "file_notes": notes,                                   # 438
            "status": "dormant",                                   # 440
            "inbox": [],                                           # 441
            "ctx_cur": 0, "ctx_peak": 0, "window": 0,              # 443–445
        })                                                         # 446
    return entries                                                 # 447
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 382–397 | `walk` 递归收集子树 | 环/重复名截断（385） |
| 387–388 | 叶子单文件 | 树里一个文件一个叶子（2026-09-14） |
| 394 | `file_notes` 截断 30 字 | 一句话描述上限 |
| 411–413 | 跳过 `main_agent` 桶 | 归主 agent，不建子 agent |
| 415 | ID：`parent_id-N` 或 `top_id(i)` | 名字留血缘，层级仍平级 |
| 420–424 | **描述兜底** | 指令只要求顶层节点写描述（产物太长会撞端点输出预算被截断）；非顶层没描述就
  用"节点名 + 文件清单"机械拼一句——注册表/职责表不能出现"（无描述）"，路由就靠它 |
| 433–435 | 三种文件清单 | `files`（精确）/`file_domains`（老产物前缀）/`history_files`（历史） |
| 440 | `status="dormant"` | 休眠是默认态（不对话即零成本） |

---

# §7 `migrate_agent_ids`（457–522）——ID 体系迁移

```python
def _legacy_id_shaped(value: str) -> bool:                          # 457
    """值是否恰好是旧体系的路径 ID 形态（`A` / `A-1` / `A-1-2`…）。"""
    v = str(value or "").strip()                                   # 459
    if not v:                                                      # 460
        return False                                               # 461
    parts = v.split("-")                                           # 462
    if parts[0] != LEGACY_MAIN_AGENT_ID:                            # 463
        return False                                               # 464
    return all(p.isdigit() for p in parts[1:]) if len(parts) > 1 else True  # 465

def migrate_agent_ids(registry, rounds=None) -> tuple[int, list[str]]:  # 468–471
    """把旧体系（主 agent 占 `A`）的 ID **就地**迁到新体系（2026-09-12）。

    只动 **ID 形态**的字段，不碰任何自由文本与职责描述：…
    **不是幂等的**：新体系里 `A-1` 另有含义，重复迁移会把子域读成顶层域。
    故调用方必须先确认 `agent_id_scheme < 2`。
    """
    changed = 0                                                    # 489
    samples: list[str] = []                                        # 490
    for entry in registry or []:                                   # 491
        if not isinstance(entry, dict):                            # 492
            continue                                               # 493
        old = str(entry.get("id") or "")                           # 494
        new = migrate_legacy_id(old)                               # 495
        if new != old:                                             # 496
            entry["id"] = new                                      # 497
            changed += 1                                           # 498
            if len(samples) < 8:                                   # 499
                samples.append(f"{old}→{new}")                     # 500
        for item in entry.get("inbox") or []:                      # 501
            if not isinstance(item, dict):                         # 502
                continue                                           # 503
            for key in ("from", "to"):                             # 504
                value = str(item.get(key) or "")                   # 505
                if value and _legacy_id_shaped(value):             # 506
                    item[key] = migrate_legacy_id(value)           # 507
                    changed += 1                                   # 508
    for r in rounds or []:                                         # 509
        if not isinstance(r, dict):                                # 510
            continue                                               # 511
        for key in ("active_view", "route_explicit"):              # 512
            if str(r.get(key) or "") == LEGACY_MAIN_AGENT_ID:      # 513
                r[key] = MAIN_AGENT_ID                             # 514
                changed += 1                                       # 515
        handoff = r.get("route_handoff")                           # 516
        if isinstance(handoff, dict):                              # 517
            for key in ("from", "to"):                             # 518
                if str(handoff.get(key) or "") == LEGACY_MAIN_AGENT_ID:  # 519
                    handoff[key] = MAIN_AGENT_ID                   # 520
                    changed += 1                                   # 521
    return changed, samples                                        # 522
```

**就地迁移（只动 ID 形态的字段，不碰自由文本）**，四个扫描点：

| 扫描点 | 改什么 |
|---|---|
| 注册表条目 `id`（491–500） | `A` → `Main`、`A-1` → `A`、`A-1-2` → `A-2` |
| 条目收件箱 `from`/`to`（501–508） | 值恰为旧 ID 形态时（`_legacy_id_shaped`） |
| 轮上 `active_view`/`route_explicit`（509–515） | **只换主 agent 哨兵 `A`**（域是模型给的中文名，不是 ID） |
| 轮上 `route_handoff.{from,to}`（516–521） | 同左 |

**⚠ 不是幂等的**（483–485）：新体系 `A-1` 另有含义（域 A 的子域 1），重复迁移会把子域读成顶层域。
**调用方必须先确认 `agent_id_scheme < 2`**（`task.py` 加载期迁移）。

---

# §8 `latest_domains` / `domains_digest`（525–555）

## 8.1 `latest_domains`（525–540）

```python
def latest_domains(rounds) -> list[dict]:                           # 525–526
    """取**最近一次**已生效的分域产物（域树）。

    分域是对"全体现状"做归属分析，故最新一次即最完整的现状投影
    （对齐"决定只认已生效状态 / 提案新鲜度"）。旧批次的域树被取代，
    不作并集——并集会**把已消失的域复活成僵尸条目**。
    """
    chosen: list[dict] = []                                        # 533
    for r in rounds or []:                                         # 534
        if not isinstance(r, dict):                                # 535
            continue                                               # 536
        doms = r.get("domains")                                    # 537
        if isinstance(doms, list) and doms:                        # 538
            chosen = doms          # 后出现的覆盖先出现的             # 539
    return chosen                                                  # 540
```

**取最近一次已生效的分域产物**（遍历轮次，`domains` 非空就覆盖——539）。**不作并集**（530–531）：
并集会**把已消失的域复活成僵尸条目**。

## 8.2 `domains_digest`（543–555）

```python
def domains_digest(domains) -> str:                                 # 543–544
    """域树产物的指纹（预备归属的"对得上哪一版产物"判据）。…"""
    payload = [d for d in (domains or []) if isinstance(d, dict)]   # 551
    if not payload:                                                 # 552
        return ""                                                   # 553
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True)  # 554
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:16]      # 555
```

**域树指纹**（SHA1 前 16 位）：异步线程按**未生效**的产物预判归属（`pending_view` 预备区），轮边界生效时
用它核对"预备所依据的产物 == 现在落地的产物"——对不上就丢弃预备值。空产物给空串（"没有产物"本身也是一个可比较的状态）。

---

# §9 `backfill` / `merge_same_name_entries`（558–638）

## 9.1 `backfill`（558–567）

```python
def backfill(registry, rounds) -> tuple[list[str], list[str]]:      # 558–560
    """加载期回填：把历史上已生效的分域产物补进注册表（幂等）。

    为什么需要：注册表落实是 2026-09-11 才接上的下游，此前 promote 过
    的分域产物（`r["domains"]` 已进正式字段）不会再走 promote 路径，
    注册表就永远补不上——同 v1→v3 块迁移，属"历史数据没被新机制覆盖"。
    """
    return merge_into(registry, latest_domains(rounds))             # 567
```

**加载期回填**（`Task.load` 调用）：把历史上已生效的分域产物补进注册表。**为什么需要**（562–565）：
注册表落实是后来才接上的下游，此前 promote 过的产物不会再走 promote 路径——注册表就永远补不上。
**幂等**（走 `merge_into`）。

## 9.2 `merge_same_name_entries`（570–638）——同名合并

```python
def merge_same_name_entries(registry) -> list[str]:                 # 570–571
    """**同名即同一身份**：注册表里同名的条目合成一条（原地改，返回留痕）。

    为什么必须有（2026-09-20 用户报障）：`名字`是路由、执行者索引、权限归属共用的
    **唯一身份**（"名字即身份"），同名两条 = 面板上并列两个同名 agent（实测会话
    20260918-165925-fe2e72：A/B 同名，一条揣 15 个文件、一条是空壳，界面写
    "B 未激活（零成本待命）"）。重复怎么来的：产物落地按**名字**就地更新
    （`_land_domains_incremental`），而**加载期回填按位置发 id**（`top_id(i)`）——
    同一棵树在两条路径上认到不同的 id，两条就都留下了。
    """
    entries = [e for e in (registry or [])                          # 584
               if isinstance(e, dict) and str(e.get("name") or "")]  # 585
    if len(entries) < 2:                                            # 586
        return []                                                   # 587
    by_name: dict[str, list[dict]] = {}                             # 588
    for e in entries:                                               # 589
        by_name.setdefault(str(e["name"]), []).append(e)            # 590
    notes: list[str] = []                                           # 591
    for name, group in by_name.items():                             # 592
        if len(group) < 2:                                          # 593
            continue                                                # 594
        keep = max(group, key=lambda e: (len(entry_files(e))        # 595
                                         + len(entry_history(e))))  # 596
        rest = [e for e in group if e is not keep]                  # 597
        taken = {f for e in registry or []                          # 600
                 if isinstance(e, dict) and e is not keep and e not in rest  # 601
                 for f in entry_files(e) + entry_history(e)}        # 602
        for gone in rest:                                           # 603
            moved, dropped = [], []                                 # 604
            keep.setdefault("files", [])                            # 605
            for f in entry_files(gone):                             # 606
                if f in taken:                                      # 607
                    dropped.append(f)                               # 608
                elif f not in keep["files"]:                        # 609
                    moved.append(f)                                 # 610
            for f in moved:                                         # 611
                keep["files"].append(f)                             # 612
            hist = keep.setdefault("history_files", [])             # 613
            for f in entry_history(gone):                           # 614
                if f not in hist and f not in keep["files"]:        # 615
                    hist.append(f)                                  # 616
            notes_map = dict(keep.get("file_notes") or {})          # 617
            for k, v in (gone.get("file_notes") or {}).items():     # 618
                if k not in notes_map:                              # 619
                    notes_map[k] = v                                # 620
            if notes_map:                                           # 621
                keep["file_notes"] = notes_map                      # 622
            cons = list(keep.get("constraints") or [])              # 623
            for c in (gone.get("constraints") or []):               # 624
                if c not in cons:                                   # 625
                    cons.append(c)                                  # 626
            if cons:                                                # 627
                keep["constraints"] = cons                          # 628
            if not str(keep.get("description") or "").strip():      # 629
                keep["description"] = str(gone.get("description") or "")  # 630
            if registry is not None:                                # 631
                registry.remove(gone)                               # 632
            notes.append(                                           # 633
                f"同名合并：{gone.get('id')}（{name}）并入 {keep.get('id')}"  # 634
                f"（+{len(moved)} 个文件"                             # 635
                + (f"，{len(dropped)} 个已属他人不动" if dropped else "") + "）"  # 636
            )                                                       # 637
    return notes                                                    # 638
```

**同名即同一身份**（2026-09-20 用户报障）：名字是路由/执行者索引/权限归属共用的**唯一身份**，同名两条 =
面板上并列两个同名 agent（实测 A/B 同名：一条揣 15 个文件、一条空壳）。

**重复怎么来的**（576–578）：产物落地按**名字**就地更新（`_land_domains_incremental`），而**加载期回填按位置
发 id**（`top_id(i)`）——同一棵树在两条路径上认到不同 id，两条就都留下了。

**合并规则**（580–582）：
- 保留**有文件/有历史**的那条（595–596 `max` by 文件数）；都空则留先出现的；
- 另一条的 `files`/`history_files`/`file_notes`/`constraints` 并进来；
- **别人已经据着的文件不并进来**（600–602 `taken` 集合）——合并绝不制造 F2 重叠（一个文件一个域）。

---

# §10 归属结算（641–734）

## 10.1 `settle_ownership`（641–691）——产物认领从别人清单减掉

```python
def settle_ownership(registry, entries) -> list[str]:               # 641–642
    """**归属结算**：产物认领的文件，从其他条目的清单里减掉（原地改，返回明细）。

    为什么必须有这一步（2026-09-13 实测缺陷，worklog §78）：分域产物是
    **全体 LIVE 文件的完全划分**（F3 强制每个 LIVE 文件恰好落一个域），可
    `merge_into` 原先只写新条目、只更新同 id 条目——**分域方（主 agent）自己
    的清单谁也不碰**。于是主 agent 从创建时累积的清单（F5 谁创建谁拥有）会
    与子域清单**重叠**：实测会话里 `Main.files`(17) ∩ `D.files`(17) = 16 个文件…
    后果不是"页面难看"：`_file_permission` 先看 `mine`，两家 `file_owned_by`
    都返回 True → **两个 agent 都能写同一批文件**，F2 互斥事实上失效。
    """
    if not entries:                                                 # 666
        return []                                                   # 667
    claimed = {f for e in entries for f in entry_files(e)}           # 668
    claimed_hist = {f for e in entries for f in entry_history(e)}    # 669
    taken = claimed | claimed_hist                                  # 670
    new_ids = {str(e.get("id") or "") for e in entries}             # 671
    moved: list[str] = []                                           # 672
    for e in registry or []:                                        # 673
        if not isinstance(e, dict) or str(e.get("id") or "") in new_ids:  # 674
            continue                                                # 675
        who = f"{e.get('id')}（{e.get('name')}）"                     # 676
        old_files = entry_files(e)          # 已归一（去空格/去首尾斜杠）  # 677
        old_hist = entry_history(e)                                  # 678
        keep_files = [f for f in old_files if f not in taken]        # 679
        keep_hist = [f for f in old_hist if f not in taken]          # 680
        lost = [f for f in old_files if f in taken]                 # 681
        if len(keep_files) != len(old_files) or len(keep_hist) != len(old_hist):  # 682
            e["files"] = keep_files                                 # 683
            e["history_files"] = keep_hist                          # 684
            alive = set(keep_files) | set(keep_hist)                # 685
            notes = {k: v for k, v in (e.get("file_notes") or {}).items()  # 686
                     if k in alive}                                 # 687
            if notes != (e.get("file_notes") or {}):                # 688
                e["file_notes"] = notes                             # 689
            moved.extend(f"{who} 交出 {f}" for f in lost)            # 690
    return moved                                                    # 691
```

**为什么必须有**（644–652 注释）：分域产物是全体 LIVE 文件的完全划分，但 `merge_into` 原先只写新条目、
只更新同 id 条目——**分域方（主 agent）自己的清单谁也不碰**。于是主 agent 的清单与子域清单重叠。
**后果不是页面难看**：两家 `file_owned_by` 都返回 True → **两个 agent 都能写同一批文件**，F2 互斥事实上失效。

**做法**（658–661）：产物认领的 LIVE → 从其他条目的 `files` **和** `history_files` 减掉；清单里没了的文件，
`file_notes` 一并摘掉（不给主 agent 留空抽屉）。

**只查精确清单**（662–664）：老产物只有 `file_domains` 路径前缀，前缀归属是历史兼容读取，不参与结算——
旧会话原样保留（用户口径"旧会话原样保留，只修机制"）。

## 10.2 `ownership_snapshot` / `reinstate_claims`（694–734）

```python
def ownership_snapshot(registry) -> dict[str, list[str]]:           # 694–695
    """按条目 id 记下"此刻谁据着哪些文件"（`reinstate_claims` 的前置快照）。"""
    out: dict[str, list[str]] = {}                                  # 697
    for e in registry or []:                                        # 698
        if isinstance(e, dict) and e.get("name"):                   # 699
            out[str(e.get("id") or "")] = entry_files(e)            # 700
    return out                                                      # 701

def reinstate_claims(registry, before) -> list[str]:                # 703–705
    """**既有认领不因重建而丢**：重建后没有条目据着的文件，贴回原主（原地改）。

    用户口径（2026-09-20）："公共文件……后面第一次写/改的 agent 获得其所有权……
    有人认领就摘，跟分域没关系"——树管结构，认领管归属。一批产物**没声明**某个
    已认领的文件（范围没盖到它）时，那是"这批没盖到"，不是"变回无主"。
    """
    if not before:                                                  # 716
        return []                                                   # 717
    taken = {f for e in (registry or []) if isinstance(e, dict)     # 718
             for f in entry_files(e) + entry_history(e)}            # 719
    restored: list[str] = []                                        # 720
    for e in registry or []:                                        # 721
        if not isinstance(e, dict) or not e.get("name"):            # 722
            continue                                                # 723
        want = [f for f in before.get(str(e.get("id") or ""), []) if f not in taken]  # 724
        if not want:                                                # 725
            continue                                                # 726
        files = e.setdefault("files", [])                           # 727
        for f in want:                                              # 728
            if f in taken:                                          # 729
                continue                                            # 730
            files.append(f)                                         # 731
            taken.add(f)                                            # 732
            restored.append(f"{e.get('id')}（{e.get('name')}）保住 {f}")  # 733
    return restored                                                 # 734
```

**这是一对"重建不丢认领"的机制**：
- `ownership_snapshot`（694）：重建**前**记下"谁据着哪些文件"。
- `reinstate_claims`（703）：重建**后**，产物没声明到的**已认领**文件贴回原主。

**为什么**（708–710 注释）："树管结构，认领管归属"。一批产物**没声明**某个已认领的文件（范围没盖到它）
时，那是"这批没盖到"，不是"变回无主"。

**只贴"重建后没有任何条目据着"的文件**（724）→ 构造上不可能造成 F2 重叠；已进历史清单的不贴
（那是历史不是归属）。

---

# §11 `registry_defects`（737–762）——跨条目互斥体检

```python
def registry_defects(registry) -> list[str]:                        # 737–738
    """**跨条目**归属互斥体检（F2 的全注册表版，2026-09-13）。

    `split_defects` 只查**新产物内部**的互斥与完备——它看不见注册表里早已
    据着同一批文件的旧条目，于是 `产物 ⊕ 现状` 那一步无人查，F2 破坏被静默
    合并（worklog §78）。这里把互斥判据抬到**整个注册表**：任意两个条目的
    `files`/`history_files` 都不许交集。

    只查精确清单，理由同 `settle_ownership`（前缀属历史兼容口径）。
    """
    entries = [e for e in (registry or []) if isinstance(e, dict) and e.get("name")]  # 747
    defects: list[str] = []                                         # 748
    for i, a in enumerate(entries):                                 # 749
        for b in entries[i + 1:]:                                   # 750
            for ka in ("files", "history_files"):                   # 751
                for kb in ("files", "history_files"):               # 752
                    left = set(entry_history(a) if ka == "history_files" else entry_files(a))  # 753
                    right = set(entry_history(b) if kb == "history_files" else entry_files(b))  # 754
                    both = sorted(left & right)                     # 755
                    if both:                                        # 756
                        defects.append(                             # 757
                            f"F2 违反：{a.get('id')}.{ka} 与 {b.get('id')}.{kb} "  # 758
                            f"共认 {len(both)} 个文件（{'、'.join(both[:5])}"  # 759
                            + ("…" if len(both) > 5 else "") + "）——一个文件只能一个域"  # 760
                        )                                           # 761
    return defects                                                  # 762
```

**F2 的全注册表版**：`split_defects` 只查新产物**内部**；这里把互斥判据抬到**整个注册表**——任意两个条目的
`files`/`history_files` 都不许交集。**四重循环**（749–752）：对每对条目、每种文件清单组合查交集。

---

# §12 落地（765–874）

## 12.1 `project_merge`（765–822）——预演分域合并

```python
def project_merge(registry, domains, parent_id="", retire_id="") -> tuple:  # 765–770
    """**预演**一次分域合并（纯函数，不改传入的注册表）。

    返回 `(合并后的注册表, 新增 id, 更新 id, 归属结算明细)`。存在的理由：合并
    必须**先看结果再落地**——`registry_defects` 要在写入之前跑，不通过就整批
    拒收（"根基错误直接停，不许静默兜底"）。故 `merge_into` 内部走同一条路，
    只是最后把投影结果写回去：门与落地**同一套代码**，不会各算各的。
    """
    entries = build_entries(domains, parent_id)                     # 778
    merged = [dict(e) for e in (registry or []) if isinstance(e, dict)]  # 779
    if not entries:                                                 # 780
        return merged, [], [], []                                   # 781
    before = ownership_snapshot(merged)                             # 784
    gone = str(retire_id or parent_id or "")                        # 785
    retired: list[str] = []                                         # 786
    if gone and gone != MAIN_AGENT_ID:                              # 787
        keep = [e for e in merged if str(e.get("id")) != gone]      # 788
        if len(keep) != len(merged):                                # 789
            retired = [gone]                                        # 790
            merged[:] = keep                                        # 791
    by_id = {str(e.get("id")): e for e in merged}                   # 792
    added: list[str] = []                                           # 793
    updated: list[str] = []                                         # 794
    for entry in entries:                                           # 795
        existing = by_id.get(entry["id"])                           # 796
        if existing is None:                                        # 797
            merged.append(dict(entry))                              # 798
            by_id[entry["id"]] = merged[-1]                         # 799
            added.append(entry["id"])                               # 800
            continue                                                # 801
        changed = False                                             # 802
        for key in ("name", "description", "goal", "files", "file_domains",  # 803
                    "history_files"):                               # 804
            if existing.get(key) != entry[key]:                     # 805
                existing[key] = entry[key]                          # 806
                changed = True                                      # 807
        notes = dict(existing.get("file_notes") or {})              # 810
        notes.update(entry.get("file_notes") or {})                 # 811
        if existing.get("file_notes") != notes:                     # 812
            existing["file_notes"] = notes                          # 813
            changed = True                                          # 814
        if changed:                                                 # 815
            updated.append(entry["id"])                             # 816
    settle = settle_ownership(merged, [by_id[e["id"]] for e in entries])  # 818
    settle.extend(reinstate_claims(merged, before))                 # 821
    return merged, added + retired, updated, settle                 # 822
```

**纯函数预演**：合并必须**先看结果再落地**（`registry_defects` 在写入前跑，不通过就整批拒收）。
**门与落地同一套代码**（776 注释）：`merge_into` 内部走同一条路，只是最后把投影写回去——不会各算各的。

**步骤**：build_entries（778）→ 浅拷贝注册表（779）→ 快照认领（784）→ 退役被分域域（785–791）→
按 id 合并/新增（792–816，`file_notes` **合并**而不是覆盖——agent 每轮自己改的那几条要活过下一次分域）→
归属结算（818）→ 认领重建（821）。

## 12.2 `land`（825–842）——把投影写回注册表

```python
def land(registry: list[dict], merged: list[dict]) -> None:         # 825
    """把投影结果写回注册表（原地），**按 id 复用原条目对象**。

    投影为了无副作用用的是浅拷贝，但运行时有别人握着条目引用（`_claim_new_file`/
    `update_responsibility` 拿到后就地改），整表换成拷贝会让那些引用变成"改了
    也不生效"的僵尸。故落地时把内容搬回原对象，只对真正新增的 id 用新对象。
    """
    by_old = {str(e.get("id")): e for e in registry if isinstance(e, dict)}  # 832
    landed: list[dict] = []                                         # 833
    for entry in merged:                                            # 834
        old = by_old.get(str(entry.get("id") or ""))                # 835
        if old is None:                                             # 836
            landed.append(entry)                                    # 837
        else:                                                       # 838
            old.clear()                                             # 839
            old.update(entry)                                       # 840
            landed.append(old)                                      # 841
    registry[:] = landed                                            # 842
```

**按 id 复用原条目对象**（826–831 注释）：投影为了无副作用用浅拷贝，但运行时有别人握着条目引用
（`_claim_new_file`/`update_responsibility` 拿到后就地改），整表换成拷贝会让那些引用变成"改了也不生效"的
僵尸。**落地时把内容搬回原对象**（839–840 `old.clear(); old.update(entry)`），只对真正新增的 id 用新对象。

## 12.3 `merge_into`（845–874）——幂等并入

```python
def merge_into(registry, domains, parent_id="", retire_id="", settle_lines=None) -> tuple:  # 845–851
    """把分域产物幂等并入注册表，返回 (新增 id 列表, 更新 id 列表)。

    已存在的 id 只更新职责描述/文件清单/目标（现状变了就跟着变），
    **不动 status 与 inbox**——那是运行时状态，重放产物不该把它抹掉。

    **两级替换**（2026-09-12 用户口径，worklog §63）：`parent_id` = 正在分域的
    那个域；它的产物平级登记为 `parent_id-1`、`parent_id-2`…，被分域的域
    自己**随之消失**（`retire_id`，默认同 `parent_id`）。
    """
    merged, added, updated, settle = project_merge(                # 866
        registry, domains, parent_id, retire_id                    # 867
    )                                                              # 868
    if registry is None:                                           # 869
        registry = []                                              # 870
    land(registry, merged)                                         # 871
    if settle_lines is not None:                                   # 872
        settle_lines.extend(settle)                                # 873
    return added, updated                                          # 874
```

**幂等并入**：走 `project_merge`（预演）→ `land`（落地）——**门与落地同一套代码**。
**不动 status 与 inbox**（854–855）：那是运行时状态，重放产物不该把它抹掉。
**两级替换**（857–860）：`parent_id` 的产物平级登记为 `parent_id-1`/`parent_id-2`，被分域的域自己随之消失
（`retire_id`，默认同 `parent_id`）——注册表里永远是"主 agent + 一排平级子域"，不会长出三层。

---

# §13 【附录 A】函数索引

| 函数 | 定义处 | 摊开节 | 一句话 |
|---|---|---|---|
| `top_id` | 46 | §2.1 | Excel 式字母 ID |
| `migrate_legacy_id` | 61 | §2.2 | 旧 ID → 新 ID（非幂等） |
| `_index_by_name` | 84 | §3.1 | 按名字建域树索引 |
| `_children_of` | 92 | §3.1 | 找子节点 |
| `entry_files` | 100 | §3.2 | 具体文件清单 |
| `entry_prefixes` | 116 | §3.2 | 历史路径前缀 |
| `entry_history` | 126 | §3.2 | 历史文件清单 |
| `file_owned_by` | 140 | §3.3 | 文件归属判定 |
| `mark_forked` | 157 | §4.1 | 首次激活 = fork |
| `next_free_top_id` | 178 | §4.2 | 下一个空闲顶层字母 |
| `is_public_file` | 195 | §4.3 | 是否公共文件 |
| `owner_of_file` | 223 | §4.4 | 文件归谁（三级） |
| `split_defects` | 251 | §5 | 分域产物机械校验 |
| `build_entries` | 312 | §6 | 域树 → 条目 |
| `_legacy_id_shaped` | 457 | §7 | 是否旧 ID 形态 |
| `migrate_agent_ids` | 468 | §7 | ID 体系迁移 |
| `latest_domains` | 525 | §8.1 | 最近一次分域产物 |
| `domains_digest` | 543 | §8.2 | 域树指纹 |
| `backfill` | 558 | §9.1 | 加载期回填 |
| `merge_same_name_entries` | 570 | §9.2 | 同名合并 |
| `settle_ownership` | 641 | §10.1 | 产物认领从别人减掉 |
| `ownership_snapshot` | 694 | §10.2 | 认领快照 |
| `reinstate_claims` | 703 | §10.2 | 重建贴回原主 |
| `registry_defects` | 737 | §11 | 跨条目 F2 体检 |
| `project_merge` | 765 | §12.1 | 预演分域合并 |
| `land` | 825 | §12.2 | 投影写回（复用对象） |
| `merge_into` | 845 | §12.3 | 幂等并入 |

---

# §14 【附录 B】关键概念

## 14.1 F2 / F3 / F5（分域校验的三把尺）

| 记号 | 含义 | 在哪查 |
|---|---|---|
| **F2** | 一个文件不可能两个子 agent 共同维护（互斥） | `split_defects`（§5）+ `registry_defects`（§11） |
| **F3** | 被分域者名下的文件必须 100% 分完（完备） | `split_defects`（§5） |
| **F5** | 谁创建谁拥有 | `settle_ownership`（§10.1）的前提 |

**F2 的两层检查**：`split_defects` 查新产物**内部**；`registry_defects` 抬到**整个注册表**（旧条目与产物之间）。

## 14.2 两级替换

**A 分域 → A-1、A-2，A 不再存在**（`parent_id`/`retire_id`）。注册表里永远是"主 agent + 一排平级子域"，
不会长出三层。**"名字留血缘，层级仍平级"**。

## 14.3 幂等性

- `merge_into`/`backfill`/`reinstate_claims`：幂等（可重复 promote/加载）。
- `migrate_legacy_id`/`migrate_agent_ids`：**非幂等**（必须靠 `Task.agent_id_scheme` 把住）。

---

# §15 已确认的问题（读代码时留意）

| # | 位置 | 问题 |
|---|---|---|
| 1 | registry.py:600–602 | `merge_same_name_entries` 的 `taken` 计算（600–602）用 `e is not keep and e not in rest`——O(n²) 且依赖对象身份，大批注册表时慢；功能正确 |
| 2 | registry.py:424 | `desc` 兜底的三元表达式嵌套难读（`… if own else …`）——功能正确 |
| 3 | registry.py:170 | `mark_forked` 用 `want in (id, name)`——**两种形态都认**，但若 id 和 name 恰好相同（同名同 id）会先匹配到别的条目（与装配文档 §17.1 的"形态不统一"隐患同源） |
