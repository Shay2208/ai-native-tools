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
