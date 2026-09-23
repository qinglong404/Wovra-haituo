# `src/wovra/task.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 按行号逐行解释任务数据底座（1089 行），含自定义函数摊开
>
> **行号基准**：2026-09-22 工作区版本（`task.py` 1089 行）。行内行号会随并行改动漂移，
> **以函数名与节号为准**。
>
> **这一文件的角色**：Wovra 的**核心数据结构**——一个 Task 是一个持久的工作空间，
> 对应 `task.json`（程序读）+ `report.md`（人看）。它是**唯一事实源**：装配、维护、
> 前端全部从它读，全部写回它。
>
> 配套：`jiangjie/README.md`（总纲，本篇是 A1）、`jiangjie/agent/assembly.md`（已读，装配层用这里的 `TaskState.render`）。

---

## 目录

| 节 | 行号 | 内容 |
|---|---|---|
| §1 | 1–24 | 模块 docstring：Task 是什么 |
| §2 | 26–50 | import 与 `TASKS_ROOT` |
| §3 | 52–128 | 原子落盘（Windows 稳健性） |
| §4 | 131–208 | 常量：容量/节顺序/配额/结案纪律 |
| §5 | 211–240 | `_section_need` / `_fit_section` |
| §6 | 243–275 | `sanitize_surrogates` / `find_children` |
| **§7** | **278–430** | **`TaskState`（状态账本）** |
| §8 | 433–452 | `_KIND_LABELS` / `_one_line` |
| **§9** | **455–704** | **`Task` 类：字段 + 计划账本** |
| §10 | 705–893 | 构造与加载（`create`/`load`/`load_or_create`） |
| §11 | 895–964 | 状态更新与持久化（`record`/`save`） |
| §12 | 966–1089 | 视图（`context`/`_render_report`/`_render_timeline`） |
| §13 | — | 附录：函数索引 |
| §14 | — | 附录：字段速查 |

---

# §1 模块 docstring（1–24）

```python
"""任务状态：Wovra 的核心数据结构（路线图阶段 2）。

一个 Task 是一个持久的工作空间，对应 README 里的那棵树：

    Task
    ├── Goal（目标）              要做成什么
    ├── Requirements（需求）      约束条件
    ├── Acceptance Criteria（验收标准）  怎样才算完成
    ├── Current State（当前状态）  status + 摘要报告
    └── History（历史）           发生过什么，只追加不修改

落盘格式刻意选择"人类可读的文件"而不是数据库：

    tasks/<task-id>/
    ├── task.json    结构化状态（给程序读）
    └── report.md    进度报告（给人看——人与 AI 的共享接口）

选择文件而不是 SQLite：阶段 2 的规模下文件完全够用，且人类
可以直接打开看、直接手改（手改后下次 load 就生效），这本身就是
一种最朴素的人工干预方式。等并发和规模成为真实问题时再换存储。

当前实现用一个 dataclass + dict 承载数据，没有引入 pydantic：
字段还很少，标准库足够；schema 复杂起来后再引入校验库也不迟。
"""                                                            # 1–24
```

**记住三个设计决定**（整个项目都围绕它们）：

1. **Task = 持久工作空间**，不是一段对话（对话只是它的一部分——`rounds`）。
2. **选文件不选数据库**：人类可以直接打开 `task.json` 手改，下次 `load` 就生效——这本身就是最朴素的人工干预。
3. **dataclass + dict，不引 pydantic**：字段还少，标准库够用。

**重要**：docstring 里的"Acceptance Criteria"**已经不存在**（`create` 的注释 715–718 说它 2026-09-11 删了，验收口径改由阶段的 `acceptance` 字段承担）——docstring 是 V1 时代的遗留描述，读代码时别去找这个字段。

---

# §2 import 与 `TASKS_ROOT`（26–50）

```python
import contextlib                                                    # 26
import itertools                                                     # 27
import json                                                          # 28
import os                                                            # 29
import threading                                                     # 30
import time                                                          # 31
import uuid                                                          # 32
from dataclasses import asdict, dataclass, field                     # 33
from dataclasses import fields as dataclass_fields                   # 34
from datetime import datetime                                        # 35
from pathlib import Path                                             # 36
from typing import Optional                                          # 37

from . import registry as registry_module                            # 39
from . import tools as tools_module                                  # 40
from .tools import result_status                                     # 41
```

| 行 | import | 用途 |
|---|---|---|
| 26 | `contextlib` | `_write_atomic` 的 `suppress(OSError)` 清理半截 tmp（111） |
| 27 | `itertools` | `_SAVE_TMP_SEQ` 序号生成器（68） |
| 28 | `json` | 读写 task.json |
| 30 | `threading` | 落盘锁（`_SAVE_LOCKS`） |
| 31 | `time` | 退避重试的 sleep、tmp 清理的年龄判断 |
| 32 | `uuid` | `create` 里生成任务 id 的短随机串（721） |
| 33 | `asdict/dataclass/field` | `TaskState`/`Task` 定义与 `asdict` 落盘 |
| 34 | `dataclass_fields` | `load` 里取字段名集合做兼容过滤（773） |
| 39 | `registry_module` | `MAIN_AGENT_ID`/`AGENT_ID_SCHEME`/`migrate_agent_ids`/`backfill`/`merge_same_name_entries` |
| 40 | `tools_module` | `create` 里取 `safety.workspace_root()`（726） |
| 41 | `result_status` | `_result_tail` 的成败判定（1085） |

```python
TASKS_ROOT = Path(
    os.environ.get("WOVRA_TASKS_ROOT")                               # 48
    or Path(__file__).resolve().parent.parent.parent / "tasks"       # 49
)                                                                    # 50
```

**任务目录**：默认 `项目根/tasks/`（本文件在 `src/wovra/`，向上三级是项目根）；`WOVRA_TASKS_ROOT`
可指向另一份数据目录（演示/验收/只读回放——`WOVRA_TASKS_ROOT=/tmp/demo wovra serve` 起一个不碰真实
会话的演示服务）。

---

# §3 原子落盘（52–128）——Windows 稳健性

## 3.1 为什么需要这一层（52–70）

```python
# ---- 原子落盘（Windows 稳健性，2026-09-12）--------------------------------
#
# 为什么需要这一层：原实现是"固定 tmp 名 + os.replace"，在 Windows 上会撞车
# ——**同一个任务的保存不止一个线程在做**：主线程（账本工具、转交、轮闭合）
# 与后台整理线程会同时 save()，两边写同一个 `task.json.tmp`，或目标文件被
# 另一方短暂持有，os.replace 直接抛 PermissionError [WinError 5]，异常一路
# 穿透到 CLI，**把整个会话进程带走**（2026-09-12 实测崩掉正在进行的会话）。
# …
# 故三层保护：①每次保存用**唯一** tmp 名（pid/线程/序号，跨进程也不会撞）；
# ②同一 task id 的保存按 id 串行（锁在模块级，跨 Agent 实例有效）；
# ③replace 遇 PermissionError 退避重试，重试耗尽才上抛。
_SAVE_LOCKS: dict[str, threading.RLock] = {}                        # 66
_SAVE_LOCKS_GUARD = threading.Lock()                                 # 67
_SAVE_TMP_SEQ = itertools.count(1)                                   # 68
_SAVE_ATTEMPTS = int(os.environ.get("WOVRA_SAVE_ATTEMPTS", "6"))     # 69
_SAVE_BACKOFF = float(os.environ.get("WOVRA_SAVE_BACKOFF", "0.05"))  # 70
```

**为什么这么麻烦**（54–60 注释）：**同一个任务的保存不止一个线程在做**——主线程（账本工具/转交/轮闭合）
与后台整理线程会同时 `save()`。Windows 上固定 tmp 名直接 PermissionError 崩掉整个会话。

**三层保护**（62–64）：①唯一 tmp 名（pid/线程/序号）；②按 task id 串行（锁在模块级，跨 Agent 实例有效）；
③replace 遇 PermissionError 退避重试。

**四个模块级常量**：

| 常量 | 值 | 含义 |
|---|---|---|
| `_SAVE_LOCKS` | `{}` | task id → 落盘锁（模块级，跨实例） |
| `_SAVE_LOCKS_GUARD` | `Lock()` | 保护 `_SAVE_LOCKS` 字典本身的锁 |
| `_SAVE_TMP_SEQ` | `count(1)` | tmp 文件名的唯一序号 |
| `_SAVE_ATTEMPTS` | 6（`WOVRA_SAVE_ATTEMPTS`） | replace 重试次数 |
| `_SAVE_BACKOFF` | 0.05（`WOVRA_SAVE_BACKOFF`） | 退避初始秒数 |

## 3.2 `_save_lock`（73–80）

```python
def _save_lock(task_id: str) -> threading.RLock:                     # 73
    """同一任务的落盘锁（模块级按 id 复用；RLock 以防 save 被重入）。"""
    with _SAVE_LOCKS_GUARD:                                          # 75
        lock = _SAVE_LOCKS.get(task_id)                              # 76
        if lock is None:                                            # 77
            lock = threading.RLock()                                 # 78
            _SAVE_LOCKS[task_id] = lock                              # 79
        return lock                                                 # 80
```

