# `src/wovra/agent/assembly.py` 逐行详解

> [!IMPORTANT]
> **文档状态：现状** — 按行号逐行解释装配层（约 1168 行），含自定义函数摊开
>
> **怎么用这份文档**
>
> - **行号基准：2026-09-22 工作区版本（`assembly.py` 约 1168 行）**。该文件正被并行会话精简历史
>   注释，**行内行号会小幅漂移**——以**函数名与节号**为准（节标题行号已对齐到该版本）。
> - 结构：**行号范围 → 代码原文 → 逐行解释**。核心处给了"为什么"。
> - 标 **【摊开】** 的函数，本文档内有独立小节完整展开。
> - 读法建议：§5（`_assemble_messages_impl`）是全文核心，其余可按需查。
>
> 配套：`docs/code-reading-guide.md`（导航图）、`docs/architecture-status.md`（现状/死代码）、
> `docs/organization-split-explained.md`（机制通俗版）。

---

## 目录

| 节 | 行号 | 内容 |
|---|---|---|
| §1 | 1–23 | 文件头与 import |
| §2 | 26–46 | 两个内容估算工具 |
| §3 | 50–66 | `_assemble_messages`（常规入口） |
| §4 | 68–88 | `_assemble_full_messages`（维护/预览入口） |
| **§5** | **90–308** | **`_assemble_messages_impl`（核心）** |
| §6 | 308–356 | `_tail_messages`（两条路共用尾部） |
| §7 | 358–399 | `_tail_envelope`（信封内容） |
| §8 | 401–439 | 传话取件 |
| §9 | 441–481 | 三个判断小工具 |
| §10 | 483–535 | `_fork_baseline`（fork 基线） |
| §11 | 537–566 | 文件变更通知 |
| §12 | 568–624 | 剥路由步 + 转交说明 |
| §13 | 626–677 | 计划尾部 |
| §14 | 679–741 | `_current_round_messages`（当前轮） |
| §15 | 743–874 | 估算 / 视觉 / 附件 / 图片 |
| §16 | 876–1168 | `expand_history` 家族 |
| §17 | — | 【附录 A】自定义函数索引（摊开处） |
| §18 | — | 【附录 B】字段速查（`self.xxx` 与轮字段） |

---

# §1 文件头与 import（1–23）

```python
"""Agent 上下文装配与展开：每步装配、紧凑/折叠视图渲染、文件地图、
expand_history（检索/看窗口/看地图）、紧急折叠。
"""                                                            # 1–3
```

**这是 V3 时代的模块描述，已经过时**：V4 取消了"紧凑视图"与"文件地图"，现在这个模块只做
"共享历史装配 + 展开"。文档字符串没跟着改——读代码时别被它误导。

```python
import json                                                        # 4
import re                                                          # 5
from pathlib import Path                                           # 6
from typing import Optional                                        # 7
```

| 行 | import | 用途 |
|---|---|---|
| 4 | `json` | `_event_parts` 序列化 `tool_calls`（933）；`_expand_block` 序列化调用（1148） |
| 5 | `re` | `_history_scope` 解析 `R3-R8`（964）；`_expand_round` 匹配合并组（1058） |
| 6 | `Path` | `_with_file_change_notice` 传给 `observed.notice_text`（554） |
| 7 | `Optional` | 类型注解 |

```python
from .. import blocks as blocks_module                              # 8
from .. import lifecycle as lifecycle_module                        # 9  ← 死 import
from .. import routing as routing_module                            # 10
from .. import tokens as tokens                                     # 11
from .. import truncate as truncate                                 # 12
from .. import views as views_module                                # 13
from .. import attachments as attachments_module                    # 14
from .. import observed as observed_module                          # 15
from . import note as note_module                                   # 16
from ..task import _MODEL_SIDE_SECTIONS                             # 17
from ..tools import eyes as eyes_module                             # 18
from ..tools import safety as tools_module                           # 19
from .support import (                                              # 20
    state_render_budget,                                            # 21
    _runtime_reminder,                                              # 22
)                                                                  # 23
```

| 行 | 模块 | 在本文件里干什么 |
|---|---|---|
| 8 | `blocks` | `segment_round_by_file`——块切分（163/167/955/1123） |
| **9** | `lifecycle` | **只为 `ledger`（161）——死 import**（见 §5.3） |
| 10 | `routing` | `identity_card`（260/381）、`responsibility_lines`（263/384） |
| 11 | `tokens` | `_estimate_messages` 估算正文（750/752） |
| 12 | `truncate` | 紧急折叠的事件索引行（736） |
| 13 | `views` | `MAIN_AGENT_ID`、`executor_index_lines`、`latest_domains` |
| 14 | `attachments` | 附件解析（786–788） |
| 15 | `observed` | 文件变更通知（553） |
| 16 | `note` | 段落档渲染（200/534） |
| 17 | `_MODEL_SIDE_SECTIONS` | 账本渲染的节白名单（121） |
| 18 | `eyes` | 图片 token 折算、图片注入（37/840/847） |
| 19 | `safety` | `workspace_root`（554） |
| 20–23 | `support` | `state_render_budget`（121）、`_runtime_reminder`（329/346/568） |

**注意 9 行**：`lifecycle_module` 在本文件里**只被 161 行的死代码用**（见 §5.3），删死代码时它一起删。

---

# §2 两个内容估算工具（26–46）

## 2.1 `_content_tokens`（26–41）

```python
def _content_tokens(content) -> int:                                # 26
    """按形态估一条消息内容的 token：文本走分词器，图片按固定口径折算。

    2026-09-13（眼睛）：content 可能是 parts 列表（图片注入）。图片若走
    文本口径，base64 长度会算出天文数字 → 水位误判 → 触发紧急折叠把
    正常历史折掉。故图片一律记 `eyes.TOKENS_PER_IMAGE`。
    """                                                            # 27–32
    if isinstance(content, list):                                   # 33
        total = 0                                                  # 34
        for part in content:                                        # 35
            if isinstance(part, dict) and part.get("type") == "image_url":  # 36
                total += eyes_module.TOKENS_PER_IMAGE                # 37
            else:                                                  # 38
                total += tokens.estimate(eyes_module.part_text(part))  # 39
        return total                                               # 40
    return tokens.estimate(str(content or ""))                       # 41
```

| 行 | 做什么 | 为什么 |
|---|---|---|
| 33 | 判 content 是不是 parts 列表 | 图片注入后 content 是 `[text, image_url, …]` |
| 36–37 | 图片 → 固定 `TOKENS_PER_IMAGE` | **不能按 base64 长度算**（百万字符 → 天文数字 → 水位误判 → 紧急折叠折掉正常历史） |
| 39 | 其他 part → `part_text` 后估 token | 图片 part 的 `part_text` 是它的文字说明 |
| 41 | 纯文本 → 直接估 | 常态路径 |

**这个函数是水位判定的最底层**：`_estimate_messages`（746）用它，`_assemble_messages`（62）又用
`_estimate_messages` 记 `last_context_estimate`——所以它的估算口径直接决定水位触发。

## 2.2 `_content_chars`（44–46）

```python
def _content_chars(content) -> int:                                 # 44
    """内容的字符数（图片按其文字说明计——不是 base64 长度）。"""        # 45
    return len(eyes_module.content_to_text(content))                 # 46
```

**只用于紧急折叠的廉价预检**（724）：先按"1 字 ≈ 1 tok"粗判是否超窗，避免对每条消息都跑分词器。
**图片同样按文字说明计**（不是 base64），否则几张图就会误判超窗（721–723 注释）。

---

# §3 `_assemble_messages`（50–66）——常规入口

```python
class _AssemblyMixin:                                              # 50
    def _assemble_messages(self, *, deliver: bool = True,            # 51
                           full_material: bool = False) -> list[dict]:  # 52
        """装配本轮请求的上下文，并记录体量估算（终端展示与窗口保底同口径）。

        `deliver=False`：**不取件**（不投递、不清空收件箱）——维护快照与诊断
        端点走这条路。收件箱是"送达即清"的破坏性动作，只有真正发给某个 agent
        的那一次装配才该做（见 `_take_thread_lines`）。
        `full_material=True`：不做主 agent 的路由裁剪（维护/预览要全量材料）。
        """                                                        # 53–59
        msgs = self._assemble_messages_impl(deliver=deliver,          # 60
                                            full_material=full_material)  # 61
        self.last_context_estimate = self._estimate_messages(msgs)     # 62
        # 3a：per-agent 上下文账（每个 agent 自己的体量与窗口占比）——记的是
        # **本轮真实生效的那个视图**（开关关掉时 = 主 agent）。
        self._touch_view_context(self._active_view(), self.last_context_estimate)  # 65
        return msgs                                                 # 66
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 51–52 | 两个开关 | `deliver`：取不取件；`full_material`：裁不裁 Main 的路由 |
| 60–61 | 调 impl 拿消息 | **唯一的装配调用点** |
| **62** | 记 `last_context_estimate` | **水位触发的唯一口径**（真实装配体量） |
| 65 | 记 per-agent 观测 | 界面数字（`ctx_cur`/`ctx_peak`）；**不动 62 那个数** |
| 66 | 返回 | |

**这是唯一记观测的地方**——`_assemble_full_messages`（§4）**故意绕过它**，所以维护输入口径不会
污染水位判定（见 §4 的"为什么不更新"）。

---

# §4 `_assemble_full_messages`（68–88）——维护/预览入口

```python
    def _assemble_full_messages(self) -> list[dict]:                  # 68
        """**全量材料装配**（不看 active_view）：维护管线专用（2026-09-12）。
        …
        不更新 `last_context_estimate`：水位触发判定继续用"本轮真实装配体量"，
        维护输入口径不参与水位判定（两个口径不可混用，见 worklog §44.3-6）。
        """                                                        # 69–84
        return self._assemble_messages(deliver=False, full_material=True)  # 88
```

| 行 | 为什么这么写 |
|---|---|
| 88 | `deliver=False`：维护调用**不是"某人的回合"**，不许取件（取件是破坏性的——`inbox` 送达即清，在维护提示词里清掉等于把传话丢了） |
| 88 | `full_material=True`：维护/分域要**全量材料**，裁过的输入会让它们看不到料（§44 的老病） |
| 88 | **绕过** `_assemble_messages` → 不记 `last_context_estimate`、不记 per-agent 观测 |

**口径对比**（这是最容易混的一处）：

| 调用方 | 走哪 | `last_context_estimate` | 用途 |
|---|---|---|---|
| 常规装配 | `_assemble_messages` | **更新**（真实装配） | 水位触发 |
| 维护/预览 | `_assemble_full_messages` | **不更新**（全量材料） | 整理/分域输入 |

**注意 71–76 行的 docstring 有重复句子**（"曾经用 `_assemble_messages()` 当维护输入…实测" 连写两遍），
是编辑时重复粘贴的痕迹，不影响代码。

---

# §5 `_assemble_messages_impl`（90–306）——核心

## 5.1 签名与 docstring（90–103）

```python
    def _assemble_messages_impl(self, *, force_full: bool = False,   # 90
                                deliver: bool = True,               # 91
                                full_material: bool = False) -> list[dict]:  # 92
        """按变化频率排序装配上下文（缓存友好布局）。

        [1] system 人设（静态）
        [2] 历史轮次视图（少变：闭合时成形，之后不可变）
        [3] Task State + 降档轮次的一行索引 + 文件地图（每轮变——放尾部）
        [4] 当前 Round 事件（追加式全量，轮内赦免）

        `force_full=True` 时跳过视图分化分支（见 `_assemble_full_messages`）。
        `full_material=True` 时**不做主 agent 的路由裁剪**（维护/预览要全量材料）。
        `deliver=False` 时不取件（见 `_assemble_messages`）。
        """                                                        # 93–103
```

**docstring 已过时两处**：
- `[3]` 里的"降档轮次的一行索引 + 文件地图"——V4 不注入文件地图了（368–370 是空 `file_map`）；
- `force_full=True 时跳过视图分化分支`——那个分支已随对照组删除（62f5c91），**`force_full` 现在没有调用点**（死参数，见 §5.2）。

## 5.2 准备（104–109）

```python
        past = [r for r in self.rounds if r is not self.current_round]   # 104
        # **取消重组**：所有 agent 看同一份共享历史（段落档 ＋ 近期原文），不按域重切
        # （"树与上下文不一致"整类问题从源头消失）。对照组（`WOVRA_V4=0` / 按域视图装配）
        # 2026-09-22 用户拍板删除。
        view_name = self._active_view()                                  # 107
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 104 | `past` = 除当前轮外的所有轮 | 用 `is not` 比**对象身份**，不是 `!=`（dict 逐字段比） |
| 109 | `view_name` = 本轮归谁 | 缺省 Main（【摊开】§17.1） |

