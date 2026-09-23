# 上下文与分域：V4 的流程到底是怎么跑的（通俗版）
> [!IMPORTANT]
> **文档状态：现状** — V4 整理与分域流程通俗版


> 面向读者：想搞清机制、但不打算逐行读代码的人。写法是"讲人话 + 举例子"，
> 每个结论都能在代码里找到出处（关键处标了 `文件:行号`）。
> **本文 2026-09-22 按 V4 现状重写**：V3 的"整理（org）→ 分裂（split）串行两阶段 + 按域视图"
> 已被 V4 取代——整理停用（改为**每轮一段话**）、分裂只**按活性文件画树**、
> 所有 agent 看**同一份共享历史**（取消按域重组）。想看旧口径去
> `docs/architecture-status.md` §2（淘汰清单）和 git 历史。

---

## 0. 一张全景图

```
用户一轮一轮地聊
      │  每轮 = 一次输入 → 干完 → 回答；轮闭合成一句话（note）
      ▼
 水位处（默认 10 万 tok）触发的维护，其实只有两件事：
  ① 轮闭合结算：把"这一轮干了什么"写成一段话（note），追加进共享历史
  ② 分域（split）：按**活性文件**问模型"画一棵结构树"——满了才分、分得开才分
      │
      ▼
  各 agent 看什么？
  ├─ 没分域：只有 Main，看共享历史（段落档 + 近期原文）
  ├─ 分域后没激活：子 agent 共享同一份历史（零成本待命）
  └─ 分域后激活（fork）：子 agent = 自己 fork 后未折的轮全量 + 其余段落
      │
      ▼
  水位继续涨：先折档（老轮变段落），子 agent 满了就回落（重建为
  "当前公共上下文 + 自己的职责"）
```

三个词先记住：

| 词 | 一句话 |
|---|---|
| **note（一段话）** | 轮闭合时把整轮压成一段话（用户要什么 → 干了什么 → 卡在哪 → 结论），追加进共享历史 |
| **分域** | 水位到了、且活性文件按同轮共现能分成 ≥2 簇时，让模型画一棵结构树；产物 = 建子 agent |
| **fork（激活）** | 子 agent 第一次真正干活 = 与共享历史分离，之后它看"自己的轮全量 + 别人的段落" |

一个必须先说的口径（2026-09-13 用户纠正，V4 不变）：**多 agent 是分域的自然产物，
本质是单 agent 分流（主 agent 把活分出去），不是多个 agent 同步并行。**

---

## 1. 地基：轮 → 一段话（note）

**轮（round）**：一次用户输入到回答完成。V3 的"块（block）"结构退居后台
（`blocks/` 的 `segment_round_by_file` 仍用于文件生命周期账本，但**不再进模型输入**）。

V4 的核心写机制是 **note**（`agent/note.py`，结算入口 `_settle_round_notes_of_round`，
`maintenance.py:600` 一带）：

- **分域前**：水位处**攒批结算**——一批未结算轮一次调用，一批一次（`_maybe_organize_batch`，
  `maintenance.py:322`）。
- **分域后**：**一轮一结算**（每轮闭合处 `close_round` → `core.py:1368`），一轮多 agent 就
  每段一条（`note_segments`）。
- 结算产物 = 用户原话 + 一句话（做了什么/卡在哪/结论）+ 失败原因；写入共享历史，**尾部追加**，
  不改历史字节（缓存前缀纪律）。

**写节奏就是分层**（§5.2 用户口径）：不另设"压缩阈值"机制——分域前一批一次、分域后一轮一次。

---

## 2. 什么时候触发维护

两道闸门（`_maybe_organize_batch`，`maintenance.py:322-403`）：

1. **水位**：`last_context_estimate ≥ WOVRA_ORG_WATERMARK`（默认 100,000 tok）——注意口径是
   "最近一次装配的估算"，不是"未整理积压量"；
2. **宽限 + 冷却**：前 3 轮全豁免（`<=`）；两次维护之间至少安静 3 轮（`<=`，2026-09-12 口径更正）。

触发即**异步**（用户 2026-09-17 口径："异步吧"）：批次冻结、交给后台线程，跑完由
`_catch_up_after_maintenance` 阻塞补齐维护期间聊过的新轮。

---

## 3. 结算：轮闭合那一件事

`close_round` 的收尾顺序（`core.py:1385-1406`，V4 全部主线）：

```
① 结算本轮 note（一轮一段话）
② 新建 agent 没自报职责 → 用本轮段落兜底
③ 阶段锚点回填
④ _maybe_organize_batch：水位到了 → 攒批结算（异步入队）
⑤ _settle_after_maintenance：产物即时生效（分域产物就绪即落）
⑥ _advance_fold_line：水位到了 → 老轮折成段落
⑦ _maybe_fall_back_to_public：子 agent 满了 → 回落
⑧ _refresh_view_observations：各 agent 的观测量重算（界面数字不再慢一拍）
```

折档（⑥，`_advance_fold_line`，`maintenance.py:1026`）：`_fold_plan` 纯函数选轮
（公共线内容到 **40% 水位**就折：**只保留最近 50 轮**，更早的轮降成"只留用户输入"）；
只在轮闭合处推进（轮内冻结）；
折过的轮对**谁都**进段落（共享那份和 fork 基线同一把尺子）。

