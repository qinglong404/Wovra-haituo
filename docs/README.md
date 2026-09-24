# Wovra 文档索引（按机制状态分类）

> 本文把 `docs/` 下所有文档按**机制状态**归类，每篇一句话说明它讲什么、现在还有没有用。
> 分类口径（2026-09-22 代码审查后整理）：
>
> - **现状** = 描述现行 V4 机制 / 仍在维护的活文档；
> - **淘汰** = 描述已被取代或删除的机制（对照组、V1–V3、旧整理/旧分裂路线）——保留作历史与取证，**不按它实现**；
> - **规划** = 意图存档 / 设计稿，尚未实现或部分实现；
> - **记录** = 实验样本、会话日志、已合并的修复记录——一次性取证，不再更新。

**入门顺序**：先读 [architecture-status.md](architecture-status.md)（代码级现状 + 死代码清单）→
[context-management-v4-intent.md](context-management-v4-intent.md)（V4 机制）→
[organization-split-explained.md](organization-split-explained.md)（V4 整理/分域通俗版）→
[worklog-20260911.md](worklog-20260911.md)（工程日志，按需查）。

---

## 现状（现行机制）

| 文档 | 一句话 |
|---|---|
| [architecture-status.md](architecture-status.md) | **代码级现状审查**：现行机制清单、仍残留清单、待办（本文档体系的地图） |
| [code-reading-guide.md](code-reading-guide.md) | **代码阅读理解指南**：按运行主线导航，标注深读/浅读，两小时通读路径 |
| [../jiangjie/README.md](../jiangjie/README.md) | **逐行解读总纲**：全项目非测试代码逐行解读的索引与阅读顺序（jiangjie/ 目录） |
| [worklog-20260911.md](worklog-20260911.md) | 工程日志：每批改动的动机/证据/回滚方式，随工作**追加**不重写 |
| [context-management-v4-intent.md](context-management-v4-intent.md) | **V4 上下文模型（已实现，现行）**：取消重组，共享叙事 + 文件归属；原本是"草稿待拍板"，现已全线落地 |
| [organization-split-explained.md](organization-split-explained.md) | V4 整理与分域流程的通俗版（每轮一段话 + 分域画树） |
| [context-runtime-round-walkthrough.md](context-runtime-round-walkthrough.md) | **一轮一轮的推演**（助手读码后的理解，含例子与自查表；供用户核对——口径以用户为准） |
| [cache-layout-intent.md](cache-layout-intent.md) | 缓存前缀布局：两条硬线（前缀纪律、tools 恒定），仍适用 |
| [frontend-visualization-plan.md](frontend-visualization-plan.md) | 前端可视化规划与接口契约：webui 已实现（含分裂结构树画布） |
| [todo-milestone-tool.md](todo-milestone-tool.md) | todo 阶段/工作项工具设计（已实现） |
| [maint-progress-command-20260911.md](maint-progress-command-20260911.md) | `wovra maint` 维护进度命令（已实现） |
| [next-stage-intent.md](next-stage-intent.md) | 下一阶段意图存档（活文档；部分已随 V4 落地，未落地部分见"规划"） |

## 淘汰（历史机制，保留作取证）

