"""Agent 支撑层：运行常量、无状态工具函数（schema 生成/信封/JSON 解析）。

零逻辑搬运（2026-09-11 自原单文件 agent.py 切出，拆分后归属本模块）。
所有名字对包内各 mixin 公开；`_schema_of` 亦经包 __init__ 再导出
（测试与 scripts 直接引用）。
"""

import hashlib
import inspect
import json
import os
from typing import Callable

from ..task import sanitize_surrogates


MODE_MANAGED = "managed"


# 维护性调用的 purpose 集合：这些调用的成本与延迟**不摊给任何一轮**
# （它们异步/在轮边界跑，混进轮账会漏记或错记）。
# 三条 = 维护管线现有的三次 LLM 调用（见 agent/maintenance.py 模块 docstring）。
# 曾有第四个 "compaction"：那是阶段四之前"阈值压缩上下文"留下的桶，折叠
# 口径统一后（worklog §238）折叠不再产生 LLM 调用、自然没有成本，桶已删。
_MAINTENANCE_PURPOSES = ("organization", "split", "note")

_READ_ONLY_TOOLS = frozenset(
    {"read_file", "search_files", "list_files", "get_current_time",
     "glob_files", "web_fetch", "web_search", "list_background"}
)

# 算"已经闭合、可以进入维护视野"的终态（2026-09-24 加）。
#
# 为什么把 `failed` 也算进来：维护管线原先四处都只认 `completed`，于是异常
# 终止的轮（`serve` 把 turn 的异常收成 `end_state="failed"`）**既不算已闭合**
# （不结算、不折叠、不分域）**也不算开放轮**（`_open_round_on_disk` 只认 "" 和
# open）——永久停在中间态。最重的一条后果在折叠：`assembly` 的公共线装配按
# `note_state=="done"` 决定要不要折，而 failed 轮的 note 永远是 None，于是
# **整轮原文无限期留在之后每一轮的公共上下文里**，每失败一轮就多一份不可压缩
# 的原文、`last_context_estimate` 单调抬高。这是累积性的，几百轮后显著。
#
# `_note_pending_rounds` 的 docstring 早就写着"`failed` 也收"——代码没做，
# 属文档与实现矛盾；这里按它的意图统一。
CLOSED_END_STATES = ("completed", "failed")


def end_state_is_closed(state) -> bool:
    """这一轮是否算"已闭合"（可进维护视野）。见 `CLOSED_END_STATES`。"""
    return str(state) in CLOSED_END_STATES


# 一轮"还开着"的两种写法：`"open"`（现行代码开轮时写死的值）与 `""`（更早的
# 写法，`test_serve.py` 有一条用例把它钉成"开"）。
_OPEN_END_STATES = ("", "open")


def end_state_is_open(round_: dict | None) -> bool:
    """这一轮**还开着**吗？（`\\c` 续跑、维护取开放轮、并轮判定都用它）

    **缺失与 `""` 同义**（2026-09-24，外部评审查出）：原先六处判定里，三处写
    `str(x or "")`（缺失 → 当"开"）、三处写 `x in ("", "open")`（缺失 → 当"关"）
    ——**同一份数据两个答案**。后果分两种：说它"开"的会**把新输入并进一个状态
    不明的老轮**；说它"关"的会让 `\\c` 拒绝续跑。两边都不可接受，故统一。

    取"缺失 = 开"而不是"缺失 = 关"，依据是**既有口径**：`""` 已被
    `test_serve.py` 的用例钉成"开"，而缺失只是"这个键还没被写过"——它与 `""`
    在"还没闭合"这件事上没有区别（新轮开出来就带 `"open"`，写不进去才会缺）。
    六处现在共用这一个判据，不会再各答各的。
    """
    if not isinstance(round_, dict):
        return False
    return str(round_.get("end_state") or "") in _OPEN_END_STATES


def _split_retry_limit() -> int:
    """同一批材料上分域最多尝试几次（含首次），1 = 一次失败即放弃。

    背景（2026-09-24，用户拍板）：分域的指纹去重原先在 LLM 调用**之前**就设、
    且**不分成败**，于是失败一次后只要活跃文件集不变就永久不再尝试——一次瞬时
    故障（超时/断网/模型不听话）换本会话永久没有域树。
    docstring 自称"等文件集变化再试"，那是防重复烧钱的有意设计，但代价被低估。

    现在允许重试、但封顶：既不是"一失败就永久放弃"，也不是"失败就无限重烧"
    （系统性失败如 prompt 超长会一直失败，那样必须有止损）。
    """
    return _env_int("WOVRA_SPLIT_RETRY_LIMIT", 3, lo=1)


