# `src/wovra/tools/eyes.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 工具层（🟢 浅读级：接口 + 关键行为，不逐行）
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：眼睛——screenshot 截图落盘 + view_image 看图回读 + page_text 读渲染后文本 + 像素统计与图片尺寸/上限把关（服务端硬上限 8192px、预算上限 3000px）。

## 目录（节 | 行号 | 内容）

| 节 | 行号 | 内容 |
|---|---|---|
| §1 投递标记与常量 | 40–113 | `EYE_MARKER_RE`、`drop_eye_marker`、图片字节上限、`TOKENS_PER_IMAGE`、`shots_dir` |
| §2 浏览器探测 | 116–155 | `_browser_candidates` / `find_browser`（零新依赖，本机 chrome/edge） |
| §3 页面文本 | 158–221 | `_run_browser_dom` / `page_text`（无视觉通道也能读文字） |
| §4 PNG 像素统计 | 224–367 | 纯 stdlib 解 PNG（zlib + 反滤波）、亮度/配色/疑似空白结论 |
| §5 截图 | 370–549 | `_resolve_target` / `_browser_base_args` / `_run_browser` / `screenshot` |
| §6 看图 | 552–607 | `view_image`（延迟投递，"未注入"提示） |
| §7 图片上限 | 610–747 | 硬上限 8192 / 预算 3000、`_image_size` 读头、`image_reject_reason`、`load_image_part` |
| §8 装配期辅助 | 750–808 | `eye_parts_from_marker` / `describe_part` / `part_text` / `content_to_text` |

## 0. 角色与调用关系

- **被谁调**：`agent/core.py` 工具 schema 的 eyes 部分；**装配期** `agent/assembly.py::_eye_image_message` 按 `view_image` 返回的引用标记展开成 user 消息的 image parts（内部 `load_image_part`）；`webui` 展示消息时用 `content_to_text` 压平 content。
- **调谁**：`safety`（路径守卫 `_safe_write_path`）、`limits`（`clip`）、`web._html_to_text`（page_text 的正文提取）。
- **两条实测事实决定形态**（模块 docstring，11–24）：① 本端点 **user 通道能看图**（纯色图颜色全答对）；② **tool 通道传图被 400 拒**——多模态图片**不能内联在工具结果字符串里**。于是 `view_image` 只返回一行**引用标记**（纯文本，可落 task.json），图片本体由装配期展开成 user 消息 image parts 追加在尾部。好处：task.json 不被 base64 撑爆、引用纯文本可检索、追加尾部不破坏前缀缓存。零新依赖：截图用本机 chrome/msedge `--headless --screenshot`，像素统计纯 stdlib。

## 1. 投递标记与常量（40–113）

| 项目 | 行号 | 内容 |
|---|---|---|
| `EYE_MARKER_RE` | 49 | `view_image` 结果里的引用标记正则，格式 `【图片】path=<工作区内相对路径>`。2026-09-15 收紧（实施中实测假阳性）：要求**行首** + 路径字符集不含引号/花括号/括号/空白 + **以图片后缀结尾**——真标记天然满足，源码/JSON 里的模板字面量一个都不满足 |
| `EYE_QUEUE_RE` | 54 | 投递队列里的一条：整个标记行 + "尚未进入视野"那句（到预算硬线要整条撤掉） |
| `drop_eye_marker` | 59 | `(text: str, count: int, hard: int) -> str` | 撤掉结果里的投递标记（图仍在盘上、人还能看），并说明为何没投递 | 到看图硬线时用：截图本身照常执行（它兼着落盘留档），只是不再往上下文塞图 |
| `_MAX_IMAGE_BYTES` | 73 | 单张图上限 12MB（base64 后 ×1.37 进请求体；超过就不该塞进上下文） |
| `TOKENS_PER_IMAGE` | 81 | 一张图折算 1500 prompt token（**只用于水位/成本估算，不是实测**）——若沿用"逐字符估 token"的文本口径，一张 1MB PNG 会被算成上百万 tok → 水位误判触发紧急折叠 |
| `MAX_INJECTED_IMAGES` | 84 | 一次注入上下文的最大图片张数 4（多了就是拿钱换噪声） |
| `shot_max_side` | 97 | `() -> int` | 截图每边夹取上限（现读环境，与服务端硬上限同一个值） | 两次实测才定下来（86–96）：旧代码把 height 静默夹到 6000 是**自己的夹取不是浏览器的**（12000/20000 都能出图）；但抬到 20000 后服务端对图片有**每边 8192px 硬上限**（1440×8192 接受、1440×8193 被 400 拒），超限图既发不出去、还会把这一轮之后**每一次**请求都 400。故上限 = 服务端硬上限：截得出、也看得见 |
| `shots_dir` | 109 | `() -> Path` | 截图落盘目录（`.shots/`，已 gitignore） | 现算有效工作区 + mkdir |

