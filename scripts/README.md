# scripts/ 索引（常驻仪器与取证脚本）

> 纪律（AGENTS.md §0）：**先查这里再动手写新脚本**——同一测量不写第二遍。
> 取证脚本一律保留不删；反复用得到的固化成常驻仪器；输出只打结论（≤20 行）。
> 运行统一用 `uv run --no-sync python scripts/<name>.py`（个别脚本写 `.venv/bin/python`，同样可跑）。

## 一、健康体检（先跑这些）

- **maint_health.py** —— 维护健康体检（装配地板/折叠档/缓存命中/账本体量/域视图）。入口：`maint_health.py [task_id]`。常驻。
- **authz_health.py** —— 授权清单体检：`.wovra/authorized-paths.json` 越界边界现状。常驻。
- **probe_search_backends.py** —— 检索后端（web_search/web_fetch）可用性一条命令看清。常驻。
- **probe_tool_status.py** —— 工具结果成败判定（新权威口径 vs 旧误判）。常驻。
- **probe_serve_latency.py** —— 在跑 serve 各接口响应时间（"一直加载中"判据）。常驻。
- **probe_live_chunks.py** —— 在跑 serve 的真实直播分片流（直播 bug 取证）。常驻。
- **probe_cache_hits.py** —— 缓存命中审计：哪些 miss 是浪费的（零 LLM）。常驻。
- **probe_claim_durability.py** —— 公共文件认领能否活过「下一批分裂/下一次加载」。常驻。
- **route_replay.py** —— 路由规则在历史轮上离线回放（命中率/误转）。常驻。

## 二、webui 前端六件套（每批前端改动收尾必跑）

- **webui_syntax_check.py** —— 内联 `<script>` 逐块编译检查（语法）。
- **webui_html_check.py** —— HTML 解析陷阱检查（浏览器能不能解析）。
- **webui_static_check.py** —— 静态体检（重复 id、遗留调试等）。
- **webui_render_check.py** —— Node 里真跑渲染函数核对产出 HTML（60 场景，权威）。
- **webui_status_sync.py** —— 前端成败判定表与 Python 侧同步核对。
- **webui_attach_check.py** —— 前端附件条核对（粘贴内容/文件/图片转附件）。
- **webui_preview.py** —— 生成前端"看真容"预览页（纯本地，零 LLM）。
- **probe_ctxbar_visual.py / probe_status_visual.py** —— 顶部上下文条/成败徽标**真浏览器截图**视觉核对（界面验收纪律）。

## 三、缓存 / 上下文成本

- **cache_ttl_probe.py** —— 缓存 TTL 存活曲线（把 WOVRA_CACHE_TTL 从猜想变数字）。
- **d_e_forensic.py** —— A/D/E 组缓存法医（逐调用时长重建 + TTL 拟合）。
- **probe_prefix_drift.py** —— 前缀分叉定位：同一轮相邻两步在第几个字节分叉。
- **probe_settlement_cost.py** —— 结算调用该喂什么的缓存账探针。
- **probe_max_tokens.py / max_output_probe.py** —— 端点输出预算（max_tokens 不传 vs 显式）。
- **replay_context_cost.py** —— 同一轨迹 managed/baseline 历史携带成本回放。
- **synthetic_heavy_replay.py** —— 合成数百轮长会话，三种上下文策略逐轮回放累计账目。
- **realdata_three_mechanisms.py** —— 真实生产轨迹（29轮/606步）× 四种策略账目对照。

## 四、整理 / 分裂 / 路由管线