- **按 task id 复用锁**：同一任务的所有保存串行，不同任务互不阻塞。
- **RLock**：可重入——`save()` 内部如果又触发保存（比如 `record` 不触发，但万一），不会自己锁死自己。
- **锁在模块级**（不在 Task 实例上）：`ledger/cli/maintenance` 各处的 Agent 实例共享，逐个加锁改不动也容易漏。

## 3.3 `_replace_with_retry`（83–96）

```python
def _replace_with_retry(src: Path, dst: Path) -> None:               # 83
    """os.replace + 退避重试（只重试 PermissionError：外部句柄是短暂的）。"""
    delay = _SAVE_BACKOFF                                           # 85
    last: Optional[Exception] = None                                # 86
    for attempt in range(1, max(_SAVE_ATTEMPTS, 1) + 1):             # 87
        try:                                                        # 88
            os.replace(src, dst)                                    # 89
            return                                                  # 90
        except PermissionError as error:  # WinError 5：目标/源被别的句柄持有  # 91
            last = error                                            # 92
            if attempt < _SAVE_ATTEMPTS:                            # 93
                time.sleep(delay)                                   # 94
                delay *= 2                                          # 95
    raise last if last is not None else PermissionError("replace 失败")  # 96
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 89 | `os.replace` | 原子替换（先写 tmp 再换名） |
| 91 | **只重试 `PermissionError`** | 外部句柄（杀毒/搜索索引/编辑器）是**短暂**的，退避即可过去；其他异常直接抛 |
| 94–95 | 指数退避 | 0.05 → 0.1 → 0.2 → … |
| 96 | 耗尽才上抛 | 让调用方看见失败（`task.json` 写不进必须上抛） |

## 3.4 `_write_atomic`（99–113）

```python
def _write_atomic(path: Path, text: str) -> None:                    # 99
    """原子写入：唯一 tmp → fsync → replace（失败清理半截文件）。"""
    tmp = path.with_name(                                            # 101
        f"{path.name}.tmp.{os.getpid()}.{threading.get_ident()}.{next(_SAVE_TMP_SEQ)}"  # 102
    )                                                                # 103
    try:                                                            # 104
        with open(tmp, "w", encoding="utf-8", newline="") as handle:  # 105
            handle.write(text)                                      # 106
            handle.flush()                                          # 107
            os.fsync(handle.fileno())                                # 108
        _replace_with_retry(tmp, path)                              # 109
    except BaseException:                                           # 110
        with contextlib.suppress(OSError):                          # 111
            tmp.unlink()                                            # 112
        raise                                                       # 113
```

| 行 | 做什么 | 为什么 |
|---|---|---|
| 101–103 | **唯一 tmp 名**：`名字.tmp.pid.线程id.序号` | 多线程/多进程不撞 |
| 105–106 | 写 tmp | `newline=""` 防 Windows 换行转换 |
| 107–108 | flush + fsync | **先落盘再换名**——崩掉也不留半截正式文件 |
| 109 | replace（带重试） | 见 §3.3 |
| 110–113 | 失败清理 tmp | 不留半截垃圾 |

## 3.5 `_cleanup_stale_tmp`（116–128）

```python
def _cleanup_stale_tmp(directory: Path, keep_younger_than: float = 600.0) -> None:  # 116
    """清掉历史崩溃留下的半截 tmp（best-effort，只动**够旧**的）。

    年龄下限是必须的：另一个线程/进程可能正在写它自己的唯一 tmp，删了就把
    对方的保存打坏——只清超过 10 分钟没人动的。
    """
    now = time.time()                                               # 122
    for path in directory.glob("*.tmp.*"):                           # 123
        try:                                                        # 124
            if now - path.stat().st_mtime > keep_younger_than:      # 125
                path.unlink()                                      # 126
        except OSError:                                             # 127
            pass                                                    # 128
```

**best-effort 清理**：历史崩溃留下的半截 tmp，只清超过 10 分钟（`keep_younger_than=600`）没人动的。
**年龄下限必须**：另一个线程/进程可能正在写它自己的唯一 tmp，删了就把对方的保存打坏。

---

# §4 常量（131–208）

## 4.1 容量（131–141）

```python
STATE_LIST_CAP = 200                                                # 135
_PATCH_LIST_FIELDS = (                                              # 138
    "constraints", "decisions", "completed", "known_issues",
    "open_questions", "escalations", "experiments",
)                                                                   # 141
```

- **`STATE_LIST_CAP = 200`**：TaskState 每类列表的容量上限，超出淘汰最旧。被淘汰的内容仍在 History 里
  （可通过 `expand_history` 找回）——"状态是当前是什么，历史是过去发生了什么"。
- **`_PATCH_LIST_FIELDS`**：state_patch 里允许的 7 个列表字段。**注意 `is_done`/`current_status`/`goal` 不在其中**（它们是标量，单独处理）。

## 4.2 模型侧注入的节（143–162）

```python
# `completed` **退出模型侧**，理由三条实测依据：
# 1. 它是唯一无限增长的节——活会话实测 49 条 / 19,582 字符 / 14,005 tok，
#    占全部条目文本的 62.7%，而其内容几乎全是 `[阶段] …（验收：…）`，
#    即 verify_stage 自动写入的**验收证据副本**，与 worklog、
#    report.md、events 流三重冗余；
# 2. R16 的按节预算已把它压到 143 tok——占着 62.7% 的存储，模型实际
#    只看到一句片段，等于纯噪声；
# 3. 档案的读取时刻是"人想知道"，不是"每轮都要"（人视图 `wovra report`
#    与 task.py 的报告渲染仍全量输出，本节不删数据、只不注入模型）。
_MODEL_SIDE_SECTIONS = (                                            # 159
    "decisions", "known_issues", "open_questions",
    "escalations", "experiments", "constraints",
)                                                                   # 162
```

**为什么 `completed` 退出模型侧**（三条实测依据）：①唯一无限增长的节（62.7% 存储）且是验收证据的
三重冗余副本；②R16 预算后模型只看到 143 tok 片段 = 纯噪声；③档案读取时刻是"人想知道"不是"每轮都要"。
**不删数据**，只是装配不注入它（`render` 的 `sections` 参数）。

## 4.3 结案机制（164–176）

```python
# 结案机制（2026-09-11 用户拍板）。状态账本此前**只增不减**——全链只有
# 追加去重，没有任何删除/结案路径。实测代价：活会话 11 条 escalations 里
# 8 条已结案仍挂着…
# 分工纪律：**语义判断归模型、机械匹配归机制**。模型在整理时给出
# "哪条已结案 + 用于识别的片段"，机制只做子串**唯一匹配**与移除；
# 找不到或匹配到多条一律**不猜**。结案是删除操作，必须留痕可见。
```

**这是"账本只增不减"的修正**：没有结案机制时，账本退化成"没清理的收件箱"，化石污染行动判断。
**分工纪律**：语义判断归模型（它说"哪条结了"），机械匹配归机制（子串唯一匹配才移除）；**找不到或
匹配到多条一律不猜**（宁可留着化石，不可误删活账）。

## 4.4 裁剪策略（178–208）

```python
# 旧实现是对整块文本做 `text[:budget]` 切片…于是活会话实测"只剩已完成一节"：
# 决策升级与待办实验被整节吃掉——需要人拍板的事模型永远读不到…
# 新策略：**按节分配**，每节在配额内保留**最新**条目…
_STATE_SECTION_ORDER = (                                            # 188
    ("已完成", "completed"),
    ("已决策", "decisions"),
    ("已知问题", "known_issues"),
    ("待解决问题", "open_questions"),
    ("决策升级", "escalations"),
    ("待办实验", "experiments"),
    ("约束", "constraints"),
)                                                                   # 196

_STATE_SECTION_PRIORITY = (                                         # 202
    "escalations", "experiments", "constraints",
    "decisions", "known_issues", "open_questions", "completed",
)                                                                   # 205

_STATE_TRIM_NOTE = "(任务状态按预算裁剪，省略条目见 report)"            # 208
```

**三个常量**：
- `_STATE_SECTION_ORDER`：渲染顺序（中文标签, 字段名）。
- `_STATE_SECTION_PRIORITY`：**配额优先级**——关键节（决策升级/待办实验/约束）先取，`completed` 最后。
- `_STATE_TRIM_NOTE`：裁剪时追加的总注（可 grep 的锚点）。

**为什么按节分配而不是整块切片**（178–187）：旧实现 `text[:budget]` 保头部，而节顺序是"已完成"在最前 →
整节吃掉决策升级与待办实验（需要人拍板的事模型永远读不到）；且"保最旧"与 `apply_patch` 的"淘汰最旧"方向相反。

---

# §5 `_section_need` / `_fit_section`（211–240）

## 5.1 `_section_need`（211–213）

```python
def _section_need(label: str, items: list[str]) -> int:             # 211
    """一节完整渲染所需的字符数（用于配额分配）。"""
    return len(label) + 1 + len("；".join(items))                    # 213
