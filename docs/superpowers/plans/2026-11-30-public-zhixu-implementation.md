# 公开版知序 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 交付可单独运行、可按需组合的 Android、PC、服务器与开发者模块。

**Architecture:** 一个仓库，PC/服务器共享 Python 领域核心；手机使用原生本地存储与端侧推理；跨端复用版本化记录、附件、派生结果和同步协议。第一版每个工作空间最多一个同步协调端。

**Tech Stack:** Python ≥3.11、FastAPI、SQLite、现有网页 JavaScript、Go 启动器；Android Java/Kotlin、Gradle、Room、WorkManager、sherpa-onnx、llama.cpp；Linux Compose。具体依赖版本在 Task 0 验证并锁定，不在未构建前声称兼容。

**Spec:** [设计方案](../specs/2026-11-30-public-zhixu-design.md)。计划已产生 0.1 开发预览；复选框保留为稳定版验收清单，不代表所有项已完成。

## Global Constraints

- 手机首发 Android；minSdk 保持 26，targetSdk 不低于现有 35，执行时核验分发渠道要求再锁定。
- 公开版与个人版使用不同的应用标识、数据目录、端口和签名配置；个人版源码仅作只读迁移来源。
- 用户未连接其他节点时，手机和 PC 均独立保存、读取、搜索；手机端侧 ASR/LLM 必须有真实断网收据。
- 所有录入先本地持久化；录音优先于推理；上传成功不删除本机原件。
- 原件、机器派生结果、人工修改和确认快照分开保存。
- 模型放应用持久目录，不放系统缓存；失败保留原件，不伪造转写/向量。
- 第一版个人工作空间，每空间最多一个协调端；PC 与服务器只通过协议共享数据，不共享活跃 SQLite 文件。
- 公共代码不依赖私人 NAS、SSH、固定 IP、Codex 应用或隐式外部账户。
- 仅使用合成测试资料；真实设备验收单列，不能用模拟器代替所有支持声明。
- 不修改私有仓库可见性，不修改生产录音服务，不自动迁移真实个人资料。2026-11-30 用户已明确授权创建独立公开仓库并推送本实现。

## Review Focus

- 进程在录音封段/资料提交中途退出：Task 2/3 测试原件恢复、事务与 outbox 一致，缺口必须可见。
- 断网重传、旧设备重连、游标失效：Task 6 测试幂等、墓碑和完整重同步，不能复活已删除内容。
- 用户刚确认内容，旧模型结果才回传：Task 1/7 测试确认快照不变、结果标过期。
- 非 Mac 环境缺模型/系统解析工具：Task 5/8 测试启动可用、能力诚实报告、资料仍可检索。
- 扩展传入损坏媒体、超大文件或重复外部 ID：Task 9/10 测试限额、隔离、幂等和失败原件留存。

## 执行分组与依赖

Task 0–1 是共同基础；Task 2–4 是手机；Task 5 是 PC；Task 6–7 是协同；Task 8 是服务器；Task 9–10 是开发模块；Task 11 是发行。Task 1 完成后手机与 PC 可并行。同步不得早于两端持久存储与契约冻结。SDK 协议设计从 Task 1 开始，Task 9 完成可安装交付。

每个任务使用独立提交和验收记录。产品代码先写有意义的失败测试，再实现、运行针对性测试；文档、清单和格式调整不强行编写镜像实现的测试。每阶段只执行必要回归，测试不碰个人生产数据库。

## Task 0：建立公开版迁移基线与端侧性能依据

**Files:** 新建 `docs/migration/source-manifest.md`、`docs/decisions/runtime-baseline.md`、`docs/validation/android-model-spike.md`、根 `pyproject.toml`、`apps/android/settings.gradle.kts`、`apps/android/gradle/libs.versions.toml`、`apps/android/gradlew`、`apps/desktop/go.mod`；模型试验放 `experiments/android-models/`。

**Interfaces:** 输入只读源文件允许清单；输出锁定依赖、标准构建入口、模型包 manifest（`id/version/source/license/sha256/runtime/capability/bytes`）。试验数据接口只验证下一任务的可行性，不直接升级为生产设计。

