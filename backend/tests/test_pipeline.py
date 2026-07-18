import os
import io
import threading
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

os.environ["CLIPMATCH_DATABASE"] = "backend/data/test_clipmatch.db"
os.environ["CLIPMATCH_SEED_ASSETS"] = "true"

from fastapi.testclient import TestClient

from app.db import database_path
from app.main import app
import app.services as services
import app.runner as runner_module
from app.db import connect
from app.runner import TaskRunner


def wait_task(client, task_id, terminal=("SUCCESS", "FAILED", "TIMED_OUT", "CANCELLED"), timeout=5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        task = client.get(f"/api/v1/tasks/{task_id}").json()
        if task["status"] in terminal:
            return task
        time.sleep(0.02)
    raise AssertionError(f"task {task_id} did not finish: {task}")


def wav_bytes(seconds=0.05):
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\x00\x00" * int(16000 * seconds))
    return output.getvalue()


def setup_function():
    database_path().unlink(missing_ok=True)


def test_text_pipeline_returns_three_matches_and_persists_selection():
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/tasks",
            headers={"Idempotency-Key": "pipeline-test"},
            json={"text": "人工智能帮助团队分析数据。创作者可以选择更合适的视觉素材。"},
        )
        assert response.status_code == 202
        task_id = response.json()["task_id"]
        task = wait_task(client, task_id)
        assert task["status"] == "SUCCESS"
        assert task["progress"] == 100
        assert len(task["segments"]) >= 1
        assert all(len(segment["matches"]) == 3 for segment in task["segments"])
        assert all(match["reason"] for segment in task["segments"] for match in segment["matches"])

        segment = task["segments"][0]
        asset_id = segment["matches"][1]["asset"]["id"]
        saved = client.put(f"/api/v1/segments/{segment['id']}/selection", json={"asset_id": asset_id})
        assert saved.status_code == 200
        reloaded = client.get(f"/api/v1/tasks/{task_id}").json()
        assert reloaded["segments"][0]["selected_asset_id"] == asset_id


def test_idempotency_and_optimistic_locking():
    with TestClient(app) as client:
        headers = {"Idempotency-Key": "same-request"}
        first = client.post("/api/v1/tasks", headers=headers, json={"text": "城市数据分析推动商业增长。"}).json()
        second = client.post("/api/v1/tasks", headers=headers, json={"text": "不同内容不会重复创建。"}).json()
        assert first["task_id"] == second["task_id"]
        assert second["deduplicated"] is True

        segment = wait_task(client, first["task_id"])["segments"][0]
        updated = client.patch(f"/api/v1/segments/{segment['id']}", json={"text": "城市数据促进业务增长。", "version": segment["version"]})
        assert updated.status_code == 200
        conflict = client.patch(f"/api/v1/segments/{segment['id']}", json={"text": "过期修改", "version": segment["version"]})
        assert conflict.status_code == 409


def test_asset_search_and_segment_reorder():
    with TestClient(app) as client:
        search = client.get("/api/v1/assets", params={"q": "数据", "type": "image"})
        assert search.status_code == 200
        assert search.json()["items"]

        created = client.post("/api/v1/tasks", json={"text": "团队讨论项目。数据分析支持决策。自然环境需要保护。"}).json()
        task = wait_task(client, created["task_id"])
        ids = [segment["id"] for segment in task["segments"]]
        reversed_ids = list(reversed(ids))
        result = client.put(f"/api/v1/tasks/{task['id']}/segments/order", json={"segment_ids": reversed_ids})
        assert result.status_code == 200
        reloaded = client.get(f"/api/v1/tasks/{task['id']}").json()
        assert [segment["id"] for segment in reloaded["segments"]] == reversed_ids


def test_media_upload_asr_and_traceability(monkeypatch):
    monkeypatch.setattr(services, "transcribe_media", lambda _: ("团队使用人工智能分析数据。", "fake-whisper-tiny", "zh"))
    with TestClient(app) as client:
        response = client.post("/api/v1/tasks/media", files={"file": ("sample.wav", wav_bytes(), "audio/wav")})
        assert response.status_code == 202
        task = wait_task(client, response.json()["task_id"])
        assert task["status"] == "SUCCESS"
        assert task["input_type"] == "audio"
        assert task["model_name"] == "fake-whisper-tiny"
        assert task["attempts"][0]["status"] == "SUCCESS"
        assert any(log["stage"] == "asr" for log in task["logs"])


