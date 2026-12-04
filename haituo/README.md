# Wovra Workdesk · 海拓 AI 2.0

伙伴替商机拓展人员在 9 个业务系统之间，把一条商机从「对方回复」推进到「出差落地」，人只在 4 个关键节点拍板。理解交给海尔 HiAgent，编排建在本仓库 Wovra 的任务模型上。

本目录是参赛作品「海拓 AI 2.0」的源码，在本仓库以 Wovra Workdesk（企业智能工作台）的名字发布。两者代码相同，只是名字不同：`node build.mjs` 生成 Wovra Workdesk 版，`node build.mjs --brand=haitop` 生成参赛版。商机、邮箱、日历、商旅、出行、OA、通讯、会议、财务 9 个系统都是模拟接口，人名、公司和数据均为虚构。方法说明见 [METHOD.md](METHOD.md)。

## 打开就能看

- 双击「打开离线网页.cmd」，或用浏览器直接打开 `public/index.html`，不需要网络。
- 宽屏窗口是演示舞台：左边是手机界面，右边是伙伴的航迹、Wovra 任务和事件账本；窄窗口只显示手机。也可以在地址后加 `?view=stage` 或 `?view=phone` 指定。
- 右上「自动演示」会从头带字幕播一遍完整流程，约 2 分钟。

## 演示流程

| 段 | 伙伴做什么 | 你拍板 |
| --- | --- | --- |
| 回复研判 | 读供应商回复，判断意向，抽取时间、地点、议题；每条结论附邮件原文，邮件没提的标「待确认」 | 同意约见 |
| 洽谈准备 | 查 14 天日程避开冲突，调企业档案，生成洽谈背景、议程、风险提示和邀约草稿 | 审阅后发邀约 |
| 差旅协同 | 按差旅标准给出 3 个航班和 3 家酒店；确认后出票、约接送、填 OA、通知上级、约会议、预填报销、写日历 | 确认机酒方案 |
| 改期自愈 | 对方来信改期：比对新旧时间并附原文，评估 7 处影响，给出两个方案，选定后逐项调整 | 选改期方案 |

相比初版（`reference/海拓.html`），2.0 新增了 Wovra 任务与事件账本、HiAgent 在线网关与离线规则双引擎、带原文依据的研判、改期自愈、宽屏演示舞台与自动演示，以及按环节累计的价值计量。

## 在线模式（海尔 HiAgent）

需要 Node.js 22 或更新版本，并且能访问 HiAgent（测试环境只在海尔内网可达）。

1. 复制 `.env.example` 为 `.env`，填写 `HIAGENT_APP_KEY`、`HIAGENT_API_KEY` 和访问码 `HAITOP_ACCESS_CODE`。
2. 运行 `node --env-file=.env server.mjs`。Windows 也可以在 PowerShell 7 里运行 `./连接HiAgent.ps1`，凭据只设置到本次进程。
3. 打开 http://127.0.0.1:8787 ，点舞台顶部「HiAgent 在线」，输入访问码。

没有 HiAgent 凭据时，可以填 `LLM_API_BASE`、`LLM_API_KEY`、`LLM_MODEL`，接任何兼容 OpenAI 接口的模型。双击打开的离线网页连不到网关，始终使用离线规则。

| 接口 | 用途 |
| --- | --- |
| `GET /api/status` | 在线模式是否可用、上游类型 |
| `POST /api/meeting-brief` | 邮件 → 结构化简报；每项依据必须能在邮件里逐字找到，否则为「待确认」 |
| `POST /api/agent` | 伙伴对话 → 白名单内的意图和不超过 200 字的回复 |

HiAgent 调用沿用历史集成的接口：`create_conversation` 建会话，`chat_query_v2` 阻塞问答，`Apikey` 头认证。AppKey 与 Apikey 只在服务端，浏览器只带访问码（请求头 `x-haitop-access-code`）。上游返回的格式不对时带提示重试一次，仍失败就报错，界面退回离线规则。

如果 HiAgent 可以从公网访问，也可以用 `npx wrangler deploy` 部署到 Cloudflare Workers，在平台上设置同名变量。

## 与 Wovra 的关系

编排建在 Wovra 的任务模型上（本仓库 `src/wovra/task.py`）：

- `src/wovra-task.mjs` 是这一模型的 JavaScript 移植：任务字段与状态（in_progress / blocked / done）、history 事件、task_state 补丁语义（列表追加去重、上限 200 条、按唯一子串关闭）、todos 里的阶段与验收、report.md 渲染。
- 每个商机是一个 Wovra 任务，4 个阶段 M1–M4 各带验收标准。需要拍板时任务转为 blocked 并记一条 escalation，拍板后记 human_decision 再继续。
- 应用里可以导出 task.json 和 report.md。`examples/tasks/` 是一次完整自动演示导出的任务包，可以直接放进 Wovra 的任务目录，用 Wovra 原生的 `Task.load` 读取，保存往返不丢字段：

```
python tools/verify_wovra_compat.py ../src examples/tasks 20261028-082000-a7c105
```

浏览器里跑的是移植后的任务模型，没有调用 Wovra 的 Python 运行循环。

## 目录

```
haituo/
├─ public/index.html     构建好的单文件网页，可离线打开
├─ app/                  网页外壳 shell.html、v2 脚本与样式、数字字体
├─ src/                  浏览器与网关共用的模块
│  ├─ wovra-task.mjs     Wovra 任务模型移植
│  ├─ workflow.mjs       邮件字段、样例、原文校验、改期比对
│  ├─ planner.mjs        伙伴对话的意图白名单与离线规则
│  ├─ gateway.mjs        在线网关（HiAgent / OpenAI 兼容）
│  └─ worker.mjs         Cloudflare Workers 入口
├─ server.mjs            本机网关与静态页
├─ build.mjs             app/ + src/ → public/index.html
├─ tests/                12 项自动化测试
├─ examples/tasks/       完整演示导出的 Wovra 任务包
├─ tools/                Wovra 兼容校验；qa/ 下是界面回归脚本（需要 Playwright）
├─ reference/海拓.html   初版单页（v1）
└─ METHOD.md             方法：流程拆解、拍板点、原文校验、任务映射、价值口径
```

## 开发与验证

```
node build.mjs     # 重新生成 public/index.html（加 --brand=haitop 生成参赛版）
node --test        # 12 项测试：网关请求格式与鉴权、任务模型、意图与改期识别
python tools/qa/autoplay_check.py public/index.html /tmp/qa    # 跑一遍自动演示，检查卡住和报错
python tools/qa/export_demo_task.py public/index.html /tmp/tasks   # 重新导出示例任务包
```

字体：数字与拉丁字符用 Barlow Semi Condensed 子集（SIL Open Font License，见 `app/fonts/OFL-Barlow.txt`），中文使用系统字体。
