# API 摘要

服务地址默认是 `http://localhost:8000`，交互文档位于 `/docs`。

## 任务

- `POST /api/v1/tasks`：创建文本任务，支持 `Idempotency-Key`。
- `POST /api/v1/tasks/media`：上传音频或视频并创建 ASR 任务。
- `GET /api/v1/tasks`：任务列表。
- `GET /api/v1/tasks/{id}`：任务、片段、候选、选择、日志和尝试记录。
- `GET /api/v1/tasks/{id}/events`：SSE 状态与日志流。
- `POST /api/v1/tasks/{id}/retry`：重试失败或超时任务。
- `POST /api/v1/tasks/{id}/cancel`：取消排队或运行中的任务。

## 字幕与素材

- `PATCH /api/v1/segments/{id}`：按版本编辑字幕并重新计算关键词和推荐。
- `PUT /api/v1/tasks/{id}/segments/order`：持久化片段顺序。
- `PUT /api/v1/segments/{id}/selection`：保存人工选择。
- `GET /api/v1/assets?q=&type=`：搜索和筛选素材。
- `POST /api/v1/assets`：创建素材元数据，省略关键词时自动生成。
- `POST /api/v1/assets/upload`：上传图片或短视频素材。

## 登录与错误

- `POST /api/v1/auth/login`：演示账号登录，返回 8 小时 HMAC 令牌。
- `GET /api/v1/auth/config`：返回是否强制登录。

统一错误结构：

```json
{"error":{"code":"INVALID_FILE_TYPE","message":"文件内容与扩展名不一致","trace_id":"...","retryable":false}}
```

