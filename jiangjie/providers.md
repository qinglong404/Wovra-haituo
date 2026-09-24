# `src/wovra/providers.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 按行号逐行解释渠道商档案（443 行，🟡 中读级）
>
> **行号基准**：2026-09-22 工作区版本。行内行号会漂移，**以函数名与节号为准**。
>
> **这一文件的角色**：**供应商档案**（`providers.json`，gitignored）——端点/密钥/模型/能力
> （窗口/视觉/思考）的登记与读写。模型配置页（前端）与 `LLM._resolve` 都读它。
>
> 配套：`jiangjie/llm.md`（已读，`_resolve` 调这里）、`jiangjie/settings.md`（运行参数）。

---

## 目录

| 节 | 行号 | 内容 |
|---|---|---|
| §1 | 1–139 | 规范化工具（模型/effort_map/路径/掩码/slug） |
| §2 | 140–170 | 查询（model_names/find_model/effort_map_of） |
| §3 | 171–333 | 读写（load/save/env_derived/describe/get/upsert/remove/set_current） |
| §4 | 334–440 | 探测（_probe_target/list_models/test_provider） |

---

# §1 规范化工具（1–139）

```python
def _int_or(raw, default: int = 0) -> int:                         # 37
def _norm_model(raw) -> dict:                                      # 48
    """模型档案规范化（窗口/最大输出/视觉/思考映射）。…"""
def _norm_effort_map(raw) -> dict:                                 # 70
def providers_path() -> Path:                                      # 83
    """providers.json 路径（gitignored；WOVRA_PROVIDERS 可覆盖）。…"""
def _mask(value: str) -> str:                                      # 91
    """密钥掩码（只露后 4 位）——前端展示用。"""
def _slug(name: str, taken: set[str]) -> str:                      # 100
def _norm(raw: Any) -> dict:                                       # 112
    """整个档案规范化（补默认字段、掩码密钥、slug 唯一化）。…"""
```

**规范化**：模型档案补默认字段（窗口/最大输出/视觉/思考映射）、密钥掩码（只露后 4 位）、slug 唯一化。

---

# §2 查询（140–170）

```python
def model_names(entry: dict | None) -> list[str]:                  # 140
def find_model(entry: dict | None, name: str) -> dict | None:      # 154
def effort_map_of(entry: dict | None) -> dict:                     # 164
    """渠道商的思考等级映射（没写用默认 OPENAI_EFFORT_MAP）。…"""
```

**查询工具**：模型列表、按名查找、effort_map（渠道商可覆盖默认映射）。

---

# §3 读写（171–333）

```python
def load() -> dict:                                                # 171
    """读 providers.json（不存在给空）。"""
def save(data: dict) -> None:                                      # 196
    """原子写 providers.json。"""
def env_derived() -> dict:                                         # 221
    """环境变量里已有的渠道商（兼容老配置）。…"""
def describe() -> dict:                                            # 243
    """给前端配置页的完整视图（含默认 effort_map）。…"""
def get(provider_id: str) -> dict | None:                          # 272
def current() -> dict | None:                                      # 281
def upsert(entry: dict) -> dict:                                   # 286
def remove(provider_id: str) -> dict:                              # 312
def set_current(provider_id: str) -> dict:                         # 320
```

**读写**：load/save（原子写）、env_derived（老配置兼容）、describe（前端视图）、
get/current/upsert/remove/set_current（CRUD）。

---

# §4 探测（334–440）

```python
def _probe_target(entry: dict | None, provider_id: str = "") -> dict:  # 334
    """探测目标：给 model 就测它，没给用渠道商第一个。…"""
def _timeout_seconds() -> float:                                   # 348
def list_models(provider_id: str = "") -> dict:                    # 356
    """拉渠道商的模型列表（/models 端点）。…"""
def test_provider(provider_id: str = "", model: str = "") -> dict:  # 396
    """测渠道商连通性：发一个最小请求，回延迟/错误。…"""
```

**探测**：`list_models` 拉渠道商模型列表（`/models` 端点），`test_provider` 发最小请求测连通性
（模型配置页的"测试"按钮）。
