"""给 docs/ 下全部文档插入统一的"文档状态"横幅（现状/淘汰/规划/记录）。
用法：.venv/bin/python scripts/doc_status_banner.py
幂等：已有横幅的跳过；无标题的文档在前置横幅。分类映射在文件内 MAP。
"""
import sys
import pathlib, re

DOCS = pathlib.Path("docs")
# (文件名, 分类, 一句话)
MAP = {
    # 现状
    "architecture-status.md": ("现状", "代码级现状审查：现行机制/死代码/待办（本文档体系的地图）"),
    "worklog-20260911.md": ("现状", "工程日志，随工作追加不重写"),
    "context-management-v4-intent.md": ("现状", "V4 上下文模型，已实现现行"),
    "organization-split-explained.md": ("现状", "V4 整理与分域流程通俗版"),
    "cache-layout-intent.md": ("现状", "缓存前缀布局两条硬线，仍适用"),
    "frontend-visualization-plan.md": ("现状", "前端可视化规划+接口契约，webui 已实现"),
    "context-differentiation-runtime.md": ("现状", "上下文分化运行时；视图物化部分已被 V4 取代"),
    "todo-milestone-tool.md": ("现状", "todo 阶段/工作项工具，已实现"),
    "maint-progress-command-20260911.md": ("现状", "wovra maint 维护进度命令，已实现"),
    "next-stage-intent.md": ("现状", "下一阶段意图存档（活文档）"),
    # 淘汰
    "context-management-v3.md": ("淘汰", "V3 机制基线，被 V4 取代（保留作历史基线）"),
    "context-management-explained.md": ("淘汰", "V2 通俗讲解版，被 V3/V4 取代"),
    "context-runtime-v2.md": ("淘汰", "V2 设计定稿，被 V3/V4 取代"),
    "context-runtime-experiment.md": ("淘汰", "V1 对照组实验设计，对照组已删"),
    "round11-context-experiment.md": ("淘汰", "三代机制实验报告（结论仍被引用）"),
    "managed-vs-baseline-11rounds.md": ("淘汰", "managed vs baseline 对照数据，baseline 已删"),
    "org-experiment-minecraft.md": ("淘汰", "组织运行时首战实验（V1）"),
    "org-product-28rounds.md": ("淘汰", "旧整理产物样本（28 轮）"),
    "org-product-35rounds.md": ("淘汰", "旧整理产物样本（35 轮）"),
    "org-prompt-v1.md": ("淘汰", "旧整理提示词 v1"),
    "org-prompt-v2.md": ("淘汰", "旧整理提示词 v2"),
    "block-tags-v1.md": ("淘汰", "块标签定义 v1.1，V4 取消块地图"),
    "first-organization-sample.md": ("淘汰", "首次水位整理实测样本"),
    "first-split-analysis-sample.md": ("淘汰", "首次分裂分析实测样本"),
    "append-mode-organization-input.md": ("淘汰", "追加式整理输入存档"),
    "append-mode-organization-sample.md": ("淘汰", "追加式整理样本"),
    "block-detail-organization-sample.md": ("淘汰", "块细节描述形态存档"),
    "file-block-structure-20260909-181052-643355.md": ("淘汰", "块结构样本"),
    "split-plan-v1.md": ("淘汰", "分裂方案 v1（块地图输入），V4 只画活性文件树"),
    "split-assembly-plan.md": ("淘汰", "分裂视图物化+路由设计稿，V4 取消按域重组"),
    "split-reassembly.md": ("淘汰", "分裂产物重组验证，V4 取消重组"),
    "organization-runtime-v1.md": ("淘汰", "组织运行时 V1（多 Agent），被上下文分化取代"),
    "notes-contract-rehearsal-20260917.md": ("淘汰", "新整理契约练兵（契约 v7 已固化进 note 机制）"),
    "self-check-report-20260917.md": ("淘汰", "能力自检报告（一次性）"),
    "session-log-20260907.md": ("淘汰", "早期会话日志，已被 worklog 取代"),
    "session-log-20260908-09.md": ("淘汰", "早期会话日志，已被 worklog 取代"),
    "思考内容与AI对话.md": ("淘汰", "早期对话记录"),
    "结构化.md": ("淘汰", "早期结构讨论记录"),
    "讨论v2.md": ("淘汰", "早期讨论记录"),
    # 规划
    "preflight-planning-intent.md": ("规划", "开工前规划闸门，未实现"),
    "zcode-borrowings.md": ("规划", "ZCode 借鉴清单，意图存档未排期"),
    # 记录
    "cli-bg-move-fixes-20260911.md": ("记录", "CLI 后台命令+move_file 修复（已合并）"),
    "no-ack-on-runtime-injection-20260911.md": ("记录", "运行时注入不做确认性回复（已合并）"),
    "safety-escape-fix-authorization-20260911.md": ("记录", "安全层误伤修复+越界授权（已合并）"),
    "tool-feedback-fixes-20260911.md": ("记录", "文件工具误用反馈修复（已合并）"),
    "venv-usability-prompt-reconcile-20260911.md": ("记录", "venv 可用性+提示词对账（已合并）"),
    "web-tooling-research-20260913.md": ("记录", "免费爬虫/检索方案调研（结论已进 web 工具链）"),
}

def banner(cat, note):
    return f"\n> [!IMPORTANT]\n> **文档状态：{cat}** — {note}\n"

for name, (cat, note) in MAP.items():
    p = DOCS / name
    if not p.exists():
        print(f"MISSING {name}")
        continue
    text = p.read_text(encoding="utf-8")
    # 找第一个标题行
    m = re.search(r"^(# .+)$", text, flags=re.M)
    if not m:
        print(f"NO-TITLE {name}")
        continue
    # 若已带状态横幅则跳过（防重复）
    if "**文档状态：" in text:
        print(f"SKIP (has banner) {name}")
        continue
    title = m.group(1)
    new = text[:m.start()] + title + banner(cat, note) + text[m.end():]
    p.write_text(new, encoding="utf-8")
    print(f"OK {name} -> {cat}")
