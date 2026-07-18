# 测试与验收计划

## 自动化门槛

```powershell
python -m pytest
cd frontend
npm.cmd run build
npm.cmd run test:e2e
cd ..
python scripts/verify_no_secrets.py
python scripts/create_release_manifest.py
```

服务启动后执行 `python scripts/smoke_test.py`。

## 当前自动化覆盖

- 文本任务、异步状态、Top 3 推荐、理由与选择持久化。
- 幂等创建、编辑乐观锁、顺序调整、搜索和筛选。
- 媒体文件头校验、路径穿越文件名、ASR 管线接口。
- 运行中取消、截止时间、失败重试、SSE 和尝试追踪。
- 素材文件上传、自动关键词、字幕编辑后重新匹配。
- 可选登录保护、错误结构和追踪 ID。
- 前端 TypeScript 与生产构建。
- 常见密钥模式扫描。

## 人工验收

1. 创建多段字幕任务并观察真实进度。
2. 修改字幕，确认关键词和候选随之变化。
3. 调整顺序，搜索其他素材并替换，刷新确认保存。
4. 上传伪造扩展名文件，确认明确拒绝。
5. 上传含语音的短 WAV/MP4，确认 ASR、分段和匹配成功。
6. 开启登录要求，验证未授权访问和演示账号。
7. 重启后端，确认历史任务、选择和素材仍存在。
