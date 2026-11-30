# 多媒体处理扩展

处理器接收 v1 Asset 对应的只读本地原件、记录 ID 和输入版本。运行时把原件复制到独立工作目录，校验字节数和 SHA256，再调用解析器。正常结束、失败或取消时清理工作目录。调用方使用领域服务保存得到的 Derivation。

| 处理器 | 输入 | 输出和默认上限 |
| --- | --- | --- |
| `DocumentProcessor` | UTF-8 纯文本、Markdown、带文字层的 PDF | 正文和页码。文件 25 MiB，PDF 300 页 |
| `ImageProcessor` | PNG、JPEG | OCR 文本。文件 25 MiB，4000 万像素 |
| `VideoProcessor` | MP4、MKV、WebM 和可选 SRT 或 WebVTT 附件 | 字幕或 ASR 时间码。视频 512 MiB、120 分钟，字幕 8 MiB |

`probe(Asset)` 检查声明格式和大小。运行时检查原件及主要格式字段。PDF 先核对文件签名和页数，图片在启动 OCR 前检查尺寸。视频通过容器签名和 ffprobe 检查类型、视频轨和时长。各处理器接受调低上限的参数，单条外部命令默认最长运行 120 秒。

视频支持可转换为 WebVTT 的内嵌文本字幕，也支持同一记录和输入版本的独立 SRT 或 WebVTT 附件。字幕和转录都提供毫秒区间。带有独立字幕的处理使用视频和字幕的组合 SHA256 作为输入指纹。缺少可用字幕时，将首个音轨转换成临时的 16 kHz 单声道 PCM WAV，交给配置的 ASR 提供器。无音轨和文本字幕时返回 `Unsupported`，缺少 ASR 提供器也会返回 `Unsupported`。提供器未返回带时间码的文本时，处理返回错误。OCR 和字幕转写只生成文本证据。视频画面理解、图片语义描述和扫描版 PDF 的逐页 OCR 需要其他处理能力。

调用 `run(asset_ref, {"job_id": job_id})` 后，`cancel(job_id)` 会向同一处理器的活动作业发出取消信号。原生工具运行器在任务结束时清理 POSIX 进程组，并在取消时终止组内仍在运行的工具。自定义 Runner 和 ASR 提供器需响应传入的取消事件。外部工具使用固定参数、受限环境和工作目录。macOS 默认经系统 sandbox-exec 隔离，Linux 默认需要可运行的 Bubblewrap。在其他部署环境中可注入隔离 Runner，只授予临时工作目录写权限，并关闭网络。默认工具在隔离层不可用时返回 `Unsupported`。

PDF 解析使用系统安装的 Poppler 工具 `pdfinfo` 和 `pdftotext`，OCR 使用 Tesseract，视频使用 FFmpeg 与 ffprobe。发行包需要核对实际分发的构建及其许可。处理器不会自动获取工具或模型。

使用本地 FFmpeg 生成并处理一秒钟的合成 MP4。

```sh
PYTHONPATH=packages/core:packages/python-client uv run python -m examples.video_audio
```

示例分别验证真实解码得到的 WAV 和 WebVTT 时间码。随例提供的测试提供器只验证音频交接，识别真实语音需另行配置本地 ASR。
