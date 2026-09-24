# `src/wovra/serve.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 按行号逐行解释 Web 服务层（2478 行，🟡 中读级：接口 + 关键行为）
>
> **行号基准**：2026-09-22 工作区版本（`serve.py` 2478 行）。行内行号会随并行改动漂移，
> **以函数名与节号为准**。
>
> **这一文件的角色**：**人视图前端**的 HTTP API + 静态文件服务（`wovra serve`，默认
> 127.0.0.1:8600）。核心口径：**task.json 是唯一事实源，前端是只读投影**——接口层零 LLM、
> 会话数据 GET-only；**唯一写通道是「新建会话 / 追加一轮对话」＋ `/api/settings`**（写仓库根
> `.env`，改的是运行参数、不碰任何 task.json）；驱动 agent 跑轮的是 POST `/api/sessions/<id>/turn`
> 与 `/resume`（经 job 队列），`/api/jobs/*` 的 GET 只读、`/answer` `/cancel` 是交互桥回填与取消。
>
> 配套：`jiangjie/README.md`（总纲，本篇是 G1）、`jiangjie/agent/core.md`（已读，`_execute_turn` 调 `core.run`）。

---

## 目录

| 节 | 行号 | 内容 |
|---|---|---|
| §1 | 1–36 | import 与全局 |
| §2 | 38–222 | 用量解析工具 |
| §3 | 224–335 | agent 统计 |
| §4 | 336–425 | 回合辅助 / agent 构造 |
| §5 | 426–679 | `_execute_turn`（轮执行线程） |
| §6 | 681–793 | 项目树 / 文件列表 |
| §7 | 794–880 | 成本/用量/确认 |
| §8 | 881–1091 | 维护状态 / todo / 会话摘要 |
| §9 | 1094–1338 | 视图 / 共享投影 / 事件归属 |
| §10 | 1340–1612 | 轮元数据 / 会话元数据 |
| §11 | 1613–1756 | 轮详情 / 视图字节 / 上下文导出 |
| §12 | 1758–1827 | 缓存 / 服务器 |
| §13 | 1829–2260 | HTTP 处理器（GET/POST/DELETE 路由） |
| §14 | 2261–2478 | 辅助（API 收尾/启动） |
| §15 | — | 附录：HTTP API 总表 |

---

# §1 import 与全局（1–36）

```python
"""Web 服务：只读 API + 静态前端（人视图仪表盘）。…"""
from __future__ import annotations                                # 15
import argparse, itertools, json, os, re, sys, threading, time     # 17–24
from datetime import datetime                                      # 25
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # 26
from pathlib import Path                                           # 27
from typing import Iterable                                        # 28
from urllib.parse import parse_qs, unquote, urlparse               # 29
from . import registry as registry_module                          # 31
from . import task as task_module                                  # 32
from . import tokens as tokens_module                              # 33
from . import views as views_module                                # 34
from .tools import eyes as eyes_module                             # 35
```

**纯标准库 HTTP 服务器**（`http.server`），无框架。**只读投影**是设计核心——API 层从 task.json
机械派生 JSON，零 LLM。

---

# §2 用量解析工具（38–165）

```python
def _content_text(content) -> str:                                 # 38
    """消息内容 → 纯文本（图片 parts 走文字说明）。"""
def parse_usage_row(detail: str) -> dict | None:                   # 71
    """把 history 里的 usage 行解析成结构化字段。…"""
def _blank_usage() -> dict:                                        # 108
    """空用量账（前端展示用）。"""
def _merge_usage(agg: dict, row: dict) -> None:                    # 113
    """把一行 usage 合并进聚合账。"""
def round_open_times(rounds: Iterable[dict]) -> list[tuple[int, str]]:  # 127
    """每轮的**开轮时刻**（首事件时间；没有事件的轮沿用上一轮的）。"""
def round_usage_map(data: dict) -> dict[int, dict]:                # 150
    """轮 → 用量（usage 行按轮号归属）。…"""
```

**用量解析**：`parse_usage_row` 解析 `history` 里的 `[working] round=… prompt=… cached=… ttft=…`
格式的 usage 行；`round_usage_map` 按轮号归属。**前端用量页的数据源**。

---

# §3 agent 统计（224–335）

