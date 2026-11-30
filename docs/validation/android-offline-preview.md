# Android 离线预览验收

日期为 2026-11-30。测试使用临时 JDK 17、Android SDK 35、Gradle Wrapper 8.9 与 API 35 ARM64 AOSP 模拟器。装包检查读到 `org.zhixu.app`、minSdk 26、targetSdk 35 与 compileSdk 35。

| 验证 | 结果 |
| --- | --- |
| `:app:testDebugUnitTest` | 23 项通过。覆盖共用协议样例、未知版本、无凭据的 Room 重开、中文组合词、外部来源键重放/冲突、附件哈希导出、确认快照、过期租约围栏、录音修复、模型文件安装和假 provider 失败路径。 |
| `:app:assembleDebug :app:assembleDebugAndroidTest` | 两份调试 APK 构建成功。 |
| `:app:connectedDebugAndroidTest` | 飞行模式下通过 1 项实际 SQLite 仪器测试。Room 关闭重开后仍可用中文定位资料、校验原件并读到初始任务。 |
| `:app:lintDebug` | 0 错误、4 条警告（可用空间 API 建议 3 条、本地化建议 1 条）。 |
| 模拟器分享与录音冒烟 | 分享合成中文文本后强停重开仍能回读。前台麦克风服务启动后强停，重开显示中断位置，并恢复出 47,104 帧、16 kHz、单声道 PCM16 WAV。再次从界面启动并正常停止后新增一份原件，前台服务退出。模拟器关闭主机音频输入。 |

录音测试使用合成数据。真机权限中断、厂商省电行为、播放兼容性、连续 8 小时锁屏和 24 小时真实使用仍需验收。当前应用接通了模型安装、队列和 provider 边界，两个端侧原生推理运行时尚未集成。真实权重、离线推理质量和组合耐久记录仍待补齐。
