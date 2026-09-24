# `src/wovra/llm.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 按行号逐行解释模型客户端（354 行，🟡 中读级）
>
> **行号基准**：2026-09-22 工作区版本。行内行号会漂移，**以函数名与节号为准**。
>
> **这一文件的角色**：**唯一模型出口**——所有 LLM 调用都经 `LLM.chat()`。封装供应商 SDK、
> reasoning（思考）配置、缓存对账、错误分类。**`core._stream_call` 调它**。
>
> 配套：`jiangjie/agent/core.md`（已读，`_stream_call` 调这里）、`jiangjie/providers.md`（渠道商档案）。

---

## 目录

| 节 | 行号 | 内容 |
|---|---|---|
| §1 | 1–20 | import 与模块 docstring |
| §2 | 23–51 | `LLMStreamError` / 代理协议名规范化 |
| §3 | 53–103 | `.env` 加载 / `reasoning_of` / `cached_tokens_of` |
| §4 | 106–152 | 配置错误分类 |
| §5 | 155–308 | `LLM` 类（构造/会话/解析/reasoning/客户端） |
| §6 | 310–354 | `chat`（唯一出口） |
| §7 | — | 附录：函数索引 / 已知问题 |

---

# §1 import 与模块 docstring（1–20）

```python
"""LLM 客户端：Wovra 中所有与模型交互的代码都统一经过这里。…"""        # 1–6
import os                                                          # 8
from pathlib import Path                                           # 9
from typing import Any, Optional                                   # 10
from dotenv import load_dotenv                                     # 12
from openai import (…)                                             # 13–20
```

**统一收口**（1–6 docstring）：换模型、换服务商、调整默认参数只改这一个文件。`openai` SDK 的
6 个符号（`APIConnectionError/APIError/AuthenticationError/NotFoundError/OpenAI/
PermissionDeniedError`）在 §4 错误分类与 §6 重试里用。

---

# §2 `LLMStreamError` / 代理协议名规范化（23–51）

```python
class LLMStreamError(RuntimeError):                                # 23
    """流式迭代中途失败（服务端报错/断流/读超时），保留原始错误文本。…"""  # 24–29
```

**`LLMStreamError`**：流式调用中途失败（正文不全）——`core` 的"空响应护栏"用它区分"空响应
可重试"与"真异常"。选 `RuntimeError` 作基类：重试耗尽后 CLI 的 RuntimeError 分支按
"轮保持开放"收尾——无论哪条路，进程都不再被 `openai.APIError` 打崩。

## 2.1 `_normalize_proxy_schemes`（32–51）——代理协议名改写

```python
def _normalize_proxy_schemes() -> None:                            # 32
    """把 httpx 不认识的 `socks://` 代理协议名改写为 `socks5://`。…"""  # 64–71
    for name in ("ALL_PROXY", "all_proxy",
                 "HTTP_PROXY", "http_proxy",
                 "HTTPS_PROXY", "https_proxy"):  # 75–79
        value = os.environ.get(name, "")  # 77
        if value.startswith("socks://"):  # 78
            os.environ[name] = "socks5://" + value[len("socks://"):]  # 79

_normalize_proxy_schemes()                                        # 51
```

**代理协议名改写**：常见代理工具（clash 等）导出的环境变量用**非 URL 标准的 `socks://`**，
httpx 构造客户端时会直接抛 "Unknown scheme for proxy URL"。模块导入期把六个代理变量里的
`socks://` 全改成 `socks5://`（实际转发能力由 socksio 依赖提供），保证发生在任何 OpenAI
客户端构造之前。

---

# §3 `.env` 加载 / 思考与缓存工具（53–103）

```python
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent      # 56
load_dotenv(dotenv_path=_PROJECT_ROOT / ".env")                    # 57
```

**.env 加载**（53–57）：本文件位于 `src/wovra/`，向上三级即项目根目录。包被安装到别处时
路径不存在，`load_dotenv` 静默跳过；真正的部署环境用环境变量注入配置。`__init__.py` 已先
加载过，这里重复调用是无害幂等。