```

**简单计算**：`标签 + 冒号 + 条目用分号连接的总长度`。配额分配时用（418 行 `take = min(_section_need(...), left)`）。

## 5.2 `_fit_section`（216–240）

```python
def _fit_section(label: str, items: list[str], share: int) -> tuple[str, int]:  # 216
    """在 share 字符内保留尽量多的**最新**条目（与 apply_patch 淘汰最旧同向）。

    至少保留最新的一条：宁可略微超配额，也不让一节整节消失——旧实现
    正是"整节消失"。返回 (渲染文本, 被省略条数)；省略条数写进标签。
    """
    kept: list[str] = []                                            # 223
    used = len(label) + 1  # 全角冒号                               # 224
    for item in reversed(items):                                    # 225
        cost = len(item) + (1 if kept else 0)  # 分隔用全角分号      # 226
        if kept and used + cost > share:                            # 227
            break                                                   # 228
        kept.append(item)                                           # 229
        used += cost                                                # 230
    kept.reverse()                                                  # 231
    omitted = len(items) - len(kept)                                # 232
    if not kept:                                                    # 233
        return f"{label}（{omitted} 条已省略，见 report）", omitted    # 234
    if omitted:                                                     # 235
        return (                                                    # 236
            f"{label}（前 {omitted} 条已省略，见 report）：" + "；".join(kept),  # 237
            omitted,                                                # 238
        )                                                           # 239
    return f"{label}：" + "；".join(kept), 0                          # 240
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 225 | **从最新的开始遍历**（`reversed`） | 与 `apply_patch` 淘汰最旧同向——**保最新** |
| 227 | **第一条永远放**（`if kept and …`） | 至少留最新一条，宁可略超配额 |
| 232 | 算省略条数 | 写进标签，与 report.md 对得上 |
| 234/237 | 省略时显式标注 | `（N 条已省略，见 report）` |

**返回** `(渲染文本, 被省略条数)`。这是"关键节优先 + 每节保最新"的落地。

---

# §6 `sanitize_surrogates` / `find_children`（243–275）

## 6.1 `sanitize_surrogates`（243–250）

```python
def sanitize_surrogates(text: str) -> str:                          # 243
    """把字符串里的未配对代理项替换为 U+FFFD（�），其余字节不变。

    模型的工具参数偶发把 emoji 拆成不成对的 \\uD83D 转义，json 解析后
    成为无法 UTF-8 编码的代理字符——不清洗会让落盘（json.dumps →
    write_text）和目标文件写入当场崩掉（实测 2026-09-05）。
    """
    return text.encode("utf-8", errors="surrogatepass").decode("utf-8", errors="replace")  # 250
```

**一行清洗**：`encode(surrogatepass)` 允许代理字符通过编码，再 `decode(replace)` 把未配对的换成 U+FFFD。
**为什么需要**：模型的工具参数偶发把 emoji 拆成不成对的 `\uD83D` 转义，json 解析后成为无法 UTF-8 编码的
代理字符——不清洗会让落盘当场崩掉（实测 2026-09-05）。

## 6.2 `find_children`（253–275）

```python
def find_children(parent_id: str) -> list[dict]:                    # 253
    """扫描任务目录，返回 parent_id 匹配的子任务摘要（id/status/goal）。

    组织运行时的派发板、report 命令、\\sub 页面共用这一个扫描。
    """
    children: list[dict] = []                                       # 258
    if not TASKS_ROOT.exists():                                     # 259
        return children                                             # 260
    for directory in sorted(TASKS_ROOT.iterdir()):                   # 261
        path = directory / "task.json"                              # 262
        if not path.exists():                                       # 263
            continue                                                # 264
        try:                                                        # 265
            data = json.loads(path.read_text(encoding="utf-8"))     # 266
        except (json.JSONDecodeError, OSError):                     # 267
            continue                                                # 268
        if data.get("parent_id") == parent_id:                      # 269
            children.append({                                       # 270
                "id": data.get("id", directory.name),               # 271
                "status": data.get("status", ""),                   # 272
                "goal": data.get("goal", ""),                       # 273
            })                                                      # 274
    return children                                                 # 275
```

**扫描整个任务目录，找 `parent_id` 匹配的子任务**。`parent_id` 是**遗产字段**（§9.9 会讲：多 agent 编排已废，
但子任务扫描/报告仍读得到）。**组织运行时已废弃**，但派发板/report 命令还在用它——读代码时留意这是"读兼容"。

---

# §7 `TaskState`（278–430）——状态账本

## 7.1 定义与字段（278–299）

```python
@dataclass
class TaskState:                                                    # 279
    """任务当前状态的增量可变视图（History 之外的另一本账）。

    History 回答"过去发生了什么"；TaskState 回答"现在是什么状态"。
    它通过 Round Organization 产出的 patch 增量更新，从不整体重写；
    设有大小限制，防止它自己变成新的无限上下文。
    """                                                             # 279–285
    goal: str = ""                                                  # 287
    constraints: list[str] = field(default_factory=list)             # 288
    decisions: list[str] = field(default_factory=list)               # 289
    completed: list[str] = field(default_factory=list)               # 290
    known_issues: list[str] = field(default_factory=list)            # 291
    open_questions: list[str] = field(default_factory=list)          # 292
    # 组织运行时（organization-runtime-v1.md）：
    # escalations = 决策升级（实测与预期不符、影响方向、需人拍板的事项）
    # experiments = 待办实验（机器无法闭环验证、需要人当传感器的事项）
    escalations: list[str] = field(default_factory=list)             # 296
    experiments: list[str] = field(default_factory=list)             # 297
    current_status: str = ""                                         # 298
    is_done: bool = False                                            # 299
```

**这是"History 之外的另一本账"**：History 回答"过去发生了什么"，TaskState 回答"现在是什么状态"。
**从不整体重写**，只通过 patch 增量更新；设有大小限制（`STATE_LIST_CAP`）。

**10 个字段**：

| 字段 | 类型 | 含义 |
|---|---|---|
| `goal` | str | 目标 |
| `constraints` | list | 约束 |
| `decisions` | list | 已决策 |
| `completed` | list | 已完成（**模型侧不注入**） |
| `known_issues` | list | 已知问题 |
| `open_questions` | list | 待解决问题 |
| `escalations` | list | **决策升级**（实测与预期不符、需人拍板） |
| `experiments` | list | **待办实验**（机器无法闭环验证、需要人当传感器） |
| `current_status` | str | 当前状态一句话 |
| `is_done` | bool | 是否完成 |

**注意 `escalations`/`experiments` 的语义**（294–295 注释）：这是人机协同的**一等公民**——需要人拍板/当传感器的事项，**没有第二个注入点**，分域后更是子 agent 唯一的升级通道。

## 7.2 `close_items`（301–323）——结案（唯一匹配才移除）

```python
    def close_items(self, field: str, snippets: list[str]) -> tuple[list[str], list[str], list[str]]:  # 301
        """按片段从某个列表字段里结案（移除）条目。

        返回 `(存活条目, 已结案条目文本, 未匹配片段)`。机械匹配纪律：
        **子串命中且唯一**才移除；命中 0 条或多条一律不动、原样列出片段，
        交由调用方留痕——宁可留着化石，不可误删活账（错删比滞留危险：
        滞留只是噪，误删会丢约束）。
        """
        items = list(getattr(self, field) or [])                    # 309
        closed: list[str] = []                                      # 310
        unmatched: list[str] = []                                   # 311
        for raw in snippets:                                        # 312
            snippet = str(raw).strip()                              # 313
            if not snippet:                                         # 314
                continue                                            # 315
            hits = [x for x in items if snippet in x]               # 316
            if len(hits) != 1:                                      # 317
                unmatched.append(snippet)                            # 318
                continue                                            # 319
            items.remove(hits[0])                                   # 320
            closed.append(hits[0])                                  # 321
        setattr(self, field, items)                                 # 322
        return items, closed, unmatched                             # 323
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 316 | 子串匹配（`snippet in x`） | **机械匹配**：模型只给片段，机制找 |
| 317 | **`len(hits) != 1` 一律不猜** | 命中 0 条（找不到）或多条（歧义）都原样列出，交给调用方留痕 |
| 320 | 唯一命中才移除 | **宁可留着化石，不可误删活账**（错删比滞留危险：滞留只是噪，误删会丢约束） |

## 7.3 `apply_patch`（325–369）——应用整理产出的补丁

```python
    def apply_patch(self, patch: dict) -> dict:                     # 325
        """应用一轮 Organization 产出的状态补丁。

        * 列表字段：追加去重，超出容量淘汰最旧
        * current_status / goal：直接覆盖
        * is_done：仅接受布尔
        * closed：结案清单（模型给的片段，机制唯一匹配后移除，见常量注释）
        * 非法/缺失字段一律忽略，不让坏数据进状态

        返回结案报告 `{"closed": [...], "unmatched": [...]}`。
        """
        if patch.get("goal"):                                       # 337
            self.goal = str(patch["goal"])                          # 338
        if isinstance(patch.get("is_done"), bool):                  # 339
            self.is_done = patch["is_done"]                         # 340
        if patch.get("current_status"):                             # 341
            self.current_status = str(patch["current_status"])      # 342
        for name in _PATCH_LIST_FIELDS:                              # 343
            items = patch.get(name)                                 # 344
            if not isinstance(items, list):                         # 345
                continue                                            # 346
            merged = getattr(self, name)                             # 347
            for item in items:                                      # 348
                text = str(item).strip()                            # 349
                if text and text not in merged:                     # 350
                    merged.append(text)                             # 351
            del merged[: max(0, len(merged) - STATE_LIST_CAP)]       # 352

        report: dict = {"closed": [], "unmatched": []}              # 354
        for entry in patch.get("closed") or []:                     # 355
            if not isinstance(entry, dict):                         # 356
                continue                                            # 357
            field = str(entry.get("field") or "").strip()            # 358
            snippet = entry.get("match")                            # 359
            if field not in _PATCH_LIST_FIELDS or not snippet:       # 360
                continue                                            # 361
            # 先追加再结案：同一批里"新增即结案"（历史里已解决的问题
            # 被重复提到）也应当能结掉，否则化石要等下一批
            _items, closed, unmatched = self.close_items(field, [str(snippet)])  # 364
            if closed:                                              # 365
                report["closed"].append((field, closed[0]))         # 366
            elif unmatched:                                         # 367
                report["unmatched"].append((field, unmatched[0]))   # 368
        return report                                               # 369
