# `src/wovra/tools/web.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 工具层（🟢 浅读级：接口 + 关键行为，不逐行）
> **行号基准**：2026-09-22 工作区版本；行内行号会漂移，以函数名/节号为准。
> **这一文件的角色**：网络工具箱——`web_search`（检索 API 多供应商轮换 + 本地 DDG 兜底）、`web_fetch`（SSRF 防护 + 正文提取 + 磁盘缓存 + 外部抓取兜底）、`web_automate`（TinyFish 云浏览器自动化，按步计费）。

## 目录（节 | 行号 | 内容）

| 节 | 行号 | 内容 |
|---|---|---|
| §1 结果缓存 | 31–136 | `output/cache/` 磁盘缓存：搜索缓存与抓取缓存（v3 键版本） |
| §2 SSRF 防护 | 139–269 | Fake-IP 段、`_is_internal`、`_assert_public_url`、逐跳重定向校验 `_open_url` |
| §3 正文提取 | 272–437 | 编码探测、密度打分 `_html_to_text`、表格扁平化、内容协商（markdown/llms.txt） |
| §4 web_fetch | 440–590 | 抓取主流程 + TinyFish/Firecrawl 兜底 + `_render_fetch` 渲染 |
| §5 相关性判定 | 592–760 | 停用词、广告识别、`_relevant`、DDG 本地通道解析 |
| §6 检索 API | 763–1066 | 七家供应商注册表、轮换顺序、`_api_search`、`_screen_local`、`web_search` |
| §7 云浏览器自动化 | 1069–1182 | `web_automate`（SSE 流式、协作式中断） |

## 0. 角色与调用关系

- **被谁调**：`agent/core.py` 工具 schema 的 web 部分；`eyes.page_text` 复用 `_html_to_text`。
- **调谁**：`safety`（`_audit`）、`limits`（`spill`/`clip`）、`abort`（web_automate 的中断检查）。
- **核心口径**（模块 docstring，1–14）：2026-09-16 用户口径「检索好好写，走专业 API，本地的只保留简单稳定功能」——GAIA 评测证明自研抓取两头都烧（DDG 遇 TLS 抖动、Bing 对中文长查询返无关页，再叠词面过滤会得出"网上没有资料"的错误结论）。现在：配了密钥只走供应商接口（排序即结论，不再词面过滤）；没配或 API 挂了才退本地单通道（lite DDG），并把"可能有噪声"显式写给模型。**Bing 裸抓已删除**。

## 1. 结果缓存（31–136）

常量：`_CACHE_DIR = "output/cache"`（33）、`_CACHE_MAX_ENTRIES = 500`（34）、`_CACHE_VERSION = "v3"`（56）。缓存键带版本号（2026-09-15）：旧版把**截断后**的渲染结果写进缓存且键里没有 max_chars 维度——"再抓一次试试"永远拿到同一份残缺内容。现在缓存**完整正文**（meta + body 的 JSON），键加版本前缀，旧条目自然失效。

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_env_int` | 37 | `(name: str, default: int) -> int` | 调用期读环境变量（非法值退回默认） | 配置面板改完，下一次调用就是新值 |
| `_cache_ttl` | 48 | `() -> int` | 抓取缓存存活秒数 | `WOVRA_WEB_CACHE_TTL`，默认 3600 |
| `_cache_dir` | 59 | `() -> Path` | 缓存目录（现算有效工作区） | 建目录失败静默 |
| `_cache_key` | 68 | `(kind: str, text: str) -> str` | 缓存键 = 类型 + sha256 前 16 位 | |
| `_cache_get` | 74 | `(kind: str, key_text: str) -> str | None` | 命中且未过期返回内容；否则 None | 过期条目顺手删 |
| `_cache_put` | 95 | `(kind: str, key_text: str, value: str) -> None` | 写入缓存；超条数清最老（按 mtime） | 失败静默 |
| `_fetch_cache_get` | 115 | `(url: str) -> dict | None` | 取抓取缓存：`{"meta", "body"}`，body 是**完整正文** | 单独一套而非直接用 `_cache_get`：抓取缓存存两段（原始体量/编码 meta + 完整正文 body），截断只发生在渲染那一步（`_render_fetch`）——同一次抓取能被任意 max_chars 复用，不会像旧实现被第一次调用的小额度"固化"成残缺副本 |
| `_fetch_cache_put` | 133 | `(url: str, meta: str, body: str) -> None` | 写抓取缓存（完整正文 + meta） | |

## 2. SSRF 防护（139–269）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_fake_ip_nets` | 153 | `() -> tuple` | 伪影段清单；`WOVRA_FAKE_IP_NETS` 逗号分隔追加 | Fake-IP 劫持伪影段：clash 等代理开 TUN 时把所有域名解析到 `198.18.0.0/15`、`fdfe:dcba:9876::/48`（147–150），连接实际由代理路由到真实目标——把它们当内网会把整个互联网拦在门外（2026-09-11 实测教训） |
| `_is_internal` | 168 | `(ip) -> bool` | 判定 IP 是否内网/回环/保留地址 | Fake-IP 段不算内网。**IPv4 与 IPv6 必须同时放行**：getaddrinfo 双栈返回两族，`_assert_public_url` 逐条检查、一条判死即整体拒绝，只放行 v4 会被 v6 抵消（2026-09-13 实测：v4 放行 + v6 拒绝 = 全网打不开） |
| `_assert_public_url` | 182 | `(url: str) -> str | None` | URL 安全校验：仅 http/https，主机不得指向内网/回环/保留地址 | `socket.getaddrinfo` 全部分析结果逐条过 `_is_internal`；返回错误文本而非抛异常（调用方直接回传模型） |
| `_unwrap_redirect` | 206 | `(href: str) -> str` | 把搜索引擎跳转壳还原成真实目标 URL | Bing 的 `bing.com/ck/a?...&u=a1<base64url>`：抽 `u=` 参数、剥 `a1` 前缀、base64url 解码；解不开退回原链。DDG 的 `uddg=` 已是明文不走这里 |
| `_NoRedirect` | 234 | `class` | 禁止 urlopen 自动跟随重定向 | urllib 默认自动跟随 3xx 且**不再校验新目标**：公网 URL 302 跳到 `http://169.254.169.254/...` 就绕过 SSRF 校验（云元数据窃取的经典手法）。`redirect_request` 返回 None 让 3xx 抛异常 |
| `_open_url` | 247 | `(url: str, timeout: int = 30, max_hops: int = 5)` | 打开 URL 并手动跟随重定向，逐跳 SSRF 校验 | 返回 (response, 最终 URL)；跳转目标内网 → `ValueError`；超过 max_hops → `OSError` |

