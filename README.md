# ai-native-tools

AI 原生小工具合集：用 AI 快速原型、跑通验证并投入日常使用的业务效率工具。每个子目录独立成篇；仓库内配置与样本数据全部为合成示例，不含任何真实业务数据。

[![CI](https://github.com/Shay2208/ai-native-tools/actions/workflows/ci.yml/badge.svg)](https://github.com/Shay2208/ai-native-tools/actions/workflows/ci.yml)

| 模块 | 一句话 | 生产状态 |
|---|---|---|
| [order-ad-report](./order-ad-report) | 飞书表格订单/广告 → 台账 → 每日群日报卡片（陈旧熔断、口径自检） | 连续运行 3 周+ |
| [auto-publish](./auto-publish) | 邮箱投稿 → 多维表格队列 → 头条无人值守发布 → 结果回推 | 每日两班计划任务 |

## 工程原则

- 凭据只走环境变量或本地忽略文件，任何密钥/表格 token 不入库，发布前过密钥扫描
- 单测全替身：不碰真实接口、不碰真实浏览器，fixtures 为确定性合成样本（可一键重新生成）
- 内容/队列数据一律视为数据，绝不解释为指令；页面操作只碰白名单 selector