```

**四个处理分支**：

| patch 字段 | 处理 |
|---|---|
| `goal` | 直接覆盖（337–338） |
| `is_done` | **仅接受布尔**（339–340） |
| `current_status` | 直接覆盖（341–342） |
| 7 个列表字段 | 追加去重 + 超容量淘汰最旧（343–352） |
| `closed` | 结案清单（354–368） |

**关键点**：
- **352 行** `del merged[: max(0, len(merged) - STATE_LIST_CAP)]`：删除**最旧的**（列表头部）超出部分。
- **363 行**"先追加再结案"：同一批里"新增即结案"（历史里已解决的问题被重复提到）也应当能结掉，否则化石要等下一批。
- **返回结案报告**：`{"closed": [(field, text)], "unmatched": [(field, snippet)]}`——**结案是删除操作，必须可见**（调用方留痕）。

## 7.4 `render`（371–430）——渲染成给模型看的文本块

```python
    def render(self, budget: int | None = None, sections: tuple[str, ...] | None = None) -> str:  # 371
        """渲染成给模型看的文本块。

        空状态返回空串——新会话不给模型一个空的任务状态头
        （否则模型会困惑"任务状态是空的"）。

        budget=None：全量渲染（人读视图、report、测试用）。
        budget=N：**按节分配**配额（见 _STATE_SECTION_PRIORITY 的注释）——
        关键节优先取满、每节在配额内保最新条目、被裁条数显式标注。
        sections：只渲染指定的节（模型侧注入用 `_MODEL_SIDE_SECTIONS`）。
        """
        head: list[str] = []                                        # 388
        if self.goal:                                               # 389
            head.append(f"目标：{self.goal}")                        # 390
        if self.current_status:                                     # 391
            head.append(f"当前状态：{self.current_status}")           # 392
        if self.is_done:                                            # 393
            head.append("任务已完成。")                               # 394
        sections = [                                                # 395
            (label, name, getattr(self, name))                      # 396
            for label, name in _STATE_SECTION_ORDER                  # 397
            if getattr(self, name) and (sections is None or name in sections)  # 398
        ]                                                           # 399
        if not head and not sections:                               # 400
            return ""                                               # 401
        if budget is None:                                          # 402
            lines = head + [                                        # 403
                f"{label}：" + "；".join(items) for label, _name, items in sections  # 404
            ]                                                       # 405
            return "\n".join(["[任务状态]"] + lines)                 # 406

        # 按节分配：头部固定开销先扣，再给裁剪提示留一行
        fixed = len("[任务状态]") + 1 + sum(len(x) + 1 for x in head)  # 409
        quota = max(0, budget - fixed - len(_STATE_TRIM_NOTE) - 1)   # 410
        share: dict[str, int] = {}                                  # 411
        left = quota                                                # 412
        by_name = {name: (label, items) for label, name, items in sections}  # 413
        for name in _STATE_SECTION_PRIORITY:                        # 414
            if name not in by_name:                                 # 415
                continue                                            # 416
            label, items = by_name[name]                            # 417
            take = min(_section_need(label, items), left)            # 418
            share[name] = take                                      # 419
            left -= take                                            # 420

        trimmed = False                                             # 422
        lines = list(head)                                          # 423
        for label, name, items in sections:                         # 424
            text, omitted = _fit_section(label, items, share.get(name, 0))  # 425
            trimmed = trimmed or omitted > 0                        # 426
            lines.append(text)                                      # 427
        if trimmed:                                                 # 428
            lines.append(_STATE_TRIM_NOTE)                          # 429
        return "\n".join(["[任务状态]"] + lines)                     # 430
```

**这是装配层直接调用的函数**（`assembly._assemble_messages_impl` 里 `task.get_state().render(state_render_budget(), sections=_MODEL_SIDE_SECTIONS)`）——**理解装配就看这里**。

| 行 | 做什么 | 关键点 |
|---|---|---|
| 388–394 | head：目标/当前状态/已完成 | 这些总是全量 |
| 395–399 | 过滤节 | `sections is None` 全量；否则只渲染指定的 |
| 400–401 | **空状态返回空串** | 新会话不给模型一个空的任务状态头 |
| 402–406 | `budget=None`：**全量渲染** | 人视图/report/测试用 |
| 409–420 | **按节分配配额** | 头部固定开销先扣；按 `_STATE_SECTION_PRIORITY` 顺序逐节取（关键节先） |
| 418 | `take = min(_section_need(...), left)` | 一节最多要多少给多少（不超 left） |
| 422–429 | 每节 `_fit_section` 渲染 | 被裁的节加总注 |

**关键口径**：**装配用 `budget=8000, sections=_MODEL_SIDE_SECTIONS`**（裁 `completed`）；**人视图/report 用 `budget=None`**（全量）。同一份 `TaskState`，两种渲染口径。

---

# §8 `_KIND_LABELS` / `_one_line`（433–452）

## 8.1 `_KIND_LABELS`（433–442）

```python
_KIND_LABELS = {                                                    # 434
    "user_input": "用户输入",                                        # 435
    "tool_call": "调用工具",                                          # 436
    "tool_result": "工具结果",                                        # 437
    "final_answer": "最终回答",                                        # 438
    "task_context_loaded": "加载上下文",                               # 439
    "file_change": "文件变更",                                        # 440
    "usage": "用量",                                                 # 441
}                                                                   # 442
```

**history 事件的 kind → 报告里显示的中文标签**（`_render_timeline` 用）。

## 8.2 `_one_line`（445–452）

```python
def _one_line(text: str, limit: int = 120) -> str:                   # 445
    """把任意多行文本压成一行摘要（换行折叠为空格、超长截断）。

    报告里的每个事件必须恰好占一行——否则工具返回的文件内容、
    多行回答会把 Markdown 列表结构冲垮，这正是报告"看不懂"的根源。
    """
    collapsed = " ".join(text.split())                               # 451
    return collapsed if len(collapsed) <= limit else collapsed[:limit] + "…"  # 452
```

**把多行压成一行**：`text.split()` 折叠所有空白为单个空格。**为什么必须单行**（448–450）：否则工具返回的
多行内容会把 Markdown 列表结构冲垮——这正是报告"看不懂"的根源。

---

# §9 `Task` 类（455–704）

## 9.1 类 docstring（455–464）

```python
@dataclass
class Task:                                                         # 456
    """一个长时运行任务的全部持久状态。

    status 取值约定（阶段 2 只需要这几个粗粒度值）：
        in_progress -- 正在进行
        blocked     -- 被阻塞（等待人类输入或外部资源）
        done        -- 已完成
        merged      -- 子任务已被父任务清算合并（历史原样保留，解散≠删除）
    """                                                             # 456–464
```

**status 四个值**：`in_progress` / `blocked` / `done` / `merged`（merged = 子任务被父任务清算合并，历史原样保留，解散≠删除）。

## 9.2 字段速查（466–551）

```python
    id: str                                                         # 466
    goal: str                                                       # 467
    requirements: list[str] = field(default_factory=list)           # 471
    status: str = "in_progress"                                     # 472
    summary: str = ""                                               # 476
    history: list[dict] = field(default_factory=list)                # 479
    rounds: list[dict] = field(default_factory=list)                # 481
    task_state: dict = field(default_factory=dict)                   # 482
    workspace: str = ""                                             # 488
    safety_mode: str = "approve"                                     # 491
    approved_tags: list[str] = field(default_factory=list)           # 494
    mode: str = ""                                                   # 496
    provider: str = ""                                               # 500
    model: str = ""                                                  # 501
    reasoning: str = ""                                              # 502
    parent_id: str = ""                                              # 512
    org_context: str = ""                                            # 513
    pending_instruction: str = ""                                    # 514
    todo: dict = field(default_factory=dict)                         # 515
    todos: dict = field(default_factory=dict)                        # 519
    registry: list[dict] = field(default_factory=list)               # 523
    agent_id_scheme: int = 1                                         # 527
    pending_view: str = ""                                           # 531
    chat: list = field(default_factory=list)                         # 535
    file_map_sig: str = ""                                           # 539
    public_files: list = field(default_factory=list)                 # 545
    notes_started: bool = False                                      # 549
    created_at: str = ""                                             # 550
    updated_at: str = ""                                             # 551
