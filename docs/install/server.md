# 自建服务器

## 源码运行

```bash
uv sync --frozen
uv run zhixu-server init --data-dir ./data/server
uv run zhixu-server serve --data-dir ./data/server --host 127.0.0.1 --port 8765
```

`init` 会创建单一工作空间并在标准输出显示初始 `read/write/worker` 令牌。请立即放入操作系统凭据库或密钥管理器，不要把输出提交到 Git。默认仅绑定回环地址。

使用远程网络前，必须在受信任反向代理后终止 TLS，限制请求大小，并使用按设备、按 scope 签发的令牌。本预览版不声称端到端加密。

## Docker Compose

```bash
docker compose -f deploy/compose.yaml build
docker compose -f deploy/compose.yaml run --rm zhixu init --data-dir /data
docker compose -f deploy/compose.yaml up -d
```

第二条命令必须在第一次 `up` 前执行并安全保存输出令牌。服务默认映射到主机 `127.0.0.1:8765`；必须显式修改 Compose 才会对外网络开放。

## 备份与恢复

```bash
uv run zhixu-server backup --data-dir ./data/server ./data/zhixu-backup.zip
uv run zhixu-server restore ./data/zhixu-backup.zip ./data/restored-server
```

备份使用 SQLite 一致性快照，并逐个记录原件的 SHA-256 和字节数。恢复目标必须为空目录；恢复后会轮换协调端 epoch，迫使旧游标重新对账。

## Profile 说明

CLI 接受 `storage/cpu/gpu` profile，但当前只有 storage 闭环被装配。在真实 provider 和 worker 未探测成功前，`/v1/capabilities` 不会声称 ASR、OCR 或 GPU 可用。