```python
def agent_cost_map(data: dict) -> dict[str, dict]:                 # 224
    """agent → 成本汇总（按 by= 段归属）。"""
def agent_stats(                                                     # 247
    data: dict, ledger: dict | None = None, plan: dict | None = None
) -> list[dict]:
    """每个 agent 的状态条：轮/步/转出/上下文占用/窗口。…"""
```

**agent 统计**：前端顶栏每个 agent 的状态条（轮/步/转出/上下文占用）。`agent_cost_map` 按 `by=` 段
归属成本。

---

# §4 回合辅助 / agent 构造（336–425）

```python
def _main_or_landing(r: dict, ledger: dict, main_id: str) -> str:  # 336
    """事件该归属哪个 agent（无落点的轮按主 agent）。"""
def _ask_timeout() -> int:                                         # 365
    """ask_user 的等待上限（WOVRA_ASK_TIMEOUT，默认 1800s）。"""
def _round_seq_for(agent, content: str | None) -> int:             # 373
    """从 agent 的 content 里嗅探轮号（"R{n}" 前缀）。"""
def _build_turn_agent(task):                                       # 401
    """按会话构造执行 agent（懒导入 _build_agent，绑定工作区）。"""
```

---

# §5 `_execute_turn`（426–679）——轮执行线程

```python
def _execute_turn(job_id: str, task_id: str, content: str) -> None:  # 426
    """轮执行线程：CLI 同款管线（会话锁 → agent → run → 补整理）。…"""
    job = _JOBS[job_id]                                            # 434
    from .cli import prompt as _cli_prompt                         # 435
    from .cli.session import _acquire_session_lock, _release_session_lock  # 436
    from .tools import interaction as _interaction                 # 437
    from .tools import safety as _safety                           # 438
    # MODE_MANAGED 与 _build_agent 的懒导入在 _build_turn_agent（420–421）

    def _wait(kind: str, text: str, choices: list | None = None,
              multi: bool = False):                                # 445–446
        ev.clear()                                                 # 447
        job["pending"] = {"type": kind, "question": text,
                          "choices": choices or [], "multi": bool(multi)}  # 448–449
        got = ev.wait(_ask_timeout())                              # 450
        job["pending"] = None                                      # 451
        return (state.get("answer") or ""), got                    # 452

    def web_ask_user(question: str, choices: str = "",
                     multi: bool = False) -> str:                  # 454
        opts = _interaction._split_choices(choices)[:8]            # 455
        ans, got = _wait("ask", question, opts, multi)             # 456
        # 458–466 字母→选项映射（A–H）：回答 "A" 转成实际选项文本
    def web_ask_yes_no(question: str) -> bool:                     # 468
        """确认闸门（审批模式）：自主全放行；白名单命中放行；always 记入白名单。"""
        tag = confirm_tag(question)                                # 471
        # 471–483 先判 mode/白名单，484 行才 _wait("confirm", question)
        ans, got = _wait("confirm", question)                      # 484
    # 495–497 monkey-patch 补丁（646–648 finally 恢复）
    orig_ask, orig_yes = _cli_prompt.ask_user, _safety._ask_yes_no  # 495
    _cli_prompt.ask_user = web_ask_user                            # 496
    _safety._ask_yes_no = web_ask_yes_no                           # 497
    try:                                                           # 499
        job["status"] = "running"                                  # 500
        task = task_module.Task.load(task_id)                      # 501
        ...
        with _TURN_GATE:                                           # 510
            _acquire_session_lock(task)  # 被占用时抛 SystemExit    # 511
            try:                                                   # 512
                agent = _build_turn_agent(task)                    # 513
                ...
                answer = agent.resume(  # 602–605（content is None 续跑）
                    on_thinking=..., on_answer_delta=...,
                )  # else 607–611: answer = agent.run(content, on_thinking=..., on_answer_delta=...)
                ...
                agent.organize_backlog()  # 异步：排队即返回       # 620
            finally:                                               # 621
                _release_session_lock(task)                        # 622
        job["status"] = "done"                                     # 623
        job["answer"] = answer                                     # 624
```

**轮执行线程**（前端发消息 → 真正驱动 agent 的地方）：
- **交互桥**（445–497）：轮内 `ask_user`/确认不再走 stdin——发布到 `job.pending`（前端渲染选项/输入框），
  `/api/jobs/{id}/answer` 回填后 `_ev` 置位放行；`_wait` 返回 `(answer, got)`，`got` 表示是否在
  超时（`_ask_timeout()`，默认 30 分钟）内等到——超时回退发生在调用方（ask → 空回答、confirm → 拒绝）；
  495–497 monkey-patch `_cli_prompt.ask_user` / `_safety._ask_yes_no` 生效，646–648 finally 恢复；