## 5.3 账本渲染（111–122）

```python
        state_render = ""                                          # 110
        if self.task is not None:                                   # 111
            state_render = self.task.get_state().render(             # 118
                state_render_budget(), sections=_MODEL_SIDE_SECTIONS  # 119
            )                                                      # 120
```

| 行 | 做什么 | 为什么 |
|---|---|---|
| 112 | 先置空 | `task is None`（无任务模式）时后面不占位 |
| 120 | `TaskState.render` | 【摊开】§17.2 |
| 121a | `state_render_budget()` | 字符预算 **8,000**（`WOVRA_STATE_BUDGET`） |
| 121b | `sections=_MODEL_SIDE_SECTIONS` | **只渲染 6 节**（排除 `completed`） |

**位置是关键：它在 fork 分支（130）之前 → 两条路都经过它**（"两条路都要"）。放在后面，fork 路的子
agent 就拿不到账本（132–137 记的那类事故）。

## 5.4 fork 路（124–144）

```python
        # ---- fork：激活过的子 agent 看**自己那份**上下文（V4 §3.8）----
        # 未激活的 agent 不在装配路径上（它没在干活）；激活过（`forked_at > 0`）的：
        #   * **自己干的轮** → 全量原文（自己那几轮是它的工作集）；
        #   * **别人干的轮** → 只进**那一段话**（轮简述 ＋ 用户原话逐字）——"内容可丢，
        #     存在性不可丢"；没有产物的轮按原文进（fail-safe，宁可多花 token）。
        # 从 fork 那一刻起只追加，所以它的前缀是稳定的（fold 只动公共那条线）。
        fork_base = self._fork_baseline(view_name, past)           # 128
        if fork_base is not None:                                  # 129
            # **尾部那一套两条路共用**（2026-09-22 用户："不是有 todo 吗？咋不用呢？"）：
            # 原先这条支路**直接 return**，于是 fork 过的 agent 拿不到：`[todo]` 与账本、
            # 身份卡/职责表/执行者索引、传话取件、**§3.7 文件变更通知**、
            # **用户粘贴的附件与刚看到的图**。它手上只有"自己的轮 ＋ 别人的段落"，
            # 计划与拍板无处可查 → 只能每步在思考里重推（实测 R7：41 步、
            # 思考 213,551 字符、27.5 分钟）。这里补上同一套尾部（顺序与共享路径逐字一致）。
            msgs = list(fork_base)                                # 136
            cur_msgs, handoff = self._current_round_for(view_name) # 137
            msgs.extend(self._tail_messages(                      # 138
                view_name, cur_msgs, handoff, state_render=state_render,  # 139
                deliver=deliver,                                   # 140
            ))                                                     # 141
            return msgs                                            # 142
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 130 | 拿 fork 基线 | 非 Main 且 `forked_at > 0` 才非 None（【摊开】§17.3） |
| 138 | 基线拷一份 | 不改 `fork_base` 本身 |
| 139 | 当前轮 + 转交说明 | 接手方看不到 `route_to` 回执（【摊开】§17.8） |
| 140–143 | 拼尾部 | **和 managed 路同一个 `_tail_messages`**（§6） |
| 144 | 直接 return | 不走下面的 managed 路 |

**这里的关键设计**：fork 路**没有自己的尾部组装代码**——它调 §6 那个共用的尾部。132–137 的注释就是
记"此前直接 return，子 agent 什么都没有"的事故。

## 5.5 managed 路起头（146–177）

```python
        # ---- managed：未整理全量，已整理紧凑视图 --------------------
        # 前缀纪律（2026-09-07 用户拍板）：**只有整理生效才破坏前缀**。
        # 未整理轮次原文全量在上下文里；已整理轮次渲染为紧凑视图——
        # 视图替换只发生在 promotion（新轮开启）那一刻，除此之外装配
        # 严格追加。V2 三档滑窗废除：它每轮在装配中部改写历史，
        # 实测把命中率从 83.7% 砸到 49.9%（R7→R8）。
        msgs: list[dict] = []                                      # 150
        if self.system_prompt:                                      # 151
            msgs.append({"role": "system", "content": self.system_prompt})  # 152

        view_msgs: list[dict] = []                                  # 154
        organized_rounds: list[dict] = []                           # 155
        # 折叠判定（2026-09-10 用户拍板）：视图只保留最近 3 批整理
        # （org_generation 最大的 3 代）；更早的轮按文件当前状态折叠——
        # ledger 现场重算（含当前轮），零 LLM、状态不过期
        ledger = lifecycle_module.FileLedger()                       # 159
        for rr in past:                                            # 160
            ledger.update(rr, blocks=blocks_module.segment_round_by_file(rr))  # 161
        if self.current_round is not None:                           # 162
            ledger.update(                                          # 163
                self.current_round,                                 # 164
                blocks=blocks_module.segment_round_by_file(self.current_round),  # 165
            )                                                      # 166
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 152–154 | system 人设放最前 | 静态 → 缓存前缀头部 |
| 156–157 | 两个收集列表 | `view_msgs` 历史；`organized_rounds` 只用于旧口径（现在没人读） |
| **158–160** | **注释已过时** | 说"只保留最近 3 批整理"，实际折叠口径已是"40% 水位 + 近 50 轮"（§17.6） |
| **161–168** | **死代码** | `ledger` 算了 3 处，**后面再没读过**；`lifecycle_module`（9 行）只为它存在 |

**161–168 的 `ledger` 为什么是死的**：它是旧链路"紧凑视图"的配套——紧凑视图要按文件当前状态渲染才
需要它；V4 走段落档（note），不需要。删它时连同 9 行的 import 一起删。

**`organized_rounds`（157）** 也是残留：它在 198 行被 append，但之后没人读（旧口径的"整理过的轮"）。

## 5.6 历史循环（178–229）

```python
        for r in past:                                             # 176
            # **还在跑的那一轮不进任何视图的历史**（2026-09-22 用户："为什么 A 在跑，main
            # 对应的上下文也在涨？其只需要等 A 整理好之后增加一次就可以吧"）：开放轮是
            # "在飞"的工作，只该出现在**它自己那一轮的装配**里（经 `_current_round_messages()`）。
            # 判据只认 `end_state == "open"`（老数据缺这个字段的轮照旧当历史，不误伤）。
            if str(r.get("end_state") or "") == "open":             # 186
                continue                                           # 187
            evs = r.get("events") or []                            # 188
            if (not full_material                                # 189
                    and str(r.get("note_state") or "") == "done"):  # 190
                # 段落档（V4 §3.2/§6.3）：**段落一写出来就按它渲染**（一级形态）
                # …装配只读标志、不现场重算——于是 note 迟到或折叠线不动都不会在轮次中部改历史字节。
                # **维护/预览不受影响**（`full_material=True`）：那里一律走原文。
                organized_rounds.append(r)                       # 196
                # 一级＝用户原话 ＋ 一段话；二级（`folded == "users"`）＝只留用户输入
                view_msgs.extend(note_module.folded_messages(r))  # 198
                prev_was_compact = True                          # 199
                prev_compact_tail = (                            # 200
                    evs[-1]["message"]                           # 201
                    if evs and evs[-1]["message"].get("role") == "assistant"  # 202
                    and evs[-1]["message"].get("tool_calls")      # 203
                    else None                                     # 204
                )                                                 # 205
            else:                                                 # 206
                # 没写成段落（note 未落）的轮：原文全量——**分辨率损失只允许来自整理
                # （段话），不来自装配**。（旧链路那支"已整理＝紧凑视图/降档"随对照组
                # 删除，2026-09-22：那套读的是 org 产物的 block_summaries/refined_index。）
                # 协议补缝（2026-09-12 实测 400）：里程碑检查点把轮闭在
                # "tool_call 已发出、结果落进下一轮"的中间态。前一轮若已
                # 整理成紧凑视图（tool_calls 不在流里）而本轮原样回放且以
                # tool 消息开头，严格端点（DeepSeek）直接 400——补上前一轮
                # 的收尾 tool_call 原文恢复配对；取不到时丢弃开头的孤儿
                # tool 消息（协议优先，原文仍在 Full 存档可 expand 取回）。
                if (prev_was_compact and evs                       # 218
                        and evs[0]["message"].get("role") == "tool"):  # 219
                    if prev_compact_tail is not None:              # 220
                        view_msgs.append(prev_compact_tail)        # 221
                    else:                                         # 222
                        while evs and evs[0]["message"].get("role") == "tool":  # 223
                            evs = evs[1:]                         # 224
                view_msgs.extend(e["message"] for e in evs)          # 225
                prev_was_compact = False                              # 226
                prev_compact_tail = None                              # 227
```

**三个判据，按优先级**：

| 行 | 判据 | 结果 | 为什么 |
|---|---|---|---|
| 188–189 | `end_state == "open"` | **跳过** | 开放轮是"在飞"的工作，只该出现在它自己那一轮的装配里（179–187 注释） |
| 191–207 | `note_state == "done"` 且 `not full_material` | **段落档** | 一级＝用户原话 + 一段话；二级（`folded=="users"`）只留用户输入 |
| 208–229 | 其余 | **原文全量** | 没写成段落 → fail-safe，分辨率损失只来自整理不来自装配 |

**补缝（220–229）**：里程碑检查点把轮闭在"`tool_call` 已发出、结果落下一轮"的中间态。前一轮若已折成
段落（`tool_calls` 不在流里），本轮以 `tool` 开头 → 严格端点 400。补上前一轮的收尾 `tool_call`（223）；
取不到就丢掉开头的孤儿 `tool`（225–226）。

**`prev_was_compact`/`prev_compact_tail`（170–171）**：跨轮传的两个状态变量，只在历史循环里用——**它
们不是 `self` 字段，是局部变量**（读代码时容易找不到定义）。

**`full_material=True` 时全走原文**（191）：维护/预览要全量材料。

## 5.7 尾部信封组装（231–291）

```python
        block = []                                                  # 229
        if state_render:                                            # 230
            block.append(state_render)                               # 231
        todo_lines = self._todo_tail_lines(view_name)                 # 232
        if todo_lines:                                              # 233
            block = todo_lines + block                              # 234
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 231 | 新建 `block` | 信封的行列表（不是消息） |
| 232–233 | 账本放**第一个** | 但后面全是"前插"，所以它最终在**最后** |
| 234–236 | todo 前插到账本前 | 计划按 agent 分（【摊开】§17.5） |

```python
        # **身份卡 ＋ 全局职责表 ＋ 执行者索引**（2026-09-18 修，V4 断线）。
        # 这三样原先只由 `_assemble_view_messages`（按域视图那条路）注入，而 V4
        # **取消了重组**、装配根本不走那条路——于是分域落地后，主 agent 手里
        # 既没有"你只做路由、不干活"的身份卡，也没有可查的职责表，**它只能自己干**
        # （实测会话 20260918-165925-fe2e72：R5 分域已生效、A/B 都在注册表里，
        # 用户只回了「A」一个字母，主 agent 自己跑了 9 步去改 B 名下的
        # `docs/worklog-20260911.md` 并提交，`route_to` 一次没调）。
        # 三者与视图路径**同源**（同一个 `identity_card` / `responsibility_lines`
        # / `executor_index_lines`），只是挂到这里；放**尾部信封**——它们是随文件
        # 认领与归属落地而变的状态，动它们只作废信封，不连累历史与当前轮。
        # **只在"分域落过地"时注入**（2026-09-21 修，用户问"现在没有分域，哪来的
        # 职责和分别？"）：这三样都是**多 agent 才有意义**的东西——没有别的 agent，
        # 职责表只有 Main 一条、执行者索引也只有 Main 自己、身份卡那套"只做路由不干活"
        # 的纪律更是无的放矢。原先只要分域过就注入，于是**未分域的会话每轮都收到**
        # "[全局职责表][执行者索引]"和路由纪律，模型被迫回"收到执行者索引——本会话就是 Main"
        # （实测会话 20260921-153950-afe98d 续跑时反复出现）。
        # 判据 = **有子 agent 条目 或 有域树**（见 `_split_happened`）。
        if self.task is not None and self._split_happened():          # 257
            identity = routing_module.identity_card(view_name, self.task.registry)  # 258
            if identity:                                            # 259
                block = list(identity) + block                      # 260
            resp = routing_module.responsibility_lines(self.task.registry)  # 261
            if resp:                                                # 262
                block = ([                                         # 263
                    "[全局职责表]（跨 agent 唯一公共信息；路由与转交都以此为依据）"  # 264
                ] + resp + block)                                   # 265
                index = views_module.executor_index_lines(self.rounds)  # 266
                if index:                                           # 267
                    block = ([                                      # 268
                        "[执行者索引]（事实态：谁实际碰过哪些文件 → 哪几轮；"  # 269
                        "与上面的职责表对不上时，以这张为准）"            # 270
                    ] + index + block)                              # 271
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 259 | 判据 `_split_happened()` | 有子 agent 条目 **或** 有域树（【摊开】§17.7） |
| 260–262 | 身份卡**前插**（最前） | 主 agent 的"只做路由不干活"纪律（【摊开】§17.4） |
| 263–267 | 全局职责表前插 | 跨 agent 唯一公共信息（【摊开】§17.5） |
| 268–273 | 执行者索引前插 | **事实态**：谁实际碰过（【摊开】§17.6） |

