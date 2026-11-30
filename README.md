# 知序 Zhixu

知序是一个本地优先、可追溯的个人记忆与知识工作台。它把文字、录音和文件保存为原件，再通过可选处理器生成可检索、可引用、可修正的派生结果。

> 当前是 **0.1 开发预览**，不是稳定发行版。请先阅读[支持矩阵](docs/validation/support-matrix.md)和[已知限制](docs/known-limitations.md)。

## 已交付的模块

| 模块 | 当前可用能力 | 预览阶段边界 |
| --- | --- | --- |
| Android | 无账号本机保存、系统分享导入、录音与 WAV 恢复、Room 持久化、关键词搜索、导出、持久任务、模型包原子启用，以及今天/资料库/回顾三段式本地体验 | 真实 sherpa-onnx/llama.cpp 提供器、真机长测和同步客户端尚未交付 |
| PC | Python 本地知识核心、文件/笔记导入、FTS 搜索与引用回读、受保护导出、loopback 网页工作台、Go 子进程启动器，以及响应式今天/资料库/每周回顾体验 | 尚无 macOS/Windows 安装包，本地真实 ASR/生成模型尚未接入 |
| 服务器 | FastAPI 认证 API、存储/搜索、同步原语、持久任务租约、原件备份恢复、Compose 配置 | CPU/GPU profile 尚未装配真实处理 provider；同步 change log 尚未自动投影到可搜索记录 |
| 开发者 | JSON Schema/固定样例、Python SDK、离线知识包、stdio MCP 文字写入、文档/OCR/视频音轨处理边界和合成示例 | 处理器是隔离组件，尚未接通服务器 worker 执行链；不声称视频画面理解 |

## 快速开始

需要 Python 3.11+ 和 [uv](https://docs.astral.sh/uv/)。

```bash
git clone https://github.com/DarkerPlayer/zhixu.git
cd zhixu
uv sync --frozen --all-groups
```

启动 PC 本地工作台：

```bash
uv run python apps/desktop/local_app.py
```

命令会输出只在本机回环地址上可用的一次会话 URL。默认数据位于操作系统用户数据目录；也可用 `--workspace` 指定独立目录。

启动自建服务：

```bash
uv run zhixu-server init --data-dir ./data/server
uv run zhixu-server serve --data-dir ./data/server
```

`init` 会在终端输出一次初始令牌；它不会被写入普通日志。容器、Android 和更完整的安装步骤见 [`docs/install`](docs/install/)。

## 本地体验

PC 与 Android 现在共享“今天、资料库、回顾”的产品结构，但不共享活跃数据库。快速记录会先落到本机；PC 会恢复同一浏览器会话内尚未提交的草稿，Android 会把待提交草稿写入持久日志后再进入写入队列。失败会保留原文并明确显示，不会伪造成功。

每周回顾直接从本机已保存资料计算，包含本周资料数、活跃天数、跨周连续记录、类型构成、词迹、片段、往日回响和一个记录提示。它是确定性的本地提取与统计，不是生成式模型结论；空库会显示可行动的空状态，不会编造洞察。

PC 工作台还提供命令面板、键盘保存、拖放导入、安全关键词高亮、深色/高对比度/减少动态效果适配、窄屏底部导航，以及不在浏览器内聚合完整导出包的受保护导出流程。

## 验证

```bash
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run python scripts/check_public_bundle.py --root .
go -C apps/desktop test ./...
./apps/android/gradlew -p apps/android testDebugUnitTest lintDebug assembleDebug
```

真实浏览器回归需要 Node.js 20 或更高版本、Node 可加载的 `playwright` 包和本机 Chrome。若使用 Playwright 下载的 Chromium，请将 `CHROME_PATH` 设为该浏览器的可执行文件路径。

```bash
node tests/web/workbench-browser.cjs
```

公开扫描会拒绝凭据形状文本、个人绝对路径、内部迁移笔记、数据库、录音、模型权重、签名材料和未批准二进制。

## 数据原则

- 任何录入先在本机持久化；模型、网络或同步失败不得伪造成功或删除原件。
- 原件、机器派生结果、人工修改和确认快照分开保存。
- 用户确认的快照不会被后来的机器结果改写。
- 大模型权重不进入 Git；模型来源、许可证和哈希必须单独核对。
- 所有仓库测试只使用合成数据。

## 开发

架构与版本化协议见[设计方案](docs/superpowers/specs/2026-11-30-public-zhixu-design.md)。贡献前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)。需要使用真实录音、私有数据或未明确许可的模型才能复现的问题，请先制作可公开的最小合成样例。

## 许可证

代码以 [Apache License 2.0](LICENSE) 发布。第三方依赖、外部处理器与用户自行导入的模型权重仍适用各自的许可条款。
