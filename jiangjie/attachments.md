# `src/wovra/attachments.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 🟢 浅读级：接口 + 关键行为，不逐行
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：粘贴/上传附件落盘与注入

## 目录

| 函数 | 行号 | 签名 | 一句话 |
|---|---|---|---|
| `is_image` | 49 | `is_image(rel)` |  |
| `safe_name` | 53 | `safe_name(name)` | 用户给的文件名 → 可安全落盘的名字（去目录、去危险字符、保后缀）。 |
| `unique_name` | 63 | `unique_name(name, base)` | 同目录内不覆盖已有文件：重名时补 -2、-3（附件是用户材料，不能悄悄替掉）。 |
| `save` | 73 | `save(data, name)` | 把附件写进工作区 `wovra-attachments/`，返回相对路径（如 wovra-attachments/x.py）。 |
| `save_text` | 84 | `save_text(text, name)` | 粘贴文本的落盘口（UTF-8，前端给的名字只作提示）。 |
| `marker` | 89 | `marker(rel)` | 给用户消息用的引用行。 |
| `save_data_url` | 94 | `save_data_url(data_url, name)` | 浏览器 `FileReader` 的 data URL → 落盘（粘贴图片走这条路）。 |
| `resolve` | 104 | `resolve(rel)` | 引用路径 → 实际文件；不存在或越界返回 None。 |
| `read_text` | 118 | `read_text(rel)` | 附件 → (来源标签, 文本)；读不出返回 None。 |
| `_header` | 144 | `_header(rel, label, text)` |  |
| `load_parts` | 150 | `load_parts(text)` | 装配期：扫引用 → (content parts, 未注入说明)。 |

## 逐函数解读

### `is_image(rel)`（49）

（无 docstring）

### `safe_name(name)`（53）

用户给的文件名 → 可安全落盘的名字（去目录、去危险字符、保后缀）。

### `unique_name(name, base)`（63）

同目录内不覆盖已有文件：重名时补 -2、-3（附件是用户材料，不能悄悄替掉）。

### `save(data, name)`（73）

把附件写进工作区 `wovra-attachments/`，返回相对路径（如 wovra-attachments/x.py）。

### `save_text(text, name)`（84）

粘贴文本的落盘口（UTF-8，前端给的名字只作提示）。

### `marker(rel)`（89）

给用户消息用的引用行。

### `save_data_url(data_url, name)`（94）

浏览器 `FileReader` 的 data URL → 落盘（粘贴图片走这条路）。

### `resolve(rel)`（104）

引用路径 → 实际文件；不存在或越界返回 None。

### `read_text(rel)`（118）

附件 → (来源标签, 文本)；读不出返回 None。

### `_header(rel, label, text)`（144）

（无 docstring）

### `load_parts(text)`（150）

装配期：扫引用 → (content parts, 未注入说明)。

---

> 本文档由自动提取生成（函数签名 + 首行 docstring + 行号）。详细语义以源码注释为准。