**注意 `index` 的取法是 `self.rounds`**（268），不是 `past`——它要覆盖全部轮（含当前轮）。

```python
            # **路由依据**（2026-09-21 修，V4 断线第三处）：主 agent 的
            # `[上一轮落点]`（事实）＋`[路由建议]`（规则起点）此前只在视图路径
            # 注入（`_assemble_view_messages`），而 V4 取消了那条路——于是
            # `_route_view` 每轮白算一个 `route_hint`，主 agent **永远看不到它**。
            # 与视图路径同口径：**只有主 agent 起手时给**。
            if str(view_name or "") == views_module.MAIN_AGENT_ID:   # 279
                block = self._route_hint_lines() + block             # 280
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 281 | 只有 Main 才给 | 子 agent 已在干活，路由不是它的动作 |
| 282 | 路由依据前插（最前） | 【摊开】§17.8 |

```python
        # **传话**（收件箱投递，送达即清）：`notify`/`join_with` 把消息写进目标
        # 的 `inbox`，此前只有视图路径取件——V4 下没人取，消息**永不送达、
        # 且收件箱无界增长**（2026-09-21 修）。同视图路径口径：只取发给本视图的。
        if deliver:                                                # 286
            thread_lines = self._thread_lines(view_name)              # 287
            if thread_lines:                                       # 288
                block = thread_lines + block                        # 289
```

**传话最终在信封最前**（291 是最后一个前插）。`deliver=False` 时**不取件**（§8）——维护/诊断不是"某人的回合"。

## 5.8 拼接尾部并返回（293–307）

```python
        msgs.extend(view_msgs)                                     # 291
        cur_msgs, handoff_here = self._current_round_for(view_name)  # 292
        # 补缝先算（判据是 cur_msgs[0] 是不是 tool 结果），通知后插——通知是
        # user 消息，先插会把 tool 结果挤到它后面，撞 tool 悬空（严格端点 400）。
        if (prev_was_compact and cur_msgs                          # 295
                and cur_msgs[0].get("role") == "tool"):            # 296
            if prev_compact_tail is not None:                       # 297
                msgs.append(prev_compact_tail)                      # 298
            else:                                                  # 299
                while cur_msgs and cur_msgs[0].get("role") == "tool":  # 300
                    cur_msgs = cur_msgs[1:]                        # 301
        msgs.extend(self._tail_messages(                            # 302
            view_name, cur_msgs, handoff_here, block=block,          # 303
            state_render=state_render, deliver=deliver,               # 304
        ))                                                         # 305
        return msgs                                                # 306
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 293 | 历史（段落/原文）进 `msgs` | 顺序：system → 历史 → 当前轮 → 尾部 |
| 294 | 当前轮 + 转交说明 | 【摊开】§17.8 |
| 297–303 | **当前轮的补缝** | 和历史尾的补缝（220–229）同一形态，只是这次在当前轮 |
| 304–306 | 尾部（`_tail_messages`） | **注意 305 传了 `block`，306 又传 `state_render`**（冗余，见下） |
| 308 | 返回 | |

**305 传 `block` 后，306 的 `state_render` 被忽略**：`_tail_messages`（332）是 `if block is None:` 才调
`_tail_envelope`——传了 `block` 就永远不会调它，所以 `state_render` 实参没用（账本已在 232–233 进 block 了）。
无害，但冗余。

**补缝为什么要算两次**（220–229 与 297–303）：折过的轮可能是**最后一个历史轮**，也可能是**当前轮的前一轮**。

---

# §6 `_tail_messages`（308–356）——两条路共用的尾部

```python
    def _tail_messages(self, view_name: str, cur_msgs: list[dict],   # 308
                       handoff, *, block: list[str] | None = None,  # 309
                       state_render: str = "",                   # 310
                       deliver: bool = True,                      # 311
                       organized_rounds: list[dict] | None = None) -> list[dict]:  # 312
        """**两条装配路共用的尾部**（2026-09-22）：文件变更通知 → 当前轮 → 接手说明 →
        运行时信封（todo/账本 ＋ 身份卡/职责表/执行者索引 ＋ 路由依据 ＋ 传话）→ 附件 → 图片。

        为什么必须共用：fork 那条路（激活过的子 agent，凡干过活的都走它）原先**直接 return**，
        上面这几样一个都没有——子 agent 看不到 todo/账本，计划与拍板无处可查，只能每步在
        思考里重推；附件与图也送不到它手里。这里收成一处，两条路同源，顺序与旧的 managed
        尾部逐字一致（前缀缓存布局不动：信封仍在绝对尾部）。
        """                                                        # 315–322
        out: list[dict] = []                                       # 321
        for m in self._with_file_change_notice(list(cur_msgs)):      # 322
            out.append(m)                                          # 323
        if handoff is not None:                                     # 324
            # 接手说明放当前轮尾部（同视图路径）：告诉它"这活现在在你手上、
            # 用户原话就是上一条、直接动手干完"。
            out.append(_runtime_reminder(                            # 327
                "\n".join(self._handoff_lines(view_name, handoff))   # 328
            ))                                                     # 329
        if block is None:                                           # 330
            block = self._tail_envelope(view_name, state_render=state_render,  # 331
                                        organized_rounds=organized_rounds or [],  # 332
                                        deliver=deliver)             # 333
        if block:                                                  # 334
            # 信封绝对尾部（2026-09-08 用户拍板，D 组实证）：todo/TaskState/
            # 文件地图是高频变化状态，放在当前轮事件之前时每次变化都作废其
            # 后全部前缀——D 段1 26 次 todo 变化把命中率砸到 77.5%（段2/3
            # 零变化 99.2-99.5%）。放尾部后状态变化只作废信封本身（~1-2K）。
            # 运行时专属通道（zcode-borrowings.md 1.1）：机制信息用
            # <runtime-reminder> 信封注入，与用户发言语义分离。
            out.append(_runtime_reminder("\n\n".join(block)))        # 344
        attach = self._attachment_message()                         # 345
        if attach is not None:                                      # 346
            # 用户粘贴的附件（内容已展开）摆在图片之前：两者都在绝对尾部，
            # 但附件是"用户说的话"，图片是"上一眼看到的东西"。
            out.append(attach)                                     # 349
        eye = self._eye_image_message()                             # 350
        if eye is not None:                                        # 351
            # 图片放在**绝对尾部**（在运行时信封之后）：信封每轮变，图片
            # 天然只能在尾部；且它必须在最后一条 user 消息里，模型才把
            # 它当"刚看到的东西"。不放前面 = 不破坏任何已缓存前缀。
            out.append(eye)                                         # 355
        return out                                                 # 356
```

**尾部顺序（从前往后）**：

```
① 文件变更通知（324，插在当前轮首）
② 当前轮消息
③ 接手说明（326–331）
④ 运行时信封（336–346）—— todo → 路由依据 → 执行者索引 → 职责表 → 身份卡 → 账本
⑤ 附件（347–351）
⑥ 图片（352–357）
```

| 行 | 做什么 | 为什么 |
|---|---|---|
| 324 | 文件变更通知 | 轮首插一条 `<runtime-reminder>[文件变更]`（【摊开】§17.9） |
| 326–331 | 接手说明 | 只在回合内转交时给 |
| 332–335 | block 缺省才算信封 | managed 路已算好传进来，不重复算 |
| 336–346 | 信封包 `<runtime-reminder>` | 机制信息与用户发言语义分离（【摊开】§17.10） |
| 347–351 | 附件 | 内容已展开，历史轮只留路径引用 |
| 352–357 | 图片 | **绝对尾部**：它必须在最后一条 user 消息里 |

**为什么信封在绝对尾部**（337–342 注释）：todo/TaskState 是高频变化状态；放在当前轮事件之前时，每次变化都作废其后全部前缀（D 段1 实测命中率砸到 77.5%）。放尾部后状态变化只作废信封本身（~1-2K）。

**为什么图片在最最后**（354–356 注释）：图片必须在**最后一条 user 消息**里，模型才把它当"刚看到的东西"；且它每轮天然只能变，放最尾不破坏任何已缓存前缀。

---

# §7 `_tail_envelope`（358–399）——信封内容

```python
    def _tail_envelope(self, view_name: str, *, state_render: str = "",  # 358
                       organized_rounds: list[dict] | None = None,   # 359
                       deliver: bool = True) -> list[str]:           # 360
        """运行时信封的内容（顺序即注入顺序）：传话 → 路由依据 → 执行者索引 → 职责表 →
        身份卡 → todo 尾巴 → 账本 → 历史涉及文件（旧链路）。"""               # 363–364
        block: list[str] = []                                      # 363
        if state_render:                                            # 364
            block.append(state_render)                              # 365
        # V4：不注入文件地图——它要回答的"有哪些文件、碰过几次"已由"段落 ＋ 检索窗口
        # ＋ 尾部职责表（按域列文件）"覆盖，而它随文件变动会作废信封（180~1,000 tok/次）。
        file_map: list[str] = []                                    # 368
        if file_map:                                               # 369
            block.append(                                           # 370
                "[历史涉及文件]（这些轮次的原文已整理收纳，修改前先 read_file "
                "获取现状，通读时用大 num_lines 一次读完）"              # 372
            )                                                      # 373
            block += file_map                                       # 374
        todo_lines = self._todo_tail_lines(view_name)                 # 375
        if todo_lines:                                             # 376
            block = todo_lines + block                              # 377
        if self.task is not None and self._split_happened():          # 378
            identity = routing_module.identity_card(view_name, self.task.registry)  # 379
            if identity:                                            # 380
                block = list(identity) + block                      # 381
            resp = routing_module.responsibility_lines(self.task.registry)  # 382
            if resp:                                                # 383
                block = ([                                         # 384
                    "[全局职责表]（跨 agent 唯一公共信息；路由与转交都以此为依据）"  # 385
                ] + resp + block)                                   # 386
                index = views_module.executor_index_lines(self.rounds)  # 387
                if index:                                           # 388
                    block = ([                                      # 389
                        "[执行者索引]（事实态：谁实际碰过哪些文件 → 哪几轮；"  # 390
                        "与上面的职责表对不上时，以这张为准）"            # 391
                    ] + index + block)                              # 392
            if str(view_name or "") == views_module.MAIN_AGENT_ID:   # 393
                block = self._route_hint_lines() + block             # 394
        if deliver:                                                # 395
            thread_lines = self._thread_lines(view_name)              # 396
            if thread_lines:                                       # 397
                block = thread_lines + block                        # 398
        return block                                               # 399
```

**这段和 231–291 是同一段逻辑的两份**：

| | 231–291（impl 内联） | 356–401（`_tail_envelope`） |
|---|---|---|
| 谁用 | managed 路（304 传 `block`） | fork 路（332 走这里） |
| 顺序 | 一样 | 一样 |

**为什么有两份而不是共用一份**：managed 路的 `block` 在 231–291 里已经组装好（它还要处理"当前轮补缝"等），
fork 路的 `block` 是空的 → 走 `_tail_envelope`。两份**逐字一致**（这是"顺序与旧的 managed 尾部逐字一致"的意思）。

**370–376 的 `file_map` 恒空**：V4 不注入文件地图（368–369 注释）。这是"死分支"——`if file_map` 永远为假。
保留它是为了将来可能要恢复（或者只是忘了删）。

**389 用 `self.rounds` 而不是 `past`**：执行者索引要覆盖全部轮。

---

# §8 传话取件（401–439）

## 8.1 `_thread_lines`（399–418）