- **会话锁**（511）：与 CLI 同一把锁（`_acquire_session_lock(task)`），网页与终端不会同时跑同一会话；
- **run → 收尾**（602–620）：`agent.run`（或续跑 `agent.resume`）+ `organize_backlog`（异步，排队即返回）；
- **finally / done**（621–624）：`_release_session_lock(task)` → `job["status"]="done"`、`job["answer"]=answer`。

---

# §6 项目树 / 文件列表（681–793）

```python
def project_tree(workspace: str, data: dict | None = None) -> dict:  # 681
    """项目页：文件树 + 分域树（只读投影）。…"""
def fs_list(path: str | None) -> dict:                             # 758
    """工作区文件列表（fs/ls 端点）。"""
```

**项目页数据源**：`project_tree` 是前端"项目页"（文件树 + 分域生长树画布）的只读投影。

---

# §7 成本/用量/确认（794–880）

```python
def parse_llm_call(detail: str) -> dict | None:                    # 794
    """把 history 里的 llm_call 行解析成结构化字段。…"""
def tool_call_count(history: list[dict] | None) -> int:            # 815
    """工具调用次数（tool_call 事件计数）。"""
def usage_totals(history: list[dict] | None) -> dict:              # 825
    """用量合计（成本页的 Σ）。"""
def confirm_tag(question: str) -> str:                             # 860
    """确认问题 → "同类"标签（三型）：命中 `` `X` `` → "cmd:X"；删除文件 → "del:路径"；
    其余 → "q:"+前 60 字（同类判据，审批三选项的"以后同类"靠它）。"""
```

---

# §8 维护状态 / todo / 会话摘要（881–1038）

```python
def maint_state(data: dict) -> dict:                               # 881
    """维护进度条的状态：在跑/跑了多久/收没收尾。…"""
    rounds = [r for r in (data.get("rounds") or [])
              if isinstance(r, dict)]                              # 901
    pending = [r.get("seq") for r in rounds
               if str(r.get("org_state") or "") == "pending"]      # 902–903
    splitting = [r.get("seq") for r in rounds
                 if str(r.get("split_state") or "")
                 in ("running", "deferred")]                       # 911–912
    last_defect = ""                                               # 913
    for r in rounds:                                               # 915
        if str(r.get("split_state") or "") == "failed":            # 916
            note = str(r.get("split_note") or "").strip()          # 917
            last_defect = f"分域失败：{note}" if note else "分域失败（无原因记录）"  # 918
            break                                                  # 919
    since = batch = last_end = finished_at = ""                    # 920–923
    for h in data.get("history") or []:                            # 924
        kind = str(h.get("kind") or "")                            # 927
        detail = str(h.get("detail") or "")                        # 928
        if kind == "maintenance" and detail.startswith("启动：批次"):  # 929
            since, batch, last_end, finished_at = str(h.get("time") or ""), detail, "", ""  # 930
        elif kind == "maintenance" and detail.startswith("结束："):  # 931
            last_end, finished_at, since = detail, str(h.get("time") or ""), ""  # 934
        elif kind in ("split_defect", "split_stale"):              # 935
            last_defect = detail                                   # 936
        elif kind == "split" and ("失败" in detail or "异常" in detail):  # 937
            last_defect = detail                                   # 938
    ...
    if since and elapsed > _MAINT_STALE_AFTER:                     # 950
        return {"active": False, "phase": "", "since": since, "elapsed": elapsed,
                "org_pending": pending, "splitting": splitting, "batch": batch,
                "last_end": last_end or "（上次维护没有正常收尾：进程可能被重启/中断）",
                "finished_at": finished_at, "last_defect": last_defect, "stale": True}  # 951–954
    ...
    return {"active": bool(since), "phase": phase, "since": since,
            "elapsed": elapsed, "org_pending": pending, "splitting": splitting,
            "batch": batch, "last_end": last_end, "finished_at": finished_at,
            "last_defect": last_defect, "stale": False}            # 964–967

def todo_log(data: dict, limit: int = 60) -> list[dict]:           # 970
    """todo/账本变更的时间线（前端账本页）。"""
def session_summary(task_id: str, data: dict) -> dict:             # 1039
    """会话摘要（list 页 + 顶栏）。"""
```