## 3. 正文提取（272–437）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_decode_body` | 272 | `(raw: bytes, ctype: str) -> str` | 按响应声明编码解码正文 | 优先级：Content-Type charset → HTML `<meta charset>` → UTF-8 兜底（2026-09-13 前固定 UTF-8，GBK 页面整页乱码） |
| `_visible_text` | 306 | `(fragment: str) -> str` | 片段 → 可见文本：去脚本/样式与所有标签、反转义、空白收敛 | 2026-09-15：旧实现正文分支保留原始 HTML，`<td style=…>` 等行内标签原文漏进正文（TOOLING_REVIEW.md §1 的"错乱内联样式"） |
| `_link_text` | 318 | `(block: str) -> str` | 块内链接文本——判定"像不像导航"的信号 | |
| `_block_text_density` | 324 | `(block: str) -> float` | 正文密度（0–1）：可见文本里"非链接"占比 × 短块衰减 | 2026-09-15 改口径（P0 缺陷）：旧公式分母含标签与内联样式——厂商文档 Modbus 寄存器表每格带 `style="padding:4px"`，密度落到 0.07 被整张丢弃。新口径度量"像不像导航"（链接密集），分母 = 可见文本长度。短块衰减只压 1–2 字碎片（"•"），不再压短标题（`<h1>渲染标题</h1>` 正是要读的内容） |
| `_html_to_text` | 346 | `(raw: bytes, ctype: str = "") -> str` | 正文提取：按正文密度打分（去导航/页脚），零依赖 | ① 内容协商拿到的干净文本优先，不走这里；② 按块级标签切段逐段打分（`_BLOCK_TAGS` 必须含 nav/header/footer/aside/li，301——纯链接块单独切出来才能按链接占比判掉），**打分必须在原始片段上做**（剥成文本后链接信息就没了，导航块会被误判成正文）；③ 表结构扁平化（`<table>` 内标签换空串）——寄存器表不会连成一片。打分全不过（极端页面）退回粗剥标签 |
| `_preserve_tables` | 383 | `(text: str) -> list[str]` | 把 `<table>…</table>` 摘出来扁平化 | 表格是信息密度最高、最容易被"按块打分"整块丢掉的形态（Modbus 寄存器表全丢的教训）。单元格标签换空串 → 每格自然占一行；返回列表元素以 `\x00` 开头的是已扁平化的表格文本 |
| `_fetch_with_accept` | 411 | `(url: str, timeout: int = 30) -> tuple[str, str] | None` | 内容协商：请求不带 Accept 头，仅当响应 Content-Type 为 text/markdown/text/x-markdown 时直接返回干净 Markdown | 站点支持时直接返回干净 Markdown 绕过 HTML 解析；返回 (内容, 描述) 或 None；SSRF 校验在调用前已做，重定向仍逐跳校验 |
| `_llms_txt_url` | 430 |

## 4. web_fetch（440–590）

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `web_fetch` | 442 |
| `_tinyfish_fetch` | 515 |
| `_firecrawl_markdown` | 539 |
| `_render_fetch` | 561 |

## 5. 相关性判定（592–760）