## 2. 浏览器探测（116–155）

不引入 playwright（要下 ~300MB 浏览器，与单进程 CLI 形态不符）；本机已有 chrome/edge 直接用。

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_browser_candidates` | 120 | `() -> list[str]` | 候选浏览器可执行文件：`WOVRA_BROWSER` > 常见安装路径 > PATH | 含 Windows Program Files 下的 Chrome/Edge 与 `shutil.which` 找的 chrome/msedge/chromium |
| `find_browser` | 147 | `() -> str | None` | 第一个真实存在的浏览器路径 | 都没有返回 None（调用方给可行动提示） |

## 3. 页面文本（158–221）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_run_browser_dom` | 160 | `(browser: str, url: str, wait_ms: int, timeout: int = 60) -> tuple[str, str]` | 无头浏览器 `--dump-dom` 取**渲染后**的 DOM，返回 (html, 诊断) | 为什么有这条路（2026-09-15 用户口径"多模态是加分项，没有多模态也可以做"）：此前大量本该读文本的活被当 OCR 用——界面文字/按钮名/控制台报错全在拿位图问模型。这条路把"页面长什么样"与"页面上写了什么"分开：**文本永远读得到**，JS 渲染的内容也在（`--dump-dom` 是执行完脚本后的 DOM） |
| `page_text` | 186 | `(target: str, wait_ms: int = 0) -> str` | 读出页面上真正渲染出来的文字（DOM 文本），不需要图像/视觉通道 | 看界面优先用这个（又便宜又准）；**只有"配色/重叠/对齐"这类文字量不出来的事才需要 screenshot**。target 传工作区内相对路径或 http(s) URL；有 JS 渲染传 wait_ms（夹到 [0, 30000]）。无浏览器/无文本时给可行动提示。正文提取复用 `web._html_to_text` |

## 4. PNG 像素统计（224–367）

