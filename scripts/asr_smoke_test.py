"""Real local ASR acceptance test against a running API."""
import sys
import time
from pathlib import Path

import httpx


BASE = "http://127.0.0.1:8000/api/v1"
audio = Path(sys.argv[1] if len(sys.argv) > 1 else "backend/data/asr-test.wav")
if not audio.is_file():
    raise SystemExit(f"Audio fixture does not exist: {audio}")

with httpx.Client(base_url=BASE, timeout=30, trust_env=False) as client:
    with audio.open("rb") as source:
        response = client.post("/tasks/media", files={"file": (audio.name, source, "audio/wav")})
    response.raise_for_status()
    task_id = response.json()["task_id"]
    deadline = time.time() + 120
    while time.time() < deadline:
        task = client.get(f"/tasks/{task_id}").json()
        if task["status"] in {"SUCCESS", "FAILED", "TIMED_OUT", "CANCELLED"}:
            break
        time.sleep(0.25)
    assert task["status"] == "SUCCESS", task
    assert "Artificial" in task["source_text"], task["source_text"]
    assert task["model_name"].startswith("faster-whisper"), task["model_name"]
    assert task["segments"] and all(len(item["matches"]) == 3 for item in task["segments"])
    print(f"PASS real ASR: task={task_id}, transcript={task['source_text']!r}, segments={len(task['segments'])}")
