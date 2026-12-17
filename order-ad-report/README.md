# order-ad-report — 订单与广告日报机器人

飞书电子表格里的订单与广告花费 → 自动汇算台账 → 每天推一张飞书群卡片日报，带陈旧熔断与口径自检，无人值守。

## 问题

运营把订单和广告花费分别记在飞书表格的两个页签，人工抄数做日报：漏天、漏块、源表停更被当 0，最严重时日报连发 11 天旧数据无人察觉。

## 方案

- **读表**：lark-cli 只读导出 annotated CSV（每格带 `[row=N]` 前缀），按列区间只取非隐私列；行数交给接口裁到实际边界，不写死上限
- **聚合**：纯函数层按天汇总订单金额/退款/广告花费（双广告块分列），Decimal 精确两位
- **台账**：`data/ledger.csv` 追加式合并；源表状态显式三态 `ok / ads_missing / orders_missing / empty`，不冒充 ¥0.00
- **日报**：飞书 IM 卡片（当日 + 当月/上月对照 + ROI）；台账落后或源表停更自动变红告警
- **指纹**：对原始表内容做 sha256 短指纹，同一份数据重跑幂等

## 架构

```mermaid
flowchart LR
  A[飞书电子表格<br>订单页+广告页] -->|lark-cli 只读| R[reader<br>annotated CSV 解析]
  R --> O[agg_orders<br>按天汇总]
  R --> D[agg_ads<br>双广告块分列]
  O --> L[ledger<br>追加式台账]
  D --> L
  L --> C[card<br>IM 卡片构建]
  C --> P[push<br>陈旧熔断+发送]
  P --> F[(飞书群卡片)]
```

## 难点与处理

- `[row=N]` 前缀污染字段解析 → 统一剥离层 + 回归单测（块首行 off-by-one 曾吞掉首日数据）
- 写死行数上限把运营新追加的行截掉，误判「源表无数据」→ 改整表读、接口裁边界
- 缺数据被当 0 上报 → 三态口径 + stale 熔断，主指标显「—」，卡片标题红色告警

## 本地运行

依赖：Python 3.10+（仅标准库）、[lark-cli](https://github.com/larksuite/cli)（只读飞书表格权限）。

```bash
cp config/config.example.json config/config.json   # 填入你的表格 token 与接收人
python -m unittest discover -s tests               # 28 个单测，全替身不碰真实接口
python tests/make_fixtures.py                      # 重新生成合成测试样本
python -m src.run_recompute --days 3               # 刷新最近 3 天台账
python -m src.push --dry-run --to group            # 干跑：只打印卡片不发送
```

## 免责声明

本项目源自公司内部效率工具，公开已获授权；仓库内配置与样本均为合成示例，不含任何真实业务数据与凭据。
