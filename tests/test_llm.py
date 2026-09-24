"""代理环境归一化与 LLM 客户端构造的测试。"""

from types import SimpleNamespace

import openai
import pytest

try:
    # openai 3.x 依赖改名版 httpx（见 uv.lock 里的 httpx2）
    import httpx2 as httpx
except ImportError:  # pragma: no cover——直接 pip 装的环境用的是原版 httpx
    import httpx

from wovra.llm import (
    LLM,
    LLMConfigError,
    _is_bad_param,
    _normalize_proxy_schemes,
    _strip_ipv6_from_no_proxy,
    cached_tokens_of,
    reasoning_of,
)


# ---- 参数错误判定 ------------------------------------------------------------


def test_is_bad_param_detects_unknown_param_with_status():
    """端点不认字段的典型报错（unknown + 422/400）判为参数问题。"""
    assert _is_bad_param(ValueError(
        "422 Unknown parameter: extra_body is not supported"))
    assert _is_bad_param(RuntimeError(
        "400 unexpected field: reasoning_effort not recognized"))


def test_is_bad_param_rejects_non_param_errors():
    """网络/权限/超时等错误文本不该误判成参数问题。"""
    assert not _is_bad_param(ValueError("connect timeout after 30000ms"))
    assert not _is_bad_param(RuntimeError("rate limit exceeded, retry later"))
    assert not _is_bad_param(RuntimeError("server error 500"))


def test_is_bad_param_handles_empty_and_broken_text():
    """空文本、拿不到文本（str() 抛异常）都不抛异常，按非参数问题处理。"""
    assert not _is_bad_param(ValueError(""))

    class _Broken(Exception):
        def __str__(self):
            raise RuntimeError("cannot stringify")

    assert not _is_bad_param(_Broken())


# ---- 思考内容提取 ------------------------------------------------------------


def _part(**kwargs):
    return SimpleNamespace(**kwargs)


def test_reasoning_of_reads_reasoning_content_attr():
    p = _part(reasoning_content="深度思考", model_extra=None)
    assert reasoning_of(p) == "深度思考"


def test_reasoning_of_reads_reasoning_content_from_model_extra():
    p = _part(model_extra={"reasoning_content": "在 extra 里"})
    assert reasoning_of(p) == "在 extra 里"


def test_reasoning_of_reads_reasoning_attr_and_extra():
    assert reasoning_of(_part(reasoning="网关思考")) == "网关思考"
    p = _part(model_extra={"reasoning": "OpenRouter 系"})
    assert reasoning_of(p) == "OpenRouter 系"


def test_reasoning_of_returns_empty_when_absent():
    assert reasoning_of(_part()) == ""
    assert reasoning_of(_part(model_extra=None)) == ""
    # 字段在却非字符串 → 不崩溃，按空处理
    assert reasoning_of(_part(reasoning=123, model_extra={"reasoning": 456})) == ""


# ---- usage 归一 --------------------------------------------------------------


def test_cached_tokens_of_openai_style():
    usage = SimpleNamespace(
        prompt_tokens=100,
        prompt_tokens_details=SimpleNamespace(cached_tokens=30),
    )
    assert cached_tokens_of(usage) == (30, 70)


def test_cached_tokens_of_deepseek_top_level():
    usage = SimpleNamespace(
        prompt_tokens=100,
        prompt_tokens_details=None,
        prompt_cache_hit_tokens=40,
        prompt_cache_miss_tokens=60,
    )
    assert cached_tokens_of(usage) == (40, 60)


def test_cached_tokens_of_deepseek_in_model_extra():
    usage = SimpleNamespace(
        prompt_tokens=100,
        prompt_tokens_details=None,
        model_extra={"prompt_cache_hit_tokens": 25,
                     "prompt_cache_miss_tokens": 75},
    )
    assert cached_tokens_of(usage) == (25, 75)


def test_cached_tokens_of_miss_falls_back_to_prompt_minus_hit():
    """miss 缺省（或为 0）时用 prompt - hit 兜底。"""
    usage = SimpleNamespace(
        prompt_tokens=200,
        prompt_tokens_details=SimpleNamespace(cached_tokens=50),
    )
    assert cached_tokens_of(usage) == (50, 150)


def test_socks_scheme_is_normalized(monkeypatch):
    # 模拟 clash 等工具导出的非标准协议名
    monkeypatch.setenv("ALL_PROXY", "socks://127.0.0.1:7897/")
    monkeypatch.setenv("https_proxy", "socks://127.0.0.1:7897")
    monkeypatch.delenv("HTTP_PROXY", raising=False)

    _normalize_proxy_schemes()

    import os

    assert os.environ["ALL_PROXY"] == "socks5://127.0.0.1:7897/"
    assert os.environ["https_proxy"] == "socks5://127.0.0.1:7897"


def test_standard_schemes_are_untouched(monkeypatch):
    import os

    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:7890")
    monkeypatch.setenv("HTTPS_PROXY", "socks5://127.0.0.1:7897")

    _normalize_proxy_schemes()

    assert os.environ["ALL_PROXY"] == "http://127.0.0.1:7890"
    assert os.environ["HTTPS_PROXY"] == "socks5://127.0.0.1:7897"


