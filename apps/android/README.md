# 知序 Android 开发预览

JDK 17、Android SDK 35 和 Android SDK Build-Tools 34.0.0 为构建依赖。设置 `JAVA_HOME` 与 `ANDROID_HOME`，在仓库根目录运行：

```sh
./apps/android/gradlew -p apps/android :app:testDebugUnitTest :app:assembleDebug
./apps/android/gradlew -p apps/android :app:connectedDebugAndroidTest
```

连接 Android 设备或启动模拟器后可运行第二条命令。调试 APK 位于 `apps/android/app/build/outputs/apk/debug/app-debug.apk`。应用 ID 为 `org.zhixu.app`，支持构建的最低版本为 Android 8.0。

首次打开即可本机保存文字，从文件选择器或系统分享导入附件，以及搜索和导出记录。普通附件上限为 25 MiB。录音由用户在前台启动，应用通过系统通知显示录音状态并提供停止入口。本机使用 Room 和应用私有目录保存资料，模型工件存放于应用持久目录。

模型和任务入口支持文件校验、原子启用与查看任务状态。当前开发预览尚未接入 sherpa-onnx 或 llama.cpp。端侧推理和长期锁屏录音的验收见项目的 Android 验证记录。