```

**字段分组**（这是理解整个数据模型的钥匙）：

**A 组 · 身份与目标**：
| 字段 | 含义 |
|---|---|
| `id` | 任务 id（日期 + 短随机串） |
| `goal` | 目标（人视图显示用；权威值在 `task_state.goal`） |
| `status` | `in_progress`/`blocked`/`done`/`merged` |

**B 组 · 遗产字段（标废不删）**——注意这些都有大段注释（468–515），都是"无生产者但历史数据有"的：
| 字段 | 注释要点 |
|---|---|
| `requirements` | V1.2 遗迹·标废不删：无生产者、无模型侧注入（471 注释） |
| `summary` | V1 时代 Agent 周期性写入的摘要，`set_summary()` 已删，0 消费者（473–476） |
| `parent_id`/`org_context`/`pending_instruction` | 组织运行时三件套，多 agent 编排已废，都没有生产者（503–514） |
| `todo` | 旧全局计划账本（读兼容；新数据进 `todos`）（515） |

**C 组 · 核心数据**：
| 字段 | 含义 |
|---|---|
| `history` | 只追加的事件列表 `{"time","kind","detail"}`（479） |
| `rounds` | Round/Event 结构化历史（V1 Context Runtime，481） |
| `task_state` | 状态账本 dict（`TaskState` 的序列化形态，482） |
| `registry` | agent 注册表（523） |
| `todos` | **计划按 agent 分**：`{agent 名: 阶段/工作项账本}`（519） |

**D 组 · 会话配置**：
| 字段 | 含义 |
|---|---|
| `workspace` | 会话绑定的工作区（创建时取，恢复时用它）（488） |
| `safety_mode` | `"approve"`（先问人）/ `"auto"`（全放行）（491） |
| `approved_tags` | 会话级"同意以后同类"白名单（494） |
| `provider`/`model`/`reasoning` | 本会话渠道商/模型/思考强度（500–502） |

**E 组 · 机制标记**：
| 字段 | 含义 |
|---|---|
| `agent_id_scheme` | ID 体系版本（1 旧/2 新），迁移非幂等，靠它把住（527） |
| `pending_view` | **已废弃**：`switch_view` 工具已删，只剩历史值迁移（531） |
| `chat` | 传话线程（`{round,from,to,text,kind}`）（535） |
| `file_map_sig` | 文件地图注入签名（变了才注入）（539） |
| `public_files` | 无主活性文件（所有 agent 全权，先写者得主）（545） |
| `notes_started` | 第一次水位批次已发出（此后一轮一压缩）（549） |
| `created_at`/`updated_at` | 时间戳 |

**注意几个注释要点**：
- 471–476、503–514：`requirements`/`summary`/`parent_id` 三件套都是"V1.2 遗迹·标废不删"——**删字段会丢现场**（历史 task.json 里有数据），故保留并随 Level 1/2 落地处置。
- 516–519：**计划是每个 agent 独立的**（2026-09-22 用户口径），但**账本（task_state）全体共享**——只有计划按人分。
- 528–531：`pending_view` **已废弃**——agent 不能决定下一轮归谁（`switch_view` 工具已删），只剩历史值迁移。

## 9.3 `apply_state_patch`（553–576）

```python
    def apply_state_patch(self, patch: dict) -> dict:                # 553
        """把 Organization 的 state_patch 合并进任务状态（持久化字段）。

        返回结案报告（`{"closed": [...], "unmatched": [...]}`）供调用方
        留痕——结案是删除操作，必须可见。
        """
        state = TaskState(**(self.task_state or {}))                 # 559
        report = state.apply_patch(patch)                            # 560
        self.task_state = asdict(state)                              # 561
        # goal 同步（2026-09-11 用户拍板）：`Task.goal` 是**人视图**显示的目标，
        # `TaskState.goal` 是整理产出的**权威**当前目标。此前两者各自为政，
        # 实测活会话 `Task.goal` 为空而 `TaskState.goal` 写满了整段真实目标…
        if state.goal:                                              # 569
            self.goal = state.goal                                   # 570
        # is_done 与粗粒度状态机打通：整理判定完成 → status=done
        if patch.get("is_done") is True and self.status != "done":    # 573
            self.status = "done"                                     # 574
            self.updated_at = datetime.now().isoformat(timespec="seconds")  # 575
        return report                                                # 576
```

**这是 Task 层对 `TaskState.apply_patch` 的包装**：
1. 559–561：把 `task_state` dict 转成 `TaskState` → 应用 patch → 转回 dict。
2. 569–570：**goal 同步**——`Task.goal`（人视图显示）与 `TaskState.goal`（整理产出的权威目标）长期分域，
   实测前者空后者有值 → 只要 state 有 goal 就镜像过来（**不只是本批带了 goal 时，故历史遗留也能自愈**）。
3. 573–575：**is_done 与 status 打通**——整理判定完成 → `status=done`，避免 report 里"任务已完成"与
   list 里"进行中"两本账打架。

## 9.4 `get_state`（578–582）

```python
    def get_state(self) -> TaskState:                                # 578
        """以 TaskState 对象的形式读取当前任务状态。"""
        state = TaskState()                                          # 580
        state.__dict__.update(self.task_state or {})                 # 581
        return state                                                 # 582
```

**一行模式**：新建空 `TaskState`，用 `__dict__.update` 把 `task_state` dict 灌进去。**注意**：不校验字段名——
历史数据里有脏键也会进 `__dict__`（`render` 用 `_STATE_SECTION_ORDER` 白名单取，所以脏键不影响渲染）。

## 9.5 计划账本四件套（584–606）

```python
    def plan_of(self, name: str) -> dict:                            # 584
        """某个 agent 的计划账本（不存在就建空的；**只有它自己能改**）。"""
        key = str(name or "").strip()                                # 586
        if not key:                                                  # 587
            return {}                                                # 588
        return self.todos.setdefault(key, {})                        # 589

    def plan_read(self, name: str) -> dict:                          # 591
        """**只读**看某人的计划（读别人的计划不建、不改）。"""
        return dict(self.todos.get(str(name or "").strip()) or {})   # 593

    def set_plan(self, name: str, todo: dict) -> None:               # 595
        key = str(name or "").strip()                                # 596
        if not key:                                                  # 597
            return                                                   # 598
        self.todos[key] = dict(todo or {})                           # 599

    def plans_index(self) -> dict[str, dict]:                        # 601
        """所有 agent 的计划（含迁移过来的旧全局计划）。"""
        out = {k: v for k, v in (self.todos or {}).items() if isinstance(v, dict)}  # 603
        if self.todo and not out:                                    # 604
            out = {registry_module.MAIN_AGENT_ID: self.todo}         # 605
        return out                                                   # 606
```

**四个函数的分工**：
- `plan_of(name)`：取某 agent 的计划（不存在就**建空的**，返回的是引用——只有它自己能改）。
- `plan_read(name)`：**只读**看（`dict()` 拷贝，不建不改）。
- `set_plan(name, todo)`：整体覆盖。
- `plans_index()`：所有 agent 的计划；`todos` 空时**兼容旧的全局 `todo`**（迁移到 Main 名下）。

**记住**：`plan_of` 返回**引用**（可改），`plan_read` 返回**拷贝**（只读）。这是"计划按 agent 分、别人只读"的实现。

## 9.6 `todo_lines` / `_one_plan_lines`（608–671）——计划的人视图

```python
    def todo_lines(self) -> list[str]:                               # 608
        """机械渲染当前阶段 / 工作项计划账本（人视图共用，零 LLM）。

        词表（2026-09-12 用户口径）：**阶段**（Stage，M{n}）= 可验收的推进增量；
        **工作项**（Item）= 阶段内的拆解。旧名"大步/小步"带"步"字，与执行账里的
        "步数"撞车，故只改看得见的词（落盘键不变）。
        """
        plans = self.plans_index()                                   # 616
        if not plans:                                                # 617
            return ["-（无进行中的阶段）"]                             # 618
        if len(plans) > 1:                                           # 619
            # **计划按 agent 分**（2026-09-22 用户口径）：人视图逐本列，写明归属
            out: list[str] = []                                      # 621
            for owner, plan in sorted(plans.items()):                 # 622
                out.append(f"- 「{owner}」的计划：")                   # 623
                out += ["  " + ln for ln in self._one_plan_lines(plan)]  # 624
            return out                                               # 625
        todo = next(iter(plans.values()))                            # 626
        return self._one_plan_lines(todo)                             # 627
