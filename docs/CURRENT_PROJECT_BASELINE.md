# ClipMatch AI 当前项目基线

> 审计日期：2026-07-19  
> 对应迭代：迭代 0（项目基线审计）  
> 审计依据：`ITERATION_EXECUTION_GUIDE_CODEX.md`  
> 结论边界：本文件记录当前工作区与本机环境的可复核事实，不代表多实例生产就绪或公网验收完成。

## 1. 结论要点

1. 单机核心闭环已有可靠基线：后端 `17/17` 测试通过，浏览器 E2E `2/2` 通过，前端生产构建通过，密钥模式扫描通过。
2. 当前实现采用 SQLite + 进程内 `ThreadPoolExecutor`。指南迭代 1 指定的 PostgreSQL、SQLAlchemy、Alembic、Redis、Celery 尚未实现，数据库迁移目录也不存在。
3. 当前工作区没有 `.git` 元数据，无法核验提交历史、Git 历史中的 Secret 或执行基于提交的回滚。
4. 本机没有 Docker，无法提供 Compose 配置解析、容器构建、健康检查、持久卷重启恢复的实测证据。
5. 工程质量门未闭合：Python 环境缺少 Ruff、Mypy；前端没有 `typecheck`、`lint`、`test` 脚本。`npm run build` 内含 TypeScript 编译，因此 TypeScript 编译本身已通过。
6. 下一轮应进入迭代 1，先建立生产数据层与迁移基础，并保持现有 API 契约和已通过的单机业务测试。

## 2. 环境与仓库审计

| 项目 | 状态 | 证据 | 问题 | 优先级 |
|---|---|---|---|---|
| 工作区结构 | 部分通过 | 存在 `backend/`、`frontend/`、`docker-compose.yml`、`.env.example`、`tests`、`docs/`、`.github/` | 缺少 `migrations/` 或 Alembic 目录 | P0 |
| Git 工作区 | 失败 | `git status --short --branch` 返回“not a git repository” | 无法审计历史、提交边界与 Git 回滚 | P0 |
| Git 最近提交 | 未执行 | 当前目录及父目录无 `.git` | `git log --oneline -20` 无有效目标 | P0 |
| Python | 可用 | Python 3.11.9 | 无 | - |
| Node.js / npm | 可用 | Node.js 24.14.1，npm 11.11.0 | README 声明 Node.js 20+，当前版本满足 | - |
| Docker | 环境阻塞 | `docker` 命令不存在 | 无法执行容器质量门 | P0 |

## 3. 核心能力基线

| 项目 | 状态 | 证据 | 问题 | 优先级 |
|---|---|---|---|---|
| 后端启动 | 通过 | Playwright 启动 Uvicorn，`/api/health` 就绪，2 项 E2E 完成 | 仅验证单机 Uvicorn | - |
| 前端启动 | 通过 | Playwright 启动 Vite，浏览器完成核心流程 | 未验证 Docker/Nginx 入口 | P0 |
| 数据库初始化 | 部分通过 | `init_db()` 可创建 SQLite 表；后端测试 17 项通过 | 使用运行时 DDL 和 `_ensure_columns`，无版本化迁移 | P0 |
| 数据持久化 | 单机通过 | E2E 验证字幕编辑、素材替换和刷新恢复 | 未验证 PostgreSQL、容器卷、跨实例一致性 | P0 |
| 异步任务 | 单机通过 | `ThreadPoolExecutor`、状态进度、取消、超时、恢复和重试已有测试 | 无 Celery Worker、Redis Broker，多实例会重复调度 | P0 |
| 核心闭环 | 通过 | 文本任务、分段、Top 3、理由、编辑、排序、选择、刷新恢复由 Pytest 与 E2E 覆盖 | 拆分、合并接口及前端操作尚缺；编辑器按钮明确禁用 | P1 |
| 音视频 ASR | 代码与既有测试通过 | 文件校验、私有路径、faster-whisper 链路存在；集成测试通过 | 本轮未重复下载/运行真实 ASR 模型 | P1 |
| 素材库 | 通过 | 上传与搜索 E2E 通过；后端测试覆盖种子素材和筛选 | 视频缩略图、EXIF 清理证据不足 | P1 |
| 登录 | 部分通过 | 可选演示登录与令牌测试存在 | 无多租户隔离、限流 | P1 |
| 公网验收 | 未完成 | 当前仅本地证据 | 缺 HTTPS 公网地址与独立访客验收 | P0（交付前） |