def _env_int(name: str, default: int, lo: int | None = None) -> int:
    """调用期读环境变量（非法值退回默认）——`WOVRA_*` 一律走这几个读取器。

    现读而不是 import 期快照：前端"配置"面板改完写进 `.env` 并同步进运行中
    进程的环境，**下一轮**（新建 Agent / 下一次触发判定）就该用新值。

    **`lo` 是配置面板承诺的下限**（2026-09-24，外部评审查出）：面板的
    `settings.SPECS` 给这些旋钮写了 `lo=1`，但那只是**面板侧的校验**——直接改
    `.env` 或环境变量能绕过它。绕过之后的后果不是报错而是**静默改变行为**：
    实测 `WOVRA_MAX_TURNS=0` → 主循环 `while 0 < 0` 一步都不跑，用户只看到
    "没反应"；`WOVRA_IMAGE_VIEWS_MAX=0` → 所有看图调用被硬拒。传 `lo` 就在
    读取处兑现面板的口径（低于下限按**默认值**处理，与"值非法"同一处置——
    是 `WOVRA_MAX_TURNS=abc` 已有的行为，用户能理解）。
    """
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(float(raw))
    except ValueError:
        return default
    if lo is not None and value < lo:
        return default
    return value


def _env_float(name: str, default: float, lo: float | None = None) -> float:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    if lo is not None and value < lo:
        return default
    return value


def context_limit() -> int:
    """该 agent 的模型上下文窗口（tok）。"""
    return _env_int("WOVRA_CONTEXT_LIMIT", 1000000, lo=1000)


def compress_threshold() -> float:
    """窗口保底折叠阈值（占窗口比例）。

    默认 0.9（2026-09-24 改，原为 0.8）：接上旋钮时把默认对齐硬编码的那个值——
    `assembly.py` 原先写死 `* 0.9`，三处文档也都写 90%，只有这个默认值是 0.8
    的孤立错值。不改就等于顺手收紧紧急折叠的触发点（行为变更）。
    """
    return _env_float("WOVRA_COMPRESS_THRESHOLD", 0.9, lo=0.05)


def org_watermark() -> int:
    """整理水位（tok）：到线触发结算/分域/折档。"""
    return _env_int("WOVRA_ORG_WATERMARK", 100000, lo=1000)


def org_grace_rounds() -> int:
    """会话前 N 轮硬豁免维护。"""
    return _env_int("WOVRA_ORG_GRACE_ROUNDS", 3)


def org_cooldown_rounds() -> int:
    """两次维护之间的最小轮距。"""
    return _env_int("WOVRA_ORG_COOLDOWN_ROUNDS", 3)


def note_timeout() -> float:
    """一批结算的硬上限（秒）；超时按失败处理、只留痕。"""
    return _env_float("WOVRA_NOTE_TIMEOUT", 180, lo=1)


def note_batch_max() -> int:
    """一批结算最多写多少轮的产物（超了切几次调用）。"""
    return _env_int("WOVRA_NOTE_BATCH_MAX", 12, lo=1)


def fold_keep_rounds() -> int:
    """折叠时**保留最近多少轮**（更早的轮降成"只留用户输入"）。

    用户口径（2026-09-22）："折叠时机是公共上下文内容达到 40%，只保留近 50 轮数据。"
    """
    return _env_int("WOVRA_FOLD_KEEP_ROUNDS", 50, lo=5)


def org_maint_timeout() -> float:
    """整理/分域那一路的硬上限（秒）。"""
    return _env_float("WOVRA_MAINT_TIMEOUT", 900, lo=1)


def max_route_hops() -> int:
    """一个用户回合内允许的转交跳数。"""
    return _env_int("WOVRA_ROUTE_HOPS", 3)


def image_view_soft() -> int:
    """看图软线（本回合 view_image 次数）：到线把"该收敛了"写进工具结果。"""
    return _env_int("WOVRA_IMAGE_VIEWS", 6, lo=1)


def image_view_hard() -> int:
    """看图硬线：到线拒绝本次调用（不注入新图）。"""
    return _env_int("WOVRA_IMAGE_VIEWS_MAX", 12, lo=1)


def state_render_budget() -> int:
    """任务状态渲染的字符预算（每轮都进上下文的那一段）。"""
    return _env_int("WOVRA_STATE_BUDGET", 8000, lo=100)


def max_turns() -> int:
    """一个用户回合内的最大步数。"""
    return _env_int("WOVRA_MAX_TURNS", 200, lo=1)


