# 运行时基线

日期：2026-11-30。

## 已锁定

- Python：`>=3.11`；当前开发环境由 uv 安装 CPython 3.11.15。
- Python 依赖：由根 `uv.lock` 固定；核心不在导入时要求 ASR、OCR、GPU 或平台专用库。
- 数据：SQLite；设备之间传输协议对象与附件，不共享活跃数据库文件。
- Android：`applicationId=org.zhixu.app`、minSdk 26、compile/target 35；AGP 8.7.3、Kotlin 2.0.21 和 Gradle 8.9 由版本目录/Wrapper 固定。
- 服务器：FastAPI 装配已交付 storage 闭环。CLI 保留 `cpu/gpu` profile 配置位，但在真实 provider 未探测前不报告 ASR/OCR/GPU 可用。

## 当前环境收据

| 工具 | 本机状态 | 结论 |
| --- | --- | --- |
| uv | 0.13.5 | Python 依赖与测试可运行 |
| CPython | uv 管理的 3.11.15 | 满足项目基线 |
| Node/npm | 18.16.0 / 9.5.1 | 共享网页 JavaScript 语法检查通过 |
| JDK / Android SDK | 临时 JDK 17.0.14 / SDK 35 | 23 项 JVM 测试、lint、应用 APK 和仪器测试 APK 构建通过 |
| Go | 1.27.4 darwin/arm64 | 桌面启动器 `go test ./...` 通过；Go 1.22.12 在当前 macOS 上已不兼容 |
| Docker | 未发现 | Compose 可静态审查，容器实跑尚未形成收据 |

工具缺失不改变能力声明：未经真实运行的平台只标为未验证或实验支持。