**`maint_state`**：前端维护进度条的数据源——**靠 history 里的"启动：/结束："对**判断"在跑/收了没"
（V4 之前不写这两个端点，前端进度条在 V4 下从不亮起，2026-09-18 实测）。

---

# §9 视图 / 共享投影 / 事件归属（1094–1338）

```python
def pending_views(task_id: str, domain: str = "") -> dict | None:  # 1094
    """各视图的装配口径体量（只读派生）。…"""
def _shared_views_payload(agent, task) -> dict:                    # 1152
    """V4 的"各 agent 看到什么"：**同一份共享历史** ＋ 各 agent 的职责与文件。…"""
    forked = [e for e in (task.registry or [])                    # 1173
              if isinstance(e, dict) and int(e.get("forked_at") or 0) > 0]  # 1174
    if forked:                                                      # 1175
        # fork 之后：各家各有各的上下文（rows 循环 1186–1214）
        rows.append({
            "id": str(e.get("id") or ""), "name": str(e.get("name") or ""),
            "is_main": ..., "shared": False, "count": ...,
            "total_chars": ..., "tokens": ..., "measured": ...,
            "forked_at": ...,                                      # 1206–1214
        })
        return {
            "agents": rows, "shared": False, "forked": True,
            "window": ..., "note": "各 agent 已有自己的上下文（首次激活＝fork："
            "公共快照＋职责；`tokens` 现算、`measured` 是上次实测）",   # 1222–1228
        }
    return {
        "agents": [{"id": "Main", "name": "主agent", "is_main": True,
                    "shared": True, "count": ..., "total_chars": ...,
                    "tokens": ..., "truncated": ..., "messages": ...}],
        "shared": True,
        "duties": ..., "window": ...,
        "note": "V4 取消重组：所有 agent 共用同一份共享历史（段落档＋近期原文）",  # 1255–1267
    }

def view_sizes(task_id: str) -> dict | None:                       # 1270
    """上下文占用条的数据（VIEWSIZES 接口）。"""
```

**`_shared_views_payload`**（前端上下文占用条的数据源，V4 核心）：
- **未 fork**：所有 agent 共享同一份（`shared: True`）；
- **已 fork**（有 `forked_at > 0` 的条目）：各家各有各的（`forked: True`，给 fork 基线体量）。

**这是"共享上下文 / fork 后各家一份"的 API 面**（前端 `VIEWSIZES` 两态）。

---

# §10 轮元数据 / 会话元数据（1340–1612）

```python
def _event_agents(r: dict, main_id: str) -> list[str]:             # 1340
    """轮内逐事件的 agent 归属（复用 views.event_owners）。"""
def _live_file_paths(rounds: list[dict]) -> list[str]:             # 1354
    """活性文件路径清单（去重）。"""
def _split_meta(r: dict, live_files=None) -> dict | None:          # 1372
    """该轮的分域元数据（drawn/state/note）。"""
def _note_pending_for(r: dict, running: bool = False) -> bool:     # 1413
    """该轮是否"正在等一段话写出来"（维护运行中才算 pending）。"""
def _org_state_of(r: dict, running: bool = False) -> str:          # 1441
    """轮整理状态的唯一折算点（done/pending/raw）。"""
def _round_meta(r, usage=None, plan=None, live_files=None, maint_running=False) -> dict:  # 1462
    """轮元数据（不含 events 原文——16MB 级会话按需单轮取）。"""
def _live_ctx(registry: list | None) -> list[dict]:                # 1521
    """各 agent 的上下文占用（ctx_cur/window 等）。"""
def session_meta(task_id: str, data: dict) -> dict:                # 1541
    """会话元数据（前端六格 KPI + agent 列表）。"""
```

**前端六格 KPI + agent 列表的数据源**（`session_meta`）：Σ prompt/缓存命中率/LLM 调用/轮数/工具调用/
平均 TTFT。

---

# §11 轮详情 / 视图字节 / 上下文导出（1613–1756）

```python
def round_detail(data: dict, seq: int, ...) -> dict:               # 1613
    """单轮的完整详情（前端对话页，事件流逐条）。"""
def _v4_view_bytes(agent, task, view: str) -> tuple[list[dict] | None, str]:  # 1654
    """V4 下"这个 agent 看到什么"（真实装配，不是按域重组）。…"""
def view_messages(task_id: str, view: str) -> dict | None:         # 1673
    """某个视图的装配消息（wovra views 命令的数据源）。"""
def context_dump(task_id: str, mode: str = "view", view: str = "") -> dict | None:  # 1705
    """导出上下文供人工核对（raw=全量原文 / view=当前装配视图）。"""
```

