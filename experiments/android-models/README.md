# Android 模型实验

`manifest.synthetic.json` 对应 7 个字节的 ASCII 文本 `weights`。可用 `printf '%s' weights` 在设备外生成文件，再通过应用选择清单和文件，复现安装、拒绝坏哈希和保留上一版等测试。该文件用于验证安装。

候选来源为 SenseVoice int8 与 Qwen3 0.6B 量化。实际测试结束后，为每个已验证的模型工件单独登记下载地址、权重许可证、精确字节数、SHA-256 和运行时提交。应用只在长度与哈希匹配时启用工件。

- [sherpa-onnx Android](https://k2-fsa.github.io/sherpa/onnx/android/index.html)
- [SenseVoice 模型说明](https://k2-fsa.github.io/sherpa/onnx/sense-voice/index.html)
- [llama.cpp Android](https://github.com/ggml-org/llama.cpp/blob/master/docs/android.md)
- [Qwen3-0.6B 模型卡](https://huggingface.co/Qwen/Qwen3-0.6B)
