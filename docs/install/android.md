# Android 开发预览

需要 JDK 17、Android SDK 35 与 Build-Tools 34.0.0。设置 `JAVA_HOME` 和 `ANDROID_HOME` 后：

```bash
./apps/android/gradlew -p apps/android testDebugUnitTest lintDebug assembleDebug
```

连接 Android 8.0+ 设备或模拟器后：

```bash
./apps/android/gradlew -p apps/android connectedDebugAndroidTest
```

调试 APK 生成在 `apps/android/app/build/outputs/apk/debug/app-debug.apk`，应用 ID 为 `org.zhixu.app`。该 APK 使用调试签名，不是面向应用商店的发行物。

首次启动不需要账号或服务器。录音必须由用户从可见界面开始，并保留系统前台服务通知。当前的模型管理和推理队列使用假 provider 验证原子安装与失败保护；不包含任何模型权重，也尚未接入真实端侧 ASR/LLM 运行时。

测试证据见 [Android 离线预览验收](../validation/android-offline-preview.md)。