**`_v4_view_bytes`**：V4 下"这个 agent 看到什么"（真实装配——未激活给共享、已激活给 fork 基线），
**不是按域重组的旧视图**（1731–1733 注释：那条路运行时不再走）。

---

# §12 缓存 / 服务器（1758–1827）

```python
class SummaryCache:                                                # 1758
    """会话列表缓存（文件 mtime 变了才重扫）。"""
    def __init__(self, tasks_root: Path): ...                      # 1761
    def scan(self) -> None: ...                                    # 1767
    def snapshot(self) -> list[dict]: ...                          # 1794
def _warm(cache: SummaryCache, stop: threading.Event) -> None:     # 1801
    """后台预热缓存（mtime 变化即重扫）。"""
class _Server(ThreadingHTTPServer):                                # 1817
    def handle_error(self, request, client_address) -> None: ...   # 1822
```

**`SummaryCache`**：会话列表缓存（文件 mtime 变了才重扫，秒回）。

---

# §13 HTTP 处理器（1829–2260）

## 13.1 `_Handler`（1829–1880）

```python
class _Handler(BaseHTTPRequestHandler):                            # 1829
    def log_message(self, fmt, *args):  # 静默访问日志（默认 stdout 刷屏）  # 1833
        pass                                                        # 1834
    def _json(self, payload, code: int = 200) -> None: ...         # 1837
    def _bytes(self, body: bytes, ctype: str) -> None: ...         # 1849
    def _html(self) -> None: ...                                   # 1861
    def _load_task(self, task_id: str) -> dict | None: ...         # 1869
```

## 13.2 `do_GET`（1881–2104）——全部 GET 路由

```python
    def do_GET(self):  # noqa: N802                                # 1881
        path = urlparse(self.path).path                            # 1882
        if path in ("/", "/index.html"): return self._html()       # 1883
        mv = re.fullmatch(r"/vendor/([\w.-]+)", path)              # 1885
        if path == "/api/settings": return self._json(settings_module.describe())  # 1896
        if path == "/api/providers": return self._json(providers_module.describe())  # 1899
        mpm = re.fullmatch(r"/api/providers/([^/]+)/models", path)  # 1902
        if path == "/api/fs/ls": ...                               # 1906
        if path == "/api/sessions": ...                            # 1909
        m = re.fullmatch(r"/api/sessions/([^/]+)", path)           # 1915
        m = re.fullmatch(r"/api/sessions/([^/]+)/views/(.+)", path)  # 1945
        mvs = re.fullmatch(r"/api/sessions/([^/]+)/view-sizes", path)  # 1952
        mpv = re.fullmatch(r"/api/sessions/([^/]+)/pending-views", path)  # 1958
        mctx = re.fullmatch(r"/api/sessions/([^/]+)/context", path)  # 1966
        mplan = re.fullmatch(r"/api/sessions/([^/]+)/plan", path)   # 1978
        mtree = re.fullmatch(r"/api/sessions/([^/]+)/tree", path)   # 2023
        m = re.fullmatch(r"/api/sessions/([^/]+)/rounds/(\d+)", path)  # 2029
        mj = re.fullmatch(r"/api/jobs/([^/]+)", path)              # 2040
        ml = re.fullmatch(r"/api/jobs/([^/]+)/live", path)         # 2048
        mss = re.fullmatch(r"/api/jobs/([^/]+)/stream", path)      # 2061（SSE）
```

## 13.3 `do_POST` / `do_DELETE`（2105–2260）