## 3.1 `reasoning_of`（60–78）——思考内容提取

```python
def reasoning_of(part) -> str:                                     # 60
    """兼容地取出思考内容（reasoning content）。…"""  # 93–99
    def _str(value) -> str:  # 101
        return value if isinstance(value, str) else ""  # 102
    return (
        _str(getattr(part, "reasoning_content", None))  # 105
        or _str((getattr(part, "model_extra", None) or {}).get("reasoning_content"))  # 106
        or _str(getattr(part, "reasoning", None))  # 107
        or _str((getattr(part, "model_extra", None) or {}).get("reasoning"))  # 106
        or ""                                                      # 77
    )                                                              # 78
```

**从流分片取思考内容**：各家字段名不一——DeepSeek 官方走 `reasoning_content`（SDK 没建模
时落进 `model_extra`）；OpenRouter 系网关走 `reasoning`（实测 commandcode 网关，
2026-09-12）。message 与流式 delta 都适用。

## 3.2 `cached_tokens_of`（81–103）——缓存命中对账

```python
def cached_tokens_of(usage) -> tuple[int, int]:                    # 81
    """返回 (缓存命中 tok, 未命中 tok)——各服务字段位置不同。…"""  # 114–119
    details = getattr(usage, "prompt_tokens_details", None)  # 120
    hit = getattr(details, "cached_tokens", None) or 0  # 121
    hit_ds = getattr(usage, "prompt_cache_hit_tokens", None)  # 122
    if hit_ds is None:
        hit_ds = (getattr(usage, "model_extra", None) or {}).get(
            "prompt_cache_hit_tokens"
        ) or 0                                                     # 91–94
    miss_ds = getattr(usage, "prompt_cache_miss_tokens", None)  # 127
    if miss_ds is None:
        miss_ds = (getattr(usage, "model_extra", None) or {}).get(
            "prompt_cache_miss_tokens"
        ) or 0                                                     # 96–99
    prompt = getattr(usage, "prompt_tokens", 0) or 0  # 132
    hit = int(max(hit or 0, hit_ds or 0))  # 133
    miss = int(miss_ds) if miss_ds else max(0, prompt - hit)  # 134
    return hit, miss  # 135
```

**缓存命中对账**：OpenAI 协议走 `prompt_tokens_details.cached_tokens`；DeepSeek 走顶层
`prompt_cache_hit_tokens` / `prompt_cache_miss_tokens`（SDK 未建模时在 `model_extra`）。
归一成 `(hit, miss)`；miss 缺省用 `prompt - hit` 兜底。**成本页与实验的缓存命中率数据源**。

---

# §4 配置错误分类（106–152）

```python
class LLMConfigError(RuntimeError):                                # 106
    """模型服务接入配置错误（BASE_URL / 模型名 / 密钥 / 网络）。…"""  # 139–143
def _raw_detail(error: Exception) -> str:                          # 114
    """压成单行的原始错误信息（截断），拼在友好提示后面供排查。…"""  # 147–149
def _is_bad_param(error: Exception) -> bool:                       # 120
    """错误像"端点不认这个参数"吗（用于去掉可选字段重发一次）。…"""  # 153–159
def _config_hint(error, model, base_url) -> str:                   # 130
    """按错误类型给出"检查哪里"的提示，全部指向 .env 里的配置项。…"""  # 166–187
```

**配置错误分类**：`LLMConfigError`（配置错误用户自己能修）直说"检查哪里"，原始异常经
`__cause__` 保留供排查。`_config_hint` 按异常类型分派：NotFound → "模型名/端点/密钥权限"、
Authentication（401）→ "密钥"、PermissionDenied（403）→ "模型需单独开通"、其余 →
"网络/代理/端点"，全部指向 `.env` 的检查项。`_is_bad_param`（参数关键词 in text，且 text 含 400/422 或 invalid/unsupported/unknown 关键词——注意：
该条件式在源码里有 bug，运行即抛 TypeError，见 §7 已知问题 #5）
供 §6 的"去掉可选字段重发一次"用。

---

