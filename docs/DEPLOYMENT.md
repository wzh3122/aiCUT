# 部署说明

## Docker Compose

复制 `.env.example` 为 `.env`，至少替换 `CLIPMATCH_AUTH_SECRET` 和 `CLIPMATCH_DEMO_PASSWORD`，随后执行：

```powershell
docker compose up -d --build
```

访问 `http://localhost:8080`。后端和数据卷不直接暴露到公网；Nginx 是唯一入口，已设置上传限制和基础安全响应头。

## 本地开发

```powershell
python -m pip install -r backend/requirements.txt
cd frontend
npm.cmd install
cd ..
powershell -ExecutionPolicy Bypass -File scripts/start.ps1
```

## 生产注意事项

- 必须设置随机的 `CLIPMATCH_AUTH_SECRET` 和强演示密码。
- 使用 HTTPS，限制管理端口和服务器来源 IP。
- SQLite + 内置线程池适合单机演示。多实例部署需要迁移至 PostgreSQL、Redis 和 Celery。
- 首次 ASR 会下载模型。应在部署阶段预热模型卷，避免现场等待。
- 定期备份 `clipmatch_data`，上传文件根据保留策略清理。