```

**`todo_lines`**：人视图（`wovra report`）读计划。**计划按 agent 分**（619–625）：多本时逐本列、写明归属；
只有一本时直接渲染。

**词表**（611–614）：阶段（Stage，M{n}）= 可验收的推进增量；工作项（Item）= 阶段内拆解。**旧名"大步/小步"
已弃用**（带"步"字与执行账的"步数"撞车，只改看得见的词，落盘键不变）。

```python
    def _one_plan_lines(self, todo: dict) -> list[str]:              # 629
        """一本书的渲染（`todo_lines` 的分支；按 agent 分之后逐本用）。"""
        todo = todo or {}                                            # 631
        milestone = todo.get("milestone")                            # 632
        steps = todo.get("steps") or []                              # 633
        history = todo.get("history") or []                          # 634
        if not milestone:                                            # 635
            lines = ["-（无进行中的阶段）"]                             # 636
            if history:                                              # 637
                last = history[-1]                                   # 639
                label = f"{last.get('id')} " if last.get("id") else ""  # 640
                lines.append(                                        # 641
                    f"- 已验收 {len(history)} 个阶段"
                    f"（最近：{label}{_one_line(str(last.get('goal', '')), 50)}）"  # 643
                )                                                    # 644
            return lines                                             # 645
        done_n = sum(1 for s in steps if s.get("done"))              # 646
        detail = []                                                  # 647
        if milestone.get("started_seq") is not None:                 # 648
            detail.append(f"自 R{milestone['started_seq']}")          # 649
        if steps or milestone.get("planned"):                        # 650
            detail.append(f"工作项 {done_n}/{len(steps)}")            # 651
        stage_id = f"{milestone.get('id')} " if milestone.get("id") else ""  # 652
        lines = [                                                    # 653
            f"- 阶段 {stage_id}{_one_line(str(milestone.get('goal', '')), 80)}"  # 654
            + (f"（{'；'.join(detail)}）" if detail else "")           # 655
        ]                                                            # 656
        if not milestone.get("planned"):                             # 657
            lines.append("  - 尚未拆工作项——先 add_item 拆出阶段内的工作项")  # 658
        acceptance = milestone.get("acceptance") or []               # 659
        if acceptance:                                               # 660
            lines.append(                                            # 661
                "- 验收标准：" + "；".join(_one_line(str(a), 60) for a in acceptance)  # 662
            )                                                        # 663
        for s in steps:                                              # 664
            mark = "x" if s.get("done") else " "                     # 665
            lines.append(f"  - [{mark}] {_one_line(str(s.get('text', '')), 80)}")  # 666
        for d in milestone.get("deferred") or []:                    # 667
            lines.append(f"  - [待人工验收] {_one_line(str(d), 60)}")  # 668
        if history:                                                  # 669
            lines.append(f"- 已验收 {len(history)} 个阶段")             # 670
        return lines                                                 # 671
```

**一本账的渲染**：
- 没阶段 → `-（无进行中的阶段）` + 已验收历史摘要（635–645）。
- 有阶段 → `- 阶段 M{id} {目标}（自 R{n}；工作项 x/y）` + 验收标准 + 工作项列表（646–670）。
- `planned` 为假 → 提醒"尚未拆工作项"（657–658）。

## 9.7 `todo_summary_line`（673–703）——终端底栏单行

```python
    def todo_summary_line(self) -> str:                              # 673
        """当前阶段 / 工作项的单行摘要（终端底栏用，无颜色）。…"""
        plans = self.plans_index()                                   # 679
        # 终端底栏只有一行：多本时先报"谁是当前阶段"（有 milestone 的第一本，优先 Main）
        todo = next((plans[k] for k in (registry_module.MAIN_AGENT_ID, *plans)  # 681
                     if (plans.get(k) or {}).get("milestone")), None) or {}  # 682
        if not todo and plans:                                       # 683
            todo = next(iter(plans.values()))                        # 684
        milestone = todo.get("milestone")                            # 685
        history = todo.get("history") or []                          # 686
        if not milestone:                                            # 687
            line = "无进行中的阶段"                                    # 688
            if history:                                              # 689
                line += f" · 已验收 {len(history)} 个"                 # 690
            return line                                              # 691
        steps = todo.get("steps") or []                              # 692
        stage_id = f"{milestone.get('id')} " if milestone.get("id") else ""  # 693
        line = f"阶段 {stage_id}{_one_line(str(milestone.get('goal', '')), 40)}"  # 694
        if milestone.get("planned") or steps:                        # 695
            done_n = sum(1 for s in steps if s.get("done"))          # 696
            line += f" · 工作项 {done_n}/{len(steps)}"                # 697
        else:                                                        # 698
            line += " · 未拆工作项"                                    # 699
        deferred = milestone.get("deferred") or []                   # 700
        if deferred:                                                 # 701
            line += f" · 待验收 {len(deferred)}"                       # 702
        return line                                                  # 703
```

**终端底栏（`wovra chat` 的状态条）的单行摘要**。**多本时先报"谁是当前阶段"**（681–682）：优先 Main，
其次按 plans 顺序找有 milestone 的第一本。**无颜色**（`bottom_toolbar` 不解析裸 ANSI，着色由终端决定）。

---

# §10 构造与加载（705–893）

## 10.1 `create`（707–741）

```python
    @classmethod
    def create(cls, goal: str, requirements: list[str] | None = None) -> "Task":  # 707–712
        """新建一个任务。id 用日期 + 短随机串，保证可读又不冲突。

        `acceptance_criteria` 参数已删除（2026-09-11 遗产整治）：实测
        0/77 会话有数据、src 内 0 处消费者…现行验收口径是阶段的 `acceptance` 字段。
        """
        now = datetime.now()                                         # 720
        task_id = now.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]  # 721
        return cls(                                                  # 722
            id=task_id,                                              # 723
            goal=goal,                                               # 724
            requirements=list(requirements or []),                   # 725
            workspace=str(tools_module.safety.workspace_root()),     # 726
            registry=[{                                              # 730
                "id": registry_module.MAIN_AGENT_ID, "name": "主agent",  # 731
                "description": "全局协调与未归属事务",                  # 732
                "file_domains": [], "status": "active", "inbox": [],  # 733
                "ctx_cur": 0, "ctx_peak": 0, "window": 0,             # 736
            }],                                                      # 737
            agent_id_scheme=registry_module.AGENT_ID_SCHEME,         # 738
            created_at=now.isoformat(timespec="seconds"),            # 739
            updated_at=now.isoformat(timespec="seconds"),            # 740
        )                                                            # 741
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 721 | **id = 日期 + 短随机串** | 可读（按时间排序）又不冲突 |
| 726 | `workspace` = 进程默认工作区 | 会话绑定文件世界 |
| 730–737 | **注册表默认只有主 agent** | `id=Main`、name="主agent"、`file_domains=[]`、观测字段 `ctx_cur/ctx_peak/window` |
| 738 | `agent_id_scheme = v2` | 新会话直接用新 ID 体系 |

**注意 730–737 注册表默认条目**：`id="Main"`（哨兵 ID）、`name="主agent"`（显示名）。**观测字段
`ctx_cur/ctx_peak/window`** 是"账本派生不落盘"之后**唯一留在条目上的观测**（735 注释）。

## 10.2 `load`（743–879）——加载期自愈的大本营

```python
    @classmethod
    def load(cls, task_id: str) -> "Task":                           # 744
        """从磁盘加载任务。task.json 是唯一的事实来源（source of truth）。

        加载期自愈（2026-09-11）：历史会话落盘的 `blocks` 可能是旧的 v1
        粗分块…迁移是**确定性、幂等**的，故可无风险随加载进行。
        """
        from . import registry as registry_module                    # 757
        from .blocks import migrate as migrate_module                # 758

        path = TASKS_ROOT / task_id / "task.json"                    # 760
        data = json.loads(path.read_text(encoding="utf-8"))          # 761
        try:                                                         # 762
            st = path.stat()                                         # 763
            loaded_sig = (st.st_mtime_ns, st.st_size)                # 764
        except OSError:                                              # 765
            loaded_sig = None                                        # 766
        known_fields = {f.name for f in dataclass_fields(cls)}        # 773
        dropped = sorted(set(data) - known_fields)                   # 774
        for key in dropped:                                          # 775
            data.pop(key, None)                                      # 776
        task = cls(**data)                                           # 777
        task._saved_sig = loaded_sig                                 # 778
        if dropped:                                                  # 779
            task.record("maintenance", "load：丢弃已删字段的遗留键（…）")  # 780–785
            task.save()                                              # 786
        # …（后面是一长串加载期自愈，见下）
        return task                                                  # 879
```

**`load` 是"加载期自愈"的大本营**——它做**七件**事（每件都幂等，可安全随加载进行）：

| # | 做什么 | 行 |
|---|---|---|
| 1 | **丢弃已删字段的遗留键** | 773–786 |
| 2 | **Agent ID 体系迁移 v1→v2** | 793–810 |
| 3 | **注册表回填**（补没赶上 promote 的分域产物） | 811–831 |
| 4 | **同名条目合并** | 832–840 |
| 5 | **历史块结构迁移 v1→v3** | 841–849 |
| 6 | **`notes_started` 自愈** | 850–860 |
| 7 | **goal 回填** | 861–872 |

**第 1 件（773–786）——丢弃已删字段**：`cls(**data)` 遇到未知键直接 `TypeError`。字段从 dataclass 删掉后，
历史 task.json 里的旧键全是未知键——**实测 77/77 个会话都带 `acceptance_criteria`**，不过滤则所有历史会话加载即崩。
**统一丢弃任何不在当前 dataclass 字段里的键**（往后删字段不用再改加载口）。

**第 2 件（793–810）——ID 体系迁移**：旧体系主 agent 占 `A`、顶层域 `A-1`；新体系主 agent = `Main`、顶层域
`A/B/C…`。**必须先看版本标记**：迁移非幂等（新体系 `A-1` = 域 A 的子域），重复迁移会把子域读成顶层域。
故只在 `agent_id_scheme < 2` 时做一次，做完落 2。

