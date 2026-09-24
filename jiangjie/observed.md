# `src/wovra/observed.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 按行号逐行解释观察快照（261 行，🟢 浅读级）
>
> **行号基准**：2026-09-22 工作区版本。行内行号会漂移，**以函数名与节号为准**。
>
> **这一文件的角色**：**"你读过的文件变了"通知的写侧与读侧**（V4 §3.7）——
> 记录 agent 观察到的文件快照，文件被外部改动时算出差异注入轮首。
>
> 配套：`jiangjie/agent/core.md`（已读，`_observe_tool_effect` 写这里）、`jiangjie/agent/assembly.md`
> （已读，`_with_file_change_notice` 读这里）。

---

## 目录

| 节 | 行号 | 内容 |
|---|---|---|
| §1 | 1–35 | docstring 与常量 |
| §2 | 37–68 | 路径/槽位/存储工具 |
| §3 | 70–119 | 写侧（record/note_write） |
| §4 | 120–199 | 读侧（snapshot/stale_report/差异） |
| §5 | 199–261 | 变更清单 / 通知文本 |

---

# §1 docstring 与常量（1–35）

```python
"""观察快照：把"agent 看过什么"落成盘上文件，供"文件变了"通知做差异。…"""
_MAX_HUNK_LINES = 14
```

**核心**：观察快照落盘（`.wovra/observed/<view>/<路径__>/<hash>.txt`，索引写进 `<view>/index.json`），下次装配时算差异 → "文件变了"通知。

---

# §2 路径/槽位/存储工具（37–68）

```python
def _root(workspace: Path) -> Path:                                # 37
    """观察目录（.wovra/observed）。"""
def _slot(workspace: Path, view: str) -> Path:                     # 41
    """某视图的观察目录。"""
def _safe(text: str) -> str:                                       # 45
    """路径 → 安全文件名（/ 与 \ 都换 __）。"""
def _load(path: Path) -> dict:                                     # 50
def _dump(path: Path, data: dict) -> None:                         # 58
    """尽力写观察文件（write_text 直接覆盖，失败静默吞掉，非原子）。"""
def _digest(text: str) -> str:                                     # 66
```

**存储工具**：观察文件按 `(workspace, view, rel)` 落盘（`.wovra/observed/`，不占 task.json）。

---

# §3 写侧（70–120）

```python
def record(workspace: Path, view: str, rel: str, content: str, *,  # 70
           by: str = "read") -> None:
    """记录一次观察（读/写）。…"""
def note_write(workspace: Path, view: str, rel: str, seq: int = 0,  # 91
               task: str = "", content: Optional[str] = None) -> None:
    """记录一次写入（带轮号与摘要）。…"""
def _write_entries(writes: dict, rel: str) -> list[dict]:          # 120
```

**写侧**：`record`（读/写观察）、`note_write`（写入带轮号与摘要）。**按视图隔离**——A 观察到的
A 自己用，不给 B 看（B 可能看到 A 改一半的文件）。

---

# §4 读侧（120–199）

```python
def snapshot_text(workspace, view, rel) -> Optional[str]:          # 133
    """取观察快照的正文（没观察过 → None）。"""
def stale_report(workspace, view, rel, now, ...) -> str:           # 142
    """文件 vs 快照的差异报告（"你读过后改了什么"）。…"""
def _read(path: Path) -> Optional[str]:                            # 155
def _observed_text(...) -> Optional[str]:                          # 162
def _hunks(before, after, limit) -> tuple:                         # 170
    """差异块（行级，带上下文）。…"""
def _history_versions(workspace, rel) -> int:                      # 191
```

**读侧**：`stale_report` 是核心——文件 vs 快照算差异（`_hunks` 行级差异块），给"你读过后改了什么"。

---

# §5 变更清单 / 通知文本（199–261）

```python
def changes(workspace: Path, view: str, *, limit: int = _MAX_HUNK_LINES) -> list[str]:  # 199
    """该视图名下所有"读过后被改"的文件的差异行。…"""
def notice_text(workspace: Path, view: str, *, limit: int = _MAX_HUNK_LINES) -> str:  # 258
    """给装配层轮首注入的通知文本（无变化返回空串）。…"""
```

**`notice_text`**：`assembly._with_file_change_notice` 直接调它——该视图名下所有"读过后被改"文件的
差异行，无变化返回空串（不占位）。