```python
    def _thread_lines(self, view_name: str, *, deliver: bool = True) -> list[str]:  # 401
        """本轮的传话行（**轮内冻结**，见 `_take_thread_lines`）。

        收件箱是"送达即清"的：只在**本轮第一次装配**取件，之后每步复用同一份
        文本——否则第 1 步有、第 2 步没有，轮次中部改了装配字节（AGENTS.md §2）。
        维护快照与诊断（`deliver=False`）**不取件、也不写缓存**。
        """                                                        # 404–410
        if not deliver:                                            # 409
            return []                                              # 410
        seq = int((self.current_round or {}).get("seq") or 0)        # 411
        key = (seq, str(view_name or ""))                          # 412
        cache = getattr(self, "_thread_cache", None)                  # 413
        if cache is not None and cache[0] == key:                   # 414
            return list(cache[1])                                   # 415
        lines = self._take_thread_lines(view_name)                   # 416
        self._thread_cache = (key, list(lines))                     # 417
        return lines                                               # 418
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 411–412 | `deliver=False` 直接空 | 维护/诊断**不取件、不写缓存**（它们不是某人的回合） |
| 413–414 | 缓存键 = `(轮号, 视图名)` | **换轮或换视图就失效** |
| 415–417 | 命中缓存就复用 | **轮内冻结**：同一轮每步同一份文本 |
| 418–419 | 未命中才取件并写缓存 | 取件是破坏性的（送达即清） |

**这就是"轮内冻结"的实现**：`_thread_cache` **不在 `__init__` 里定义**（用 `getattr` 兜底），
因为装配是 mixin、字段归 core（见附录 B）。

## 8.2 `_take_thread_lines`（418–439）

```python
    def _take_thread_lines(self, view_name: str) -> list[str]:       # 420
        """取走并返回**发给本视图的传话**（收件箱投递，送达即清）。

        用户口径（2026-09-12）：传话就像聊天软件——接手方只看到"谁交来的 +
        内容"，看不到对方的历史。故这里只投递收件箱里发给我的条目。
        """                                                        # 423–428
        if self.task is None:                                       # 427
            return []                                              # 428
        entry = self._registry_entry_for(view_name)                  # 429
        if entry is None:                                          # 430
            return []                                              # 431
        pending = [it for it in (entry.get("inbox") or []) if isinstance(it, dict)]  # 432
        if not pending:                                            # 433
            return []                                              # 434
        entry["inbox"] = []                                        # 435
        out = ["[传话]（别人交给你的消息，只看到内容、看不到对方的历史）"]  # 436
        for item in pending[-8:]:                                   # 437
            out.append(f"- 来自 {item.get('from') or '?'}：{item.get('message') or ''}")  # 438
        return out                                                 # 439
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 431 | 按视图名找注册表条目 | 【摊开】§17.7（两种形态都认） |
| 437 | **取走即清空** | 送达即清（破坏性） |
| 439 | 只取最近 8 条 | 防止收件箱无界 |

**注意 437 是破坏性的**：所以只有**真正发给某个 agent 的那一次装配**才能调它（`deliver=True`）。
`_assemble_full_messages`（维护）传 `deliver=False`，就是为了不把传话从该收到的人手里拿走。

---

# §9 三个判断小工具（441–481）

## 9.1 `_current_round_for`（439–454）

```python
    def _current_round_for(self, view_name: str) -> tuple[list[dict], Optional[dict]]:  # 441
        """当前轮消息 ＋（接手方）剥掉"路由器那一步"并给出转交说明。

        **接手方不能看到 `route_to` 的回执**（2026-09-18 修，V4 断线第二处）：
        那条回执是写给**转出方**的，接手方读到它就会当场停手——实测 R5
        主 agent 转给 A 之后，A 只写了句"已转给 A 接手"就收尾，**没人干活**。
        """                                                        # 444–451
        cur = self._current_round_messages()                         # 451
        if str(view_name or "") != views_module.MAIN_AGENT_ID:        # 452
            return self._strip_router_steps(cur)                      # 453
        return cur, None                                            # 454
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 453 | 拿当前轮消息（含紧急折叠，§14） | |
| 454–455 | **子 agent 才剥路由步** | 接手方看到 `route_to` 回执会当场停手 |
| 456 | Main 不剥，也没有转交说明 | Main 自己就是路由器 |

## 9.2 `_split_happened`（454–471）

```python
    def _split_happened(self) -> bool:                               # 456
        """**分域是否真的发生过**——决定"身份卡 / 职责表 / 执行者索引"注不注入。

        两个机械信号任一成立即算（2026-09-21）：
        * **有子 agent 条目**：分域落地过（`_has_sub_agents`）；
        * **有域树**：分域分析出了产物并生效（`latest_domains`）。
        """                                                        # 459–470
        if self._has_sub_agents():                                  # 469
            return True                                             # 470
        return bool(views_module.latest_domains(self.rounds))          # 471
```

**为什么要这个判据**（467–469 注释）：这三样都是**多 agent 才需要**的。未分域时职责表只有 Main 一条、
索引只有它自己——注入了只会让模型回"收到执行者索引——本会话就是 Main"（实测会话 20260921-153950-afe98d）。

## 9.3 `_active_view`（471–481）

```python
    def _active_view(self) -> str:                                  # 473
        """本轮生效的视图名（无标记时返回主 agent）。

        缺省 = 主 agent；对照组（`WOVRA_ACTIVE_VIEW`）已删，只剩标记这条路。
        """                                                        # 476–479
        if self.current_round is None:                               # 477
            return views_module.MAIN_AGENT_ID                        # 478
        name = str(self.current_round.get("active_view") or "").strip()  # 479
        return name or views_module.MAIN_AGENT_ID                     # 480
```

【摊开】§17.1（含"形态不统一"的隐患）。

---

# §10 `_fork_baseline`（483–535）——fork 基线

```python
    def _fork_baseline(self, view_name: str, past: list[dict]) -> Optional[list[dict]]:  # 483
        """fork 过的子 agent 的**基线**：自己还在动的轮全量 ＋ 其余的轮一段话（V4 §3.8）。

        返回 None ＝"不走 fork 路径"（主 agent、还没激活的、或基线为空时按公共上下文走）。

        **整理过的轮对谁都算整理**（2026-09-20 修，用户报"理完 A 还是 113.6K"）：
        原先"自己干的轮一律全量"，于是**已整理成一段话的轮**也会被原文复活——整理白做
        （实测会话 20260918-165925-fe2e72：R6 已折成段落、共享历史 9.7K，可 A 的 fork
        基线仍把 R6 的 92 个事件原文装了回去 = 113.6K）。判据与共享那份**同一把尺子**。
        """                                                        # 487–497
        if not view_name or str(view_name) == views_module.MAIN_AGENT_ID:  # 495
            return None                       # **Main 不 fork**（它就是公共上下文）  # 496
        entry = self._registry_entry_for(view_name)                    # 497
        forked_at = int((entry or {}).get("forked_at") or 0)          # 498
        if forked_at <= 0:                                            # 499
            return None                       # 未激活：共享公共上下文（零成本待命）  # 500
        msgs: list[dict] = []                                        # 501
        if self.system_prompt:                                        # 502
            msgs.append({"role": "system", "content": self.system_prompt})  # 503
        for r in past:                                               # 504
            if not isinstance(r, dict):                                # 505
                continue                                             # 506
            seq = int(r.get("seq") or 0)                              # 507
            # "自己的轮" = **fork 那一刻起**（`seq >= forked_at`）自己在跑的那些轮——
            # 原先这里的判据写反了（`seq <= forked_at`），于是**fork 之后自己干的轮**
            # 反被当成"别人的轮"压成段落（2026-09-20 一并订正）。
            own = (seq >= forked_at                                  # 513
                   and str(r.get("active_view") or "") == str(view_name))  # 514
            if not own and str(r.get("end_state") or "") == "open":    # 515
                # 别人**还在跑**的那一轮：不进它的基线（等它闭合了再按段落进）
                continue                                             # 517
            if own:                                                   # 518
                # fork 之后、自己干的轮：**全量原文**（V4 §3.8）。公共那条线的折档
                # 只服务公共上下文与**未来的** fork/回落——已 fork 的 agent
                # 前缀冻结，它的工作记忆不因公共折档被压成段落。
                for e in r.get("events") or []:                        # 525
                    msgs.append(e.get("message") or {})                # 526
                continue                                             # 527
            # 别人的轮（或 fork 之前的公共快照、或已整理的轮）：一段话 ＋ 用户原话逐字
            if str(r.get("note_state") or "") == "done":              # 530
                msgs.extend(note_module.folded_messages(r))            # 531
                continue                                             # 532
            for e in r.get("events") or []:    # 没产物：按原文进（fail-safe）  # 533
                msgs.append(e.get("message") or {})                    # 534
        return msgs                                                  # 535
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 498–499 | Main 直接 None | Main 就是公共上下文（【摊开】§17.1） |
| 500–503 | 未激活（`forked_at <= 0`）→ None | 零成本待命，共享公共 |
| 507–535 | 逐轮判 `own` | 见下 |
| 516–517 | **`seq >= forked_at` 且 `active_view == view_name`** | **形态不统一时会漏判**（见 §17.1 末） |
| 518–520 | 别人的**开放轮**不进 | 等它闭合了再按段落进 |
| 521–530 | 自己的轮 → **全量原文** | 它正在干的工作记忆 |
| 533–534 | 别人的轮（已折）→ 段落 | 与共享那份同一把尺子（`folded`） |
| 536–535 | 没产物 → 原文 | fail-safe |

**这个函数是"两条路"的分叉点**：返回非 None 就走 fork 路（§5.4），返回 None 就继续走 managed 路（§5.5）。

**注意 498 与 505–506**：fork 基线**自己拼 system**，因为它的历史不是共享那份（共享那份的 system 在 153–154）。

---

# §11 文件变更通知（537–566）

## 11.1 `_with_file_change_notice`（535–569）

```python
    def _with_file_change_notice(self, cur_msgs: list[dict]) -> list[dict]:  # 537
        """轮首插一条 `<runtime-reminder>[文件变更]…</runtime-reminder>`（V4 §3.7）。

        位置：**当前轮消息之前 = 用户发言上面**——那一段本来就是追加区，不动任何已有前缀。
        **轮内冻结**：同一轮里只算一次、后面每步复用同一份文本（否则轮中部改字节，撞
        AGENTS.md §2）；变化只发生在下一次开轮。
        """                                                        # 541–546
        notice = getattr(self, "_file_notice", None)                  # 544
        seq = int((self.current_round or {}).get("seq") or 0)          # 545
        if notice is None or int(getattr(self, "_file_notice_seq", -1)) != seq:  # 546
            notice = ""                                              # 547
            if self.task is not None and self.current_round is not None:  # 548
                try:                                                  # 549
                    notice = observed_module.notice_text(               # 550
                        Path(tools_module.workspace_root()), self._active_view()  # 551
                    )                                                 # 552
                except Exception:  # noqa: BLE001——通知失败绝不影响装配     # 553
                    notice = ""                                       # 554
            self._file_notice = notice                                # 555
            self._file_notice_seq = seq                                # 556
        if not notice:                                                # 557
            return cur_msgs                                           # 558
        # 通知是 user 消息：插在**开头连续 tool 结果之后**。补缝那一形态里
        # 本轮的 tool 结果排在轮头（它的 tool_call 在上一轮），插到它前面
        # 即成悬空 tool → 严格端点 400。
        lead = 0                                                      # 562
        while lead < len(cur_msgs) and cur_msgs[lead].get("role") == "tool":  # 563
            lead += 1                                                  # 564
        return (list(cur_msgs[:lead]) + [_runtime_reminder(notice)]     # 565
                + list(cur_msgs[lead:]))                              # 566
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 547–549 | `_file_notice` / `_file_notice_seq` | **惰性字段**（不在 `__init__`）；换轮就重算 |
| 553–554 | 问 `observed.notice_text` | 扫"你读过的文件有没有变" |
| 556–557 | 失败绝不影响装配 | 通知失败就当没有 |
| 565–567 | **找开头连续 `tool` 的边界** | 通知插在它们**之后** |
| 566–569 | 插通知 | 插在 tool 前 → 悬空 tool → 严格端点 400 |

**这个函数的位置很讲究**：它在 `_tail_messages`（324）里被调，作用于**当前轮消息**，插在轮首（用户发言上面）。
那是追加区，不动任何已有前缀。

**轮内冻结**（544–545）：`(seq, notice)` 存进 `self._file_notice`/`_file_notice_seq`，同一轮每步复用。
否则第 1 步有、第 2 步没有 → 轮中改字节（AGENTS.md §2）。

---

# §12 剥路由步 + 转交说明（568–624）

## 12.1 `_strip_router_steps`（566–612）

```python
    def _strip_router_steps(self, msgs: list[dict]) -> tuple[list[dict], Optional[dict]]:  # 566
        """接手方视图：剥掉本轮里"路由动作"那几步（2026-09-12 实测缺陷修复）。

        现象（R10 现场，用户报"转交后本轮只回个转交给谁，然后没了"）：主 agent
        调 `route_to` 之后视图确实换了、接手方也确实被调用了，但接手方看到的
        当前轮历史里仍留着主 agent 那次 `route_to` 调用**连它的回执**
        （"已转交 ▨▨……就此停手"）。接手方把回执当成该说的话，本轮只回一句
        "已转交 ▨▨"就闭合——用户的问题得等他下一次提问才被回答。

        路由动作是**路由器那一层的私有动作**，对目标域没有信息价值：用户原话
        已在消息里，转交理由另以运行时信封补上（`_handoff_lines`）。故整条剥掉。
        只在结构干净时动手——同一条 assistant 消息里若还夹着别的工具调用
        （混批），保留原样：宁多留一条，不坏协议结构。

        返回（消息列表, 转交说明 dict 或 None）。
        """                                                        # 572–588
        keep: list[dict] = []                                       # 586
        dropped = 0                                                  # 587
        pending_tool = 0                                             # 588
        for m in msgs:                                               # 589
            if pending_tool > 0 and m.get("role") == "tool":          # 590
                pending_tool -= 1                                      # 591
                dropped += 1                                          # 592
                continue                                              # 593
            pending_tool = 0                                         # 594
            names = [                                                 # 595
                (c.get("function") or {}).get("name")                  # 596
                for c in (m.get("tool_calls") or [])                   # 597
            ]                                                        # 598
            if names == ["route_to"]:                                  # 599
                pending_tool = 1                                      # 600
                dropped += 1                                          # 601
                continue                                              # 602
            keep.append(m)                                            # 603
        if not dropped:                                              # 604
            return keep, None                                         # 605
        rec = dict((self.current_round or {}).get("route_handoff") or {})  # 606
        rec.setdefault("to", "")                                       # 607
        rec.setdefault("reason", "")                                   # 608
        return keep, rec                                              # 609
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 592–606 | 逐条过消息 | |
| **602** | **`names == ["route_to"]`** | **只在"这一条 assistant 消息只有 `route_to` 一个调用"时才剥** |
| 593–596 | 连带剥掉它的 `tool` 回执 | |
| 602 的严格判据 | 混批（还夹别的工具调用）保留原样 | **宁多留一条，不坏协议结构** |
| 609–609 | 转交说明 | 从轮上 `route_handoff` 取 |

