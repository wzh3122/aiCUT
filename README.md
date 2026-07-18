# ClipMatch AI

字幕分析与可解释素材匹配平台的首版实现。当前版本优先完成架构文档定义的稳定演示闭环：输入字幕、后台处理、语义分段、关键词与主题提取、每段 3 个素材候选、匹配理由、人工选择和持久化恢复。

## 当前完成度

按题目二验收条款逐项追踪，核心业务闭环已经可运行；要求、实现和证据见 [docs/REQUIREMENTS_TRACEABILITY.md](docs/REQUIREMENTS_TRACEABILITY.md)，测试结果见 [docs/COMPLETION_AUDIT.md](docs/COMPLETION_AUDIT.md)。

| 模块 | 状态 | 已实现范围 |
|---|---|---|
| 文本输入与任务 | 完成 | 参数校验、幂等键、状态、进度、日志、失败与重试接口 |
| 字幕整理 | 完成 | 清洗、规则分段、编辑、排序、关键词、主题、版本冲突 |
| 素材库 | 完成 | 16 条种子素材，其中 10 张带真实预览；支持新增、关键词搜索和类型筛选 |
| 智能匹配 | 完成 | 每段 Top 3、分数、关键词、解释、人工选择、持久化 |
| 前端演示 | 核心完成 | 任务创建、历史任务、进度、编辑、候选选择、刷新恢复 |
| 自动化验收 | 核心完成 | 后端集成测试、独立冒烟脚本、前端生产构建 |
| 音视频输入与 ASR | 完成代码链路 | 文件校验、私有存储、faster-whisper、进度与错误 |
| 任务可靠性 | 单机完成 | 独立线程池、取消、超时、尝试记录、启动恢复、SSE |
| 生产数据层 | 待实现 | PostgreSQL、Alembic、pgvector、本地 Embedding |
| 部署与安全加固 | 核心完成 | Docker Compose、Nginx、可选登录、CI、密钥扫描 |

完成比例基于 P0/P1 验收能力计数，不代表多实例生产就绪度。SQLite 与内置线程池适合单机演示；多实例部署前必须迁移到文档指定的 PostgreSQL + Celery + Redis。

## 本地启动

需要 Python 3.11+ 和 Node.js 20+。

```powershell
python -m pip install -r backend/requirements.txt
python -m uvicorn app.main:app --app-dir backend --reload
```

另开终端：

```powershell
cd frontend
npm.cmd install
npm.cmd run dev
```

打开 `http://localhost:5173`。API 文档位于 `http://localhost:8000/docs`。

## 验证

```powershell
python -m pytest
cd frontend
npm.cmd run build
npm.cmd run test:e2e
```

服务启动后可额外执行：

```powershell
python scripts/smoke_test.py
python scripts/verify_no_secrets.py
```

完整人工验收步骤见 [docs/TEST_PLAN.md](docs/TEST_PLAN.md)，可直接录制的 3–5 分钟流程见 [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md)。

## 匹配算法

当前版本使用稳定、无需外部密钥的规则链路。系统从字幕中提取中英文词元并统计词频，将片段词元与素材名称、描述和关键词做集合重合及部分包含评分，按分数排序后取前三名。理由模板会列出实际参与匹配的关键词。素材不足 3 条时任务明确失败并允许重试。

该方法可解释、启动快，中文切词和深层语义能力有限。下一阶段使用 Sentence Transformers 向量相似度与关键词分数做混合排序，并保留本规则作为降级链路。

## 数据与安全边界

- 不需要外部 AI Key，仓库不包含真实密钥。
- 文本长度上限为 20,000 字符，API 使用 Pydantic 校验。
- SQLite 参数均使用绑定变量，避免字符串拼接查询值。
- 字幕编辑使用乐观锁，过期版本返回 409。
- 已有上传校验和可选演示登录；当前仍无多租户数据隔离和限流，因此适合受控的单机演示环境。

## 演示账号

本地默认不强制登录。设置 `CLIPMATCH_REQUIRE_AUTH=true` 后使用 `.env` 中配置的账号；开发默认值为 `demo / clipmatch-demo`，部署时必须更换。

## 下一阶段优先级

1. PostgreSQL + Alembic，并保持现有 API 契约。
2. Redis + Celery，将当前线程池状态机迁移至多实例 Worker。
3. 本地 Embedding 混合排序与短视频种子素材。
4. API 限流、多租户数据隔离与更完整审计。

## 已知问题与未完成交付

- SQLite + 内置线程池只面向单机演示；多实例部署需要 PostgreSQL、Redis/Celery 和对象存储。
- 16 条种子素材中有 10 张真实图片预览，其余 6 条为元数据占位；目前没有内置短视频。
- ASR 首次运行可能下载模型，部署前应预热模型缓存。
- 当前没有多租户数据隔离和 API 限流，公网演示应使用独立临时账号并限制访问范围。
- 公网 HTTPS 地址、源代码仓库地址和 3–5 分钟演示视频属于候选人的外部提交动作，本地项目无法代为发布。
