# `src/wovra/tokens.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 🟢 浅读级：接口 + 关键行为，不逐行
> **行号基准**：当前工作区版本（git 813b8f1，2026-09-18）；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：token 估算

## 目录

| 函数 | 行号 | 签名 | 一句话 |
|---|---|---|---|
| `cache_rate` | 31 | `cache_rate()` | 缓存命中的计价折扣（1/N）。 |
| `_get_encoding` | 50 | `_get_encoding()` | 惰性获取 tiktoken 词表；只探测一次，之后沿用结果。 |
| `content_to_text` | 82 | `content_to_text(content)` | 把一条消息的 content 压成纯文本（图片只留一行说明，不带 base64）。 |
| `_content_tokens` | 89 | `_content_tokens(content)` | 估一条消息内容的 token：文本走分词器，图片按固定口径折算。 |
| `caliber` | 110 | `caliber()` | 当前估算用的是哪把尺子（展示用，别让页面把估算说成实测）。 |
| `estimate` | 121 | `estimate(text)` | 估算一段文本的 token 数。 |
| `breakdown` | 136 | `breakdown(system_prompt, task_context, tool_schemas, messages)` | 把一次调用的提示词按类目拆开，返回各类目的估算 token 数。 |

## 逐函数解读

### `cache_rate()`（31）

缓存命中的计价折扣（1/N）。

### `_get_encoding()`（50）

惰性获取 tiktoken 词表；只探测一次，之后沿用结果。

### `content_to_text(content)`（82）

把一条消息的 content 压成纯文本（图片只留一行说明，不带 base64）。

### `_content_tokens(content)`（89）

估一条消息内容的 token：文本走分词器，图片按固定口径折算。

### `caliber()`（110）

当前估算用的是哪把尺子（展示用，别让页面把估算说成实测）。

### `estimate(text)`（121）

估算一段文本的 token 数。

### `breakdown(system_prompt, task_context, tool_schemas, messages)`（136）

把一次调用的提示词按类目拆开，返回各类目的估算 token 数。

---

> 本文档由自动提取生成（函数签名 + 首行 docstring + 行号）。详细语义以源码注释为准。