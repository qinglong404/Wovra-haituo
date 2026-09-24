# `src/wovra/settings.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 按行号逐行解释运行参数登记表（268 行，🟢 浅读级）
>
> **行号基准**：2026-09-22 工作区版本。行内行号会漂移，**以函数名与节号为准**。
>
> **这一文件的角色**：**运行参数登记表**——所有 env 键/类型/默认值/中文标签的一张表。
> 配置面板（前端）读它；core/support 各自现读同名 env 键——登记表与它们**对齐但非代码级派生**。
>
> 配套：`jiangjie/agent/core.md`（已读，`_EnvSetting` 定义于 core.py:129–147，getter 由 core.py:26–39
> 从 agent/support.py 导入；support.py:34–121 直接 `os.environ.get` 同名键——均未 import settings）、
> `jiangjie/envfile.md`（.env 读写）。

---

## 目录

| 节 | 行号 | 内容 |
|---|---|---|
| §1 | 1–35 | docstring 与结构 |
| §2 | 37–136 | `Spec` 类 + 全部登记项 |
| §3 | 138–268 | 掩码/布尔/当前值/describe/apply |

---

# §1 docstring（1–35）

```python
"""运行参数登记表：所有 env 键 / 类型 / 默认值 / 中文标签 / 分组的一张表。…"""
```

**这是"配置面板的数据源"**：所有 env 键在一张表里登记（`Spec`），前端配置页读 `describe()`，
改动走 `apply()` 写 .env + 同步进程环境。

---

# §2 `Spec` 类 + 全部登记项（37–136）

```python
@dataclass(frozen=True)                                            # 36
class Spec:                                                        # 37
    key: str                                                       # 38
    label: str                                                     # 39
    group: str                                                     # 40
    kind: str = "str"            # str | int | float | bool | secret  # 41
    default: str = ""                                              # 42
    scope: str = LIVE            # live=立即生效 / restart=重启生效    # 43
    hint: str = ""                                                 # 44
    lo: float | None = None                                        # 45
    hi: float | None = None                                        # 46
    choices: tuple[str, ...] = field(default_factory=tuple)        # 47

SPECS: tuple[Spec, ...] = (                                       # 50
    # ---- 模型（model）----
    Spec("Wovra_API_KEY", "API 密钥", "model", "secret", "", ...),
    Spec("Wovra_MODEL", "模型", "model", "str", "gpt-4o-mini", ...),
    Spec("Wovra_BASE_URL", "服务地址", "model", "str", "", ...),
    Spec("WOVRA_MAX_TOKENS", "单次最大输出 tok", "model", "int", "393216", lo=1, hi=4000000),
    Spec("WOVRA_READ_TIMEOUT", "读超时（秒）", "model", "float", "180", lo=1, hi=3600),
    Spec("WOVRA_TOKENIZER", "分词器", "model", "str", "", ...),
    # ---- 上下文（ctx）----
    Spec("WOVRA_CONTEXT_LIMIT", "模型上下文窗口 tok", "ctx", "int", "1000000", ...),
    Spec("WOVRA_ORG_WATERMARK", "水位 tok", "ctx", "int", "100000", ...),
    Spec("WOVRA_ORG_GRACE_ROUNDS", "维护宽限轮数", "ctx", "int", "3"),
    Spec("WOVRA_ORG_COOLDOWN_ROUNDS", "维护冷却轮数", "ctx", "int", "3"),
    Spec("WOVRA_FOLD_KEEP_ROUNDS", "折叠保留轮数", "ctx", "int", "50", ...),
    # ---- 搜索（search）----
    Spec("Wovra_SEARCH_PROVIDER", "首选检索服务", "search", "str", "", ...),
    Spec("Wovra_Tavily", "Tavily 密钥", "search", "secret", ""),
    # ---- 工具与输出（tools）----
    Spec("WOVRA_IMAGE_MAX_SIDE", "图片边长上限（px）", "tools", "int", "3000", ...),
    Spec("WOVRA_IMAGE_VIEWS", "看图软线（次/回合）", "tools", "int", "6", ...),
    ...
)
```

**`Spec` 是"一个参数的登记项"**（@dataclass(frozen=True) 十字段：key/label/group/kind/default/scope/hint/
lo/hi/choices；kind ∈ str/int/float/bool/secret）。`SPECS` 是**全部登记项的一张表**
（按分组：model/search/ctx/maint/tools/misc 六组，无 vision）。

---

# §3 掩码 / 布尔 / 当前值 / describe / apply（138–268）

```python
def _mask(value: str) -> str:                                      # 138
    """密钥掩码（只露后 4 位）。"""
def _norm_bool(value: str) -> str:                                 # 147
    """布尔值统一成 '1'/'0'。"""
def _current(spec: Spec, file_pairs: dict[str, str]) -> tuple[str, str]:  # 151
    """当前值：os.environ 优先，其次 .env 文件，最后默认值。…"""
def describe() -> dict[str, Any]:                                  # 164
    """给前端配置页的完整视图（每项的当前值/默认值/类型/分组）。…"""
def _validate(spec: Spec, raw: str) -> tuple[str | None, str | None]:  # 205
    """校验：bool/int/float 类型解析 + lo/hi 范围，返回 (归一值, 错误)。"""
def apply(values: dict[str, str]) -> dict[str, Any]:               # 235
    """把配置页的改动写进 .env（原子）并同步进程环境。…"""
```

**配置读写**：`describe`（前端视图，返回 `scopes` 档位说明与 `pending_restart` 重启待办）、`_validate`
（bool/int/float 类型解析 + lo/hi 范围）、`apply`（校验 → 写 .env 原子 → 同步进程环境）。
**生效分两档**：`live` 档（模型/密钥/开关/工具限额等调用期读 env 的参数）写完**下一步/下一轮生效**；
`restart` 档（`WOVRA_TASKS_ROOT`/`WOVRA_WORKSPACE`/`WOVRA_COLOR`，会话数据目录/默认工作区/配色）同时进
`pending_restart`，须重启 `wovra serve` 才生效。core/support 现读同名 env 键，与登记表对齐但非代码级派生。