- [ ] 对照本地源码审计，记录每个被抽取文件的来源 commit、路径和处理方式；同时检查两个已有分支，禁止直接合并私人部署目录。
- [ ] 建立独立应用 ID（建议 `org.zhixu.app`，落地前核对命名）、源码启动目录和配置示例；默认无外部服务器、无个人知识源扫描。
- [ ] 在标准 Gradle/NDK 项目做 ASR 与 LLM 小样：SenseVoice int8、Qwen3 0.6B 量化候选起步，记录精确文件哈希，ASR 与 LLM 串行。
- [ ] 用同一组 10 段授权或合成中文音频、10 份短文和 10 个有答案/无答案问题，飞行模式测试正确性、耗时、RSS、温度状态和电量。建议起始目标：60 秒音频处理 ≤60 秒、1000 中文字摘要 ≤60 秒、端侧推理总峰值 ≤2 GiB；这些是目标，不是已测结果。
- [ ] 两档机型结果不达标时先调整模型/profile，并记录可支持档位。没有真机可继续构建与模拟器验证，但记录外部验收缺口，不能把所有端侧功能换成服务器后宣布完成。
- [ ] 锁定 Gradle/AGP/Kotlin/NDK、模型运行时 commit 与依赖版本；验证空白环境命令可启动。模型权重不进 Git，许可证结论与代码依赖分开记录。

**Check:** `./apps/android/gradlew -p apps/android :app:assembleDebug`；`uv sync`；`go -C apps/desktop test ./...`。首阶段空工程编译仅证明工具链，模型能力需上述实际收据。

## Task 1：数据模型、人工确认与跨语言契约

**Files:** 新建 `packages/contracts/schemas/{record,asset,derivation,confirmation,change,job,capabilities}.schema.json`、`packages/contracts/fixtures/`、`packages/core/zhixu_core/{records,evidence,storage}.py`、`tests/contracts/test_fixtures.py`、`tests/core/test_records.py`；Android 对应 `apps/android/app/src/main/java/org/zhixu/app/domain/`。

**Interfaces:** 统一 UUID 字符串、`schema_version=1`、RFC3339 UTC 时间及 IANA 时区；`Record.kind = note|audio|document|image|video|metric`。`RecordStore.create(record: Record) -> Record`、`update(record_id: str, expected_revision: int, patch: RecordPatch) -> Record`、`confirm(record_id: str, derivation_id: str, user_text: str) -> Confirmation`、`add_derivation(value: Derivation) -> Derivation`。存储返回可区分的 `Conflict/UnsupportedSchema/NotFound`，不吞异常。

- [ ] 先写固定样例：`assert create_again.record_id == first.record_id`；`assert stale_edit.error == "conflict"`；`assert confirmation.snapshot == original_candidate`；`assert later_derivation_does_not_change_confirmation`。未知主版本必须明确拒绝并保留原始输入供导出。
- [ ] 实现迁移版本表、记录/资产/派生/确认表；正文修改增加版本，派生结果绑定输入版本与哈希；建立证据页码/时间码结构。
- [ ] 同步前的本地版本与协调端版本分开建模：本地 `local_revision` 每次编辑递增，未同步的 `base_revision=0` 表示创建；服务器 `revision` 只由协调端分配。不能把两个计数混用。
- [ ] Android 与 Python 同时消费固定样例，校验空正文附件记录、跨日时区、单位、删除标记、错误输入和来源去重键。
- [ ] 运行并提交：`uv run pytest tests/contracts tests/core/test_records.py -q`；Android domain 单元测试。输出协议 v1 与变更规则文档。

## Task 2：手机本地资料库与离线检索

**Files:** `apps/android/app/src/main/java/org/zhixu/app/{data,importer,search,ui}/`；测试 `.../src/test/.../OfflineRepositoryTest.kt`、`.../src/androidTest/.../OfflineLibraryTest.kt`。

**Interfaces:** `CaptureRepository.save(input: CaptureInput): RecordId`、`get(id: RecordId): RecordDetail`、`search(query: String, limit: Int): List<EvidenceHit>`、`export(ids: List<RecordId>): Uri`。首次运行不要求 token；连接设置是可选入口。

- [ ] 失败测试：无 token 保存文字、分享附件；终止进程后正文/原件存在；重复同一来源键不新增；中文关键词能检索并回读；导出包哈希与原件一致。
- [ ] 用 Room 和应用私有附件目录实现资料主存储；临时附件验证后原子落盘；导入失败不覆盖旧资料。把草稿、已保存资料、上传 outbox 分开。
- [ ] 迁移现有系统分享、文件选择和播放入口。普通 PDF/图片先能持久化阅读；解析能力未安装时标“待解析”，不显示虚假正文。
- [ ] 默认保留现有普通文档 25 MiB 上限；视频走 Task 10 独立限额。新应用不自动读个人版沙箱，只支持用户显式导入导出包。
- [ ] 运行 `./apps/android/gradlew -p apps/android :app:testDebugUnitTest :app:connectedDebugAndroidTest`，飞行模式从新安装完整走一次录入/搜索/重启/导出。

