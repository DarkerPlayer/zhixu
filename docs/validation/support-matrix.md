# 0.1 开发预览支持矩阵

日期：2026-11-30。“已验证”仅表示表中明确列出的流程，不外推到真实模型、所有硬件或长时运行。

| 产物/平台 | 等级 | 已验证 | 未验证 |
| --- | --- | --- | --- |
| Python 核心（macOS ARM64, Python 3.11） | 开发预览 | 契约、导入恢复、FTS 检索、引用回读、导出、备份恢复、同步冲突、租约/fence | Windows/Linux 完整回归、真实本地模型 |
| PC 网页工作台（macOS + Chrome） | 开发预览 | loopback 启动、会话令牌、保存、Unicode 搜索、回读 | 签名安装包、Safari/Edge 全流程 |
| Go 启动器（macOS ARM64, Go 1.27.4） | 实验 | `go test ./...` 通过，含子进程退出和启动失败用例 | Windows/Linux 实机退出行为；CI 将运行三平台回归 |
| Android 15 ARM64 模拟器 | 开发预览 | 23 项 JVM 测试；飞行模式分享保存/强停后保留；前台录音中断恢复；合成 WAV 格式 | 真机、真实 ASR/LLM、8h/24h 耐久 |
| Android 8.0–14 真机 | 未验证 | 仅有 minSdk/targetSdk 构建约束 | 录音、分享、厂商省电、资源与温度 |
| Linux Compose | 实验 | Dockerfile/Compose 静态配置和 Python 服务测试 | 当前环境无 Docker，尚未留下实际构建/恢复收据 |
| Python SDK / 离线 bundle / stdio MCP | 开发者预览 | 合成契约、API 实例、去重/冲突、只写回执 | HTTP MCP、真实小爱/手环硬件 |

完整 Android 收据见 [android-offline-preview.md](android-offline-preview.md)。
