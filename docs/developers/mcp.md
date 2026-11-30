# stdio MCP 与小爱接入

MCP 进程直接调用 Python 领域服务。默认提供 `capture_text(external_id, text)`，返回带 `schema_version` 和 `record_id` 的写入收据。使用同一工作空间、连接器标识和外部 ID 重试，会取得相同收据，包括记录后来编辑或删除的情况。正文、标签和修订状态只能通过已授权的读取工具查看。

从仓库根目录启动一个全新合成工作空间。

```sh
export PYTHONPATH=packages/core:packages/python-client
work_dir="$(mktemp -d)"
uv run python -m connectors.mcp \
  --database "$work_dir/workspace.sqlite3" \
  --workspace aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa \
  --connector-id example-mcp
```

MCP 客户端将命令和参数配置为本地启动入口。标准输入和标准输出使用每行一条 UTF-8 JSON-RPC 消息。先发送 `initialize`，随后发送 `notifications/initialized`，再通过 `tools/list` 和 `tools/call` 发现及调用工具。

对受信任的本地客户端，可显式加上 `--allow-read`，使用 `knowledge_search(query)` 和 `read_chunk(citation_id)`。升级旧客户端时，让其将搜索返回的 `citation_id` 直接传入 `read_chunk`。记录更新或删除后，重新搜索以取得当前引用。独立扩展应使用 MCP、SDK 或知识包。上述数据库参数由本机部署者设置。

小爱或任意其他来源客户端可以经由其明确开放的接入方式调用写入工具。配置中固定工作空间和连接器标识，每个来源事件提供稳定的外部 ID，先用合成短文本验证首次写入和断线重试。真实小爱设备的权限、可用入口及历史数据范围尚待实机核验。