| 文档 | 一句话 | 被什么取代 |
|---|---|---|
| [dead-code-review.md](dead-code-review.md) | 死代码三步清理清单（**已执行完毕**，2026-09-22）：留作方法记录——审查口径、误判点、以及"只做静态审查会漏掉仪器已坏"的教训 | 已执行，勿照它再删一遍 |
| [context-management-v3.md](context-management-v3.md) | V3 机制基线（org→split 串行、按域视图装配、文件地图） | V4（`context-management-v4-intent.md`） |
| [context-differentiation-runtime.md](context-differentiation-runtime.md) | 上下文分化运行时（Level 1 已实现）；**V4 取消按域重组后，"视图物化"部分已被取代，读前先看 V4 文档**（2026-09-24 docs 审计：由"现状"挪入"淘汰"，保留作取证） | V4（`context-management-v4-intent.md`） |
| [context-management-explained.md](context-management-explained.md) | V2 通俗讲解版 | V3 → V4 |
| [context-runtime-v2.md](context-runtime-v2.md) | V2 设计定稿 | V3 → V4 |
| [context-runtime-experiment.md](context-runtime-experiment.md) | V1 对照组实验设计 | 对照组已删 |
| [round11-context-experiment.md](round11-context-experiment.md) | 三代机制实验报告（结论仍被引用，机制本身已换代） | V4 |
| [managed-vs-baseline-11rounds.md](managed-vs-baseline-11rounds.md) | managed vs baseline 对照数据 | baseline 模式已删除 |
| [org-experiment-minecraft.md](org-experiment-minecraft.md) | 组织运行时首战（Minecraft A/B） | 组织层重构 |
| [org-product-28rounds.md](org-product-28rounds.md) · [org-product-35rounds.md](org-product-35rounds.md) | 旧整理产物全量样本 | 整理停用（V4 改轮闭合结算） |
| [org-prompt-v1.md](org-prompt-v1.md) · [org-prompt-v2.md](org-prompt-v2.md) | 旧整理提示词 v1/v2 | org 停用 |
| [block-tags-v1.md](block-tags-v1.md) | 块标签定义 v1.1 | V4 取消块地图/块归属 |
| [first-organization-sample.md](first-organization-sample.md) · [first-split-analysis-sample.md](first-split-analysis-sample.md) | 首次整理/分裂实测样本 | org 停用、分裂改画树 |
| [append-mode-organization-input.md](append-mode-organization-input.md) · [append-mode-organization-sample.md](append-mode-organization-sample.md) · [block-detail-organization-sample.md](block-detail-organization-sample.md) | 追加式整理输入/输出存档 | org 停用 |
| [file-block-structure-20260909-181052-643355.md](file-block-structure-20260909-181052-643355.md) | 块结构样本 | V4 取消块结构主线 |
| [split-plan-v1.md](split-plan-v1.md) | 分裂方案 v1（块地图输入） | V4 分域只画活性文件树 |
| [split-assembly-plan.md](split-assembly-plan.md) | 分裂视图物化+路由设计稿 v4 | V4 取消按域重组（无物化视图） |
| [split-reassembly.md](split-reassembly.md) | 分裂产物重组验证 | V4 取消重组 |
| [organization-runtime-v1.md](organization-runtime-v1.md) | 组织运行时 V1（多 Agent） | 上下文分化（单运行时分流） |
| [notes-contract-rehearsal-20260917.md](notes-contract-rehearsal-20260917.md) | 新整理契约练兵（v1→v7 演进） | 契约 v7 已固化进 note 机制（参考价值保留） |
| [self-check-report-20260917.md](self-check-report-20260917.md) | 能力自检报告（一次性） | — |
| [session-log-20260907.md](session-log-20260907.md) · [session-log-20260908-09.md](session-log-20260908-09.md) | 早期会话日志（续跑指南） | 已被 worklog 取代 |
| [思考内容与AI对话.md](思考内容与AI对话.md) · [结构化.md](结构化.md) · [讨论v2.md](讨论v2.md) | 早期对话/结构讨论原始记录 | 已被设计文档取代 |

## 规划（未实现 / 意图存档）

| 文档 | 一句话 |
|---|---|
| [preflight-planning-intent.md](preflight-planning-intent.md) | 开工前规划闸门（开放话题先规划、经用户审批再动手）——**未实现** |
| [zcode-borrowings.md](zcode-borrowings.md) | ZCode 成熟 harness 借鉴清单——意图存档，未排期 |
| [next-stage-intent.md](next-stage-intent.md) 的未落地部分 | 独立任务评估、重度场景验证等（见 README「Roadmap」） |

## 记录（已合并的修复/调研，不再更新）

| 文档 | 一句话 |
|---|---|
| [cli-bg-move-fixes-20260911.md](cli-bg-move-fixes-20260911.md) | CLI 后台命令 + move_file 摩擦修复（已合并） |
| [no-ack-on-runtime-injection-20260911.md](no-ack-on-runtime-injection-20260911.md) | 运行时注入不做确认性回复（已合并） |
| [safety-escape-fix-authorization-20260911.md](safety-escape-fix-authorization-20260911.md) | 安全层误伤修复 + 越界授权（已合并） |
| [tool-feedback-fixes-20260911.md](tool-feedback-fixes-20260911.md) | 文件工具误用反馈修复（已合并） |
| [venv-usability-prompt-reconcile-20260911.md](venv-usability-prompt-reconcile-20260911.md) | venv 可用性 + 提示词对账（已合并） |
| [web-tooling-research-20260913.md](web-tooling-research-20260913.md) | 免费爬虫/网络检索方案调研（结论已进 web 工具链） |

---

## 分类维护纪律

- 新机制落地时：改对应 intent 文档状态（"草稿待拍板"→"已实现/现行"），在索引里挪到"现状"。
- 机制被取代时：**不删文档**，在索引里挪到"淘汰"，标题加 `（历史）` 前缀，正文顶部加状态横幅。
- 取证脚本与样本文档一律保留（用户口径："测试脚本，不要删"）。
