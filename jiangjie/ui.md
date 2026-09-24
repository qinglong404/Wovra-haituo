# `src/wovra/ui.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 按行号逐行解释终端渲染（768 行，🟢 浅读级）
>
> **行号基准**：2026-09-22 工作区版本。行内行号会漂移，**以函数名与节号为准**。
>
> **这一文件的角色**：**CLI 终端渲染**——颜色/排版/直播/报告/状态条。`wovra chat`/`report`/
> `maint` 共用。
>
> 配套：`jiangjie/cli/render.md`（流式渲染）、`jiangjie/views.md`（human_report 被这里调）。

---

## 目录

| 节 | 行号 | 内容 |
|---|---|---|
| §1 | 1–33 | docstring 与常量 |
| §2 | 34–155 | 颜色/宽度/文字样式 |
| §3 | 156–201 | 直播（思考/回答逐字渲染） |
| §4 | 202–274 | 工具卡/思考/状态行 |
| §5 | 275–417 | 用量行 / 账本 / 注册表渲染 |
| §6 | 418–768 | 报告 / 域视图 / 输入行 |

---

# §1 docstring 与常量（1–33）

```python
"""终端渲染：颜色、排版、直播。…"""
```

---

# §2 颜色/宽度/文字样式（34–155）

```python
def _detect_color() -> bool:                                       # 34
    """检测终端是否支持颜色（NO_COLOR / not isatty → False）。"""
def paint(text: str, *styles: str) -> str:                         # 76
    """ANSI 上色（支持的主题色）。"""
def display_width(text: str) -> int:                               # 84
    """显示宽度（CJK 算 2）。"""
def pad(text: str, width: int) -> str:                             # 89
def info(text: str) -> str:                                        # 103
def success(text: str) -> str:                                     # 108
def error(text: str) -> str:                                       # 113
def user_prompt() -> str:                                          # 118
def user(text: str) -> str:                                        # 123
def assistant(text: str) -> str:                                   # 128
def assistant_markdown(text: str) -> None:                         # 133
    """assistant 正文以 Markdown 渲染（终端）。…"""
```

**基础渲染**：颜色检测（`NO_COLOR`/非 tty → 无色）、CJK 宽度、文字样式、Markdown 渲染。

---

# §3 直播（156–201）

```python
def _live_capable() -> bool:                                       # 156
    """终端能否逐字直播（isatty）。"""
def answer_live_start() -> None:                                   # 162
def answer_live_append(text: str) -> None:                         # 169
    """逐字追加回答（Markdown 增量渲染）。…"""
def answer_live_stop() -> None:                                    # 191
```

**逐字直播**：`answer_live_append` 增量渲染回答（Markdown 分段），支持流式显示。

---

# §4 工具卡/思考/状态行（202–276）

```python
def tool_pair(name, result_detail, limit=100) -> str:              # 202
    """工具调用+结果的一行卡（成功/失败/返回字数）。"""
def tool_call(name: str) -> str:                                   # 217
def tool_result(result: str, limit: int = 100) -> str:             # 222
def _head_reason(text: str, limit: int) -> str:                    # 233
def thinking_delta(text: str) -> str:                              # 245
    """流式思考内容（品红，与正式回答区分）。"""
def thinking_head(text: str, limit: int = 100) -> str:             # 250
def thinking_line(text: str) -> str:                               # 258
def wait_hint(text: str) -> str:                                   # 263
def status_line(text: str) -> str:                                 # 268
```

**工具卡与思考**：工具调用+结果一行卡（成功/失败/返回字数）、思考增量（品红；单行化属 `thinking_head` 250）、状态行。

---

# §5 用量行 / 账本 / 注册表渲染（277–417）

```python
def _fmt_window(window: int) -> str:                               # 275
def usage_line(stats: dict, maint: dict | None = None, ...) -> str:  # 284
    """每轮的成本行（token/缓存/耗时/上下文占用）。…"""
def rule(text: str = "") -> str:                                   # 354
def status(status_value: str, width: int | None = None) -> str:    # 361
def _registry_lines(registry: list | None, ledger: dict | None = None) -> list[str]:  # 377
    """注册表的人视图行（每 agent 的职责/文件/状态）。…"""
def _task_ledger(task) -> dict:                                    # 417
```

**用量行**：每轮成本行（token/缓存/耗时/上下文占用）；注册表人视图（职责/文件/状态）。

---

# §6 报告 / 域视图 / 维护进度视图（418–768）

```python
def report_view(task, children=None) -> str:                       # 532
    """人机协同报告（report 命令）。…"""
def _domain_view_lines(task) -> list[str]:                         # 513
    """域视图摘要（调 views.build_views/human_report）。…"""
def _org_watermark() -> int:                                       # 602
    """整理触发线（与 support.org_watermark 同口径，直接读环境变量）。…"""
def _last_context_estimate(task) -> int | None:                    # 608
    """最近一次上下文体量（从 usage 记账解析）。…"""
def maint_view(task) -> str:                                       # 631
    """维护进度视图：整理（organization）与分域（split）的机械渲染。…"""
```

**报告与维护进度**：`report_view`（report 命令的人机协同报告）、域视图摘要（调 `views.build_views`）、
`maint_view`（维护进度视图，整理/分域机械渲染；水位口径 `_org_watermark`/`_last_context_estimate`）。