def repeat_soft() -> int:
    """同一工具＋同样参数在一个回合内重复到几次开始提示（0 = 关）。

    只提示、不拒绝执行：重复调用有合法场景（轮询后台任务、重读文件看变化），
    硬拒会改工具语义。与看图预算不同——那条是真金白银（每次注入一张图），
    所以才有硬线。
    """
    return _env_int("WOVRA_REPEAT_SOFT", 3)


def tool_fail_limit() -> int:
    """同一工具连续失败到几次开始提示（0 = 关）。"""
    return _env_int("WOVRA_TOOL_FAIL_LIMIT", 5)


def turn_timeout() -> float:
    """单**段**运行的 wall-clock 上限（秒，0 = 关）。

    为什么给默认值而 token 预算不给：时长与模型价格无关，2 小时跑不完一段几乎
    一定是卡住了（正常长任务靠 `\\c` 续段，不是一段跑到底）；而 token 预算依赖
    模型单价（差 50 倍），给默认值会误伤便宜模型的长任务。
    """
    return _env_float("WOVRA_TURN_TIMEOUT", 7200)


def turn_token_budget() -> int:
    """单**段**累计输入 token 上限（0 = 关，默认关）。

    依赖模型单价（DeepSeek 与 Claude 差约 50 倍），故不给默认值——要拦成本就按
    自己的单价配一个。
    """
    return _env_int("WOVRA_TURN_TOKEN_BUDGET", 0)


def repeat_note(name: str, count: int) -> str:
    """同一调用重复到软线时的提示（写进工具结果，模型看得见、随轮落盘）。"""
    return (f"[重复调用] 本回合 `{name}` 用**同样的参数**已调用 {count} 次。"
            f"前几次没拿到新信息的话，再调一次通常也不会有——换参数、换工具，"
            f"或基于已有结果下结论并说明卡在哪。")


def tool_fail_note(name: str, count: int) -> str:
    """同一工具连续失败到线时的提示。"""
    return (f"[连续失败] `{name}` 本回合已连续失败 {count} 次。"
            f"同一写法再试大概率还是失败——先照错误里的提示改参数（路径、参数名），"
            f"或改用别的工具，或把卡点交给用户。")



def image_converge_note(count: int, hard: int) -> str:
    """软线提示：把"该下结论了"写进工具结果（模型看得见，且随轮落盘）。"""
    return (f"[看图预算] 本回合已看图 {count} 次（硬上限 {hard}）。"
            f"反复裁剪/放大同一张图的边际收益很低——现在应基于**已看过的**图像"
            f"下结论并标注不确定处，或改走文本路线（page_text / read_file / search_files）。")


def image_budget_refusal(count: int, hard: int) -> str:
    """硬线拒绝：本次调用不执行（不注入新图），要求就地收口。"""
    return (f"[看图预算用尽] 本回合已看图 {count} 次（上限 {hard}），"
            f"本次**未执行**、没有新图像注入。请基于已看过的图像给出结论："
            f"最有把握的答案 + 明确标注不确定的部分；确需再看图的，改用文本工具"
            f"（page_text / read_file / search_files），或把问题交回用户。")

# 会**注入图像**的工具（截图即投递，2026-09-18 合并两步）：两个都吃看图预算——
# 不约束截图就等于留了一条"绕过预算无限看图"的路（两者烧的是同一笔钱）。
_VISION_TOOLS = frozenset({"view_image", "screenshot"})

# 到硬线**拒绝执行**的那些：截图还兼着"落盘留档/给人看"的用途，到线只撤掉它的
# 投递标记（图仍在盘上、人还能看），不拒绝执行。
_VISION_REFUSED = frozenset({"view_image"})

# 工具执行失败的返回前缀：`_run_tool` 的异常分支写它，连续失败熔断也按它判
# ——两处必须一致，故提成常量（改一处就漂移）。
TOOL_ERROR_PREFIX = "工具执行出错"

# 维护调用（结算/分域）用**与工作对话完全相同的** tools 数组（缓存复议结论，
# 2026-09-11 实测）：
#   * 收窄的代价是真的——org 首跳 prompt=215,940/cached=896（命中 0.4%）、
#     split 首跳 290,142/896（0.3%）；每次维护都按全量未命中计费
#     （1 元/M 而非命中价 0.02 元/M），约 0.6 元/批。
#   * 收窄的收益**不成立**：维护调用根本不执行工具（只捕获提交参数），漂移的
#     唯一后果是"这批没产物"，而现在有带诊断重发兜底；且实测里工具已只剩
#     出口工具，模型照样调用了不存在于工具集的 check_background。
# 原来有个 `WOVRA_MAINT_NARROW_TOOLS` 开关可切回收窄，2026-09-22 随对照组一并删除
# （用户口径：只有这一个版本）。


