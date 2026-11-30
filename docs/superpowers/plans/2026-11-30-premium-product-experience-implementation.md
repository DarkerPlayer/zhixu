# 知序高级产品体验 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将桌面 Web 与 Android 从工程预览升级为统一的高级本地知识体验，并加入真实数据驱动的每周总结与记忆探索。

**Architecture:** Python 核心增加无副作用洞察模块，桌面 API 只负责鉴权、参数校验和序列化；Web 在现有原生 HTML/CSS/JS 上重构为无构建离线工作台。Android 保留 Room 与 Activity 边界，以纯 Kotlin 洞察计算和资源化原生组件完成同语义体验。

**Tech Stack:** Python 3.11、FastAPI、SQLite、原生 HTML/CSS/JavaScript、Kotlin 2.1、Android Views/Room、pytest、Robolectric、Android Lint

**Spec:** `docs/superpowers/specs/2026-11-30-premium-product-experience-design.md`

## Global Constraints

- 所有录入必须先本地持久化；网络、模型、解析和 UI 动画失败不得伪造成功或删除草稿/原件。
- 周报仅使用本地已保存记录，确定性、可解释且不修改任何记录。
- 不增加外部 CDN、遥测、在线字体、模型权重或真实用户资料。
- Web 继续遵守现有会话令牌、CSP 和 loopback 安全边界。
- Android 最低 SDK 26、目标 SDK 35，不更改 Room schema 和录音持久化语义。
- 模块工作者只修改各自目录；根配置、`packages/core`、桌面 API 与共享文档由主线程集成。

## Review Focus

- 跨周与非整点时区：本地周一边界必须正确，测试 `offset_minutes=-480` 与 `330`。
- 空库与附件空正文：洞察应返回零值、空词迹和明确提示，不能异常或伪造摘要。
- 保存失败：草稿与文件选择必须保留，成功提示只在 API 201 后出现。
- XSS 与长文本：搜索高亮和详情仅用文本节点，超长摘要截断但原文仍可回读。
- Android 旋转/后台切换：草稿、导航和录音真实状态必须恢复，不能重复保存。

---

### Task 1: Python 每周洞察核心

**Files:**
- Create: `packages/core/zhixu_core/insights.py`
- Modify: `packages/core/zhixu_core/__init__.py`
- Test: `tests/core/test_insights.py`

**Interfaces:**
- Consumes: `zhixu_core.records.Record`、带时区的 `datetime now`、`int offset_minutes`
- Produces: `build_weekly_insight(records: Iterable[Record], *, now: datetime, offset_minutes: int) -> WeeklyInsight` 及可 `asdict()` 的冻结 dataclass

- [ ] **Step 1: 写失败测试**，覆盖空库、周一边界、`-480`/`330` 偏移、类型计数、连续日、上周对比、关键词、七天前回忆、未来记录排除和 160 字符摘录。
- [ ] **Step 2: 运行 `uv run pytest tests/core/test_insights.py -q`**，确认因模块不存在失败。
- [ ] **Step 3: 实现纯函数与 dataclass**；所有排序以 `occurred_at`、`record_id` 形成稳定次序，回忆以本地日期序号对候选取模。
- [ ] **Step 4: 运行核心测试与 `uv run ruff check packages/core/zhixu_core/insights.py tests/core/test_insights.py`**，确认通过。
- [ ] **Step 5: 提交核心洞察变更。**

### Task 2: 桌面洞察 API 与安全边界

**Files:**
- Modify: `apps/desktop/local_app.py`
- Modify: `tests/integration/test_pc_offline.py`

**Interfaces:**
- Consumes: Task 1 `build_weekly_insight` 与 `KnowledgeService.list_records()`
- Produces: `GET /api/insights/weekly?offset_minutes=<int>` JSON，沿用 `/api/*` 会话鉴权

- [ ] **Step 1: 写失败集成测试**，断言未授权 401、合法偏移响应字段、`-841/841` 为 422、空库稳定。
- [ ] **Step 2: 运行目标集成测试**，确认 404/缺少接口失败。
- [ ] **Step 3: 增加路由**，使用 `Query(default=0, ge=-840, le=840)` 和 `datetime.now(UTC)`，在线程池中构建洞察。
- [ ] **Step 4: 运行 `uv run pytest tests/integration/test_pc_offline.py -q`**，确认通过。
- [ ] **Step 5: 提交桌面 API 变更。**

### Task 3: Web/桌面统一高级工作台

**Files:**
- Modify: `packages/web-ui/index.html`
- Modify: `packages/web-ui/assets/workbench.css`
- Modify: `packages/web-ui/assets/workbench.js`
- Test: `tests/integration/test_pc_offline.py`

**Interfaces:**
- Consumes: 原有 imports/records/search/citations/jobs/export API 与 Task 2 weekly insight JSON
- Produces: “今天/资料库/回顾”三视图、命令面板、记录详情层、任务层、拖放导入和响应式视觉系统