def test_no_proxy_ipv6_entries_are_stripped(monkeypatch):
    # httpx2 把 no_proxy 每项当 URL pattern 解析，[::1] 会被拆成端口直接抛
    # InvalidURL；裸 ::1 同理。IPv4、CIDR 段、域名、localhost 必须保留。
    import os

    monkeypatch.setenv(
        "NO_PROXY",
        "localhost,127.0.0.1,192.168.0.0/16,10.0.0.0/8,172.16.0.0/12,::1,[::1],"
        "2001:db8::1,example.com",
    )
    monkeypatch.setenv(
        "no_proxy",
        "127.0.0.1,::1,[::1],192.168.0.0/16,localhost",
    )

    _strip_ipv6_from_no_proxy()

    assert os.environ["NO_PROXY"] == (
        "localhost,127.0.0.1,192.168.0.0/16,10.0.0.0/8,172.16.0.0/12,example.com"
    )
    assert os.environ["no_proxy"] == "127.0.0.1,192.168.0.0/16,localhost"


def test_no_proxy_missing_or_empty_is_ok(monkeypatch):
    import os

    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    _strip_ipv6_from_no_proxy()  # 不抛异常即可

    monkeypatch.setenv("NO_PROXY", "127.0.0.1,::1")
    _strip_ipv6_from_no_proxy()
    assert os.environ["NO_PROXY"] == "127.0.0.1"


def test_no_proxy_all_ipv6_is_removed(monkeypatch):
    import os

    monkeypatch.setenv("NO_PROXY", "::1,[::1]")
    _strip_ipv6_from_no_proxy()
    assert "NO_PROXY" not in os.environ


# ---- 配置类错误的友好翻译 ----------------------------------------------------


def _status_error(cls, status_code: int, message: str) -> Exception:
    """构造 openai SDK 的 HTTP 状态错误（需要绑定 httpx Request/Response）。"""
    request = httpx.Request("POST", "https://example.com/v1/chat/completions")
    response = httpx.Response(
        status_code, request=request, json={"error": {"message": message}}
    )
    return cls(message, response=response, body=None)


class _FakeCompletions:
    def __init__(self, error: Exception) -> None:
        self._error = error

    def create(self, **kwargs):
        raise self._error


def _llm_that_raises(error: Exception) -> LLM:
    llm = LLM(api_key="test-key", base_url="https://example.com/v1", model="glm-x")
    llm._client = SimpleNamespace(
        chat=SimpleNamespace(completions=_FakeCompletions(error))
    )
    return llm


def test_model_not_found_points_to_model_config():
    """404（端点上没有这个模型）→ 提示检查 BASE_URL 与 MODEL 的配套关系。"""
    error = _status_error(
        openai.NotFoundError, 404,
        "The model or endpoint glm-x does not exist or you do not have access",
    )
    with pytest.raises(LLMConfigError, match="模型配置问题") as excinfo:
        _llm_that_raises(error).chat([{"role": "user", "content": "hi"}])
    message = str(excinfo.value)
    assert "Wovra_BASE_URL" in message and "Wovra_MODEL" in message
    assert "glm-x" in message
    assert excinfo.value.__cause__ is error  # 原始异常保留，排查时可见


def test_auth_error_points_to_api_key():
    error = _status_error(openai.AuthenticationError, 401, "invalid api key")
    with pytest.raises(LLMConfigError, match="Wovra_API_KEY"):
        _llm_that_raises(error).chat([{"role": "user", "content": "hi"}])


def test_connection_error_points_to_endpoint():
    request = httpx.Request("POST", "https://example.com/v1/chat/completions")
    error = openai.APIConnectionError(request=request)
    with pytest.raises(LLMConfigError, match="无法连接"):
        _llm_that_raises(error).chat([{"role": "user", "content": "hi"}])


def test_chat_injects_reasoning_when_extra_body_is_none(monkeypatch):
    """回归（2026-09-24 提交 2f7b046）：core._stream_request 显式传
    `extra_body=None`，旧判断 `"extra_body" not in kwargs` 把 None 当成
    "已给"，reasoning_body() 从不执行 → 思考强度配置（含 off）在 agent
    路径上全部失效。None 必须视同未给，照常注入 reasoning_body()。"""
    llm = LLM(api_key="test", base_url="http://localhost:9999",
              model="m", reasoning="off")
    captured = {}

    class FakeCompletions:
        def create(self, **kwargs):
            captured.update(kwargs)
            return None

    class FakeChat:
        completions = FakeCompletions()

    class FakeClient:
        chat = FakeChat()

    monkeypatch.setattr(llm, "_client", FakeClient())
    llm.chat([{"role": "user", "content": "hi"}], stream=False, extra_body=None)
    # 非 volces 端点 + off → OpenAI 风格最低档
    assert captured.get("extra_body") == {"reasoning_effort": "minimal"}


def test_chat_keeps_explicit_extra_body(monkeypatch):
    """调用方显式给的 extra_body 优先，不被 reasoning_body() 覆盖。"""
    llm = LLM(api_key="test", base_url="http://localhost:9999",
              model="m", reasoning="off")
    captured = {}

    class FakeCompletions:
        def create(self, **kwargs):
            captured.update(kwargs)
            return None

    class FakeChat:
        completions = FakeCompletions()

    class FakeClient:
        chat = FakeChat()

    monkeypatch.setattr(llm, "_client", FakeClient())
    explicit = {"thinking": {"type": "disabled"}}
    llm.chat([{"role": "user", "content": "hi"}], stream=False, extra_body=explicit)
    assert captured.get("extra_body") == explicit
