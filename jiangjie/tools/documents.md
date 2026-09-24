# `src/wovra/tools/documents.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 工具层（🟢 浅读级：接口 + 关键行为，不逐行）
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：附件原生解析（2026-09-16）——把 docx/xlsx/pptx/pdf/csv/zip 解成文本，**纯 stdlib 零新依赖**，供 read_file 在非 UTF-8 文件上自动调用。

## 目录（节 | 行号 | 内容）

| 节 | 行号 | 内容 |
|---|---|---|
| §0 设计纪律与上限 | 1–34 | 零依赖基础（ZIP+XML / zlib+正则）、两条纪律、规模上限常量 |
| §1 入口 | 36–69 | `extract` 分发 / `binary_hint` 读不出时给下一步 |
| §2 通用工具 | 72–117 | 编码探测、XML 本地名、截断、自然排序、csv 非 UTF-8 解析 |
| §3 Office | 120–237 | docx（w:p 段落）/ xlsx（sharedStrings + sheet）/ pptx（slide） |
| §4 PDF | 240–314 | FlateDecode 流 + `(…)` 字符串还原 + 质量闸 `_looks_like_text` |
| §5 ZIP 清单 | 317–327 | 不是文档时至少能看见里面有什么 |

## 0. 角色与调用关系

- **被谁调**：`files.read_file`（`UnicodeDecodeError` 时 `documents.extract(target)`，解不出回退原有提示）。
- **调谁**：只调 stdlib（`csv`/`io`/`re`/`xml.etree`/`zipfile`/`zlib`/`pathlib`）。
- **动机**（docstring，1–16）：Wovra 原先只有 read_file（UTF-8 文本），带附件的题 agent 只能自己 run_command 写脚本调库——GAIA 实测一道音频题堆出 392M `.venv-asr` + 1.9G `.hf-cache`。这里把零依赖能解出来的格式收进工具层。
- **两条纪律**：① **解析不出就返回 None**（调用方回退原有提示），绝不返回乱码——乱码比"读不出"更有害，模型会基于垃圾字符编出看似有据的答案；② 输出有硬上限（行数/页数/字符），超了在正文里显式写明截断，不静默丢。

规模上限常量（26–30）：`_MAX_ROWS_PER_SHEET = 5_000`、`_MAX_SHEETS = 20`、`_MAX_SLIDES = 200`、`_MAX_CHARS = 2_000_000`。

## 1. 入口（36–69）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `extract` | 36 | `(path: Path) -> tuple[str, str] | None` | 文档 → (来源标签, 文本)；解不出返回 None | 按后缀分发：csv/tsv → `_from_csv`、docx → `_from_zip_xml`、xlsx → `_from_xlsx`、pptx → `_from_pptx`、pdf → `_from_pdf`、zip → `_from_zip_listing`。异常（OSError/BadZipFile/ParseError/zlib.error/ValueError）统一返回 None |
| `binary_hint` | 57 | `(path: Path) -> str` | 读不出时给下一步 | 图片 → 用 view_image 看图；音视频 → 没有转写工具，用 run_command 调系统工具或请用户提供；office/pdf → 可能是扫描件/加密，pdftotext 兜底；其余 → "二进制或未知格式" |

## 2. 通用工具（72–117）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_decode` | 74 | `(raw: bytes) -> str` | 按常见编码依次尝试（中文附件 GBK 很常见） | 包装 `_decode_with_name` |
| `_decode_with_name` | 79 | `(raw: bytes) -> tuple[str, str]` | 同 `_decode` + 实际编码名 | 顺序：`utf-8-sig` → `utf-8` → `gbk` → `big5` → `latin-1` → `utf-8(replace)`（有损）。编码名要写进给模型的标签 |
| `_local` | 89 | `(tag: str) -> str` | XML 标签的本地名（去掉 `{namespace}` 前缀） | |
| `_clip` | 94 | `(text: str, note: str = "") -> str` | 超过 `_MAX_CHARS` 时截断并显式写明 | 不静默丢 |
| `_sort_key` | 100 | `(name: str) -> tuple` | `slide2.xml` 排在 `slide10.xml` 前（按数字，不按字典序） | `re.split(r"(\d+)")` 后逐段 int/str |
| `_from_csv` | 105 | `(path: Path, delimiter: str) -> tuple[str, str]` | 非 UTF-8 的中文表格 | utf-8 的 csv 本来就走文本路径，这里管的是 GBK 等。标签里写出实际编码（后面模型自己按字节算长度、做字符串比较时口径不一样）与列数 |

