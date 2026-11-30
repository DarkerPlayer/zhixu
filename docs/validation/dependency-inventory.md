# 0.1 依赖与许可清单

日期：2026-11-30。版本来自 `uv.lock`、Android version catalog 和 `go.mod`。该清单用于预览审查，不替代对最终二进制的 SBOM 和法律审核。

## Python 运行时直接依赖

| 包 | 锁定版本 | 上游许可 |
| --- | --- | --- |
| FastAPI | 0.165.0 | MIT |
| HTTPX | 0.29.0 | BSD-3-Clause |
| jsonschema | 4.26.0 | MIT |
| platformdirs | 4.14.9 | MIT |
| Pydantic | 2.14.4 | MIT |
| python-multipart | 0.0.34 | Apache-2.0 |
| Uvicorn | 0.55.0 | BSD-3-Clause |

`uv.lock` 是 Python 转递依赖的唯一锁定来源。预览快照已对生产 Python 环境执行已知漏洞检查，结果为未发现已知漏洞；这不是对未来风险的保证。

## Android

| 组件 | 版本 | 上游许可 |
| --- | --- | --- |
| Android Gradle Plugin | 8.7.3 | Apache-2.0 |
| Kotlin / kotlinx.serialization | 2.0.21 / 1.7.3 | Apache-2.0 |
| AndroidX Core / Room | 1.15.0 / 2.7.2 | Apache-2.0 |
| JUnit 4 | 4.13.2 | EPL-1.0 |
| Robolectric | 4.14.1 | MIT |

Gradle Wrapper 是仓库中唯一允许的工具二进制。`gradle-wrapper.properties` 固定 Gradle 8.9 分发包 SHA-256；仓库不包含 Android SDK、NDK 或模型权重。

## Go 与外部工具

Go 启动器仅使用 Go 1.22 标准库，没有第三方 module。FFmpeg、OCR、ASR 和 LLM 运行时不作为核心依赖随本快照发布；将来的打包人必须根据实际编译选项、分发形式和模型卡重新核对条款。
