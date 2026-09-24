# `src/wovra/llm.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 按行号逐行解释模型客户端（354 行，🟡 中读级）
>
> **行号基准**：2026-09-22 工作区版本。行内行号会漂移，**以函数名与节号为准**。
>
> **这一文件的角色**：**唯一模型出口**——所有 LLM 调用都经 `LLM.chat()`。封装供应商 SDK、
> reasoning（思考）配置、缓存对账、错误分类。**core._stream_call 调它**。
>
> 配套：`jiangjie/agent/core.md`（已读，`_stream_call` 调这里）、`jiangjie/providers.md`（渠道商档案）。

---

## 目录

| 节 | 行号 | 内容 |
|---|---|---|
| §1 | 1–31 | import 与 `LLMStreamError` |
| §2 | 32–105 | 代理规范化 / reasoning / 缓存对账 |
| §3 | 106–153 | 配置错误分类 |
| §4 | 155–309 | `LLM` 类（构造/会话/解析/reasoning/客户端） |
| §5 | 310–354 | `chat`（唯一出口） |
| §6 | — | 附录：关键流程 |

---

# §1 import 与 `LLMStreamError`（1–31）

```python
class LLMStreamError(RuntimeError):                                # 23
    """流式调用中途失败（正文不全）——上游区分"空响应"用。"""
```

**`LLMStreamError`**：流式调用中途失败（正文不全）——`core._work_loop` 的"空响应护栏"用它区分"空响应
可重试"与"真异常"。

---

# §2 代理规范化 / reasoning / 缓存对账（32–105）

## 2.1 `_normalize_proxy_schemes`（32–58）

```python
def _normalize_proxy_schemes() -> None:                            # 32
    """把代理环境变量里**漏了 scheme 的**补上 http://（urllib 的坑）。…"""
```

**代理环境变量规范化**：`HTTPS_PROXY=127.0.0.1:7890` 这种漏 scheme 的写法会让 urllib 报
"Invalid port: ':1]'"——补上 `http://`。

## 2.2 `reasoning_of`（60–79）——思考内容提取

```python
def reasoning_of(part) -> str:                                     # 60
    """从流分片里取思考内容（reasoning_content / thinking 两种协议）。…"""
    def _str(value) -> str:                                        # 69
        ...
```

**从流分片取思考内容**：DeepSeek 系走 `reasoning_content`，OpenAI 系走 `thinking` 分片——两种协议都认。

## 2.3 `cached_tokens_of`（81–103）——缓存命中对账

```python
def cached_tokens_of(usage) -> tuple[int, int]:                    # 81
    """从 usage 里取缓存命中数；供应商口径不一（prompt_tokens_details / 其他），归一。…"""
```

**缓存命中对账**：从 usage 里取缓存命中数——供应商口径不一（`prompt_tokens_details.cached_tokens` /
`cache_read_input_tokens` 等），归一成 `(cached, miss)`。**成本页与实验的缓存命中率数据源**。

---

# §3 配置错误分类（106–153）

```python
class LLMConfigError(RuntimeError):                                # 106
def _raw_detail(error: Exception) -> str:                          # 114
    """取服务端错误原文（含 request id）。"""
def _is_bad_param(error: Exception) -> bool:                       # 120
    """是不是"参数不合法"类错误（400 Bad Request）。"""
def _config_hint(error: Exception, model: str, base_url: Optional[str]) -> str:  # 130
    """配置错误给一条人话（改 .env 的哪一项）。…"""
```

**配置错误分类**：`LLMConfigError`（配置错误可自行修复）+ `_config_hint`（"改 .env 的哪一项"的人话）。

---

# §4 `LLM` 类（155–309）

## 4.1 构造（164–198）

```python
class LLM:                                                         # 155
    def __init__(                                                    # 164
        self,
        provider_id: str = "",
        model: str = "",
        reasoning: str = "",
        max_tokens: int | None = None,
        extra_headers: dict | None = None,
    ):                                                             # 164–172
        self.provider_id = provider_id                             # 174
        self.model = model or ""                                   # 175
        self.reasoning = reasoning or ""                           # 176
        self._client: Optional[httpx.Client] = None                # 185
        self._client_lock = threading.Lock()                       # 186
        self._last_base: Optional[str] = None                      # 187
```

**构造**：provider/model/reasoning（task.json 里记着，切会话即切）。

## 4.2 `set_session` / `_resolve`（199–245）

```python
    def set_session(self, provider_id="", model="", reasoning=""):  # 199
        """切会话（task.json 的 provider/model/reasoning）。…"""
    def _resolve(self) -> tuple[str, Optional[str], float]:        # 207
        """解析出 (base_url, api_key, timeout)。…"""
```

**会话解析**：`_resolve` 从 providers 档案 + 环境变量解析出 `(base_url, api_key, timeout)`。

## 4.3 `reasoning_body`（246–280）——思考等级 → 请求体

```python
    def reasoning_body(self) -> dict:                              # 246
        """思考等级 → 请求体片段（DeepSeek 系走 thinking 开关，OpenAI 系走 reasoning_effort）。…"""
        level = (self.reasoning or "").strip().lower()             # 252
        if not level or level in ("auto", ""):                     # 253
            return {}                                              # 254
        effort = providers_module.effort_map_of(self._provider_entry()).get(level, "")  # 266
        if self._is_deepseek_style:                                # 275
            return {"thinking": {"type": "enabled"}}               # 276
        return {"reasoning_effort": "minimal" if level == "off" else effort}  # 280
```

**思考等级 → 请求体**：DeepSeek 系走 `thinking: {type: enabled|disabled}`；OpenAI 系走 `reasoning_effort`
（按 `effort_map` 映射，猜不到就发 `reasoning_effort`——主流兼容端点都认）。

## 4.4 `_ensure_client`（282–308）

```python
    def _ensure_client(self) -> None:                              # 282
        """按当前 provider/base 建/复用 httpx 客户端。…"""
```

**httpx 客户端复用**：provider/base 变了才重建（复用连接池）。

---

# §5 `chat`（310–354）——唯一出口

```python
    def chat(self, messages, tools=None, stream=True, extra_body=None):  # 310
        """发送一次补全请求；流式返回分片迭代器或完整响应。…"""
        base, key, timeout = self._resolve()                       # 313
        ...
        payload = {                                                # 320
            "model": self.model, "messages": messages,             # 321–322
            "tools": tools, "stream": stream,                      # 323
            "max_tokens": self.max_tokens,                         # 324
            **(extra_body or {}), **(self.reasoning_body() or {}),  # 325
        }                                                          # 326
        ...
        if stream:                                                 # 340
            return self._stream_chat(payload)                      # 341
        return self._sync_chat(payload)                            # 342
```

**唯一出口**：所有 LLM 调用都经这里。payload 组装（model/messages/tools/stream/reasoning），
流式/同步两条路。**tools 序列化恒定纪律在这里落地**（同一模型同一 tools 数组 → 前缀缓存稳定）。