作用（225–226）：截图这一步就给出"画面是否全黑/全白/崩版"的机器判据，不必等模型看图——AGENTS.md「界面必须实际渲染检查（含像素亮度/配色）」的最小实现。

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_png_samples` | 228 | `(raw: bytes, max_samples: int = 3000)` | 解 PNG 返回 (width, height, 采样像素列表, 采样步长) | 支持 8-bit 灰度/RGB/调色板/带 alpha（非隔行）——刚好覆盖浏览器截图；遇到不支持形态（隔行、1/2/4/16-bit）返回 None，调用方降级为"仅报尺寸"。手写反滤波（Sub/Up/Average/Paeth，272–292），行采样最多 60 行 × 列采样最多 60 列 |
| `_describe_pixels` | 327 | `(raw: bytes) -> str` | 把采样像素压成几行可判读的结论 | 平均亮度/明暗分布（暗 <64 / 中 64–192 / 亮）/均值 RGB/主色（按 32 级量化桶取前 3）；警告：几乎全黑（检查渲染失败）、几乎全白（检查样式没加载）、亮度标准差极小（疑似空白页）、95% 以上暗档 |

## 5. 截图（370–549）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_resolve_target` | 372 | `(target: str) -> tuple[str, str] | tuple[None, str]` | 把入参归一化成 (浏览器 URL, 说明)；不合法返回 (None, 错误) | 两种形态：http(s) URL 与工作区内本地文件。本地文件必须落在工作区内——截图是**读**操作，但把界外文件塞进上下文等于外泄，故与 read_file 同口径（`_safe_write_path`）。拒绝 `file://` |
| `_browser_base_args` | 402 | `(browser: str, wait_ms: int = 0) -> list[str]` | 无头浏览器公共参数（截图与 DOM 两条路共用） | `--headless=new --disable-gpu --hide-scrollbars --no-first-run --no-default-browser-check --disable-extensions` + 固定 `--user-data-dir`（tempdir/wovra-eye-profile）；`wait_ms>0` 时用 `--virtual-time-budget`（虚拟时间预算比 sleep 稳） |
| `_run_browser` | 415 | `(browser, url, out: Path, width, height, wait_ms, timeout) -> tuple[bool, str]` | 跑一次无头截图；返回 (是否成功, 诊断) | `--window-size` + `--force-device-scale-factor=1` + `--screenshot`；`--headless=new` 失败回退 `--headless`（老版浏览器） |
| `screenshot` | 442 | `(target: str, width: int = 1280, height: int = 800, wait_ms: int = 0, out: str = "") -> str` | 给本地网页文件或 URL 截图，落盘 PNG，给出像素统计 | **图越小越省钱，优先只截需要的区域**（2026-09-15 用户口径）。width/height 夹到 [64, 8192]、wait_ms 夹到 [0, 30000]。默认落盘 `.shots/时间戳-靶名.png`，`out` 指定时走 `_safe_write_path`（后缀强制 .png）。**尺寸核对**（TOOLING_REVIEW.md §3.1）：请求被夹过或实际出图不符时明写出来（旧文案连自己夹了高度都不吭声）；超过 `_side_limit()` 的图明说"不会投递给模型，本张只有人能看"，并指引只截区域。**这次截图本身就是一次看图请求**（2026-09-18 合并两步）：图随本次结果排进投递队列，下一次请求送达——不必再调 view_image；返回带 `【图片】path=…` 标记 + "尚未进入你的视野，下一次回复才作为图像出现" |

## 6. 看图（552–607）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `view_image` | 554 | `(path: str, note: str = "") -> str` | 把一张**已经落盘**的图片送进你的视野（多模态） | ⚠ 截图不必两步走（screenshot 落地时就排进队列）；本工具用于看**别的来源**已落盘的图。**延迟投递**：图片在**下一次请求**才出现在上下文尾部——本次调用你**还没看到它**，不得据此声称"已查看"或描述画面内容（TOOLING_REVIEW.md §3.2 记的正是"把已调用当成已看到"的幻觉式确认）。校验：路径守卫 → 目录/不存在/格式（png/jpg/jpeg/webp/gif/bmp）/超过 12MB/空文件 → 拒绝。返回行首引用标记 + 明确"尚未进入视野" + 字节数/尺寸 |

## 7. 图片上限（610–747）

图片**每边像素数**的两道线（不是文件字节数）：

- ① 服务端硬上限（物理，实测裁定）：1440×8192 接受、1440×8193 被 400 拒；8000×1440 也接受，故是"每边"而非总面积。超过**绝不能注入**——注入是每步重建的，一张超限图会让本轮之后**每一次**请求（含续跑）都 400，一次截图就能把整轮永久锁死（2026-09-15 实测报障）。
- ② 预算上限：默认 3000px/边（省 token），超了不注入并指引区域截取。

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `image_hard_max_side` | 617 | `() -> int` | 服务端物理硬上限（每边 px，默认 8192，`WOVRA_IMAGE_HARD_MAX_SIDE` 可调） | 非法值退回 8192 |
| `image_max_side` | 626 | `() -> int` | 自己的预算上限（默认 3000，`WOVRA_IMAGE_MAX_SIDE` 可调） | |
| `_side_limit` | 635 | `() -> int` | 实际放行线 = 预算上限与硬上限的**严者**（现算） | 现算而非 import 期算死：预算线可以被 env/测试调高，但**物理硬上限永远不可绕过** |
| `_image_size` | 644 | `(raw: bytes) -> tuple[int, int] | None` | 只读**头部**取像素尺寸（不做像素解码） | PNG/GIF/JPEG（扫段找 SOF）/WebP（VP8X/VP8/VP8L 三种）都认；认不出返回 None |
| `image_reject_reason` | 692 | `(path: str) -> str` | 这张图为什么**进不了模型**（能进返回空串） | 装配期用它把"没注入"讲清楚——否则工具结果里"会在下一次回复时作为图像出现"就变成谎言。检查序：存在 → 非空 → 格式 → 12MB → 硬上限 → 预算上限，逐级给出具体原因与改法 |
| `load_image_part` | 725 | `(path: str) -> dict | None` | 把工作区内图片读成 OpenAI 协议 image_url part（装配期用） | 读不到/超限/格式不支持/超尺寸都返回 None——装配绝不能因为一张坏图整体失败，更不能把图塞进请求让服务端 400（那样整轮都再也发不出去）。base64 内联 `data:<mime>;base64,…` |