## 3. Office（120–237）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_from_zip_xml` | 122 | `(path: Path, member: str, convert, label: str) -> tuple[str, str] | None` | Office ZIP 内某个 XML 成员 → 文本 | 通用骨架：ZIP 打开 → 成员存在 → `ET.fromstring` → convert(root)；空文本返回 None |
| `_docx_text` | 131 | `(root: ET.Element) -> str` | docx：每个 w:p 一段（表格单元格段落各自成段） | 只取 `w:t` 节点文本拼行 |
| `_from_xlsx` | 144 | `(path: Path) -> tuple[str, str] | None` | 解 xlsx：sharedStrings + 各工作表 | 读 `xl/sharedStrings.xml` 得共享字符串表；工作表按 `sheet\d+` 排序取前 `_MAX_SHEETS`；每表 `_sheet_rows` 后拼成 `### 工作表：标题\n<tab 分隔行>`；超行数/超表数显式注明 |
| `_sheet_titles` | 175 | `(archive, names) -> list[str]` | 从 `xl/workbook.xml` 取各 sheet 名 | |
| `_sheet_rows` | 183 | `(root: ET.Element, shared: list[str]) -> list[list[str]]` | 一个工作表 → 行×列文本 | `t="s"`（共享字符串）查 shared 表、`t="inlineStr"` 就地取 `w:t`、其余取 `w:v`；单元格内 tab/换行替换为空格；到 `_MAX_ROWS_PER_SHEET` 截断 |
| `_from_pptx` | 214 | `(path: Path) -> tuple[str, str] | None` | pptx：每页一段文本 | slide 排序取前 `_MAX_SLIDES`，每页拼 `### 第 N 页`；超页数注明 |

## 4. PDF（240–314）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_from_pdf` | 246 | `(path: Path) -> tuple[str, str] | None` | 抽 PDF 文本层 | 不做完整 PDF 解析（那要 xref/对象流/字体全套），只做三步：① 把 FlateDecode 流解开（`_PDF_STREAM_RE` 抓 `stream...endstream`，`zlib.decompress`，非 Flate 跳过）；② 解压后 `if b"Tj" not in data and b"TJ" not in data: continue`——只保留含文本显示算子 Tj/TJ 的流，内嵌字体/图像等非文本 Flate 流直接跳过；③ 把 `(…)` 字符串按 PDF 转义还原（`_pdf_unescape`）。**质量闸**：`_looks_like_text` 不合格当解不出 |
| `_pdf_unescape` | 277 | `(literal: bytes) -> str` | 单个 PDF 字符串字面量按转义还原 | 反斜杠转义（`\n \r \t \b \f \( \) \\`）+ 八进制 `\ddd`；latin-1 解码 |
| `_looks_like_text` | 302 | `(text: str) -> bool` | 质量闸：可打印字符占比 + 至少有点字母数字 | 自定义 CID 编码的 PDF 会解出成片控制字符/私用区字符——那种"文本"交给模型比说"读不出"更坏。`printable ≥ 0.85` 且 `alnum ≥ 20` |

## 5. ZIP 清单（317–327）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_from_zip_listing` | 319 | `(path: Path) -> tuple[str, str] | None` | 不是文档时至少能看见里面有什么 | 列出前 1000 个条目（文件名 + 字节数），超了注明总数 |

## 附录：函数索引

| 函数 | 行号 | 函数 | 行号 |
|---|---|---|---|
| `extract` | 36 | `_docx_text` | 131 |
| `binary_hint` | 57 | `_from_xlsx` | 144 |
| `_decode` | 74 | `_sheet_titles` | 175 |
| `_decode_with_name` | 79 | `_sheet_rows` | 183 |
| `_local` | 89 | `_from_pptx` | 214 |
| `_clip` | 94 | `_from_pdf` | 246 |
| `_sort_key` | 100 | `_pdf_unescape` | 277 |
| `_from_csv` | 105 | `_looks_like_text` | 302 |
| `_from_zip_xml` | 122 | `_from_zip_listing` | 319 |

关键常量：`_MAX_ROWS_PER_SHEET`（27）、`_MAX_SHEETS`（28）、`_MAX_SLIDES`（29）、`_MAX_CHARS`（30）、`_IMAGE_SUFFIXES`（32）、`_MEDIA_SUFFIXES`（33）、`_PDF_STRING_RE`（242）、`_PDF_STREAM_RE`（243）。

## 已知问题 / 坑

1. **PDF 只覆盖文本型**（250–252）：扫描件或自定义 CID 编码字体解成噪声——质量闸直接返回 None（宁缺毋滥）。
2. **xlsx 公式单元格只取缓存值 `w:v`**（197–199）：不重算公式。
3. **音视频完全没有转写能力**（62–64）：`binary_hint` 明确告知，要用户提供文字稿或截图。
4. **`_clip` 是硬截断**（94–97）：超过 200 万字符直接切断并在结尾注明——不静默丢，但中间内容要模型自己分段读原始文件。
