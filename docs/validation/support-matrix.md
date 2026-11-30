# 0.1 开发预览支持矩阵

日期：2026-11-30。“已验证”仅表示表中明确列出的流程，不外推到真实模型、所有硬件或长时运行。

| 产物/平台 | 等级 | 已验证 | 未验证 |
| --- | --- | --- | --- |
| Python 核心（macOS ARM64, Python 3.11） | 开发预览 | 156 项测试：契约、导入恢复、FTS 检索、引用回读、导出、备份恢复、同步冲突、租约/fence，以及固定客户端时区的周界、DST、跨周连续记录和极端时间戳 | Windows/Linux 完整回归、真实本地模型 |
| PC 网页工作台（macOS + Chrome） | 开发预览 | loopback 会话、先确认后清稿、会话草稿恢复、超限拆分、拖放导入、Unicode 搜索与安全高亮、详情/任务对话框、每周回顾、受保护导出、390 × 844 响应式布局、深色/减少动态效果/强制色结构；浏览器控制台无错误 | 签名安装包、Safari/Firefox/Edge、独立屏幕阅读器和真实触摸设备全流程 |
| Go 启动器（macOS ARM64, Go 1.27.4） | 实验 | `go test ./...` 通过，含子进程退出和启动失败用例 | Windows/Linux 实机退出行为；CI 将运行三平台回归 |
| Android 15 ARM64 模拟器 | 开发预览 | 49 项 JVM/Robolectric 与 2 项设备测试；今天/资料库/回顾导航、持久草稿日志、失败保留、冷启动恢复、每周回顾、飞行模式分享保存/强停后保留、前台录音中断恢复、合成 WAV 格式；Lint 与 Debug APK 构建通过 | 真机、真实 ASR/LLM、十万条首次索引基准、8h/24h 耐久 |
| Android 8.0–14 真机 | 未验证 | 仅有 minSdk/targetSdk 构建约束 | 录音、分享、厂商省电、资源与温度 |
| Linux Compose | 实验 | Dockerfile/Compose 静态配置和 Python 服务测试 | 当前环境无 Docker，尚未留下实际构建/恢复收据 |
| Python SDK / 离线 bundle / stdio MCP | 开发者预览 | 合成契约、API 实例、去重/冲突、只写回执 | HTTP MCP、真实小爱/手环硬件 |

完整 Android 收据见 [android-offline-preview.md](android-offline-preview.md)。

本轮仓库级验证还包含 Ruff 检查与格式校验、Web JavaScript 语法检查、Go 测试、Android Lint/构建，以及公开包扫描；测试资料均为合成数据。每周回顾中的“总结”是本地确定性统计与提取，不代表生成式模型能力。