- **file_block_structure.py** —— 按文件分块 + 生命周期标签 → 结构化格式（辅助整理）。
- **label_blocks.py** —— 对真实会话块做 LLM 语义标注（路由式摘要 + 大类归类）。
- **render_blocks.py** —— 历史会话按 Block 结构化渲染（机制一离线检查）。
- **migrate_blocks_v3.py** —— v1 粗分块刷成 v3（默认预演，`--apply` 落盘）。
- **org_test_28.py** —— 181052 会话前 28 轮真实整理测试（`--dry` 只生成不调 LLM）。
- **split_test.py** —— R1–R28 跑 org → split 串行的分裂管线真实测试。
- **split_rehearsal.py** —— 会话副本上真跑一次维护（整理+分裂）看产物落地。
- **resplit_session.py** —— 重跑某会话的分裂并替换结果（`--drop-round N` 删轮重测出口）。
- **requeue_split_batch.py** —— 已整理但产物被拒/过期的批次回入水位（卡死会话恢复）。
- **reassemble_test.py** —— 分裂产物按 domains 重组验证（拼子 agent 上下文）。
- **rehearse_split_live_files.py** —— V4 分裂演练：只按活性文件画结构树。
- **rehearse_subagent_append.py** —— 分裂后子 agent 追加式压缩演练。
- **rehearse_round_notes.py** —— 新整理契约（V4）在会话副本真跑一次"写"。
- **probe_v4_live.py** —— V4 成品验证：副本上真跑一轮，打印新链路动作。
- **probe_split_watermark_indexerror.py** —— promote 时吞掉的 IndexError 复现。
- **probe_context_after_split.py** —— 分裂后重组上下文（走与仪器同一条调用）。
- **probe_agent_ledger_divergence.py** —— 轮/步归属账本对账（只读）。
- **probe_round_vs_file_ownership.py** —— 文件块归属 vs 轮归属关系（只读）。
- **probe_round_note_live.py** —— 水位处攒批结算真跑（一批轮一次调用）。
- **probe_round_narration.py** —— 某轮事件内容：过程发言是否跨步重复。
- **probe_file_change_notice.py** —— "读过的文件被改"渲染成注入通知（零 LLM）。

## 五、提交纪律（并行会话共存）

- **git_stage_hunks.py** —— 只把自己那部分 hunk 写进索引（按关键词分类）。
- **maint_stage_web_section.py** —— worklog 只暂存"我这一节"。
- **maint_worklog_tool.py** —— worklog 按节暂存 + 节序整理。
- **probe_index_compiles.py** —— 提交前最后一闸：索引里每个改过的 .py 能编译。
- **probe_index_contents.py** —— 核对索引里本节改动是否齐全（防关键词误伤漏 hunk）。
- **probe_index_eol.py** —— 索引与 HEAD 行尾状态（防 CRLF 污染）。

## 六、授权 / 安全 / 越界

- **probe_cmd_escape.py** —— 安全层命令检测逐项复现（git commit 误拦定位）。
- **probe_workspace_bind.py** —— 会话工作区绑定与越界读取取证。
- **probe_save_race.py** —— 并发保存竞态证明（固定 tmp 名 + replace 会炸，修后不炸）。

## 七、会话 / 数据 / 迁移 / 外部取证

- **migrate_agent_ids.py** —— 老会话 Agent ID v1（A）→ v2（Main）全量迁移。
- **f_session_analysis.py** —— F 组会话逐调用分析（命中率/前缀/org 触发/TTFT）。
- **acceptance_long_session.py** —— 长会话免费验收（真实装配/维护链，零 API）。
- **probe_live_cards_realdata.py** —— 真实轮全部事件喂渲染函数，数工具卡。
- **probe_uncovered_files.py** —— "未覆盖文件"分成两类（曾是活性 vs 历史）。
- **probe_eye_e2e.py** —— 眼睛端到端（真实 API：screenshot + view_image 见像素）。
- **probe_vision_channel.py** —— 当前端点多模态通道能力探测。
- **probe_endpoint.py** —— 新端点最小请求，逐 chunk 到达时间（缓冲/挂流区分）。
- **probe_github_stars.py / probe_pypi_meta.py** —— GitHub star 数 / PyPI 包元数据取证。

## 八、一次性取证（保留不删，勿当常用入口）

- **diag_view_assembly_buckets.py / diag_view_isolation_leak.py / diag_view_material_copy.py / diag_view_watermarks.py** —— 域视图诊断（装配体量/隔离泄漏/水位为空）。
- **demo_output_pointer.py** —— 演示"大输出不进上下文但可定位、可全取、不丢信息"。
- **probe_index_eol.py 等 probe_*** —— 已在上面分组的一次性探针，用完保留。

## 自检

- **selfcheck.py** —— 工具链自检（环境侧自动读数 + 工具侧清单），见该文件头。
- **worklog_index.py** —— worklog § 目录索引（`--latest N` / `--pattern 关键字`）。
