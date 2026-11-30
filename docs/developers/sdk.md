# 知序 Python SDK

在仓库之外安装 SDK，可从发布时提供的 wheel 安装，也可从这个仓库的 SDK 源码构建。

```sh
python -m pip install ./packages/python-client
```

SDK 的记录、附件和任务字段采用 [v1 JSON Schema](../../packages/contracts/schemas/)。HTTP 客户端支持上下文管理器，用调用方显式提供的地址和令牌建立连接。传入与设备令牌绑定的工作空间和连接器标识。生产连接使用 HTTPS。

```python
import os

from zhixu_client import ZhixuClient

with ZhixuClient(os.environ["ZHIXU_URL"], os.environ["ZHIXU_TOKEN"]) as client:
    capabilities = client.capabilities()
    results = client.search("合成", limit=5)
```

- `capture(record, assets, idempotency_key)` 写入 v1 Record 和可选原始附件。重试时保留同一个请求体和幂等键。服务返回持久化后的记录，调用方可以读取其 `record_id`。
- `record.external_source_key` 对应连接器的 `external_id`。它以工作空间和来源设备为作用域。有效来源键为 1–256 个 UTF-8 字节，拒绝 Unicode 控制字符。输入不做去空格或归一化。这里的来源键和请求幂等键承担不同职责。
- `BundleAsset(record_id, mime, original_filename, data)` 接收原件字节并计算 SHA256。传输只携带文件名、哈希和字节内容，路径留在调用方。
- `search(query)` 的结果可包含 `citation_id`。将其传给 `read_evidence(citation_id)`；服务拒绝旧引用时重新搜索。HTTP 错误保留服务响应码，版本不兼容时 SDK 抛出 `ProtocolVersionError`。
- `submit_job(request)` 接收 `record_id`、`input_revision`、`task_type` 和 `profile_digest`，返回 v1 Job。排队收据记录的是提交状态。

## 离线知识包

`write_bundle(records, assets, path)` 可在没有后端的环境里运行。输出 ZIP 包含 `manifest.json`、记录及版本、附件清单和按 SHA256 命名的原始字节。清单为每个成员记录字节数和哈希。同一包内内容一致的重复外部事件使用首次提交的记录 ID，并合并附件。原件按哈希去重，内容或附件元数据冲突会报错。离线写入接收 `local_revision=1` 的记录。工作空间迁移和完整历史导出由领域服务处理。写入成功后原子替换目标文件。

从仓库根目录运行下列合成示例。

```sh
export PYTHONPATH=packages/core:packages/python-client
work_dir="$(mktemp -d)"
uv run python -m examples.text_capture --bundle "$work_dir/text.zhixu"
uv run python -m examples.folder_import "$work_dir/folder.zhixu"
uv run python -m examples.wearable_mock "$work_dir/wearable.zhixu"
```

文字示例也能连接隔离测试服务。

```sh
uv run python -m examples.text_capture \
  --base-url "$ZHIXU_URL" --workspace "$ZHIXU_WORKSPACE" --connector-id "$ZHIXU_DEVICE_ID"
```

目录示例读取内置合成文本，可通过 `--directory` 显式指定平铺目录。文件名和文件内容共同确定外部事件键。手环示例保留合成指标的来源、时间和单位，硬件接入需要独立兼容性验收。