回落（⑦，`_maybe_fall_back_to_public`，`maintenance.py:2819`）：子 agent `ctx_cur ≥ 水位` →
把它的 `forked_at` 推到当前轮，重建为"当前公共上下文 + 自己的职责"；公共线 ≥40% 水位时先折一次
早期内容给它留余量。2026-09-21 修过接线（`just_closed`：此前 `closed[-1]` 是未定义变量，
`NameError` 被 `except: pass` 吞掉，回落机制一直是死的）。

---

## 4. 分域：只按活性文件画树

V4 分域（`_maybe_split_v4`，`maintenance.py:906` → `_split_rounds`，`maintenance.py:1964`）：

**分不分由代码判**（`_split_go`，`maintenance.py:849`，2026-09-20 用户口径："拆不拆由代码判，
满了才拆、分不开不拆，模型只画树"）：

1. **有谁满了**：某条工作线的装配体量 ≥ 水位（`_view_assembly_watermarks` 同一把尺子）；
2. **分得开**：那条线名下的**活性文件**按**同轮共现**能连成 ≥2 簇（从没在同一轮一起动过的
   文件才是两摊活；同进同出只是一摊活被细分，不拆）。

判"要分"时，喂给模型的输入**只有活性文件**（路径 + 首行说明 + 同现关系 + 既有域树），
没有块地图、没有视图水位（`_split_live_prompt`，`maintenance.py:2027`）。模型只画一棵结构树，
产物 = 域树 + 每个活性文件作为叶子（少一个就拒收整批）。

落地是**增量演进**（`_land_domains_incremental`，`maintenance.py:2671`，2026-09-17 用户口径
"名字即身份"）：按**名字**匹配既有条目就地更新（保留 id 与身份），新名字才发新 id
（最小空闲字母），**不退休任何既有条目**——树只长不改。

---

## 5. 各 agent 看到什么（V4 取消按域重组）

V4 的关键决定（2026-09-17 起）：**不再按域重切历史**——所有 agent 看同一份共享历史
（`_assemble_messages_impl`，`assembly.py:91`）。装配时按角色裁剪：

| 角色 | 看到什么 |
|---|---|
| **Main（主 agent）** | 共享历史，且闭合轮按**段落**渲染（它只做路由，不背别人工作的原文，`router_only`，`assembly.py:188`） |
| **未激活的子 agent** | 同一份共享历史（零成本待命；`ctx_cur` 显示"未激活"） |
| **已激活（fork）的子 agent** | 自己 fork 后**未折**的轮全量 + 其余轮段落（`_fork_baseline`，`assembly.py:509`） |

尾部信封（每轮追加、不在历史里）：todo（按 agent 分）+ 全局职责表 + 执行者索引 + 传话
（`_thread_lines`，轮内冻结的收件箱，送达即清）。身份卡/职责表/执行者索引只在
**分域确实发生过**时注入（`_split_happened`，`assembly.py:481`）。

---

## 6. 数字速查（实测/默认值）

| 项 | 值 | 出处 |
|---|---|---|
| 水位 | 100,000 tok（`WOVRA_ORG_WATERMARK`） | `support.py:63` |
| 折叠触发 / 保留窗口 | 公共线到 40% 水位 / 最近 `WOVRA_FOLD_KEEP_ROUNDS`（默认 50）轮 | `support.py` |
| 宽限 / 冷却 | 3 轮 / 3 轮（都 `<=`） | `support.py:68/73` |
| 回落线 | 子 agent `ctx_cur ≥ 水位`；公共 40% 线先折 | `maintenance.py:2828-2843` |
| 上下文窗口 | 模型窗口（默认 1M，`WOVRA_CONTEXT_LIMIT`） | `support.py:53` |
| 分域触发 | 某线装配体量 ≥ 水位 且 活性文件 ≥2 簇 | `_split_go` |

---

## 7. 诚实的边界（现在没做的）

- **并行执行**：仍是单 agent 分流，不是多 agent 并行（真并行时公共段才需要瘦身，§12 待定）。
- **独立任务评估** / **开工前规划闸门**：未实现（见 README Roadmap 与 `preflight-planning-intent.md`）。
- **分域产物只增不改**：落地已是增量演进，但 `_merge_same_name_domains` /
  `_merge_never_apart_domains` 仍在（用户已拍板要删，见 `architecture-status.md` §3.2）。

---

## 8. 想去代码里对照，从哪下手

按"读一条主线"的顺序：

1. 装配主线：`assembly.py::_assemble_messages_impl`（91）→ `_fork_baseline`（509）→
   `_render_compact/_render_collapsed`（1213/1273，只处理历史 org 轮）；
2. 轮闭合：`core.py::close_round`（1343 一带）；
3. 维护：`maintenance.py::_maybe_organize_batch`（322）→ `_settle_round_notes` →
   `_advance_fold_line`（1026）→ `_maybe_fall_back_to_public`（2819）；
4. 分域：`_maybe_split_v4`（906）→ `_split_go`（849）→ `_split_rounds`（1964）→
   `_land_domains_incremental`（2671）；
5. 观测：`core.py::_refresh_view_observations`（947）→ `serve.py::_shared_views_payload`（1264）。

### 一页话总结

V4 = **一个共享历史**（每轮一段话，追加写、水位折档、子 agent 满了回落）＋
**按活性文件画树分域**（代码判分不分、模型只画树、落地只增不改）＋
**fork 基线**（激活的子 agent 自己干的轮全量、其余段落）。没有按域重组，没有视图物化，
没有 org 整理管线——那些是 V3，代码里还有残留但生产不再走（见 `architecture-status.md` §2）。
