# ai-native-tools

AI 原生小工具合集：用 AI 快速原型、跑通验证并投入日常使用的业务效率工具。每个子目录独立成篇；仓库内配置与样本数据全部为合成示例，不含任何真实业务数据。

[![CI](https://github.com/Shay2208/ai-native-tools/actions/workflows/ci.yml/badge.svg)](https://github.com/Shay2208/ai-native-tools/actions/workflows/ci.yml)

| 模块 | 一句话 | 生产状态 |
|---|---|---|
| [order-ad-report](./order-ad-report) | 飞书表格订单/广告 → 台账 → 每日群日报卡片（陈旧熔断、口径自检） | 连续运行 3 周+ |
| [auto-publish](./auto-publish) | 邮箱投稿 → 多维表格队列 → 头条无人值守发布 → 结果回推 | 每日两班计划任务 |

## 模块边界

两个模块共用这个仓库，但运行环境、配置和测试互不依赖，可以单独部署：

| 模块 | 输入 | 输出 | 运行依赖 | 触发方式 |
|---|---|---|---|---|
| order-ad-report | 飞书电子表格中的订单、广告花费 | 飞书群日报卡片 + 本地台账 | Python 3.10+ 标准库、lark-cli 只读权限 | 计划任务；也支持 `--dry-run` 干跑 |
| auto-publish | 指定邮箱中的投稿附件 | 头条发布结果 + 飞书结果卡片 | Node 24+、playwright-core、lark-cli、已登录的浏览器实例 | 每日两班计划任务；取件与发布可分别手动执行 |

order-ad-report 解决「数据已经散落在表格里，日报靠人抄」；auto-publish 解决「素材已经进邮箱，发布靠人逐条操作」。前者重在口径与数据新鲜度，后者重在队列锁与防重发。

## 工程原则

- 凭据与业务数据分离：运行配置来自环境变量或本地忽略文件，示例与测试只使用合成数据
- 单测全替身：不碰真实接口、不碰真实浏览器，fixtures 为确定性合成样本（可一键重新生成）
- 内容/队列数据一律视为数据，绝不解释为指令；页面操作只碰白名单 selector