停用词表 `_STOPWORDS`（599–606，中英各一份）——只挡"这种词人人都命中"，不做词干化。`_MIN_HITS = 2`（617）原本是硬闸，2026-09-16 改口径：**不再当硬闸**用——GAIA 实测里 Bing 的 10 条候选被它全滤掉，模型据此判定"查不到"而放弃，把"我的词面判据太糙"读成"网上没有"。现在只用来**标注**本地兜底结果的可信度，硬剔除只留给广告/引擎壳页。

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_query_terms` | 622 |
| `_is_ad` | 649 |
| `_relevant` | 658 |
| `_format_results` | 682 |
| `_search_ddg` | 695 |
| `_parse_ddg` | 721 |
| `_ddg_target` | 749 |

## 6. 检索 API（763–1066）

设计（763–780）：七家支持——tavily / serper / exa / bocha（中文检索）/ serpapi / firecrawl / tinyfish（免费，30 次/分）。都只要一个密钥、都是 JSON over HTTPS、stdlib urllib 就够，**零新依赖**。供应商给的排序就是结论，**不再做词面相关性过滤**——那是本地兜底才需要的补丁。默认**随机**挑一家先试，失败换下一家，全都不行才本地兜底（用户口径 2026-09-16："其它默认随机选一个，如果失败换下一个。最后由本地保底"）——随机的意义是把调用摊到各家额度上。`Wovra_SEARCH_PROVIDER` 可以把某家钉在第一位（挂了仍会往后轮）。

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_ensure_dotenv` | 801 |
| `search_provider` | 826 |
| `_search_order` | 840 |
| `_search_key` | 855 |
| `_http_json` | 865 |
| `_api_rows` | 881 |
| `_api_search` | 918 |
| `_screen_local` | 984 |
| `web_search` | 1011 |
| `_no_result_text` | 1058 |

## 7. 云浏览器自动化（1069–1182）

设计（1069–1075）：与 search/fetch（取信息）不同，这个是"让浏览器替你操作"——按自然语言目标点页面、翻页、填表、读 SPA 渲染内容。**要花钱**（$0.016/步，走 TinyFish wallet），所以不做任何自动轮换/降级，只在你显式调用时跑。端点三选一（/run 同步、/run-async 轮询、/run-sse 流式），这里用流式：能拿到逐步轨迹（进账本），也能在"停止本轮"时立刻断开。

| 函数 | 行号 | 签名 | 一句话 | 关键行为 |
|---|---|---|---|---|
| `_sse_events` | 1085 |
| `_render_automation` | 1099 |
| `web_automate` | 1124 |

## 附录：函数索引

| 函数 | 行号 | 函数 | 行号 |
|---|---|---|---|
| `_env_int` | 37 | `_fetch_with_accept` | 411 |
| `_cache_ttl` | 48 | `_llms_txt_url` | 428 |
| `_cache_dir` | 59 | `web_fetch` | 440 |
| `_cache_key` | 68 | `_tinyfish_fetch` | 513 |
| `_cache_get` | 74 | `_firecrawl_markdown` | 537 |
| `_cache_put` | 95 | `_render_fetch` | 559 |
| `_fetch_cache_get` | 115 | `_query_terms` | 620 |
| `_fetch_cache_put` | 133 | `_is_ad` | 647 |
| `_fake_ip_nets` | 153 | `_relevant` | 656 |
| `_is_internal` | 168 | `_format_results` | 680 |
| `_assert_public_url` | 182 | `_search_ddg` | 693 |
| `_unwrap_redirect` | 206 | `_parse_ddg` | 719 |
| `_NoRedirect` | 234 | `_ddg_target` | 747 |
| `_open_url` | 247 | `_ensure_dotenv` | 799 |
| `_decode_body` | 272 | `search_provider` | 824 |
| `_visible_text` | 306 | `_search_order` | 838 |
| `_link_text` | 318 | `_search_key` | 853 |
| `_block_text_density` | 324 | `_http_json` | 863 |
| `_html_to_text` | 346 | `_api_rows` | 879 |
| `_preserve_tables` | 383 | `_api_search` | 916 |
| `_screen_local` | 984 |
| `_no_result_text` | 1058 |
| `_render_automation` | 1099 |

关键常量：`_CACHE_DIR`（33）、`_CACHE_VERSION`（56）、`_FAKE_IP_NETS`（147）、`_WEB_UA`（141）、`_BLOCK_TAGS`（301）、`_STOPWORDS`（599）、`_AD_MARKERS`（631）、`_AD_HOSTNAMES`（641）、`_SEARCH_KEY_VARS`（781）、`_AGENT_ENDPOINT`（1077）、`_AGENT_MAX_SECONDS`（1080）。

## 已知问题 / 坑

1. **本地兜底没有相关性保证**（981–1006）：结果可能含噪声，模型不能据此判定"网上没有资料"——文案里显式声明。
2. **Fake-IP 段的取舍**（147–150）：把代理的 fake-ip 段当内网会把整个互联网拦在门外；但代理段可配置，`WOVRA_FAKE_IP_NETS` 可扩——配置写错不致命（忽略该条）。
3. **web_automate 涉密风险**（1132）：页面内容经过对方基础设施，涉密页面不要用。
4. **SSE 超时与结束**（1180–1182）：流结束没等到 COMPLETE 时只回报轨迹——不会重试（它要花钱）。
5. **`_search_ddg` 的 timeout 是双重计时的**（793–795）：实测 urllib 的 timeout 按连接与读取各算一次，`timeout=10` → 实测 20.0s；兜底通道默认 5s 最坏约 10s 就有结论。