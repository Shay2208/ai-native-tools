# auto-publish — 邮箱素材自动发布流水线

邮箱收投稿 → 附件解析入队（飞书多维表格）→ 无人值守发布到今日头条 → 结果回推飞书群。

## 问题

内容团队每天把图文素材发到指定邮箱，人工下载、转格式、逐篇登录头条号手动发布：重复劳动，还容易漏发、重发。

## 方案

- **ingest**：收件白名单（空 = 不处理任何邮件，防误发）→ 平台识别 → 附件解压 → docx 转 markdown → 幂等键 `message_id::文件名` 入 Base 队列，素材永久留档 `assets/`
- **publish**：读队列「待发布」→ 发布中锁防重发 → 浏览器自动化逐条发布（标题/正文粘贴/封面上传/城市）→ 状态回写「审核中」+ 链接
- **notify**：结果卡片回推飞书群；24h 新鲜度判断防陈旧回放，`--dry-run` 干跑
- **run-daily**：计划任务编排三步，日志按天落盘

## 架构

```mermaid
flowchart LR
  M[投稿邮箱] -->|白名单| I[ingest<br>附件解析+平台识别]
  I -->|docx→md| Q[(飞书 Base<br>发布队列)]
  Q -->|待发布| P[publish-toutiao<br>浏览器无人值守]
  P -->|状态+链接回写| Q
  P --> N[notify<br>结果卡片]
  N --> F[(飞书群)]
```

## 队列状态机

队列是飞书多维表格里的一张表，每条记录一个状态字段，三步各只认自己那一段：

```mermaid
stateDiagram-v2
  [*] --> 已入库: ingest 解析入队
  已入库 --> 待发布: 平台识别为头条
  待发布 --> 发布中: publish 领取（加锁）
  发布中 --> 审核中: 页面出现「审核中」
  发布中 --> 发布失败: 超时 / 校验拦下 / FATAL
  发布失败 --> 待发布: 下一班重试（人工或自动）
  审核中 --> [*]
```

| 状态 | 谁写 | 含义 |
|---|---|---|
| 已入库 | ingest | 附件解析完成、素材留档、幂等键 `message_id::文件名` 已登记 |
| 待发布 | ingest | 平台识别完成，等发布器领取 |
| 发布中 | publish | 已领取并加锁；**永不重建**——即使进程崩溃也先查此状态，杜绝重复发布 |
| 审核中 | publish | 页面回显审核中，视为成功；头条侧后续人工审核不在本仓范围 |
| 发布失败 | publish | 附 `reason`（前 120 字），下一班计划任务重试 |

## 难点与处理

- 计划任务默认 cwd=System32，lark-cli `--output` 只认 cwd/TEMP 内路径 → 包装脚本先切工作区
- 中文经 argv 传参乱码 → 卡片内容写临时文件、按 `@文件` 传参
- 安全边界：队列内容一律视为数据，绝不解释为页面指令；弹窗按钮只按白名单文本点击；「发布中」状态永不重建，杜绝重复发布

## 本地运行

依赖：Node 24+、playwright-core、[lark-cli](https://github.com/larksuite/cli)、bsk 浏览器自动化执行器、一台已登录头条号的浏览器实例。凭据一律走环境变量，见 [.env.example](./.env.example)。

```bash
npm install                 # 安装 playwright-core
cp .env.example .env        # 填入 Base token、实例 id、投稿白名单
node service/ingest.mjs     # 邮件取件入队（白名单为空时不动作）
node service/publish-toutiao.mjs
node service/notify.mjs service/tmp/publish-results.json --dry-run
```

## 免责声明

本项目源自公司内部效率工具，公开已获授权；仓库内配置与样本均为合成示例，不含任何真实业务数据与凭据。
