# `src/wovra/settings.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 按行号逐行解释运行参数登记表（268 行，🟢 浅读级）
>
> **行号基准**：2026-09-22 工作区版本。行内行号会漂移，**以函数名与节号为准**。
>
> **这一文件的角色**：**运行参数登记表**——所有 env 键/类型/默认值/中文标签的一张表。
> 配置面板（前端）与 `_EnvSetting` 描述符（core.py §3）的 getter 都从这里派生。
>
> 配套：`jiangjie/agent/core.md`（已读，`_EnvSetting` 用这里的 Spec）、`jiangjie/envfile.md`（.env 读写）。

---

## 目录

| 节 | 行号 | 内容 |
|---|---|---|
| §1 | 1–35 | docstring 与结构 |
| §2 | 37–136 | `Spec` 类 + 全部登记项 |
| §3 | 138–263 | 掩码/布尔/当前值/describe/apply |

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
class Spec:                                                        # 37
    """一个参数的登记项：env 键 / 类型 / 默认值 / 中文标签 / 分组。…"""
    def __init__(self, env, label, group, kind, default, *,        # 44
                 lo=None, hi=None, enum=None, secret=False,        # 45
                 hidden=False):                                    # 46
        ...

SPECS: list[Spec] = [                                              # 80
    # ---- 模型（model）----
    Spec("WOVRA_PROVIDER", "渠道商", "model", "str", "", ...),
    Spec("WOVRA_MODEL", "模型", "model", "str", "", ...),
    Spec("WOVRA_REASONING", "思考等级", "model", "str", "", ...),
    Spec("WOVRA_MAX_TOKENS", "单次最大输出 tok", "model", "int", "393216", lo=1, hi=10_000_000),
    Spec("WOVRA_READ_TIMEOUT", "读超时（秒）", "model", "float", "180", lo=1, hi=3600),
    Spec("WOVRA_TOKENIZER", "分词器", "model", "str", "", ...),
    # ---- 上下文（ctx）----
    Spec("WOVRA_CONTEXT_LIMIT", "模型上下文窗口 tok", "ctx", "int", "1000000", ...),
    # ---- 维护（maint）----
    Spec("WOVRA_ORG_WATERMARK", "整理水位 tok", "maint", "int", "100000", ...),
    Spec("WOVRA_ORG_GRACE_ROUNDS", "宽限（轮）", "maint", "int", "3", ...),
    Spec("WOVRA_ORG_COOLDOWN_ROUNDS", "冷却（轮）", "maint", "int", "3", ...),
    Spec("WOVRA_FOLD_KEEP_ROUNDS", "折叠保留轮数", "maint", "int", "50", ...),
    Spec("WOVRA_FOLD_TARGET", "折叠目标比例", "maint", "float", "0.6", ...),
    # ---- 搜索（search）----
    Spec("WOVRA_SEARCH_KEY", "搜索 API 密钥", "search", "str", "", secret=True),
    Spec("WOVRA_SEARCH_PROVIDER", "搜索供应商", "search", "str", "", ...),
    # ---- 图像（vision）----
    Spec("WOVRA_IMAGE_MAX_SIDE", "图片最大边长", "vision", "int", "3000", ...),
    Spec("WOVRA_IMAGE_VIEWS", "每回合看图预算", "vision", "int", "6", ...),
    ...
]
```

**`Spec` 是"一个参数的登记项"**（env 键/类型/默认值/中文标签/分组/范围/枚举/密钥标记）。`SPECS` 是
**全部登记项的一张表**（按分组：model/ctx/maint/search/vision）。

---

# §3 掩码 / 布尔 / 当前值 / describe / apply（138–263）

```python
def _mask(value: str) -> str:                                      # 138
    """密钥掩码（只露后 4 位）。"""
def _norm_bool(value: str) -> str:                                 # 147
    """布尔值统一成 '1'/'0'。"""
def _current(spec: Spec, file_pairs: dict[str, str]) -> tuple[str, str]:  # 151
    """当前值：.env 文件里的 + 环境里的（文件优先）。…"""
def describe() -> dict[str, Any]:                                  # 164
    """给前端配置页的完整视图（每项的当前值/默认值/类型/分组）。…"""
def _validate(spec: Spec, raw: str) -> tuple[str | None, str | None]:  # 205
    """校验：类型/范围/枚举，返回 (错误, 归一值)。"""
def apply(values: dict[str, str]) -> dict[str, Any]:               # 235
    """把配置页的改动写进 .env（原子）并同步进程环境。…"""
```

**配置读写**：`describe`（前端视图）、`_validate`（类型/范围/枚举校验）、`apply`（写 .env 原子 + 同步
进程环境——**改完下一步/下一轮生效**，`_EnvSetting` 描述符现读环境）。