```python
    def do_POST(self):  # noqa: N802                               # 2105
        if path == "/api/sessions": ...   # 新建会话                # 2112
        if path == "/api/settings": ...   # 改配置                  # 2114
        if path == "/api/providers": ...  # 改供应商档案            # 2123
        if path == "/api/shutdown": ...   # 关服务                  # 2140
        m = re.fullmatch(r"/api/sessions/([^/]+)/attach", path)    # 2151
        m = re.fullmatch(r"/api/sessions/([^/]+)/turn", path)      # 2154
        mr = re.fullmatch(r"/api/sessions/([^/]+)/resume", path)   # 2157
        mmo = re.fullmatch(r"/api/sessions/([^/]+)/model", path)   # 2160
        msf = re.fullmatch(r"/api/sessions/([^/]+)/safety", path)  # 2187
        mu = re.fullmatch(r"/api/sessions/([^/]+)/undo", path)     # 2217
        mcmd = re.fullmatch(r"/api/sessions/([^/]+)/cmd", path)    # 2220
        mc = re.fullmatch(r"/api/jobs/([^/]+)/cancel", path)       # 2225
        ma = re.fullmatch(r"/api/jobs/([^/]+)/answer", path)       # 2234
    def do_DELETE(self):  # noqa: N802                             # 2252
        if path == "/api/sessions": ...   # 批量删除                # 2254
        m = re.fullmatch(r"/api/sessions/([^/]+)", path)           # 2271
```

---

# §14 辅助 / 启动（2261–2478）

```python
def cmd_serve(args: argparse.Namespace) -> None:                   # 2463
    """wovra serve：起本地只读可视化服务（前端 = webui/index.html）。…"""
```

**`cmd_serve`**（2463）：`wovra serve` 入口（建缓存 → 预热线程 → ThreadingHTTPServer → serve_forever）。
§14 主体是 `_Handler` 的收尾/启动辅助方法（2261–2460）：
`_create_session`（2277）/`_try_delete`（2303）/`_delete_session`（2332）/`_save_attachment`（2337）/
`_start_turn`（2368）/`_start_resume`（2374）/`_undo_round`（2378）/`_local_command`（2405）/`_start_job`（2445）。
serve.py 无 `_build_agent` 定义——agent 构造在 `_build_turn_agent`（401，懒导入 `_build_agent`）。

---

# §15 【附录 A】HTTP API 总表

| 方法 | 路径 | 返回 |
|---|---|---|
| GET | `/` `/index.html` | 前端页面 |
| GET | `/vendor/<file>` | vendor 静态文件 |
| GET | `/api/settings` | 配置登记表 |
| GET | `/api/providers` | 供应商档案 |
| GET | `/api/providers/<name>/models` | 模型列表 |
| GET | `/api/fs/ls` | 工作区文件列表 |
| GET | `/api/sessions` | 会话列表 |
| GET | `/api/sessions/<id>` | 会话元数据（六格 KPI，含用量） |
| GET | `/api/sessions/<id>/views/<view>` | 某视图装配消息 |
| GET | `/api/sessions/<id>/view-sizes` | 上下文占用条 |
| GET | `/api/sessions/<id>/pending-views` | 各视图装配口径体量 |
| GET | `/api/sessions/<id>/context` | 上下文导出 |
| GET | `/api/sessions/<id>/plan` | 计划（按 agent 分，含用量） |
| GET | `/api/sessions/<id>/tree` | 项目树 + 分域树 |
| GET | `/api/sessions/<id>/rounds/<seq>` | 单轮详情 |
| GET | `/api/jobs/<id>` | 任务状态 |
| GET | `/api/jobs/<id>/live` | 直播事件流（轮询） |
| GET | `/api/jobs/<id>/stream` | 直播事件流（SSE 长连接，2061） |
| POST | `/api/sessions` | 新建会话 |
| POST | `/api/settings` | 改配置（写仓库根 `.env`） |
| POST | `/api/providers` | 改供应商档案 |
| POST | `/api/sessions/<id>/attach` | 附件落盘（2151） |
| POST | `/api/sessions/<id>/turn` | 追加一轮对话（2154） |
| POST | `/api/sessions/<id>/resume` | /c 续跑开放轮（2157） |
| POST | `/api/sessions/<id>/model` | 会话级模型选择（2160） |
| POST | `/api/sessions/<id>/safety` | 切安全模式（2187） |
| POST | `/api/sessions/<id>/undo` | 撤销开放轮（2217） |
| POST | `/api/sessions/<id>/cmd` | 本地斜杠命令（2220） |
| POST | `/api/jobs/<id>/cancel` | 取消轮（⏹，2225） |
| POST | `/api/jobs/<id>/answer` | 回填交互桥答案（2234） |
| POST | `/api/shutdown` | 关服务 |
| DELETE | `/api/sessions` | 批量删除会话（2254） |
| DELETE | `/api/sessions/<id>` | 删除单个会话（2271） |

用量无独立 `/usage` 路由：内嵌于 `/api/sessions/<id>`（`usage` 字段）与 `/api/sessions/<id>/plan`（`usage` 字段）响应。
