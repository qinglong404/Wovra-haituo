# Wovra Workdesk（企业智能工作台）网页与源码仓库

Wovra Workdesk 把供应商邮件整理成带原文依据的洽谈简报。样例可更换成改期邮件，页面会保留本次会话中的处理记录、标出时间或地点变更，并把新一版简报交回人工确认。原型里的机酒、OA、会议、日历和报销继续使用模拟数据。

## 启动

双击「打开离线网页.cmd」或打开 `public/index.html`。选择「生成洽谈简报」，载入原约邮件并生成。再载入改期邮件，查看变更影响与处理记录。

用 Node.js 22 或更新版本执行 `node server.mjs`，访问 `http://127.0.0.1:8787`。在线模式需调用已授权的 HiAgent 应用。Windows 可在 PowerShell 7 运行 `./连接HiAgent.ps1`，应用凭据和网页访问码只设置到本次服务进程。也可参考 `.env.example`，在本机通过 `node --env-file=.env server.mjs` 启动。

历史集成使用 `create_conversation` 和 `chat_query_v2`，并通过 `Apikey` 头认证。本项目配置项 `HIAGENT_API_BASE` 应填写包含接口路径前缀的 HTTPS 地址。浏览器向同源的 `/api/meeting-brief` 发请求，访问码通过请求头提交。网关生成临时用户标识，将邮件转为结构化简报，依据字段必须可在当前邮件中逐字匹配。

## 部署

- **公开演示**，只部署 `public/`，内置虚构样例可直接运行。
- **在线版**，若企业提供公网可访问的 HiAgent API，可用 `npx wrangler deploy` 部署静态页面和同源代理，并在部署平台设置四个变量或 Secrets。历史测试域名在当前电脑上解析为内网地址。使用该测试环境时，请把网关放在可访问它的企业网络内，或走企业批准的接入方式。

## 代码与来源

- `src/workflow.mjs` 包含邮件字段、简报版本、改期提示和人工确认。
- `src/gateway.mjs` 实现 HiAgent 的建会话与问答、返回解析和邮件原文校验。
- `src/brief-panel.*` 是工作台新增的简报界面。由 `node build.mjs` 合并进原有单页原型。
- `tests/brief.test.mjs` 验证改期、人工确认、访问校验和 HiAgent 请求格式。运行 `node --test`。

Wovra Workdesk 的流程设计构建在 [Wovra](https://github.com/qinglong404/Wovra-Suite) 的任务状态、历史记录和人工介入机制之上。此应用实现面向洽谈业务的状态、版本管理与复核交互。