## Task 3：手机录音迁移与可靠任务队列

**Files:** `apps/android/app/src/main/java/org/zhixu/app/recording/`、`.../processing/ProcessingQueue.kt`、`.../processing/ResourcePolicy.kt`；测试 `RecordingRecoveryTest`、`ProcessingQueueTest` 与仪器测试。

**Interfaces:** `RecordingController.start()/stop()`，`RecordingState` 包含运行/中断/权限/空间状态；`ProcessingQueue.enqueue(recordId, inputRevision, taskType, profileDigest): JobId`。状态 `queued/running/succeeded/failed/cancelled/blocked`，失败原件仍在。

- [ ] 复用并移植 WAV 头恢复、五秒 checkpoint、最长五分钟切段、时段分组及只读分享测试。证明重复恢复不截断已完成音频。
- [ ] 先测进程被杀、低空间、麦克风被占、撤销权限、来电、重启：`assert original_is_playable`、`assert gap_is_visible`、`assert not false_continuous_recording`。
- [ ] 从原 Java 服务渐进迁移，保留前台通知；不要为了自动重启绕过 Android 生命周期限制。
- [ ] 处理队列持久化并与保存事务协调，推理可暂停/取消；低资源只延迟模型任务，不使已有录音丢失。
- [ ] Android 测试通过后先验证纯录音恢复；8 小时锁屏与 24 小时真实使用的最终长测安排在 Task 4 模型接入后，分别列录制、转写、总结缺口与资源消耗。尚缺长测可继续开发，但不发布稳定版。

## Task 4：手机离线模型与带来源整理

**Files:** `.../inference/{AsrProvider,LlmProvider,ModelManager,LocalPipeline}.kt`、`.../inference/native/`、`.../ui/ModelSettings*`；`ModelManagerTest`、`LocalPipelineTest`、`OfflineInferenceTest`。

**Interfaces:** `AsrProvider.transcribe(asset: AssetRef): Transcript`；`LlmProvider.summarize(evidence: List<Evidence>): Derivation`；`LlmProvider.answer(question: String, evidence: List<Evidence>): Answer`；`ModelManager.install(manifest, uri): ModelInstallResult`。接口均可取消，并报告 capability 不可用原因。

- [ ] 用假 provider 测试下载中断、哈希不符、模型消失、内存失败和取消。断言 `assert original_unchanged`、`assert previous_model_still_usable`、`assert no_fake_transcript`。
- [ ] 接入 Task 0 实测通过的 ASR、LLM；模型放持久目录，下载/导入到暂存目录验证后启用。应用升级不删除权重。
- [ ] 按分段与检索结果组织短上下文；长日汇总由片段摘要逐级归纳，保留全部证据关联。模型输出引用不存在时回退原文并标注，不由模型自行伪造记录 ID。
- [ ] 将机器候选与本人修正并列；用户确认时调用 Task 1 快照接口。升级模型仅生成新派生版本。
- [ ] 假 provider 测试通过后，用真实权重断网验收录音→转写→摘要/标签→检索问答→引用回读；记录模型哈希与设备。无真实推理收据不得关闭此任务的模型验收项。
- [ ] 在 Task 3 约定的最终长测中开启真实 ASR/LLM 与持续录音，记录入队/完成/失败/积压守恒、热状态和缺口；低内存/发热时暂停推理，恢复后追平。验证模型工作与降级不会破坏原件，不能用“纯录音通过 + 独立推理通过”替代组合验收。

## Task 5：PC 本地核心、平台适配与独立工作台

**Files:** `packages/core/zhixu_core/{ingest,retrieval,models,jobs,platform,export}/`、`packages/web-ui/`、`apps/server/zhixu_server/local_app.py`、`apps/desktop/{main.go,runtime.go,config.go}`；`tests/core/test_import.py`、`test_citations.py`、`test_platform.py`、`tests/integration/test_pc_offline.py`。

**Interfaces:** `KnowledgeService.ingest(input: ImportRequest) -> JobId`、`search(query: str, limit: int) -> list[Evidence]`、`ask(question: str) -> Answer`、`export_workspace(path: Path) -> ExportReceipt`；`ModelProvider.capabilities()`。PC 仅用 loopback 本地 API，启动器管理自身子进程。