def test_media_validation_rejects_spoofed_file():
    with TestClient(app) as client:
        response = client.post("/api/v1/tasks/media", files={"file": ("fake.wav", b"not-a-wave", "audio/wav")})
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "INVALID_FILE_TYPE"
        assert response.headers["X-Trace-Id"]


def test_running_task_can_be_cancelled(monkeypatch):
    started, release = threading.Event(), threading.Event()

    def delayed_asr(_):
        started.set()
        release.wait(2)
        return "需要取消的语音任务。", "fake-whisper", "zh"

    monkeypatch.setattr(services, "transcribe_media", delayed_asr)
    with TestClient(app) as client:
        task_id = client.post("/api/v1/tasks/media", files={"file": ("sample.wav", wav_bytes(), "audio/wav")}).json()["task_id"]
        assert started.wait(1)
        cancelled = client.post(f"/api/v1/tasks/{task_id}/cancel")
        assert cancelled.status_code == 202
        release.set()
        task = wait_task(client, task_id)
        assert task["status"] == "CANCELLED"


def test_timeout_retry_and_sse(monkeypatch):
    monkeypatch.setenv("CLIPMATCH_TASK_TIMEOUT", "0")
    with TestClient(app) as client:
        created = client.post("/api/v1/tasks", json={"text": "任务会触发截止时间校验。"}).json()
        task = wait_task(client, created["task_id"])
        assert task["status"] == "TIMED_OUT"
        assert task["error_code"] == "TASK_TIMEOUT"
        monkeypatch.setenv("CLIPMATCH_TASK_TIMEOUT", "30")
        assert client.post(f"/api/v1/tasks/{task['id']}/retry").status_code == 202
        succeeded = wait_task(client, task["id"])
        assert succeeded["status"] == "SUCCESS"
        with client.stream("GET", f"/api/v1/tasks/{task['id']}/events") as response:
            body = "".join(response.iter_text())
        assert "event: task" in body and '"SUCCESS"' in body


def test_asset_file_upload_and_edit_rematches():
    png = b"\x89PNG\r\n\x1a\n" + b"test-content"
    with TestClient(app) as client:
        uploaded = client.post(
            "/api/v1/assets/upload",
            files={"file": ("scene.png", png, "image/png")},
            data={"name": "测试画面", "type": "image", "description": "数据场景", "keywords": "数据,测试", "tags": "演示"},
        )
        assert uploaded.status_code == 201
        assert uploaded.json()["keywords"] == ["数据", "测试"]
        task_id = client.post("/api/v1/tasks", json={"text": "森林生态环境保护。"}).json()["task_id"]
        segment = wait_task(client, task_id)["segments"][0]
        old_matches = [item["asset"]["id"] for item in segment["matches"]]
        updated = client.patch(f"/api/v1/segments/{segment['id']}", json={"text": "数据测试分析。", "version": segment["version"]})
        assert updated.status_code == 200
        refreshed = client.get(f"/api/v1/tasks/{task_id}").json()["segments"][0]
        assert "数据" in refreshed["keywords"]
        assert uploaded.json()["id"] in [item["asset"]["id"] for item in refreshed["matches"]]
        assert [item["asset"]["id"] for item in refreshed["matches"]] != old_matches


