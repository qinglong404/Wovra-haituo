# `src/wovra/agent/support.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 按行号逐行解释运行常量与工具（268 行，🟢 浅读级）
>
> **行号基准**：2026-09-22 工作区版本。行内行号会漂移，**以函数名与节号为准**。
>
> **这一文件的角色**：**运行常量（环境驱动）与无状态工具函数**——所有 agent 模块共用。
> `core.py` 的 `_EnvSetting` 描述符的 getter 都从这里来。
>
> 配套：`jiangjie/agent/core.md`（已读，`_EnvSetting` 用这里）。

---

## 目录

| 节 | 行号 | 内容 |
|---|---|---|
| §1 | 1–27 | 常量（模式/维护用途/只读工具） |
| §2 | 28–141 | 环境参数 getter |
| §3 | 143–168 | 视觉工具集 / 维护 tools |
| §4 | 170–268 | 动作词 / JSON 工具 / 运行时信封 / schema 生成 |

---

# §1 常量（1–27）

```python
MODE_MANAGED = "managed"                                           # 15
_MAINTENANCE_PURPOSES = ("organization", "compaction", "split", "note")  # 20
_READ_ONLY_TOOLS = frozenset(                                       # 22
    {"read_file", "search_files", "glob_files", "get_current_time", "list_files", ...}
)                                                                  # 22–25
```

- `MODE_MANAGED`：上下文模式（baseline 已删，只剩 managed）；
- `_MAINTENANCE_PURPOSES`：维护成本分账的四个用途；
- `_READ_ONLY_TOOLS`：只读工具集（工具批次并发的判据）。

---

# §2 环境参数 getter（28–141）

```python
def _env_int(name: str, default: int) -> int:                      # 28
def _env_float(name: str, default: float) -> float:                # 43
def context_limit() -> int:                                        # 53
    """该 agent 的模型上下文窗口（tok）。"""
def compress_threshold() -> float:                                 # 58
def org_watermark() -> int:                                        # 63
def org_grace_rounds() -> int:                                     # 68
def org_cooldown_rounds() -> int:                                  # 73
def note_timeout() -> float:                                       # 78
def note_batch_max() -> int:                                       # 83
def fold_keep_rounds() -> int:                                     # 88
def org_maint_timeout() -> float:                                  # 96
def max_route_hops() -> int:                                       # 101
def image_view_soft() -> int:                                      # 106
def image_view_hard() -> int:                                      # 111
def state_render_budget() -> int:                                  # 116
def max_turns() -> int:                                            # 121
def image_converge_note(count: int, hard: int) -> str:             # 127
def image_budget_refusal(count: int, hard: int) -> str:            # 134
```

**环境参数 getter 家族**——`_EnvSetting` 描述符的 getter 函数（`core.py` §3）。每个都是"读环境变量，
带默认值"。`image_converge_note`/`image_budget_refusal` 是看图预算的提示文本。

---

# §3 视觉工具集 / 维护 tools（143–168）

```python
_VISION_TOOLS = frozenset({"view_image", "screenshot"})            # 143
_VISION_REFUSED = frozenset({"view_image"})                        # 147
def maint_tools(schemas: list[dict]) -> list[dict]:                # 161
    """维护调用的 tools 数组：**与工作调用相同**（前缀缓存恒定）。…"""
```

- `_VISION_TOOLS`/`_VISION_REFUSED`：视觉工具集（记账/硬上限用）；
- `maint_tools`：维护调用与工作调用**同一 tools 数组**（前缀缓存恒定纪律）。

---

# §4 动作词 / JSON 工具 / 运行时信封 / schema 生成（170–268）

```python
_ACTION_WORDS = {                                                  # 170
    "read_file": "读取文件", "write_file": "写入文件", ...,
}
_JSON_TYPES = {                                                    # 194
    str: "string", int: "integer", float: "number", bool: "boolean",
    list: "array", dict: "object",
}
def _clip_quote(text: str, limit: int = 60) -> str:                # 203
def _sanitize_json_strings(obj):                                   # 208
    """把 JSON 里的代理字符替换为 U+FFFD（防落盘崩溃）。"""
def _action_word(name: str) -> str:                                # 218
    """工具名 → 中文动作词（直播状态行用）。"""
def _runtime_reminder(text: str) -> dict:                          # 222
    """机制信息信封（<runtime-reminder>，user 角色）。…"""
def _schema_of(fn: Callable) -> dict:                              # 232
    """根据函数签名自动生成 OpenAI tools 协议要求的 JSON Schema。…"""
```

**四个工具**：
- `_clip_quote`：压平换行 + 截断（超长补省略号），作原话锚点/结案留痕展示用；
- `_sanitize_json_strings`：清洗代理字符（防落盘崩溃）；
- `_action_word`：工具名 → 中文动作词（直播"正在读取文件…"）；
- `_runtime_reminder`：机制信息信封（`<runtime-reminder>`，user 角色——OpenAI 协议没有独立
  reminder role，用信封 + 系统提示词声明实现身份可辨）；
- `_schema_of`：函数签名 → JSON Schema（`register` 缺省 schema 用）。