- [ ] 将现有 FTS/引用/解析失败保护/任务恢复测试随代码一起抽取；先证明不启动服务器仍能导入、搜索、回读与导出。
- [ ] 抽取核心与网页，去除默认 Codex/Obsidian 个人路径；目录监听由用户选择。FAISS/ONNX/OCR/ASR 用可选依赖与能力探测。
- [ ] 封装平台锁、解析子进程限制与 OCR provider，Windows 不导入 Unix 专用模块；MLX 仅 Apple Silicon 可选。OS 凭证库存连接令牌，不用 base64 冒充加密。
- [ ] 提供基于 sherpa-onnx 的跨平台 CPU ASR provider，复用统一 Transcript 结构，MLX 作为 Mac 可选增强。在 Windows/macOS 干净环境用真实权重断网完成音频→转写→检索→时间码回读；Linux 在 Task 8 复测。未实测平台标实验支持，不能以“无模型降级可启动”代替完整 PC 音频闭环。
- [ ] Go 启动器新增本地模式、端口选择、健康检查、崩溃日志和退出子进程处理；复用网页，加入模型、资料、任务、连接设置。
- [ ] 先交付源码可运行包，再做 Windows/macOS 安装包和干净用户环境验收。`uv run pytest tests/core tests/integration/test_pc_offline.py -q`、`go -C apps/desktop test ./...`；真实本地模型检查问答/总结，缺模型检查关键词与原文降级。

## Task 6：手机与 PC 的双向同步

**Files:** `packages/contracts/schemas/sync.schema.json`、`packages/core/zhixu_core/sync/{outbox,changes,conflicts,assets}.py`、`apps/server/zhixu_server/sync_api.py`、Android `sync/`；`tests/sync/test_{replay,conflicts,assets,cursors,deletes}.py`。

**Interfaces:** 认证后 `GET /v1/capabilities`；`POST /v1/sync/push {hub_epoch,changes}` 返回逐项 receipt；`GET /v1/sync/pull?after_seq=&limit=` 返回 changes/next_seq；`PUT /v1/assets/{sha256}/parts/{part}`、`POST /v1/assets/{sha256}/complete`、`GET /v1/assets/{sha256}` 支持范围读取。`Change = op_id, record_id, base_revision, operation, payload`，同一 op_id 不同 payload 返回冲突。

- [ ] 先写两个副本的确定性测试：响应丢失后重试仍一条记录；离线双方修改保留冲突；删后旧设备重连不复活；附件中断续传哈希不符拒绝完成。
- [ ] 实现本地事务 outbox、协调端事务 change log 与持久收据。离线 A→B→C 用 previous_op_id 串联；同记录一个在途，前序收据推进后序首次发送的 base_revision，发出后 payload 冻结。pull 只更新远端影子，不覆盖待提交编辑；冲突阻塞后续操作。一次 push 可逐项成功，但 receipt 明确，客户端仅清除成功项。
- [ ] 普通编辑/删除冲突返回 `409` 和当前 revision；同一 op_id 重发读取已有 receipt。迟到附件/派生不能清除墓碑，恢复必须显式操作。保留墓碑和收据，首版不做自动压缩回收。加测离线多改、确认、同步中再次编辑与删除后迟到 ASR。
- [ ] 游标过期返回 `410 resync_required`，客户端先保留未发送 outbox，拉完整快照与墓碑，再重放 pending，不覆盖本地冲突副本。
- [ ] 单机转配对显式选择创建/加入：空库直接加入，有数据库迁入需完整包与预览，保留原来源和引用关系。相同 ID 不同内容先冲突；选择另存则事务内映射全部引用，不清空旧库。加入测试必须两端均已有资料/派生/确认。PC 建协调端，二维码/配对码含 TLS 身份指纹，持久令牌不放 URL。
- [ ] 同步入口同时交付认证与配对：一次性短期配对码换取设备令牌；令牌按 read/write/worker 限权、可撤销；配对码过期/复用失败、错误 TLS 身份拒绝，不能等服务器阶段才补保护。Task 8 复用这套实现。
- [ ] `uv run pytest tests/sync -q` 加 Android 同步仪器测试；真机断网新增，恢复后双向回读及附件校验，关 PC 后手机继续录音/保存。

## Task 7：PC 增强、结果回传与协调端切换

**Files:** `packages/core/zhixu_core/processing/{scheduler,leases,results}.py`、`processors/asr/`、`apps/server/zhixu_server/worker_api.py`、`tests/processing/test_{leases,stale_results,confirmations}.py`、`tests/sync/test_hub_migration.py`。