**这是"接手方不能看到路由回执"的实现**：路由动作是路由器那一层的私有动作，对目标域没有信息价值。

## 12.2 `_handoff_lines`（609–624）

```python
    def _handoff_lines(self, view_name: str, handoff: dict) -> list[str]:  # 611
        """接手方尾部的转交说明（替代被剥掉的路由步骤）。"""
        src = str(handoff.get("from") or "").strip() or "主 agent"  # 613
        reason = str(handoff.get("reason") or "").strip()          # 614
        head = f"[回合内转交] 本轮由 {src} 转交给你（{view_name}）"    # 615
        if reason:                                                  # 616
            head += f"——理由：{reason}"                              # 617
        return [                                                    # 618
            head,                                                   # 619
            "上一条用户消息就是用户原话（原封转来，未经过转述）——请直接动手把"
            "这一轮干完、把结果回答给用户。不要把这条说明或转交过程复述给用户"
            "（「已转交 ▨▨」之类的话对用户没有信息量），也不要再转回主 agent。",  # 623–625
        ]                                                          # 623
```

**为什么要这段**（576–580 注释）：主 agent 转交后，接手方看到"已转交 ▨▨……就此停手"的回执，会当成该说的话，本轮只回一句"已转交"就闭合。所以剥掉回执（12.1）+ 补一段说明（12.2）。

---

# §13 计划尾部（626–677）

## 13.1 `_other_plan_lines`（624–642）

```python
    @staticmethod
    def _other_plan_lines(others: dict) -> list[str]:                # 626
        """他域计划的一行索引（谁 / 到哪一步）——看得见、认得清，但不许替它改。"""
        out: list[str] = []                                          # 628
        for name, todo in sorted((others or {}).items()):              # 629
            ms = (todo or {}).get("milestone") or {}                  # 630
            if not ms:                                                # 631
                continue                                              # 632
            steps = (todo or {}).get("steps") or []                    # 633
            done = sum(1 for x in steps if x.get("done"))              # 634
            out.append(                                                # 635
                f"[他域计划] {name}：{ms.get('id') or ''} {ms.get('goal') or ''}"  # 636
                f"（工作项 {done}/{len(steps)}）——只读；要细节用 todo(show, agent=)"  # 637
            )                                                        # 638
        return out                                                   # 639
```

**只给一行索引**：别人的计划"看得见、认得清，但不许替它改"（计划按 agent 分，2026-09-22 用户口径）。

## 13.2 `_todo_tail_lines`（639–680）

```python
    def _todo_tail_lines(self, view_name: str = "") -> list[str]:    # 641
        """当前阶段 / 工作项进度的尾部展示（跨轮续跑的工作记忆；空则不占位）。

        词表见 worklog §53：大步 → **阶段**（M{n}），小步 → **工作项**；
        "步"从此只指执行步数。

        **计划按 agent 分**（2026-09-22 用户："计划是每个agent独立的，不然同时运行容易串
        ……只要保证不强占、可以分清各自"）：这里给的是**本域那本**（要动手的那本），
        末尾附一行他域计划索引——别人的看得见、分得清，但改不了。
        """                                                        # 645–653
        if self.task is None:                                         # 651
            return []                                                # 652
        plans = self.task.plans_index()                               # 653
        todo = dict(plans.get(str(view_name or "").strip()) or {})     # 654
        others = {k: v for k, v in plans.items() if k != str(view_name or "").strip()}  # 655
        milestone = todo.get("milestone")                             # 656
        if not milestone:                                            # 657
            return self._other_plan_lines(others)                      # 658
        steps = todo.get("steps") or []                                # 659
        done_n = sum(1 for s in steps if s["done"])                   # 660
        stage_id = f"{milestone.get('id')} " if milestone.get("id") else ""  # 661
        lines = [                                                    # 662
            f"[当前阶段] {stage_id}{milestone['goal']}"                 # 663
            f"（工作项 {done_n}/{len(steps)}）"                        # 664
        ]                                                            # 665
        if not milestone.get("planned"):                               # 666
            # 结构闸门是拒绝式反馈，但模型看不到"还没拆"这件事——尾部
            # 用一行提醒把它变成可操作项，避免 verify 时才发现被拒
            lines.append(                                               # 669
                "[待办] 本阶段尚未拆工作项——先 add_item 拆出阶段内的工作项"  # 670
            )                                                        # 671
        deferred = milestone.get("deferred") or []                     # 672
        if deferred:                                                 # 673
            lines.append(                                               # 674
                f"[挂起人工验收] {len(deferred)} 项，阶段收尾一次性呈交"     # 675
            )                                                        # 676
        return lines + self._other_plan_lines(others)                  # 677
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 656–658 | 取本域那本 + 别人的 | 计划按 agent 分 |
| 660–661 | 没阶段就只列别人的 | 空则不占位 |
| 669–674 | 没拆工作项 → 提醒一行 | **结构闸门是拒绝式反馈**，模型看不到"还没拆"→ 用提醒变成可操作项 |
| 675–677 | 挂起人工验收 | 阶段收尾一次性呈交 |

---

# §14 `_current_round_messages`（679–741）——当前轮

## 14.1 主逻辑（677–718）

```python
    def _current_round_messages(self) -> list[dict]:                  # 679
        """轮内赦免：当前 Round 事件全量进入上下文，不做任何内容截断。

        执行期截断曾两次被实测证明适得其反：折叠诱发"读 → 失忆 →
        重读"死循环（39 次 read_file 烧穿 40 步上限）；2000 字符
        安全截断把模型刚读到的文件内容挡在上下文外。唯一的例外是
        模型窗口本身：估算超过 context_limit 时，把最老的事件折叠
        为索引行直到回线——最后手段，正常任务永远碰不到。
        """                                                        # 683–689
        # 没有进行中的轮：当前轮消息为空。**不能**返回残留的
        # self.messages——close_round 会把 current_round 置空但不清理
        # self.messages（它要到下一轮开启才重置），于是"刚闭合的那一轮"
        # 会同时以事件（历史）和残留消息（当前轮）出现两遍。实测
        # 整理快照因此 497 条而非 422 条，每批白烧 ~18K tok。
        if self.current_round is None:                               # 694
            return []                                               # 695
        msgs = list(self.messages)                                   # 696
        events = self.current_round["events"]                           # 697
        if len(events) != len(msgs):                                 # 698
            return msgs  # 结构对不上时不动手（宁超限，不坏数据）        # 699
        # 悬空尾兜底（工具卡即时落盘的伴生保护）：末尾若挂着没等到结果的
        # tool_calls，补合成 tool 结果——严格端点见到无配对的 tool_call 必
        # 400。仅限"重载遗留"的悬空尾：本进程工具批次执行中不修。
        if not getattr(self, "_tools_running", False):                 # 705
            answered: set = set()                                     # 706
            j = len(msgs) - 1                                         # 707
            while j >= 0 and msgs[j].get("role") == "tool":           # 708
                answered.add(msgs[j].get("tool_call_id"))              # 709
                j -= 1                                                # 710
            if j >= 0 and msgs[j].get("tool_calls"):                  # 711
                for tc in msgs[j]["tool_calls"]:                        # 712
                    if tc.get("id") not in answered:                    # 713
                        msgs.append({"role": "tool", "tool_call_id": tc["id"],  # 714
                                     "content": "（会话在工具执行中被中断，无结果返回）"})  # 715
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| **697–698** | `current_round is None` → `[]` | **不能返回残留 `self.messages`**（否则刚闭合的轮出现两遍） |
| 701–702 | 结构对不上不动手 | 宁超限，不坏数据 |
| **708** | `_tools_running` 才修悬空尾 | 见下 |
| 711–718 | 补合成 `tool` 结果 | 严格端点见无配对 `tool_call` 必 400 |

**697–698 是最容易出事故的一处**（691–696 注释）：`close_round` 会把 `current_round` 置空但**不清理
`self.messages`**（它要到下一轮开启才重置）。所以这里必须判 `current_round is None` 返回空。

**708 的 `_tools_running` 很关键**（703–707 注释）：维护闸门正是靠"尾部未回复"识别在跑状态并推迟维护；
修了会把维护调用插进正在执行的工具批次中间。所以**只在重载遗留时才修**。

## 14.2 紧急折叠（719–741）

```python
        budget = int(self.context_limit * 0.9)  # 给最终回答留余量       # 716
        # 廉价预检：最坏 1 字 ≈ 1 tok（CJK），字符数不超预算必在窗内。
        # 图片走 `_content_chars`（只算文字说明）：它的 base64 长度不是
        # 上下文成本，按字符算会误判超窗而触发紧急折叠——把正常历史
        # 折掉，为了几张图。
        total_chars = sum(_content_chars(m.get("content")) for m in msgs)  # 721
        if total_chars <= budget:                                     # 722
            return msgs                                              # 723
        sizes = [self._estimate_messages([m]) for m in msgs]           # 724
        total = sum(sizes)                                           # 725
        if total <= budget:                                          # 726
            return msgs                                              # 727
        # 每条索引行按 150 tok 保守计价（120 字符 CJK 的上界），宁多折不少折
        fold, kept = 0, total                                        # 729
        while fold < len(events) - 1 and kept + fold * 150 + 200 > budget:  # 730
            kept -= sizes[fold]                                       # 731
            fold += 1                                                 # 732
        lines = [truncate.event_index_line(e) for e in events[:fold]]   # 733
        block = {"role": "user", "content": (                           # 734
            f"[紧急折叠：当前轮上下文估算已超模型窗口（{self.context_limit:,} tok），"
            f"最老 {fold} 条事件折叠为索引；需要细节用 expand_history(pattern=…) 检索、"
            f"或按事件 ID 看窗口]\n"                                  # 737
            + "\n".join(lines)                                        # 738
        )}                                                            # 739
        return [block] + list(msgs[fold:])                             # 740
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 719 | 预算 = 窗口 × 0.9 | 给最终回答留 10% 余量 |
| 720–723 | 廉价预检（字符数） | **图片按文字说明算**（不按 base64） |
| 727–730 | 精确估算（分词器） | 只有字符预检超了才算 |
| 732–735 | 算要折几条 | 每条索引行保守 150 tok |
| 736–741 | 折成索引行 | **最后手段**，正常任务永远碰不到 |

**这是"唯一允许在轮内折叠"的地方**：模型窗口本身是硬上限，估算超 `context_limit` 时把最老的事件折成索引行。

---

# §15 估算 / 视觉 / 附件 / 图片（743–874）

## 15.1 `_estimate_messages`（741–755）

```python
    @staticmethod
    def _estimate_messages(msgs: list[dict]) -> int:                  # 743
        """估算一组协议消息的 token 数（正文 + 工具调用参数 + 图片）。"""    # 744
        total = 0                                                     # 745
        for m in msgs:                                                # 746
            total += _content_tokens(m.get("content"))                 # 747
            for call in m.get("tool_calls") or []:                     # 748
                total += tokens.estimate(                              # 749
                    (call.get("function") or {}).get("arguments") or ""  # 750
                )                                                     # 751
        return total                                                  # 752