def test_optional_auth_protects_api(monkeypatch):
    monkeypatch.setenv("CLIPMATCH_REQUIRE_AUTH", "true")
    with TestClient(app) as client:
        assert client.get("/api/v1/tasks").status_code == 401
        bad = client.post("/api/v1/auth/login", json={"username": "demo", "password": "wrong-password"})
        assert bad.status_code == 401
        login = client.post("/api/v1/auth/login", json={"username": "demo", "password": "clipmatch-demo"})
        assert login.status_code == 200
        token = login.json()["access_token"]
        response = client.get("/api/v1/tasks", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200


def test_path_traversal_filename_is_sanitized(monkeypatch):
    monkeypatch.setattr(services, "transcribe_media", lambda _: ("安全文件名测试。", "fake-whisper", "zh"))
    with TestClient(app) as client:
        response = client.post("/api/v1/tasks/media", files={"file": ("../../escape.wav", wav_bytes(), "audio/wav")})
        assert response.status_code == 202
        task = wait_task(client, response.json()["task_id"])
        assert task["status"] == "SUCCESS"


def test_asset_keywords_can_be_generated():
    with TestClient(app) as client:
        response = client.post("/api/v1/assets", json={"name": "绿色城市交通", "type": "image", "description": "低碳出行与公共交通"})
        assert response.status_code == 201
        assert response.json()["keywords_generated"] is True
        assert response.json()["keywords"]


def test_runner_does_not_drop_immediate_resubmit(monkeypatch):
    first_started, release, second_finished = threading.Event(), threading.Event(), threading.Event()
    calls = []

    def controlled(task_id):
        calls.append(task_id)
        if len(calls) == 1:
            first_started.set()
            release.wait(2)
        else:
            second_finished.set()

    monkeypatch.setattr(runner_module, "run_pipeline", controlled)
    runner = TaskRunner(1)
    try:
        runner.submit("same-task")
        assert first_started.wait(1)
        runner.submit("same-task")
        release.set()
        assert second_finished.wait(1)
        assert calls == ["same-task", "same-task"]
    finally:
        runner.shutdown()


def test_stale_worker_task_is_recovered():
    with TestClient(app) as client:
        task_id = client.post("/api/v1/tasks", json={"text": "中断任务应当自动恢复处理。"}).json()["task_id"]
        assert wait_task(client, task_id)["status"] == "SUCCESS"
        stale = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
        with connect() as db:
            db.execute("UPDATE tasks SET status='PROCESSING',stage='matching',heartbeat_at=? WHERE id=?", (stale, task_id))
        assert app.state.runner.recover(stale_seconds=60) == 1
        recovered = wait_task(client, task_id)
        assert recovered["status"] == "SUCCESS"
        assert any(log["stage"] == "recovered" for log in recovered["logs"])


def test_multiple_tasks_complete_without_database_lock():
    with TestClient(app) as client:
        def create(index):
            response = client.post("/api/v1/tasks", headers={"Idempotency-Key": f"parallel-{index}"}, json={"text": f"第 {index} 个并发任务分析团队数据和内容。"})
            assert response.status_code == 202
            return response.json()["task_id"]

        with ThreadPoolExecutor(max_workers=6) as pool:
            ids = list(pool.map(create, range(12)))
        results = [wait_task(client, task_id, timeout=10) for task_id in ids]
        assert all(task["status"] == "SUCCESS" for task in results)
        assert len(set(ids)) == 12


def test_external_ai_failure_degrades_to_local_rules(monkeypatch):
    monkeypatch.setattr(services, "external_topic", lambda text, fallback: (fallback, True, "外部 AI 服务不可用，已使用本地规则结果"))
    with TestClient(app) as client:
        task_id = client.post("/api/v1/tasks", json={"text": "本地规则应在外部服务失败时继续完成任务。"}).json()["task_id"]
        task = wait_task(client, task_id)
        assert task["status"] == "SUCCESS"
        assert task["degraded"] is True
        assert task["degradation_message"]
        assert any(log["stage"] == "fallback" for log in task["logs"])


def test_system_health_reports_real_components():
    with TestClient(app) as client:
        response = client.get("/api/v1/system/health")
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] in {"ok", "degraded"}
        assert payload["components"]["database"]["status"] == "ok"
        assert payload["components"]["database"]["asset_count"] >= 10
        assert payload["components"]["runner"]["status"] == "ok"
        assert payload["components"]["matching"]["status"] == "ok"
        assert payload["components"]["asr"]["status"] in {"ok", "unavailable"}


def test_fresh_database_seeds_real_preview_assets():
    with TestClient(app) as client:
        assets = client.get("/api/v1/assets").json()["items"]
        previews = [asset for asset in assets if asset["preview_url"]]
        assert len(assets) >= 16
        assert len(previews) >= 10
        for asset in previews:
            response = client.get(asset["preview_url"])
            assert response.status_code == 200
            assert response.headers["content-type"] == "image/jpeg"
            assert response.content.startswith(b"\xff\xd8\xff")