**Interfaces:** `submit_job(JobRequest) -> JobId`；`claim_job(worker_id, capabilities) -> Lease|None`；`finish_job(job_id, fence, result) -> Receipt`。API `POST /v1/jobs`、`GET /v1/jobs/{id}`、`POST /v1/jobs/{id}/cancel`、`POST /v1/worker/claim`、`POST /v1/worker/{id}/complete`。租约默认 120 秒、每 30 秒续约；递增 fence 拒绝旧 worker 写入。

- [ ] 失败测试：同输入/profile 只建一个任务；worker 失联可重领；旧 fence 完成被拒；用户修订后晚到结果只留历史；确认快照不变。
- [ ] 复用现有转写质量/时间码检查，去掉任务 ID 必须以 android-recording 开头等限制；支持用户独立导入的音频。
- [ ] PC 领取手机请求、拉所需原件、处理、上传派生结果；手机可查看前后版本并选择，原件与原始转写保留。ASR/OCR/摘要分别计状态，不能一个“成功”覆盖其余阶段失败。
- [ ] 实现工作空间协调端迁移包：一致性快照、附件清单、收据、游标、墓碑；旧端先持久停写、导入校验、新 `hub_epoch`、重新绑定、事件重放。所有 sync/worker 请求用 `X-Zhixu-Hub-Epoch` 验证，旧代返回 `409 hub_changed`。新端未接收写入前允许回滚，之后必须反向迁移。加测旧端重启仍停写，不支持双协调端并发。
- [ ] 跑 processing 与 migration 测试；用“手机粗转写→PC增强→手机查看”及“PC新增文件→手机搜索”两条真实链路验收。

## Task 8：服务器独立运行与轻量手机模式

**Files:** `apps/server/zhixu_server/{app,auth,worker,cli}.py`、`deploy/{compose.yaml,Dockerfile,.env.example}`、`deploy/backup.py`、`tests/server/test_{profiles,auth,restore}.py`。

**Interfaces:** `create_app(settings: ServerSettings)` 组装与 PC 相同的核心；profile `storage/cpu/gpu`；`zhixu-server init/serve/worker/backup/restore` 为计划中的 CLI 子命令。认证 scope `read/write/worker`；设备撤销立即生效。

- [ ] 测试空配置无个人端点；无模型/无 GPU可启动网页和检索；无认证/撤销令牌拒绝；只读令牌不能写入、worker 不能任意读别的工作空间。
- [ ] Compose 建单服务与可选 worker，数据库/附件/模型使用独立持久目录；模型 profile 显式启用，基础服务不自动下载大权重。
- [ ] 提供与 PC 同功能范围的远程安全网页入口，不直接把旧 localhost 管理 API 绑定公网。路径导入仅由本机管理员配置的目录使用，远程客户端走文件上传。
- [ ] 小时/日总结调度内建为持久作业：以时区、时间窗、证据版本去重，迟到录音可更新机器候选，不改已确认快照；无需 Codex 在运行。
- [ ] 备份使用 SQLite 一致性快照与附件 manifest；在空目录恢复后核对数量、哈希、版本和任务状态。恢复旧备份生成新 epoch，任务 lease 重领，客户端较新 cursor 不再接受。先保留客户端完整副本再对账，服务端缺失不解释为删除；加测恢复点后的本地资料可补回、无副本内容显式报告缺失。
- [ ] `uv run pytest tests/server -q`；`docker compose -f deploy/compose.yaml config` 与隔离实例端到端；移除 PC 后服务器继续可用，手机远端模式断网积压后可追平。

## Task 9：SDK、MCP 与开发者兼容性套件

**Files:** `packages/python-client/zhixu_client/{client,models,bundle}.py`、`connectors/mcp/`、`examples/{text_capture,folder_import,wearable_mock}/`、`docs/developers/`、`tests/sdk/test_contract.py`、`tests/connectors/test_mcp.py`。

**Interfaces:** `ZhixuClient.capabilities()`、`capture(record, assets, idempotency_key)`、`search(query)`、`read_evidence(citation_id)`、`submit_job(request)`；`write_bundle(records, assets, path)` 支持无后端开发。扩展清单含 ID/version/capabilities/permissions/network/input_limits；外部来源键由 workspace+connector_id+external_id 约束唯一。