```

**注意它算三样**：正文（750，图片走 `_content_tokens`）+ 工具调用参数（752）。

## 15.2 `vlm_ready`（752–764）

```python
    def vlm_ready(self) -> bool:                                    # 754
        """本模型是否**还接得住**图像（多模态是加分项，不是必需项）。

        用户口径（2026-09-15）："多模态是加分项，没有多模态也可以做"。
        所以这里**只报告状态、不改行为**。
        """                                                            # 758–763
        return self._vision_ok                                          # 761
```

**`_vision_ok` 是能力记忆**（core.py:199/2068）：初值 True，**第一次图像被端点拒就翻 False**，此后
装配不再注入图片（§15.3/§15.4）。

## 15.3 `_attachment_message`（761–805）

```python
    def _attachment_message(self) -> Optional[dict]:                  # 763
        """当前轮用户粘贴/上传的附件 → 一条尾部 user 消息（内容已展开）。

        用户口径（2026-09-17）：附件的粒度与 `read_file` 相同，但**不再调一次
        工具**——模型读到用户消息时内容就在眼前。历史轮只留 `【附件】path=…`
        一行引用（存档里不放原文），需要细节时自己 read_file。

        扫描面 = 当前轮的轮首输入 + 轮内用户追加发言。
        """                                                            # 767–775
        if self.current_round is None:                                 # 773
            return None                                               # 774
        texts = [str((self.current_round.get("user_input") or {}).get("original") or "")]  # 775
        for event in self.current_round.get("events") or []:            # 776
            if event.get("type") != "user":                            # 777
                continue                                              # 778
            msg = event.get("message") or {}                           # 779
            if msg.get("role") == "user":                             # 780
                texts.append(str(msg.get("content") or ""))              # 781
        blob = "\n".join(texts)                                       # 782
        if attachments_module.ATTACH_MARKER_RE.search(blob) is None:    # 783
            return None                                               # 784
        parts, skipped = attachments_module.load_parts(blob)             # 785
        if not parts and not skipped:                                  # 786
            return None                                               # 787
        if not self._vision_ok:                                        # 788
            # 不支持视觉的模型：图片附件不发（发了也被拒），只保留文本部分
            parts = [p for p in parts if p.get("type") != "image_url"]  # 790
        images = sum(1 for p in parts if p.get("type") == "image_url")  # 791
        ...
        return {"role": "user", "content": [{"type": "text", "text": "\n".join(lines)}] + parts}  # 802
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 776–777 | 没在跑轮就不注入 | 附件是"当前轮"的材料 |
| 778–784 | 扫轮首输入 + 轮内追加 | 用户补充发言同样可能带附件 |
| 786–790 | 没有附件标记就不注入 | |
| 791–793 | **不支持视觉就不发图** | 只保留文本 part |
| 805 | 一条 user 消息（parts 列表） | 内容已展开，不必再调 `read_file` |

**为什么历史轮只留路径引用**：存档里不放原文（一张图 base64 就是百万字符量级，塞进 `task.json`
等于把任务文件撑爆）。

## 15.4 `_eye_image_message`（802–874）

```python
    def _eye_image_message(self) -> Optional[dict]:                    # 804
        """当前轮 view_image 引用的图片 → 一条尾部 user 消息（parts 列表）。

        设计依据（2026-09-13 `scripts/probe_vision_channel.py` 实测）：
        * user 消息的 content 数组（text + image_url）**端点接受**，模型真答对；
          tool 角色的数组 content **被端点 400 拒**——所以只能在装配期以 user 注入。
        * 图片不进工具结果、更不进 task.json。
        """                                                            # 808–816
        if self.current_round is None:                                  # 819
            return None                                                # 820
        if not self._vision_ok:                                          # 821
            # 本模型不支持视觉：**别把图发出去**，改为一次说明，让模型走文本路
            return {"role": "user", "content": [{"type": "text", "text": (...) }]}  # 828–832
        parts: list[dict] = []                                          # 830
        skipped: list[str] = []                                          # 831
        seen: set[str] = set()                                          # 832
        for event in self.current_round.get("events") or []:              # 833
            if event.get("type") != "tool_result":                        # 834
                continue                                                # 835
            text = event.get("message", {}).get("content")                # 836
            if not isinstance(text, str) or eyes_module.EYE_MARKER_RE.search(text) is None:  # 837
                continue                                                # 838
            for match in eyes_module.EYE_MARKER_RE.finditer(text):        # 839
                rel = match.group(1)                                     # 840
                if rel in seen:                                          # 841
                    continue                                            # 842
                seen.add(rel)                                            # 843
                part = eyes_module.load_image_part(rel)                    # 844
                if part is not None:                                     # 845
                    parts.append(part)                                   # 846
                else:                                                    # 847
                    # **没注入就必须说没注入**（2026-09-15 用户报障）
                    skipped.append(f"{rel}（{eyes_module.image_reject_reason(rel) or '原因未知'}）")  # 855–857
        if not parts and not skipped:                                    # 855
            return None                                                 # 856
        if len(parts) > eyes_module.MAX_INJECTED_IMAGES:                  # 858
            parts = parts[-eyes_module.MAX_INJECTED_IMAGES:]               # 859
        ...
        return {"role": "user", "content": [{"type": "text", "text": "\n".join(lines)}] + parts}  # 871
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 822–823 | 没在跑轮就不注入 | 图片是"刚截刚看"的即时材料 |
| 824–832 | **不支持视觉就不发图** | 改为一次说明，让模型走文本路 |
| 836–841 | 扫**当前轮**的 `tool_result` 事件 | 历史轮不重复注入（省真金白银） |
| 842–849 | 从 `【图片】path=…` 标记取图 | 工具结果只留一行引用 |
| 850–857 | **没注入就必须说没注入** | 超尺寸是主因（服务端 8192px 硬上限） |
| 861–862 | 按上限截断 | 被截掉的同样要说明（§863–873） |

**为什么图片只能在装配期注入**（810–813 注释）：`probe_vision_channel.py` 实测——user 消息的 content
数组端点接受；**tool 角色的数组 content 被端点 400 拒**。

**为什么图片不进 `task.json`**（814–816 注释）：真实会话已 16MB 级，一张图 base64 就是百万字符量级。

**为什么"没注入必须说没注入"**（851–854 注释）：工具结果里那句"它会在你下一次回复时作为图像出现"
此时是假的，模型会据此描述没看见的画面。超尺寸是主因（1440×9000 这种图会让整轮之后每一次请求都 400）。

---

# §16 `expand_history` 家族（876–1168）

**这一族是模型的"取回细节"通道**——历史被折成段落/索引后，模型用它按事件 ID / 轮号 / 块号取回原文。
**它不改历史、不整轮倒出**（890 注释），只是把取回的文本**追加在工具结果尾部**。

## 16.1 `expand_history`（874–910）——统一入口

```python
    def expand_history(self,                                        # 874
        ids: str = "",                                              # 878
        level: str = "summary",                                     # 879
        pattern: str = "",                                          # 880
        scope: str = "",                                            # 881
        source: str = "",                                           # 882
        offset: int = 0,                                             # 883
        chars: int = 0,                                              # 884
        around: str = "",                                           # 885
    ) -> str:                                                       # 886
        """取回历史细节，三种用法（结果追加在尾部，不改历史，也不整轮倒出）。

        ① `pattern` 给正则 → 在历史原文里**检索**，回命中清单 + 总数 + 续取方式；
        ② `ids` 给事件 ID，配 `around`（关键字）或 `offset`（续读）→ 只看该处**窗口**；
        ③ `ids` 给轮号 + `level=summary/truncated` → 该轮的块视图 / 事件索引（先看地图）。
        `scope` 限范围：`R3-R8` 或 `file:gaia_bench/runner.py`；
        `source` 限来源：result / assistant / call / user；
        `level=full` 只对**事件/块**给原文。
        """                                                        # 890–898
        text = (ids or "").strip() if isinstance(ids, str) else ",".join(ids)  # 896
        level = (level or "summary").strip().lower()                  # 897
        if pattern:                                                  # 898
            return self._history_find(pattern, scope, source, offset, chars)  # 899
        if not text:                                                 # 900
            return ("[历史] 用法：pattern=\"正则\" 检索；ids=\"R3-E05\" around=\"关键字\" 看窗口；"
                    "ids=\"R3\" level=summary 看该轮地图。")              # 904–905
        if level not in ("truncated", "summary", "full"):              # 903
            return f"未知级别: {level}，可选 truncated / summary / full"    # 904
        id_list = [x.strip() for x in text.split(",") if x.strip()]    # 905
        results = [self._expand_one(rid, level, around, offset, chars) for rid in id_list]  # 906
        return "\n\n".join(x for x in results if x) or "未找到任何 ID"    # 907
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 899 | `ids` 支持字符串或列表 | 模型的工具参数形态不定 |
| 900 | `level` 缺省 `summary` | |
| 901–902 | **`pattern` 优先** | 检索是最常用用法 |
| 903–905 | 什么都没给 → 回用法提示 | 教模型怎么用（不是报错） |
| 906–907 | 级别校验 | |
| 908–910 | 逐个 ID 展开 | 多个 ID 用 `\n\n` 连 |

**三种用法**（890 注释）：
1. `pattern` → 检索；
2. `ids` + `around`/`offset` → 窗口；
3. `ids` + `level` → 地图（块视图 / 事件索引）。

## 16.2 `_expand_one`（907–922）——按 ID 形态分发

```python
    def _expand_one(self, rid: str, level: str, around: str, offset: int,  # 909
                    chars: int) -> str:                              # 910
        if "-B" in rid:                                             # 911
            return self._expand_block(rid)                            # 912
        if "-E" in rid:                                             # 913
            # 窗口参数优先于 level：`ids="R3-E02" around="关键字"` 是主用法，
            # 不该因为 level 默认值（summary）被挡住。
            if around or offset or chars:                             # 916
                return self._history_show(rid, around, offset, chars)   # 917
            if level == "summary":                                   # 918
                return self._event_summary(rid)                        # 919
            return self._read_full_event(rid)                          # 920
        return self._expand_round(rid, level)                          # 921
```

| ID 形态 | 走哪 | 说明 |
|---|---|---|
| `R9-B14` | `_expand_block` | 块（【摊开】§16.9） |
| `R3-E05` | `_history_show` / `_event_summary` / `_read_full_event` | 事件（【摊开】§16.5–16.7） |
| `R3` | `_expand_round` | 轮（【摊开】§16.8） |

**919 的顺序很关键**：`around`/`offset`/`chars` 优先于 `level`——否则 `ids="R3-E02" around="关键字"` 会因为
`level` 默认值 `summary` 被挡住。

## 16.3 `_event_parts`（922–944）——事件的可检索片段

```python
    @staticmethod
    def _event_parts(e: dict) -> list:                              # 924
        """事件的可检索片段（来源标签, 正文）——分开列，检索才不会把
        "哪次调用用过这个工具"与"工具结果里的结论"混成一堆噪音。"""        # 927–929
        m = e.get("message") or {}                                   # 927
        parts: list = []                                             # 928
        if m.get("tool_calls"):                                      # 929
            parts.append(("call", json.dumps(m["tool_calls"], ensure_ascii=False)))  # 930
        content = m.get("content")                                   # 931
        body = (content if isinstance(content, str)                     # 932
                else (json.dumps(content, ensure_ascii=False) if content else ""))  # 933
        if body:                                                     # 934
            role = m.get("role")                                     # 935
            parts.append(("user" if role == "user" else                   # 936
                          "result" if role == "tool" else "assistant", body))  # 937
        if e.get("full"):                                             # 938
            parts.append(("result" if m.get("role") == "tool" else "assistant",  # 939
                          str(e["full"])))                              # 940
        return parts                                                 # 941
```

