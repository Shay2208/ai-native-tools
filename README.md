# ai-native-tools

AI-native mini tools: colleagues propose a business pain point, I learn the workflow,
have AI rapidly build a prototype, validate it, and put it into daily use.

每个子文件夹是一个独立的小项目，互不依赖、单独可运行。

## 目录约定

```
ai-native-tools/
├── <project-a>/     # 项目 A：自带 README、依赖声明、.env.example（不含真实密钥）
├── <project-b>/     # 项目 B
└── docs/            # 跨项目的说明与经验总结
```

每个项目文件夹内建议包含：

| 文件 | 说明 |
|---|---|
| `README.md` | 业务背景、要解决的提效点、运行方法 |
| `requirements.txt` / `package.json` 等 | 依赖声明 |
| `.env.example` | 环境变量模板（**只有 key 名，不含真实值**） |

## 上传前检查清单（敏感信息）

公司项目公开前必须逐条确认：

- [ ] 无 API key / token / 密码（含 git 历史里出现过的）
- [ ] 无内网地址、数据库连接串、公司域名
- [ ] 无客户数据、真实姓名、手机号、订单号等样本数据（脱敏或删除）
- [ ] 不含公司敏感业务逻辑的完整复刻（脱敏到能演示即可）
- [ ] `node_modules` / `venv` / 构建产物 / 日志 已被 `.gitignore` 排除

## License

MIT