**第 3 件（811–831）——注册表回填**：注册表落实是本日才接上的下游，此前已 promote 的分域产物不会再触发
promote → 不补则历史会话的注册表永远只有主 agent。**幂等**，可随加载进行。

**第 4 件（832–840）——同名条目合并**：名字是路由/归属的唯一身份，同名两条让界面并列两个同名 agent
（实测会话 20260918-165925-fe2e72 的 A/B）。回填按位置发 id、落地按名字就地更新——同一棵树两条路径认到
不同 id 的产物就长这样，故在回填之后立刻收口。

**第 5 件（841–849）——块结构迁移**：历史会话落盘的 `blocks` 可能是旧 v1 粗分块（`close_round` 曾落 v1，
而整理/视图/展开一律按 v3 取块；两套编号空间相同而切法不同）。按事件流重算为 v3 并落盘——确定性、幂等。

**第 6 件（850–860）——`notes_started` 自愈**：老会话里只要有任何一轮写成了段落，就按"已经进过水位那一批"
认（此后一轮一压缩，不必等分域落地）。

**第 7 件（861–872）——goal 回填**：`Task.goal` 与 `TaskState.goal` 长期分域，实测前者空后者有值 → 人视图
一直显示"（目标待明确）"。幂等，随加载进行。

**最后一件重要的事（873–878）——加载不再改工作区**：这里曾把进程级 `safety.PROJECT_ROOT` 改成会话的
workspace——serve 是多线程的，于是"另一个标签页点开别的会话"就能把正在跑的那一轮的文件世界换掉
（read_file 被解析到别的目录而报"文件不存在"）。**现在由用的人在自己的线程里绑**：`cli.prompt._build_agent`
开头 `safety.bind_workspace(task.workspace)`——一轮一个线程，各绑各的。

## 10.3 `load_or_create`（881–893）

```python
    @classmethod
    def load_or_create(cls, task_id: str, goal: str,
                       requirements: list[str] | None = None) -> "Task":  # 881–887
        """已存在则加载（断点续做），否则新建。演示"停止-恢复"的入口。"""
        if (TASKS_ROOT / task_id / "task.json").exists():            # 889
            return cls.load(task_id)                                 # 890
        task = cls.create(goal, requirements)                        # 891
        task.id = task_id  # 固定 id，让第二次运行能找到同一个任务      # 892
        return task                                                  # 893
```

**已存在则加载（断点续做），否则新建**。892 行固定 id——第二次运行能找到同一个任务。

---

# §11 状态更新与持久化（895–964）

## 11.1 `record`（897–906）

```python
    def record(self, kind: str, detail: str) -> None:                # 897
        """向历史追加一条事件，并刷新更新时间。"""
        self.history.append({                                        # 899
            "time": datetime.now().isoformat(timespec="seconds"),    # 901
            "kind": kind,      # 如 user_input / tool_call / tool_result / final_answer  # 902
            "detail": detail,                                       # 903
        })                                                           # 274
        self.updated_at = datetime.now().isoformat(timespec="seconds")  # 904
```

**追加一条历史事件**。`kind` 取 `_KIND_LABELS` 里的值（user_input/tool_call/tool_result/final_answer/...）。
**只追加不修改**——可恢复性的基础。

**908–915 注释**：`set_summary` 与 `apply_state` 已删（V1 残留，0 消费者）。`summary` 字段本身保留（兼容历史）。

## 11.2 `save`（919–964）

```python
    def save(self) -> None:                                          # 919
        """把当前状态写到磁盘：task.json + report.md。…"""
        directory = TASKS_ROOT / self.id                              # 937
        directory.mkdir(parents=True, exist_ok=True)                  # 938
        data = sanitize_surrogates(                                   # 940
            json.dumps(asdict(self), ensure_ascii=False, indent=2)    # 941
        )                                                            # 942
        report = sanitize_surrogates(self._render_report())           # 943
        with _save_lock(self.id):                                     # 944
            _write_atomic(directory / "task.json", data)              # 945
            try:                                                      # 951
                st = (directory / "task.json").stat()                 # 952
                self._saved_sig = (st.st_mtime_ns, st.st_size)        # 953
            except OSError:                                           # 954
                self._saved_sig = None                                # 955
            try:                                                      # 956
                _write_atomic(directory / "report.md", report)        # 957
            except OSError as error:                                  # 958
                self.record("maintenance", f"report.md 写入失败（{error}）…")  # 959–963
            _cleanup_stale_tmp(directory)                             # 964
```

**写到两个文件**：
- **`task.json`（数据本身）**：写不进**必须上抛**（宁让调用方看见失败，不假装成功）。
- **`report.md`（派生的人视图）**：失败**只记一笔账**，下一次保存重写（信息没丢，只是晚了点）。

**为什么失败策略不对称**（930–935）：task.json 是数据本身，report.md 是可重写的派生物——被外部查看器
占着时不该拖垮正在进行的会话。

**`_saved_sig`（946–955）**：记下"我写完之后盘上是什么样"（mtime+size）。后台维护线程与下一轮的 agent
会同时写这份文件，后写的会盖掉先写的。有了签名，另一边就能用一次 stat 判断"盘上是不是别人写过"，只在
真被改过时才重读+并集合并（`Agent._rebase_if_stale`）——既救得住产物，也不必每次保存都重解析整份文件。

---

# §12 视图（966–1089）

## 12.1 `context`（968–999）——给模型的任务上下文（⚠ 遗产）

```python
    def context(self, last_n: int = 10) -> str:                      # 968
        """生成给模型看的任务上下文（作为 system prompt 的一部分）。

        ⚠ 遗产·待处置（2026-09-11 遗产整治残留）：src/ 内**已无消费者**——
        现行装配由 `cli/prompt.py::_system_prompt` 与 agent/assembly.py 承担，
        本方法只剩 tests 在用。保住不删是怕手改/外部脚本还在调；下一步
        （Level 1 装配按域分化）一并裁定去留。
        """
        lines = ["# 当前任务"]                                        # 981
        if self.goal:                                                # 982
            lines.append(f"\n目标：{self.goal}")                       # 983
        else:                                                        # 984
            lines.append("\n目标：尚未明确。请在对话中逐步理解用户想做什么，…")  # 985–988
        if self.requirements:                                        # 989
            lines.append("\n## 需求\n" + "\n".join(f"- {r}" for r in self.requirements))  # 990
        lines.append(f"\n状态：{self.status}")                         # 991
        if self.summary:                                             # 992
            lines.append("\n## 之前的进展摘要\n" + self.summary)       # 993
        if self.history:                                              # 994
            lines.append("\n## 最近发生\n" + "\n".join(               # 995
                f"- [{e['time']}] {e['kind']}: {e['detail']}"          # 996
                for e in self.history[-last_n:]                        # 997
            ))                                                       # 998
        return "\n".join(lines)                                       # 999
```

**⚠ 遗产·待处置**（971 注释）：src/ 内**已无消费者**——现行装配由 `cli/prompt.py::_system_prompt` 与
`agent/assembly.py` 承担，本方法只剩 tests 在用。**保住不删**是怕手改/外部脚本还在调。

## 12.2 `_render_report`（1001–1031）——人读的 report.md

```python
    def _render_report(self) -> str:                                  # 1001
        """渲染人类可读的 report.md。…"""
        lines = [                                                    # 1008
            f"# 任务报告：{self.id}",                                  # 1009
            "",                                                       # 1010
            f"- **目标**：{self.goal}",                                # 1011
            f"- **状态**：{self.status}",                              # 1012
            f"- **创建时间**：{self.created_at}",                       # 1013
            f"- **更新时间**：{self.updated_at}",                       # 1014
        ]                                                            # 1015
        if self.requirements:                                        # 1016
            lines.append("\n## 需求\n")                               # 1017
            lines += [f"- {r}" for r in self.requirements]            # 1018
        lines.append("\n## 计划（阶段 / 工作项）\n")                    # 1019
        lines += self.todo_lines()                                    # 1020
        lines.append("\n## 当前进展（AI 维护）\n")                      # 1021
        lines.append(self.summary or "_尚无进展摘要。_")                # 1022
        if self.history:                                              # 1023
            lines.append("\n## 时间线\n")                              # 1024
            lines += self._render_timeline(self.history)               # 1027
            lines.append("\n> 各事件为单行摘要；未截断的工具返回原文见同目录 task.json。")  # 1028–1030
        return "\n".join(lines) + "\n"                                # 1031
```

**report.md 是给人一眼看懂的**：目标/状态/计划/进展/时间线。**历史每个事件压成单行摘要**（完整内容在
task.json）。**时间线全量渲染**（不砍头部活动——否则"没头没尾"）。

## 12.3 `_render_timeline`（1033–1076）——时间线降噪