**四种来源标签**：`call`（工具调用）/ `user` / `result`（工具结果）/ `assistant`。
**分开列的意义**（927–929 注释）：否则"哪次调用用过这个工具"与"工具结果里的结论"混成一堆噪音。

**`e["full"]`（941）**：旧链路整理产物里的原文（`_read_full_event` 用它）。

## 16.4 `_history_scope`（941–967）——解析 scope

```python
    def _history_scope(self, scope: str) -> tuple:                   # 943
        """把 scope 解析成（轮下界, 轮上界, 事件 ID 白名单或 None）。"""
        text = (scope or "").strip()                                 # 945
        if not text:                                                 # 946
            return 1, 10 ** 9, None                                  # 947
        if text.lower().startswith("file:"):                            # 948
            path = text.split(":", 1)[1].strip()                       # 949
            keep: set = set()                                        # 950
            for r in self.rounds:                                     # 951
                for b in blocks_module.segment_round_by_file(r):        # 952
                    if b.get("kind") != "file" or str(b.get("file")) != path:  # 953
                        continue                                          # 954
                    lo = str(b.get("start_event") or "")                # 955
                    hi = str(b.get("end_event") or "")                  # 956
                    for e in r.get("events") or []:                      # 957
                        if lo and hi and lo <= str(e.get("id")) <= hi:    # 958
                            keep.add(str(e.get("id")))                     # 959
            return 1, 10 ** 9, keep                                 # 960
        m = re.match(r"^[Rr]?(\d+)(?:\s*-\s*[Rr]?(\d+))?$", text)   # 961
        if m:                                                        # 962
            return int(m.group(1)), int(m.group(2) or m.group(1)), None  # 963
        return 1, 10 ** 9, None                                      # 964
```

| 行 | scope 形态 | 结果 |
|---|---|---|
| 949–950 | 空 | 全轮（1 ~ 10^9） |
| 951–963 | `file:路径` | 轮范围全开 + **事件 ID 白名单**（该文件被读写过的事件） |
| 964–964 | `R3` / `R3-R8` | 轮范围 |
| 967 | 其他 | 全轮（不报错，宽松） |

**`file:` 用块结构**（955）：只有 `segment_round_by_file` 知道"这个文件在哪几个事件里被碰过"。

## 16.5 `_history_find`（964–1015）——正则检索

```python
    def _history_find(self, pattern: str, scope: str, source: str,     # 966
                      offset: int, chars: int) -> str:                 # 967
        try:                                                          # 968
            rx = re.compile(pattern)                                  # 969
        except re.error as error:                                      # 970
            return f"[历史检索] 正则不合法：{error}"                        # 971
        lo, hi, keep = self._history_scope(scope)                      # 972
        wanted = {"result": "result", "assistant": "assistant",          # 973
                  "call": "call", "user": "user"}.get((source or "").strip())  # 974
        hits: list = []                                               # 975
        for r in self.rounds:                                         # 976
            seq = int(r.get("seq") or 0)                                # 977
            if not (lo <= seq <= hi):                                  # 978
                continue                                              # 979
            for e in r.get("events") or []:                            # 980
                if keep is not None and str(e.get("id")) not in keep:   # 981
                    continue                                          # 982
                for src, body in self._event_parts(e):                 # 983
                    if wanted and src != wanted:                         # 984
                        continue                                       # 985
                    hit = rx.search(body)                             # 986
                    if hit:                                           # 987
                        hits.append((seq, str(e.get("id")), src, hit.start(), body))  # 988
                        break                                          # 989
        head = (f"[历史检索] pattern=/{pattern}/　范围={scope or '全部轮'}"  # 990
                + (f"　来源={wanted}" if wanted else "")               # 991
                + f"　命中 {len(hits)} 处")                            # 992
        if not hits:                                                  # 993
            out = head + "\n（无匹配。换词、放宽正则，或去掉 scope/source 再试一次。）"  # 994
            self._note_expand("find", f"/{pattern}/", 0, out)          # 995
            return out                                                # 996
        window = int(chars or self._HISTORY_SNIPPET)                     # 997
        start = max(0, int(offset or 0))                               # 998
        page = hits[start:start + self._HISTORY_LIMIT]                  # 999
        ...
        out = "\n".join(lines)                                        # 1010
        self._note_expand("find", f"/{pattern}/", len(hits), out)      # 1011
        return out                                                    # 1012
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 971–974 | 正则不合法 → 回一句人话 | 不抛异常 |
| 975–977 | 解析范围 + 来源 | |
| 979–992 | 逐轮逐事件搜 | **每条事件只记第一次命中**（992 `break`） |
| 1000–1002 | 分页（`offset` + `_HISTORY_LIMIT`=5） | |
| 1005–1012 | 每处给 `±window/2` 的片段 | `_HISTORY_SNIPPET`=120 |
| 1014 | 记账 | 命中数/返回体量进 history（【摊开】§16.7） |

**没匹配时不返回空串**（996–998）：给"换词、放宽正则、去掉 scope"的提示——否则模型不知道下一步怎么办。

## 16.6 `_history_show`（1012–1038）——窗口模式

```python
    def _history_show(self, eid: str, around: str, offset: int, chars: int) -> str:  # 1014
        for r in self.rounds:                                         # 1015
            for e in r.get("events") or []:                            # 1016
                if str(e.get("id")) != eid:                             # 1017
                    continue                                          # 1018
                body = "\n".join(x for _s, x in self._event_parts(e))  # 1019
                size = len(body)                                      # 1020
                at = body.find(around) if around else max(0, int(offset or 0))  # 1021
                if around and at < 0:                                  # 1022
                    return (f"[展开] {eid} 里没有 `{around}`（全文 {size:,} 字符）——"
                            "先用 pattern 检索定位，或换个关键字")            # 1026–1027
                want = int(chars or self._HISTORY_CHARS)                # 1025
                piece = body[at:at + want]                             # 1026
                head = (f"[展开] {eid}（全文 {size:,} 字符，"               # 1027
                        + (f"`{around}` @{at}）" if around else f"从 {at} 起）"))  # 1028
                tail = ("" if at + want >= size else                        # 1029
                        f"\n（本窗口 {len(piece)} 字符，还有 {size - at - want:,} 字符未显示："
                        f"offset={at + want} 续读）")                          # 1033–1034
                out = head + "\n" + piece + tail                      # 1032
                self._note_expand("show", eid, 1, out)                 # 1033
                return out                                            # 1034
        return f"[展开] 未找到事件 {eid}（可用 pattern 检索，或 ids=\"R3\" level=summary 看地图）"  # 1035
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| 1024 | 定位：`around` 关键字或 `offset` 位置 | |
| 1025–1027 | 关键字找不到 → 明确说 + 给替代 | |
| 1028–1029 | 取 `_HISTORY_CHARS`=800 字符 | |
| 1032–1034 | 没取完 → 给 `offset` 续读方式 | 否则模型不知道还有多少 |
| 1036 | 记账 | |

## 16.7 `_note_expand`（1035–1044）——记账

```python
    def _note_expand(self, mode: str, key: str, hits: int, out: str) -> None:  # 1037
        """记账：模式 / 命中数 / 返回体量——"暂时不设置上限，有数据了再说"的数据来源。"""
        if self.task is None:                                        # 1039
            return                                                    # 1040
        self.task.record("expand", f"{mode} {key}：命中 {hits} 处，返回 {len(out):,} 字符")  # 1041
```

**为什么记账**（1154–1156 注释）：细节展开的三个默认值（5/120/800）是"暂时不设置，有数据了再说"——
先用默认值跑，每次调用的模式/命中数/返回体量都记进 history，攒够数据再调。

## 16.8 `_event_summary`（1041–1053）

```python
    def _event_summary(self, event_id: str) -> str:                    # 1043
        for r in self.rounds:                                         # 1044
            refined = r.get("refined_index") or {}                     # 1045
            for e in r["events"]:                                     # 1046
                if e["id"] == event_id:                                # 1047
                    line = refined.get(event_id) or e["truncated"]      # 1048
                    return f"[{event_id}] {line}"                       # 1049
        return f"未找到事件: {event_id}"                                 # 1050
```

**`refined_index` 是旧链路整理产物**（1051）：优先用它，老数据没有就退回 `e["truncated"]`（Runtime 截断行）。

## 16.9 `_expand_round`（1050–1099）——轮地图

```python
    def _expand_round(self, round_id: str, level: str) -> str:        # 1052
        # 合并组锚点（如 "R1-2"）：紧凑视图里整组显示为一个锚点，模型会
        # 自然地按这个 ID 展开——逐轮拼出组内全部轮次。
        group = re.match(r"^[Rr](\d+)-(\d+)$", round_id.strip())      # 1055
        if group:                                                     # 1056
            lo, hi = int(group.group(1)), int(group.group(2))          # 1057
            members = [r for r in self.rounds if lo <= r["seq"] <= hi]  # 1058
            if not members:                                           # 1059
                return f"未找到轮次: {round_id}"                         # 1060
            return "\n\n".join(                                       # 1061
                self._expand_round(f"R{r['seq']}", level) for r in members  # 1062
            )                                                         # 1063
        try:                                                          # 1064
            seq = int(round_id.lstrip("Rr"))                            # 1065
        except ValueError:                                            # 1066
            return f"轮次 ID 无效: {round_id}"                           # 1067
        for r in self.rounds:                                         # 1068
            if r["seq"] != seq:                                        # 1069
                continue                                              # 1070
            lines = [f"[R{seq}] 用户：{r['user_input']['original']}"]      # 1071
            if r["user_input"].get("normalized"):                       # 1072
                lines.append(f"意图：{r['user_input']['normalized']}")      # 1073
            if level in ("summary", "truncated"):                       # 1074
                summaries = r.get("block_summaries") or {}               # 1075
                if summaries and level == "summary":                     # 1076
                    # 视图档（2026-09-10 折叠行的两级展开：行→视图→原文）
                    lines.append("块视图：")                              # 1078
                    for bid in sorted(summaries, key=lambda x: int(x.rsplit("-B", 1)[-1])):  # 1082–1084
                        lines.append(f"▸ {bid}: {summaries[bid]}")        # 1082
                else:                                                  # 1083
                    # 截断档：只给事件索引行；未整理轮无块视图也用索引
                    lines += self._round_index_lines(r)                  # 1085
                return "\n".join(lines)                                # 1086
            total = sum(len(x) for e in r["events"] for _s, x in self._event_parts(e))  # 1090–1092
            return (                                                   # 1090
                f"[R{seq}] 本轮 {len(r['events'])} 个事件 / {total:,} 字符。"  # 1091
                f"\n取细节：expand_history(pattern=\"关键词\", scope=\"R{seq}\") 检索；"
                f"或 expand_history(ids=\"R{seq}-E05\", around=\"关键词\") 看某处窗口；"
                f"\n先看地图：expand_history(ids=\"R{seq}\", level=summary)。"  # 1095–1097
            )                                                          # 1095
        return f"未找到轮次: {round_id}"                                   # 1096
```

| 行 | level | 给什么 |
|---|---|---|
| 1058–1066 | 任意 | **合并组**（`R1-2`）→ 逐轮展开 |
| 1077–1089 | `summary`/`truncated` | **块视图**（`block_summaries`）或事件索引行 |
| 1093–1096 | `full` | **只给体量 + 取细节的方式**（不整轮倒出） |

**`full` 不给原文**（1093–1096）：它只给"本轮 N 个事件 / M 字符"+ 取细节的三个方法——避免模型一次要整轮。

**`block_summaries` 是旧链路产物**（1078–1085）：老数据有它就给块视图；没有就走 `_round_index_lines`（1088）。

## 16.10 `_expand_block`（1096–1152）——块回放