- [ ] **Step 1: 增加静态结构测试**，断言 skip link、导航、状态 live region、三个视图、洞察容器、dialog 与键盘可达按钮存在。
- [ ] **Step 2: 重构语义 HTML**，保证无 JavaScript 时仍能理解主要区域，并保留既有表单与下载 ID 的兼容语义。
- [ ] **Step 3: 实现设计令牌与响应式 CSS**，覆盖 360/768/1440 布局、深色模式、减少动画、打印与焦点状态。
- [ ] **Step 4: 重构 JavaScript 状态与渲染**，加入导航、命令面板、快捷键、草稿恢复、自动增高、拖放、类型筛选、详情层、任务层、周报和往日回响；所有用户内容仅写入 `textContent`。
- [ ] **Step 5: 运行 `node --check packages/web-ui/assets/workbench.js` 和桌面集成测试**，确认语法与后端兼容。
- [ ] **Step 6: 用浏览器验证空库、保存、搜索、周报、窄屏和键盘路径并截图审查。**
- [ ] **Step 7: 提交 Web 工作台变更。**

### Task 4: Android 纯 Kotlin 洞察

**Files:**
- Create: `apps/android/app/src/main/java/org/zhixu/app/insights/LocalInsights.kt`
- Create: `apps/android/app/src/test/java/org/zhixu/app/insights/LocalInsightsTest.kt`

**Interfaces:**
- Consumes: `org.zhixu.app.domain.Record` 与 `java.time` 本地日期
- Produces: `buildLocalInsight(records: List<Record>, now: Instant, zoneId: ZoneId): LocalInsight`

- [ ] **Step 1: 写失败 JVM 测试**，覆盖空库、周边界、类型计数、活跃/连续日、词迹、回忆稳定性和未来记录。
- [ ] **Step 2: 运行 `:app:testDebugUnitTest --tests '*LocalInsightsTest'`**，确认缺少实现失败。
- [ ] **Step 3: 实现无 Android Context 的纯 Kotlin 计算**，字段与 Python 语义对应。
- [ ] **Step 4: 运行目标 JVM 测试**，确认通过。
- [ ] **Step 5: 提交 Android 洞察变更。**

### Task 5: Android 原生视觉与操作升级

**Files:**
- Modify: `apps/android/app/src/main/java/org/zhixu/app/ui/MainActivity.kt`
- Create: `apps/android/app/src/main/java/org/zhixu/app/ui/DesignSystem.kt`
- Create: `apps/android/app/src/main/res/values/colors.xml`
- Create: `apps/android/app/src/main/res/values/dimens.xml`
- Create: `apps/android/app/src/main/res/values/strings.xml`
- Create: `apps/android/app/src/main/res/values/styles.xml`
- Create/Modify: `apps/android/app/src/main/res/drawable/*.xml`
- Modify: `apps/android/app/src/main/AndroidManifest.xml`
- Modify: `apps/android/app/src/test/java/org/zhixu/app/ui/MainActivityTest.kt`

**Interfaces:**
- Consumes: Task 4 `LocalInsight`、现有 repository/queue/models/recording services
- Produces: 首页/资料/回顾分段体验、资源化主题、快速操作、周报卡、可访问记录卡和统一详情对话框

- [ ] **Step 1: 写 Robolectric 失败测试**，断言导航、保存快捷动作、周报空状态、内容描述、草稿恢复和录音状态标签。
- [ ] **Step 2: 建立资源化主题与 `DesignSystem` 工厂**，集中 dp/sp、颜色、圆角、卡片和按钮层级。
- [ ] **Step 3: 重构 Activity 结构**，保留既有持久化/文件/录音/模型方法，只替换视图组织和反馈；保存成功仅在 repository 返回后出现。
- [ ] **Step 4: 接入回顾页**，后台读取 records 后计算洞察并在主线程渲染，空库不阻塞其他操作。
- [ ] **Step 5: 运行 JVM 测试、Lint 与 Debug APK 构建**。
- [ ] **Step 6: 在模拟器验证旋转、键盘、导入、录音状态、详情和 360dp 布局。**
- [ ] **Step 7: 提交 Android 体验变更。**

### Task 6: 全局质量审查与公开发布

**Files:**
- Modify: `README.md`
- Modify: `docs/known-limitations.md`
- Modify: `docs/validation/support-matrix.md`
- Modify: relevant test documentation only when verified

**Interfaces:**
- Consumes: Tasks 1–5 完成状态
- Produces: 对外准确能力描述、验证证据、干净公开提交

- [ ] **Step 1: 新鲜审查者检查数据真实性、保存失败、时区、XSS、无障碍、窄屏和 Android 生命周期。**
- [ ] **Step 2: 根据审查修复问题并补回归测试。**
- [ ] **Step 3: 运行 `uv run pytest -q`、Ruff、JS 语法、Go、Android test/lint/assemble 与公开包扫描。**
- [ ] **Step 4: 更新能力与限制文档，只声明已验证结果。**
- [ ] **Step 5: 检查 diff、提交并推送；确认远端 SHA 和 Actions。**