## 4. 数据模型与目标差异

当前 SQLite 表：`tasks`、`task_logs`、`assets`、`media_files`、`task_attempts`、`users`、`segments`、`matches`、`selections`。

指南目标表：`processing_tasks`、`task_logs`、`subtitle_segments`、`assets`、`segment_matches`、`segment_selections`、`ai_runs`。

| 差异 | 当前事实 | 风险 |
|---|---|---|
| ORM 与数据库 | 直接使用 `sqlite3` 和 SQL 字符串 | 无 SQLAlchemy 模型层；迁移到 PostgreSQL 时需保持事务与 API 行为一致 |
| 迁移 | 启动时 `CREATE TABLE IF NOT EXISTS` + `ALTER TABLE` | 无版本、降级和部署前检查，无法证明空库升级及回滚路径 |
| 队列 | 进程内线程池 | 进程退出或多实例运行时缺少集中式任务所有权 |
| AI 运行记录 | 使用 `task_attempts` 和任务模型字段 | 与目标 `ai_runs` 的调用级追踪范围不完全一致 |
| 分数模型 | `matches.score` 单一分数 | 缺 `semantic_score`、`keyword_score`、`final_score` 的独立持久化 |
| 时间字段 | 部分业务表缺 `created_at/updated_at` | 审计、增量同步和问题定位能力不足 |
| 状态约束 | `tasks.status` 为普通文本 | 数据库层未限制非法状态与进度范围 |

迭代 1 需要先确定兼容策略：优先保留现有 API 返回字段，通过 SQLAlchemy 映射和 Alembic 迁移逐步替换存储层，避免前后端同时大改。

## 5. 页面与路由基线

已实现页面路径：

- `/dashboard`
- `/tasks`
- `/tasks/new`
- `/tasks/:taskId`
- `/tasks/:taskId/editor`
- `/assets`
- `/system`
- `/help/demo`
- 未匹配路径的 404 空态

与指南路由的差异：

- 登录当前由鉴权状态内嵌呈现，没有独立 `/login` 路由。
- 没有独立 `/tasks/:taskId/processing`，任务详情页承担处理状态展示。
- 指南使用 `/system-status`，当前实现为 `/system`。

这些差异当前不阻断单机闭环。后续若严格遵循指南路由，应增加兼容跳转，避免破坏既有深链接。

## 6. 质量门结果

### 6.1 功能门

| 检查 | 结果 | 证据 |
|---|---|---|
| 核心路径可操作 | 通过 | Playwright 2/2 |
| 刷新恢复 | 通过 | E2E 覆盖编辑、替换和刷新持久化 |
| 重复提交幂等 | 通过 | 后端测试覆盖 `Idempotency-Key` |
| 异常与恢复入口 | 部分通过 | 失败、超时、取消、重试存在；AI 失败有规则降级测试 |
| 完整编辑能力 | 失败 | 拆分、合并、重新匹配仍为禁用按钮 |

### 6.2 工程门

| 命令 | 结果 | 说明 |
|---|---|---|
| `python -m pytest` | 通过 | 17 passed in 3.04s |
| `python -m ruff check .` | 未通过 | 当前 Python 环境未安装 Ruff |
| `python -m mypy .` | 未通过 | 当前 Python 环境未安装 Mypy |
| `npm ci` | 通过 | 安装 28 个包，审计 0 漏洞 |
| `npm run build` | 通过 | `tsc && vite build`，1577 个模块完成构建 |
| `npm run typecheck` | 未通过 | `package.json` 无该脚本；TypeScript 已由 build 编译通过 |
| `npm run lint` | 未通过 | `package.json` 无该脚本 |
| `npm test` | 未通过 | `package.json` 无该脚本 |
| `npm run test:e2e` | 通过 | 2 passed in 10.5s |
| `docker compose config` | 环境阻塞 | 本机无 Docker |
| `docker compose up -d --build` | 未执行 | 本机无 Docker |