# §5 `LLM` 类（155–308）

## 5.1 构造（164–197）

```python
class LLM:                                                         # 155
    """对 OpenAI 协议客户端的薄封装。…"""  # 191–197
    def __init__(
        self,
        api_key: Optional[str] = None,  # 201
        base_url: Optional[str] = None,  # 202
        model: Optional[str] = None,  # 203
        provider_id: str = "",  # 204
        reasoning: str = "",  # 205
    ) -> None:                                                     # 171
        # 参数优先，其次会话指定的渠道商（providers.json），再次环境变量
        # （.env 已在上面加载进环境），最后兜底默认值。                 # 173–175
        self._explicit_key = api_key  # 211
        self._explicit_base = base_url  # 212
        self._explicit_model = model  # 213
        # 会话级选择（task.json 里记着，切会话即切）：渠道商 id ＋ 模型 ＋ 思考强度
        self._provider_id = str(provider_id or "").strip()  # 215
        self._model_override = str(model or "").strip()  # 216
        self._reasoning = str(reasoning or "").strip()  # 217
        self.model = ""  # 218
        self.base_url = None  # 219
        self._provider = {}  # 220
        _key, _base, _timeout = self._resolve()  # 221
        if not _key:  # 222
            raise RuntimeError(
                "未配置 API 密钥。请在项目根目录 .env 中填写 Wovra_API_KEY，"
                "或在配置页添加一个模型渠道商，也可以 LLM(api_key=...) 传入。"
            )                                                      # 188–191
        self._timeout = _timeout  # 227
        self._client_key: tuple | None = None  # 228
        self._client = None  # 229
        # 端点是否拒过思考强度字段（拒过就不再带，省一次 400 往返）
        self._no_reasoning = False  # 231
        self._ensure_client()  # 232
```

**构造**：参数优先（显式传入的**冻结**），其次会话指定的渠道商（providers.json），再次环境
变量，最后兜底默认值。没传的每次调用现读——前端改完配置或切了模型，下一轮/下一次调用就是
新值。缺密钥直接 `RuntimeError`（不甩 SDK traceback）。

## 5.2 `set_session` / `_resolve`（199–244）

```python
    def set_session(self, provider_id="", model="", reasoning="") -> None:  # 234
        """换会话级选择（下一轮生效）：渠道商/模型/思考强度。…"""  # 236–241
    def _resolve(self) -> tuple[str, Optional[str], float]:  # 242
        """(密钥, 端点, 读超时)。…"""                                # 243–247
```

**会话解析**：`set_session` 换三件套并重建客户端（下一轮生效）。`_resolve` 按 `provider_id`
指定 → providers.json 当前项 → `.env` 的三个键 → 默认的优先级找渠道商，解析出
`(key, base, timeout)`；模型名同样四级（显式传入 → 会话选的 → 渠道商清单第一条 →
`Wovra_MODEL` 默认 gpt-4o-mini），并取本模型的属性（窗口/最大输出/视觉/默认思考等级）
进 `self._model_info`；读超时取 `WOVRA_READ_TIMEOUT`（默认 180.0）。

## 5.3 `reasoning_body`（246–280）——思考等级 → 请求体

```python
    def reasoning_body(self) -> dict:  # 281
        """思考强度 → 请求体附加字段（`extra_body`）；"auto"/空返回空表。…"""  # 282–288
        level = (self._reasoning or "").strip().lower()  # 292
        if level in ("", "auto"):  # 293
            level = str(self._model_info.get("reasoning") or "").lower()  # 294
        if level in ("", "auto"):
            return {}                                              # 260–261
        effort = providers_module.effort_map_of(self._provider).get(level, "")  # 301
        if level == "off":
            effort = effort or "minimal"  # 303–304
        elif not effort:
            effort = level  # 305–306
        field = str(self._provider.get("reasoning_field") or "auto").lower()  # 306
        if field == "auto":
            host = str(self.base_url or "").lower()  # 308
            field = ("thinking" if ("volces.com" in host or "bigmodel" in host
                                    or "zhipu" in host)
                     else "reasoning_effort")  # 311–313
        if field == "thinking":
            return {"thinking": {"type": "disabled" if level == "off" else "enabled"}}  # 313–314
        # 关：OpenAI 协议里最低档是 minimal；其余按渠道商的 effort 映射发
        return {"reasoning_effort": "minimal" if level == "off" else effort}  # 315
```