- [ ] 合成样例测试重复外部事件只产生一条记录；只写设备不能读全部知识；来源变化使旧引用明确失效；协议版本不兼容时报可操作错误。
- [ ] SDK 调用已实现 API，不另建第二套语义；对齐当前 MCP 与设备 API 外部 ID 长度差异，v1 定为 UTF-8 最多 256 字节，不允许控制字符，不把来源 ID 当文件路径。
- [ ] 提供真实 stdio/HTTP MCP 契约测试，工具直接调用领域服务；保留旧 `knowledge_search/read_chunk` 兼容适配或注明新接口迁移方式。
- [ ] 输出两个真实样例：目录文件导入、本地脚本写文字；另交小爱 MCP 接入指南和手环模拟数据，明确真实硬件尚需兼容验收。
- [ ] `uv run pytest tests/sdk tests/connectors -q`；在没有服务器的 PC 模式与隔离服务器模式各运行同一份示例。

## Task 10：多媒体处理扩展与错误隔离

**Files:** `processors/{documents,ocr,video}/`、`tests/processors/test_{documents,video,limits}.py`、`examples/video_audio/`。

**Interfaces:** `Processor.probe(asset: Asset) -> Support`；`run(asset: AssetRef, options: dict) -> Derivation`；`cancel(job_id)` 复用作业层。输出包含 `page` 或 `start_ms/end_ms`，视频画面描述单独声明能力。

- [ ] PDF/图片迁入已有解析/OCR测试，明确“文字解析/OCR”与“看图理解”能力差别；坏 PDF/解压炸弹/超页数超时不得拖垮主进程。
- [ ] 视频首版支持 MP4/MKV/WebM 可解码音轨与 SRT/VTT 字幕；采用可替换外部解码器，首发默认单文件 ≤512 MiB、时长 ≤120 分钟，用户可调低。服务端重查体积与时长，不能只信扩展名。
- [ ] 保留原视频，抽音为工作副本进入 ASR，字幕与结果带时间码；无音轨无字幕时明确 unsupported，不生成虚构摘要。首版不实现语义画面理解。
- [ ] 测试取消杀掉子进程、工作副本释放、原件不变；子进程无主库写权限、不继承连接令牌、不主动联网，受时间/空间限制。
- [ ] `uv run pytest tests/processors -q`；用一份合成视频完成导入→抽音→转写→搜索→时间码回读。解码器的打包和许可条款纳入发行清单。

## Task 11：公开发布准备与模块组合验收

**Files:** `README.md`、`LICENSE`、`NOTICE`、`CONTRIBUTING.md`、`docs/install/`、`docs/validation/support-matrix.md`、`.github/workflows/`、`scripts/check_public_bundle.py`、`tests/integration/test_mode_matrix.py`。

**Interfaces:** 发行物为 Android APK、PC 对应平台包、服务器容器/Compose、可安装 SDK；每个发行物带版本、SHA256、支持矩阵、依赖/模型许可清单和升级说明。

- [ ] 所有者选定代码许可证；生成依赖清单。先扫描待发布快照及包内说明文档、截图，排除个人路径、端点、数据、主机材料、签名和本地内部迁移笔记。
- [ ] 模式矩阵测试至少覆盖：手机单机、PC单机、服务器单机、手机+PC、手机+服务器、三者组合；SDK 在无网络 bundle 模式和 API 模式均验证。停掉增强节点时已存在本地资料仍可用。
- [ ] 三端升级/中断恢复/导出导入；数据库迁移前自动生成可验证备份，失败不破坏旧版本数据。删除应用和删除资料在说明中区分。
- [ ] CI 跑契约/核心/Go/Android 单元与构建，PR 不包含模型；真实模型、真机、长时和跨平台测试以独立收据补齐。不得沿用私人版旧测试数。
- [ ] 在干净用户目录安装一遍，按 README 从零完成单机体验；把不具备实机证据的平台标为实验支持。
- [ ] 形成候选发布快照与文件清单。独立公开仓库和源码预览推送已获授权；签名二进制与正式 Release 仍需完整平台收据。

## 验收记录模板

每个阶段记录：commit；命令与结果；数据/模型哈希；平台/设备；实际通过的用户流程；失败/待验证项。测试通过与真机通过分开。阶段完成需留下可运行入口，不能只交接口空壳或模拟 provider。

## 计划自查

四模块都有独立入口与产物；静默录入有平台边界；端侧模型有真实验收；PC 增强有版本回传；服务器有无 PC 的调度与恢复；开发模块有可执行示例；公开隔离、同步冲突、迟到结果与人工确认均有对应任务。建议先执行 Task 0–4 得到第一份真正独立的手机版本，Task 5 可在共同契约完成后并行。