def maint_tools(schemas: list[dict]) -> list[dict]:
    """维护调用使用的 tools 数组 = **工作对话那一份**（副本）。

    前缀缓存要求 tools 从 system 一直骑到维护指令之前；数组一差分叉即整段
    未命中，故这里不做任何收窄。返回副本：调用方改动不污染 `_schemas`。
    """
    return list(schemas)


_ACTION_WORDS = {
    "write_file": "写入文件",
    "edit_file": "修改文件",
    "replace_lines": "按行替换文件",
    "delete_file": "删除文件",
    "move_file": "移动文件",
    "restore_file": "回滚文件版本",
    "run_command": "运行命令",
    "read_file": "读取文件",
    "search_files": "搜索内容",
    "list_files": "查看目录",
    "get_current_time": "获取当前时间",
    "expand_history": "检索/展开历史",
    "run_background": "后台启动命令",
    "check_background": "查看后台输出",
    "stop_background": "停止后台任务",
    "glob_files": "按模式找文件",
    "web_fetch": "抓取网页",
    "web_search": "网页搜索",
    "web_automate": "云浏览器自动化（TinyFish）",
    "ask_user": "询问用户",
    "list_background": "列出后台任务",
}

_JSON_TYPES = {
    str: "string",
    int: "integer",
    float: "number",
    bool: "boolean",
    list: "array",
    dict: "object",
}

def _clip_quote(text: str, limit: int = 60) -> str:
    """用户原话锚点：压平换行并截断，供分块地图每轮首行展示。"""
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= limit else flat[:limit] + "…"

def _sanitize_json_strings(obj):
    """递归清洗结构里的未配对代理项（见 task.sanitize_surrogates）。"""
    if isinstance(obj, str):
        return sanitize_surrogates(obj)
    if isinstance(obj, list):
        return [_sanitize_json_strings(v) for v in obj]
    if isinstance(obj, dict):
        return {k: _sanitize_json_strings(v) for k, v in obj.items()}
    return obj

def _action_word(name: str) -> str:
    """工具名 → 进度提示的动作词（未知工具退回"调用 xxx"）。"""
    return _ACTION_WORDS.get(name, f"调用 {name}")


def _call_fingerprint(parsed: dict) -> str:
    """一次工具调用的指纹：参数 JSON **归一化**（键排序）后的短哈希。

    用哈希而不是原文——参数可能很大（`write_file` 的 content），重复计数
    与留痕都不该把它们再存一份。键排序让 `{"a":1,"b":2}` 与 `{"b":2,"a":1}`
    算同一次调用。
    """
    try:
        blob = json.dumps(parsed, sort_keys=True, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        blob = repr(parsed)
    return hashlib.sha1(blob.encode("utf-8", "replace")).hexdigest()[:12]

def _runtime_reminder(text: str) -> dict:
    """运行时专属注入通道（zcode-borrowings.md 1.1）。

    机制信息（任务状态、文件地图、运行时意志）用 <runtime-reminder>
    信封包裹后以 user-role 注入——OpenAI 协议没有独立的 reminder role，
    用"信封 + 系统提示词声明"实现身份可辨：模型分得清这是运行时
    在说话，不是用户在发言。
    """
    return {"role": "user", "content": f"<runtime-reminder>\n{text}\n</runtime-reminder>"}

def _schema_of(fn: Callable) -> dict:
    """根据函数签名自动生成 OpenAI tools 协议要求的 JSON Schema。"""
    properties = {}
    for name, param in inspect.signature(fn).parameters.items():
        annotation = param.annotation
        # Optional[X]（X | None）取 X 的类型，避免退化为 string
        args_ = getattr(annotation, "__args__", None)
        if args_ and type(None) in args_:
            non_none = [a for a in args_ if a is not type(None)]
            if len(non_none) == 1:
                annotation = non_none[0]
        json_type = _JSON_TYPES.get(annotation, "string")
        properties[name] = {"type": json_type}

    doc = inspect.getdoc(fn)
    # 描述取首段（空行分隔、折叠空白）：关键使用约束（如 run_command
    # 的超时与常驻服务警告）往往一行装不下，首段才能完整送达模型
    description = (
        " ".join(doc.split("\n\n")[0].split()) if doc else fn.__name__
    )

    return {
        "type": "function",
        "function": {
            "name": fn.__name__,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": [
                    name
                    for name, p in inspect.signature(fn).parameters.items()
                    if p.default is inspect.Parameter.empty
                ],
            },
        },
    }
