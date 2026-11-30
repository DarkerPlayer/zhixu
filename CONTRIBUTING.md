# 贡献指南

感谢帮助完善知序。当前项目处于开发预览阶段，优先级是数据完整性、可追溯性和诚实的能力声明。

## 开发流程

1. 从 `main` 创建短期分支，一次只解决一个明确问题。
2. 功能或修复先添加能证明风险的失败测试，再做最小实现。
3. 使用合成记录、合成媒体和临时目录；不得上传个人知识库、录音、日志或生产配置。
4. 修改协议时同步更新 `packages/contracts` 的 Schema、固定样例与消费端测试。
5. 提交 PR 前运行与改动成比例的完整验证。

## 必须保持的不变量

- 保存成功才能进入后续处理；同步或模型失败不删原件。
- 同一幂等键或外部来源键只对完全相同的输入重放幂等；不同内容必须显式冲突。
- 人工确认保存当时快照，后来的机器结果不改写历史。
- 未探测、未接入或未真机验证的能力不得对外报告为可用。
- 扩展处理器不直接修改主数据库，不继承连接令牌，默认不联网。

## 本地检查

```bash
uv sync --frozen --all-groups
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run python scripts/check_public_bundle.py --root .
```

若修改桌面或 Android 模块，还应分别运行：

```bash
go -C apps/desktop test ./...
./apps/android/gradlew -p apps/android testDebugUnitTest lintDebug assembleDebug
```

## 公开安全

不要提交 `.env`、私钥、签名文件、数据库、媒体原件、模型权重、个人绝对路径、内网主机或内部迁移笔记。如果测试需要凭据形状字符串，请在代码中拆分构造，避免真实值进入历史。

提交贡献即表示你有权提供该内容，并同意其按本仓库 Apache-2.0 许可证发布。