```python
    def _expand_block(self, block_id: str) -> str:                    # 1098
        """按块 ID（如 R9-B14）取回该块全部事件的原文（紧凑视图的回放通道）。

        块结构**现场重算 v3**（segment_round_by_file）：整理产物里的块号
        来自同一函数，而持久化的 `r["blocks"]` 是旧的 v1 编号——实测
        103 轮里 42 轮两者编号不一致，用持久化编号会出现"块号不存在"
        或取到别的块。事件按块自带的 `events` 列表取。
        """                                                          # 1102–1113
        head = block_id.lstrip("Rr").split("-B")[0]                   # 1111
        try:                                                          # 1112
            seq = int(head)                                           # 1113
        except ValueError:                                            # 1114
            return f"块 ID 无效: {block_id}"                             # 1115
        for r in self.rounds:                                         # 1116
            if r["seq"] != seq:                                        # 1117
                continue                                              # 1118
            block = next(                                                # 1119
                (b for b in blocks_module.segment_round_by_file(r)        # 1120
                 if b["id"] == block_id), None)                          # 1124
            if block is None:                                          # 1123
                # 极老数据回退：仍认持久化的 v1 块
                block = next(                                            # 1125
                    (b for b in r.get("blocks") or [] if b["id"] == block_id),  # 1126
                    None,                                                # 1127
                )                                                     # 1128
            if block is None:                                          # 1129
                return f"未找到块: {block_id}（该轮无分块结构或块号不存在）"    # 1130
            target = block.get("file") or ", ".join(block.get("wrote_files") or [])  # 1131
            parts = [                                                 # 1132
                f"[{block_id}] {block['start_event']}~{block['end_event']}"  # 1133
                f"（{target or '无文件'}）"                                # 1134
            ]                                                         # 1135
            if block.get("events"):                                    # 1136
                by_id = {e["id"]: e for e in r["events"]}              # 1137
                selected = [by_id[i] for i in block["events"] if i in by_id]  # 1138
            else:                                                     # 1139
                selected = r["events"][block["start"]:block["end"] + 1]   # 1140
            for e in selected:                                        # 1141
                message = e["message"]                                # 1142
                body = message.get("content") or ""                     # 1143
                if message.get("tool_calls"):                           # 1144
                    calls = json.dumps(message["tool_calls"], ensure_ascii=False)  # 1145
                    body = f"调用: {calls}" + (f"\n{body}" if body else "")  # 1146
                parts.append(f"--- {e['id']} ({e['type']}) ---\n{body}")  # 1147
            return "\n".join(parts)                                   # 1148
        return f"未找到块: {block_id}"                                   # 1149
```

| 行 | 做什么 | 关键点 |
|---|---|---|
| **1123** | 用 `segment_round_by_file` **现场重算 v3** | **不能用持久化的 `r["blocks"]`（旧 v1）** |
| 1107–1112 | 为什么：103 轮里 42 轮两套编号不一致 | 用旧编号会"块号不存在"或取到别的块 |
| 1128–1131 | 极老数据回退 | 仍认持久化的 v1 块 |
| 1139–1143 | 事件按块自带 `events` 列表取 | v3 块的 index 区间会重叠（并行写多文件） |
| 1147–1149 | `tool_calls` 序列化后拼在正文前 | |

**这里的关键**：块号有**两套编号**（v3 现场重算 / v1 持久化），**必须用 v3**——因为持久化的那份是旧的，
实测 103 轮里 42 轮两者不一致。

## 16.11 三个默认值（1154–1157）

```python
    # 细节展开的暂定值（2026-09-17 用户口径："暂时不设置，有数据了再说"）
    _HISTORY_LIMIT = 5        # 一次最多列几处命中
    _HISTORY_SNIPPET = 120    # 每处命中给的上下文窗口（字符）
    _HISTORY_CHARS = 800      # 窗口模式默认取多少字符
```

## 16.12 `_round_index_lines`（1157–1170）

```python
    def _round_index_lines(self, r: dict) -> list[str]:                # 1159
        """事件的索引行：优先用精修索引，未整理的事件用 Runtime 截断行。"""
        refined = r.get("refined_index") or {}                         # 1161
        out = []                                                      # 1162
        for e in r["events"]:                                         # 1163
            line = refined.get(e["id"]) or e["truncated"]              # 1164
            status = f"[{e['status']}] " if e.get("status") else ""     # 1165
            out.append(f"[{e['id']}] {status}{line}")                   # 1166
        return out                                                    # 1167
```

**`refined_index` 是旧链路产物**：老数据有就用（整理产出的精修索引），没有就用 `e["truncated"]`（Runtime 截断行）。

---

# §17 【附录 A】自定义函数索引（摊开处）

| 函数 | 定义处 | 本文档摊开节 | 一句话 |
|---|---|---|---|
| `_content_tokens` | 26 | §2.1 | 内容 → token（图片固定折算） |
| `_content_chars` | 44 | §2.2 | 内容 → 字符数（图片按说明） |
| `_assemble_messages` | 51 | §3 | 常规装配入口（记观测） |
| `_assemble_full_messages` | 68 | §4 | 维护/预览入口（不记观测） |
| `_assemble_messages_impl` | 90 | §5 | **核心装配** |
| `_tail_messages` | 310 | §6 | 两条路共用尾部 |
| `_tail_envelope` | 360 | §7 | 信封内容（fork 路） |
| `_thread_lines` | 403 | §8.1 | 传话行（轮内冻结） |
| `_take_thread_lines` | 422 | §8.2 | 取件（送达即清） |
| `_current_round_for` | 443 | §9.1 | 当前轮 + 剥路由步 |
| `_split_happened` | 458 | §9.2 | 分域发生过没有 |
| `_active_view` | 475 | §9.3 | 本轮归谁 |
| `_fork_baseline` | 486 | §10 | fork 基线 |
| `_with_file_change_notice` | 540 | §11.1 | 文件变更通知 |
| `_strip_router_steps` | 571 | §12.1 | 剥掉路由步 |
| `_handoff_lines` | 614 | §12.2 | 转交说明 |
| `_other_plan_lines` | 628 | §13.1 | 他域计划一行索引 |
| `_todo_tail_lines` | 644 | §13.2 | 计划尾部 |
| `_current_round_messages` | 682 | §14 | 当前轮（轮内赦免 + 紧急折叠） |
| `_estimate_messages` | 745 | §15.1 | 消息组 → token |
| `vlm_ready` | 757 | §15.2 | 本模型能不能看图 |
| `_attachment_message` | 766 | §15.3 | 附件注入 |
| `_eye_image_message` | 807 | §15.4 | 图片注入 |
| `expand_history` | 879 | §16.1 | 取回历史细节入口 |
| `_expand_one` | 912 | §16.2 | 按 ID 形态分发 |
| `_event_parts` | 926 | §16.3 | 事件的可检索片段 |
| `_history_scope` | 946 | §16.4 | 解析 scope |
| `_history_find` | 969 | §16.5 | 正则检索 |
| `_history_show` | 1017 | §16.6 | 窗口模式 |
| `_note_expand` | 1040 | §16.7 | 记账 |
| `_event_summary` | 1046 | §16.8 | 事件一句话 |
| `_expand_round` | 1055 | §16.9 | 轮地图 |
| `_expand_block` | 1101 | §16.10 | 块回放 |
| `_round_index_lines` | 1162 | §16.12 | 事件索引行 |

**外部自定义函数**（定义在别的模块，本文档摊开处）：

| 函数 | 定义处 | 本文档摊开节 | 一句话 |
|---|---|---|---|
| `TaskState.render` | `task.py:371` | §5.3 | 账本 → 文本（按节配额） |
| `_MODEL_SIDE_SECTIONS` | `task.py:159` | §5.3 | 进模型的 6 个节 |
| `_STATE_SECTION_PRIORITY` | `task.py:202` | §5.3 | 配额优先级 |
| `_fit_section` | `task.py:216` | §5.3 | 一节内保最新条目 |
| `state_render_budget` | `support.py:116` | §5.3 | 账本字符预算 8,000 |
| `segment_round_by_file` | `blocks/segment.py:206` | §5.3 | 轮 → 块（按文件） |
| `folded_messages` | `note.py:481` | §5.6 | 折过的轮的两级形态 |
| `render_note` | `note.py:459` | §5.6 | 段落档渲染 |
| `identity_card` | `routing.py:215` | §5.7 | 身份卡（Main 只路由） |
| `responsibility_lines` | `routing.py:186` | §5.7 | 全局职责表 |
| `executor_index_lines` | `views.py:633` | §5.7 | 执行者索引（事实态） |
| `_route_hint_lines` | `core.py:1026` | §5.7 | 路由依据 |
| `_touch_view_context` | `core.py:978` | §5.3 | 记 per-agent 观测 |
| `_runtime_reminder` | `support.py:222` | §6 | 机制信息信封 |

---

# §18 【附录 B】字段速查

## 18.1 `self.xxx` 字段（定义在 `core.py::__init__`）

| 字段 | 定义处 | 谁写 | 装配用它干嘛 |
|---|---|---|---|
| `self.rounds` | core:289 | 构造时从 `task.rounds` 拷；闭合追加 | 全部轮（含当前轮） |
| `self.current_round` | core:303 | 开轮设；`close_round` 置 None | 正在跑的那一轮 |
| `self.messages` | core:304 | 每步追加；开轮重置 | 当前轮的协议消息 |
| `self.system_prompt` | core:305 | 构造时设 | 人设 + 工具说明 |
| `self.task` | core:210 | 构造时设 | 持久任务（task.json） |
| `self.context_limit` | core:161（描述符） | 环境 / 显式传 | 模型窗口（紧急折叠用） |
| `self.last_context_estimate` | core:322 | `_assemble_messages`（assembly:62） | **水位触发的唯一口径** |
| `self._vision_ok` | core:199 | core:2068（首次被拒翻 False） | 发不发图 |
| `self._tools_running` | core:332 | core:1907/1911 | 判悬空尾形态 |

## 18.2 惰性字段（**不在 `__init__`**，用 `getattr` 兜底）

| 字段 | 首次写入 | 含义 |
|---|---|---|
| `self._thread_cache` | assembly:419 | `(轮号, 视图名)` → 传话行（轮内冻结） |
| `self._file_notice` | assembly:558 | 文件变更通知文本 |
| `self._file_notice_seq` | assembly:559 | 上面那条属于哪一轮 |

## 18.3 局部变量（**不是 `self` 字段**，容易找不到）

| 变量 | 定义处 | 含义 |
|---|---|---|
| `past` | assembly:104 | 除当前轮外的所有轮 |
| `view_name` | assembly:109 | 本轮归谁 |
| `state_render` | assembly:112 | 账本文本 |
| `fork_base` | assembly:130 | fork 基线（None = 不走 fork 路） |
| `view_msgs` | assembly:156 | 历史消息（段落/原文） |
| `organized_rounds` | assembly:157 | **残留**：append 了但没人读 |
| `prev_was_compact` | assembly:171 | 上一轮是不是段落档（补缝用） |
| `prev_compact_tail` | assembly:170 | 上一已整理轮的收尾 `tool_call` |
| `block` | assembly:231 | 信封的行列表 |
| `ledger` | assembly:161 | **死代码**：算了没人读 |

## 18.4 轮 dict 字段（`self.rounds` 里每个轮）

| 轮字段 | 谁写 | 装配用它干嘛 |
|---|---|---|
| `seq` | 开轮 | 轮号 |
| `user_input.original` / `.normalized` | 开轮 | 用户原话 / 意图 |
| `events` | 每步 | 事件原文 |
| `end_state` | 闭合 | `"open"` 不进历史 |
| `active_view` | 路由（转交写 ID、补判写名字） | 这一轮归谁 |
| `note` / `note_segments` | 结算 | 每轮一段话（+分段） |
| `note_state` | 结算 | `"done"` 才进段落档 |
| `folded` | 折档 | `"users"` = 二级折叠 |
| `route_handoff` | 路由 | 转交说明 |
| `org_state` / `org_generation` / `refined_index` / `block_summaries` | 旧 org | **历史数据兼容** |

---

# §19 已确认的三处问题（读代码时留意）

| # | 位置 | 问题 | 建议 |
|---|---|---|---|
| 1 | assembly:90/100 | **`force_full` 是死参数**：没有调用点，docstring 说的"跳过视图分化分支"已删 | 删参数 |
| 2 | assembly:161–168 | **`ledger` 算了没人读**：`lifecycle_module`（9 行）只为它存在 | 连 import 一起删 |
| 3 | assembly:157 + 198 | **`organized_rounds` append 了没人读**：旧口径残留 | 删变量 |
| 4 | assembly:305/306 | managed 路同时传 `block` 和 `state_render`，后者被忽略 | 删冗余实参 |
| 5 | assembly:370–376 | **`file_map` 恒空**：V4 不注入文件地图，`if file_map` 永假 | 确认后删 |
| 6 | assembly:471–481 | **`active_view` 形态不统一**（转交写 ID、补判写名字）→ `_fork_baseline` 的裸字符串比较会漏判 | 统一形态（或比较时两种都认） |
| 7 | routing.py:134 | 注释写"兜底 `"A"` = 主 agent"，代码是 `MAIN_AGENT_ID = "Main"` | 改注释 |