```python
    def _render_timeline(self, events: list[dict]) -> list[str]:      # 1033
        """把事件列表渲染成人类可读的时间线。

        两个降噪规则：
        1. 相邻的 tool_call + tool_result 合并成一行——正常人关心的是
           "调了什么、成功没有"，而不是工具返回的内容原文；
        2. 其余每个事件压成一行（_one_line），避免多行内容冲垮列表。
        """
        merged: list[str] = []                                       # 1041
        i = 0                                                        # 1042
        while i < len(events):                                       # 1043
            event = events[i]                                        # 1044
            time = event["time"]                                     # 1045
            label = _KIND_LABELS.get(event["kind"], event["kind"])    # 1046
            detail = _one_line(event["detail"])                      # 1047
            if (event["kind"] == "tool_call"                          # 1049
                    and i + 1 < len(events)                           # 1051
                    and events[i + 1]["kind"] == "tool_result"):      # 1051
                result_event = events[i + 1]                         # 1054
                _, _, result = result_event["detail"].partition(" -> ")  # 1056
                merged.append(                                       # 1057
                    f"- `{time}` **{label}**：{detail}{self._result_tail(result)}"  # 1058
                )                                                    # 1059
                i += 2  # 结果事件已并入本行，跳过                       # 1060
                continue                                              # 1061
            if event["kind"] == "tool_result":                        # 1063
                # 孤立的 tool_result：通常是因为"最近 N 条"窗口恰好切在
                # 一对事件的中间，找不到配对的 tool_call。
                name, _, result = event["detail"].partition(" -> ")   # 1067
                merged.append(                                       # 1068
                    f"- `{time}` **{label}**：{_one_line(name)}{self._result_tail(result)}"  # 1069
                )                                                    # 1070
                i += 1                                                # 1071
                continue                                              # 1072
            merged.append(f"- `{time}` **{label}**：{detail}")         # 1074
            i += 1                                                    # 1075
        return merged                                                # 1076
```

**两个降噪规则**：
1. **相邻 tool_call + tool_result 合并成一行**（1049–1061）——关心"调了什么、成功没有"，不是工具返回原文。
2. 其余每个事件压成单行（1074）。

**孤立 tool_result**（1063–1072）：通常是"最近 N 条"窗口恰好切在一对事件的中间——同样只报字数，不贴内容。

## 12.4 `_result_tail`（1078–1089）

```python
    @staticmethod
    def _result_tail(result: str) -> str:                             # 1079
        """把工具结果文本转成给人看的一句话（错误原文/字数/短结果）。

        成败判定委托 `tools/status.py`（唯一权威）：此前是全文子串匹配，
        正文里出现"工具执行出错"等字样就报失败——读源码必中招。
        """
        if result_status(result) != "ok":                             # 1085
            return "，失败：" + _one_line(result, 80)                   # 1086
        if len(result) > 60:                                         # 1087
            return f"，返回 {len(result)} 字（详见 task.json）"          # 1088
        return "，结果：" + _one_line(result, 60)                       # 1089
```

**成败判定委托 `tools/status.py`**（唯一权威，1082–1084）：此前是全文子串匹配（正文出现"工具执行出错"就报
失败——读源码必中招）。

---

# §13 【附录 A】函数索引

| 函数 | 定义处 | 摊开节 | 一句话 |
|---|---|---|---|
| `_save_lock` | 73 | §3.2 | 按 task id 的落盘锁 |
| `_replace_with_retry` | 83 | §3.3 | os.replace + 退避重试 |
| `_write_atomic` | 99 | §3.4 | 唯一 tmp → fsync → replace |
| `_cleanup_stale_tmp` | 116 | §3.5 | 清历史崩溃半截 tmp |
| `_section_need` | 211 | §5.1 | 一节完整渲染字符数 |
| `_fit_section` | 216 | §5.2 | 一节内保最新条目 |
| `sanitize_surrogates` | 243 | §6.1 | 清洗未配对代理字符 |
| `find_children` | 253 | §6.2 | 扫子任务 |
| `TaskState.close_items` | 301 | §7.2 | 结案（唯一匹配才移除） |
| `TaskState.apply_patch` | 325 | §7.3 | 应用整理补丁 |
| `TaskState.render` | 371 | §7.4 | 渲染成给模型看的文本 |
| `_one_line` | 445 | §8.2 | 多行压一行 |
| `Task.apply_state_patch` | 553 | §9.3 | 合并 state_patch 进持久字段 |
| `Task.get_state` | 578 | §9.4 | 以 TaskState 读状态 |
| `Task.plan_of` | 584 | §9.5 | 取某 agent 计划（引用） |
| `Task.plan_read` | 591 | §9.5 | 只读看计划（拷贝） |
| `Task.set_plan` | 595 | §9.5 | 覆盖计划 |
| `Task.plans_index` | 601 | §9.5 | 所有计划（含旧全局） |
| `Task.todo_lines` | 608 | §9.6 | 计划人视图 |
| `Task._one_plan_lines` | 629 | §9.6 | 一本账渲染 |
| `Task.todo_summary_line` | 673 | §9.7 | 终端底栏单行 |
| `Task.create` | 707 | §10.1 | 新建任务 |
| `Task.load` | 743 | §10.2 | 加载 + 七件自愈 |
| `Task.load_or_create` | 881 | §10.3 | 存在则加载否则新建 |
| `Task.record` | 897 | §11.1 | 追加历史事件 |
| `Task.save` | 919 | §11.2 | 写 task.json + report.md |
| `Task.context` | 968 | §12.1 | 给模型的任务上下文（⚠遗产） |
| `Task._render_report` | 1001 | §12.2 | report.md 渲染 |
| `Task._render_timeline` | 1033 | §12.3 | 时间线降噪 |
| `Task._result_tail` | 1078 | §12.4 | 结果一句话 |

---

# §14 【附录 B】字段速查

## 14.1 `Task` 字段（Dataclass，455 起）

| 字段 | 行 | 含义 |
|---|---|---|
| `id` | 466 | 任务 id |
| `goal` | 467 | 目标（人视图显示；权威在 task_state.goal） |
| `requirements` | 471 | ⚠遗产·标废不删 |
| `status` | 472 | in_progress/blocked/done/merged |
| `summary` | 476 | ⚠遗产·标废不删（set_summary 已删） |
| `history` | 479 | 只追加事件流 |
| `rounds` | 481 | Round/Event 结构化历史 |
| `task_state` | 482 | 状态账本 dict |
| `workspace` | 488 | 会话绑定工作区 |
| `safety_mode` | 491 | approve/auto |
| `approved_tags` | 494 | "同意以后同类"白名单 |
| `mode` | 496 | 上下文模式 |
| `provider`/`model`/`reasoning` | 500–502 | 渠道商/模型/思考强度 |
| `parent_id`/`org_context`/`pending_instruction` | 512–514 | ⚠遗产三件套 |
| `todo` | 515 | 旧全局计划（读兼容） |
| `todos` | 519 | 计划按 agent 分 |
| `registry` | 523 | agent 注册表 |
| `agent_id_scheme` | 527 | ID 体系版本 |
| `pending_view` | 531 | ⚠已废弃（switch_view 已删） |
| `chat` | 535 | 传话线程 |
| `file_map_sig` | 539 | 文件地图注入签名 |
| `public_files` | 545 | 无主活性文件 |
| `notes_started` | 549 | 第一次水位批次已发出 |
| `created_at`/`updated_at` | 550–551 | 时间戳 |

## 14.2 `TaskState` 字段（278 起）

| 字段 | 行 | 含义 |
|---|---|---|
| `goal` | 287 | 目标 |
| `constraints`/`decisions`/`completed` | 288–290 | 约束/已决策/已完成 |
| `known_issues`/`open_questions` | 291–292 | 已知问题/待解决 |
| `escalations` | 296 | 决策升级（需人拍板） |
| `experiments` | 297 | 待办实验（需人当传感器） |
| `current_status` | 298 | 当前状态一句话 |
| `is_done` | 299 | 是否完成 |

## 14.3 模块级常量

| 常量 | 行 | 值 | 含义 |
|---|---|---|---|
| `TASKS_ROOT` | 47 | `WOVRA_TASKS_ROOT` 或 `项目根/tasks` | 任务目录 |
| `_SAVE_ATTEMPTS`/`_SAVE_BACKOFF` | 69–70 | 6 / 0.05 | 落盘重试 |
| `STATE_LIST_CAP` | 135 | 200 | 每类列表容量 |
| `_PATCH_LIST_FIELDS` | 138 | 7 字段 | state_patch 允许的列表字段 |
| `_MODEL_SIDE_SECTIONS` | 159 | 6 节 | 进模型的节（completed 排除） |
| `_STATE_SECTION_ORDER` | 188 | 7 节 | 渲染顺序 |
| `_STATE_SECTION_PRIORITY` | 202 | 7 节 | 配额优先级 |
| `_STATE_TRIM_NOTE` | 208 | 字符串 | 裁剪总注 |
| `_KIND_LABELS` | 434 | 7 标签 | 事件 kind → 中文 |

---

# §15 已确认的问题（读代码时留意）

| # | 位置 | 问题 |
|---|---|---|
| 1 | task.py:971 | `context()` **已无消费者**（遗产·待处置）——src 内装配不用它，只剩 tests 在用 |
| 2 | task.py:471/476/512–514 | `requirements`/`summary`/`parent_id` 三件套是**标废不删**的遗产字段（删会丢历史数据） |
| 3 | task.py:158 注释 | "待装配按域分化时按 file_domains 分片"——V4 已取消按域重组，这段注释过时 |