**思考等级 → 请求体**：等级现读 `self._reasoning`；auto/空回退到该模型的默认等级，仍空则
返回空表（不干扰请求体）。effort 按渠道商的 `effort_map` 映射（**发的是映射后的 effort，
不是档位本身**——`high → max` 写在表里就发 max）；off 走 `minimal`（OpenAI 协议没有
"关"）。**字段选择**：渠道商可钉死 `reasoning_field`；auto 时按端点域名猜——火山方舟
（volces.com）/智谱（bigmodel/zhipu）走 `thinking: {type: enabled|disabled}`，其余走
`reasoning_effort`（主流兼容端点都认）。

## 5.4 `_ensure_client`（282–308）

```python
    def _ensure_client(self) -> None:  # 317
        """密钥/端点/超时变了就换一个客户端（SDK 把它们绑在 client 上）。…"""  # 318
        key, base, timeout = self._resolve()  # 319
        sig = (key, base, timeout)  # 320
        self._timeout = timeout  # 321
        # 输出上限：渠道商给该模型填了「最大输出」就用它，否则 WOVRA_MAX_TOKENS，
        # 最后兜底声明到顶（2026-09-10：不传 max_tokens 时端点默认锁 4,096）。
        raw = (os.environ.get("WOVRA_MAX_TOKENS") or "").strip()  # 327
        try:
            self._max_tokens = int(float(raw)) if raw else 393216  # 329–330
        except ValueError:
            self._max_tokens = 393216  # 331–332
        per_model = int(self._model_info.get("max_output") or 0)  # 332
        if per_model:
            self._max_tokens = per_model  # 334–335
        if sig == self._client_key and self._client is not None:  # 335
            return                                                 # 301
        self.base_url = base  # 337
        # 流式读超时 = 相邻分块的最大静默间隔（不是总时长）——真生成时
        # token 持续到达不会触发；端点挂流在 WOVRA_READ_TIMEOUT 内被切断。
        self._client = OpenAI(api_key=key, base_url=base, timeout=timeout)  # 342
        self._client_key = sig  # 343
```

**客户端复用**：`(key, base, timeout)` 签名没变就复用连接池，变了才重建。**输出上限**
（292–299）：渠道商该模型 `max_output` 优先，否则 `WOVRA_MAX_TOKENS`，兜底声明到顶
393,216（官方 384K 上限）——不传 `max_tokens` 时端点默认锁 4,096，org 全覆盖产物、
write_file 大参数都会在此截断。**超时语义**（303–306）：是相邻分块的最大静默间隔，不是
总时长——端点挂流（实测空响应吊 751s）在 `WOVRA_READ_TIMEOUT` 内被切断，交上层重试。

---

# §6 `chat`（310–354）——唯一出口

```python
    def chat(self, messages, tools=None, stream=False, **kwargs):  # 345
        """发送一次对话补全请求；stream=True 时返回分块迭代器。…"""  # 347–352
        self._ensure_client()  # 232
        if stream:                                                 # 319
            # 流式默认要求服务端在最后一个分块附带 usage 统计
            # （OpenAI 协议扩展 stream_options，主流兼容服务都支持）。  # 320–323
            kwargs.setdefault("stream_options", {"include_usage": True})
        if kwargs.get("extra_body") is None and not getattr(self, "_no_reasoning", False):  # 365
            body = self.reasoning_body()  # 366
            if body:
                kwargs["extra_body"] = body  # 368–369
        payload: dict[str, Any] = {"model": self.model, "messages": messages}  # 371
        if stream:
            payload["stream"] = True  # 373–374
        if tools:
            payload["tools"] = tools  # 375–376
        payload["max_tokens"] = self._max_tokens  # 376
        try:
            try:
                return self._client.chat.completions.create(**payload, **kwargs)  # 381–382
            except APIError as error:
                if not kwargs.get("extra_body") or not _is_bad_param(error):
                    raise                                         # 343–345
                retry = dict(kwargs)
                retry.pop("extra_body", None)  # 386–387
                self._no_reasoning = True  # 387
                return self._client.chat.completions.create(**payload, **retry)  # 388
        except (NotFoundError, AuthenticationError, PermissionDeniedError, APIConnectionError) as error:  # 389
            raise LLMConfigError(
                f"{_config_hint(error, self.model, self.base_url)}\n"
                f"服务端原始信息：{_raw_detail(error)}"  # 392–394
            ) from error  # 393
```