### 6.3 体验门

- E2E 已验证文本主流程、顺序调整、素材替换、刷新恢复与图片上传。
- 页面具有 Loading、Empty、Error、Success 状态的实现和部分自动化覆盖。
- 浏览器自动化使用本机 Edge 无头模式，本轮 2 项均通过。
- 1024px、移动端、浏览器返回、长列表性能尚无本轮专项证据。
- 编辑器存在禁用按钮：撤销、重做、重新匹配、拆分。这些入口通过禁用状态避免无响应，但对应业务能力仍缺失。

### 6.4 安全门

| 检查 | 结果 | 边界 |
|---|---|---|
| 工作区已知 Secret 模式 | 通过 | `python scripts/verify_no_secrets.py` 返回 PASS |
| `.env` 提交防护 | 通过 | `.gitignore` 忽略 `.env`，`.env.example` 使用占位符 |
| 上传目录防护 | 通过 | `backend/data/` 被忽略，上传写入私有本地路径 |
| Git 历史 Secret | 无法验证 | 无 `.git` 元数据 |
| 前端 Bundle Secret | 部分通过 | 本地扫描通过；尚无专用 bundle 扫描报告 |
| 日志隐私 | 部分通过 | 有结构化阶段日志；需补充完整字幕、Token、Cookie 的自动化反例测试 |

## 7. P0 阻塞与处理顺序

1. **恢复或初始化可信 Git 仓库边界。** 需要提交历史、差异审计与可回滚基线；初始化新仓库前应确认是否存在应保留的远端历史。
2. **建立 PostgreSQL + SQLAlchemy + Alembic 数据层。** 先补模型与空库迁移，再迁移服务层；保持现有 API 契约和 17 项测试行为。
3. **建立 Redis + Celery Worker。** 将任务状态机从进程内线程池迁移到队列，补幂等、超时、重试、恢复和重复写入测试。
4. **补齐质量工具链。** 固定 Ruff、Mypy、前端 lint 与组件测试依赖和脚本，确保工程门可在 CI 重复执行。
5. **在具备 Docker 的环境完成实机验收。** 验证 Compose 配置、构建、健康检查、迁移、Worker、持久卷重启恢复。

第 1 项涉及仓库来源决策；在来源未知时不自动初始化，以免切断原有版本历史。第 2 至第 4 项可作为下一轮迭代 1 的实现范围。

## 8. 迭代 0 输出记录

```text
迭代编号：0
本轮目标：确认已有实现、缺陷和真实可运行程度，形成后续迭代依据。
已完成：结构审计；后端测试；前端依赖安装与构建；浏览器 E2E；密钥扫描；数据模型、路由、队列和部署差异审计。
未完成：Docker 实机验证；Git 历史审计；Ruff、Mypy、前端 lint 与组件测试。
新增文件：docs/CURRENT_PROJECT_BASELINE.md
修改文件：无业务文件修改
删除文件：无
数据库变更：无
接口变更：无
测试命令与结果：pytest 17/17；Playwright 2/2；npm build 通过；Secret 扫描通过；缺失脚本和工具已如实记录。
手工验证结果：本轮采用浏览器自动化验证本地主流程；未执行额外人工点击验收。
发现问题：无 Git 元数据；缺生产数据层和任务队列；Docker 不可用；质量脚本不完整；拆分/合并未实现。
剩余风险：多实例一致性、版本化迁移、容器恢复、公网安全与完整编辑闭环尚未证明。
下一轮进入条件：基线文档完成；P0 顺序明确。进入迭代 1 前需确认 Git 仓库来源，或接受在当前无历史目录继续开发。
回滚方法：删除 docs/CURRENT_PROJECT_BASELINE.md；本轮无业务代码、数据库结构和 API 变更。
```