## 8. 装配期辅助（750–808）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `eye_parts_from_marker` | 750 | `(text: str) -> list[dict]` | 从一条工具结果文本里抽出图片引用并加载（供装配期抽取引用的独立封装：当前装配端 `_eye_image_message` 内联实现、未调用本函数，仅测试覆盖，零 LLM） | 逐条 `EYE_MARKER_RE` → `load_image_part`，加载失败跳过 |
| `describe_part` | 760 | `(part: dict) -> str` | 把图片 part 压成一行文字（展示/落盘用，不把 base64 灌进日志） | data URL 只给头 + 近似字节数 |
| `part_text` | 774 | `(part) -> str` | 取一个 content part 的纯文本；图片 part 返回空串 | 图片的 token 另有固定口径（`TOKENS_PER_IMAGE`），**绝不能**按文本算 |
| `content_to_text` | 787 | `(content) -> str` | 把一条消息的 content 压成纯文本（图片只留一行说明） | content 两种形态：普通字符串或 parts 列表；任何地方直接 `str(content)` 都会把 base64 原文灌进去 |
| `_describe_here` | 807 | `() -> str` | 仅供人工排障：打印 browser 与 shots 目录 | `# pragma: no cover` |

## 附录：函数索引

| 函数 | 行号 | 函数 | 行号 |
|---|---|---|---|
| `drop_eye_marker` | 59 | `_resolve_target` | 372 |
| `shot_max_side` | 97 | `_browser_base_args` | 402 |
| `shots_dir` | 109 | `_run_browser` | 415 |
| `_browser_candidates` | 120 | `screenshot` | 442 |
| `find_browser` | 147 | `view_image` | 554 |
| `_run_browser_dom` | 160 | `image_hard_max_side` | 617 |
| `page_text` | 186 | `image_max_side` | 626 |
| `_png_samples` | 228 | `_side_limit` | 635 |
| `_describe_pixels` | 327 | `_image_size` | 644 |
| `image_reject_reason` | 692 | `eye_parts_from_marker` | 750 |
| `load_image_part` | 725 | `describe_part` | 760 |
| `part_text` | 774 | `content_to_text` | 787 |
| `_describe_here` | 807 | — | — |

关键常量：`EYE_MARKER_RE`（49）、`EYE_QUEUE_RE`（54）、`_MAX_IMAGE_BYTES`（73）、`TOKENS_PER_IMAGE`（81）、`MAX_INJECTED_IMAGES`（84）、`_IMAGE_SUFFIXES`（101）、`_MIME`（103）。

## 已知问题 / 坑

1. **看图是延迟投递，工具结果里明写"尚未进入视野"**（597–607）：模型必须等下一次请求才真正"看到"——声称已查看就是幻觉式确认（TOOLING_REVIEW.md §3.2）。
2. **超硬上限的图会永久锁死整轮**（612–616）：一张 8193px 的图一旦注入，本轮之后每次请求（含续跑）都 400——所以注入前的尺寸把关（`image_reject_reason`/`load_image_part`）是硬约束。
3. **`_png_samples` 只支持 8-bit 非隔行**（253）：遇到隔行/高位深返回 None，降级为"仅报尺寸"。
4. **screenshot 的实际出图可能与请求尺寸不符**（518–522）：浏览器侧截断或页面高度不足，以实际尺寸为准。