**唯一出口**：所有 LLM 调用都经这里（`core._stream_call` 等）。要点：

1. **流式 usage**（319–323）：流式默认要求服务端附带 usage 统计——没有它就拿不到 token
   数，成本核算无从谈起。
2. **思考强度注入**（324–329）：调用方显式给了 `extra_body` 以它为准（维护调用要关思考）；
   否则按会话选的强度发；端点已经拒过一次（`_no_reasoning`）就不再白试。
3. **可选参数缺省不发**（330–336）：`tools=None` 时整个字段省略，而非 `null`——严格端点
   对 `tools=null`/`stream=null` 可能直接 400。
4. **去参重试**（340–349）：`APIError` 且像"端点不认参数"（`_is_bad_param`）时，去掉
   `extra_body` 重发一次并记住（`_no_reasoning = True`），而不是让整轮卡死在不可选参数上。
5. **错误翻译**（350–354）：网络/认证类错误翻译成 `LLMConfigError`（`_config_hint` 人话 +
   原始信息单行化），不甩 SDK traceback。

---

# §7 附录

## 函数索引

| 函数 | 行号 | 作用 |
|---|---|---|
| `_normalize_proxy_schemes` | 63 |
| `reasoning_of` | 92 |
| `cached_tokens_of` | 113 |
| `LLMConfigError` | 138 |
| `_raw_detail` | 146 |
| `_is_bad_param` | 152 |
| `_config_hint` | 165 |
| `LLM.__init__` | 164 | 构造（配置四层优先级） |
| `LLM.set_session` | 199 | 切会话（渠道商/模型/思考强度） |
| `LLM._resolve` | 207 | 解析 (key, base, timeout) |
| `LLM.reasoning_body` | 246 | 思考等级 → extra_body |
| `LLM._ensure_client` | 282 | 建/复用客户端 + 输出上限 |
| `LLM.chat` | 310 | 唯一出口（流式/同步/去参重试/错误翻译） |

## 已知问题 / 坑

1. **`_no_reasoning` 是进程级记忆**（196/348）：某端点拒过思考字段后，本进程内不再带
   `extra_body`——换端点后要重开进程才恢复尝试。
2. **`.env` 加载在模块导入期**（56–57）：`__init__.py` 已先加载过，重复 load 无害幂等；
   但"导入哪个子模块先触发它"不可控，配置必须在这之前就位。
3. **`timeout` 是流式读超时**（307）：相邻分块最大静默间隔，不是总时长——长思考/长输出
   的总时长由 token 流自然决定，不受它限制。
4. **`stream` 默认是 `False`**（310）：`core._stream_call` 调用时显式传 `stream=True`；
   别依赖默认值。
5. **`_is_bad_param` 曾有的源码 bug（实测复现）**（123–127）：`any(k in text for k in (关键词元组)
   and (状态条件))` 里 for-in 迭代的是『元组 and 布尔』，恒等于布尔——`_is_bad_param` 一被
   调用就抛 `TypeError: 'bool' object is not iterable`。后果：§6 的"去参重试"分支（344–349）
   曾永远走不到。**已修复**（提交 `9fe77d5`，2026-09-24：改为 `any(k in text for k in 关键词元组) and 状态条件`，
   非参/空文本安全返回 False）。修复后"去参重试"分支恢复可达；本文档 §6 要点 4 的描述现在是实情。