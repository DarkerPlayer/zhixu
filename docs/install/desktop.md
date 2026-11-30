# PC 本地工作台

## Python 源码启动

需要 Python 3.11+ 和 uv。

```bash
uv sync --frozen --all-groups
uv run python apps/desktop/local_app.py
```

服务仅绑定随机的 `127.0.0.1` 端口。每次启动会生成新会话令牌，并通过 URL fragment 交给共享网页；浏览器会把它保存在 `sessionStorage`，不写入服务端普通日志。

指定独立工作区：

```bash
uv run python apps/desktop/local_app.py --workspace ./data/desktop-preview
```

工作区包含 SQLite 库与 `assets/` 原件。不要在应用运行时通过网盘文件级同步活跃 SQLite 文件。

## Go 启动器

源码语法基线为 Go 1.22；建议使用当前受支持的 Go 1.27 工具链：

```bash
go -C apps/desktop run . -root "$(pwd)"
```

启动器负责本地服务的子进程生命周期、就绪检查、日志和打开浏览器。当前没有把 Python 运行时打包进桌面安装程序。

## 卸载与数据

删除源码或启动器不会主动删除用户数据。删除工作区目录会永久删除其中的记录和原件；请先在网页工作台导出 ZIP 并核对哈希。
