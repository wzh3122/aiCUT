"""Run against an already started API: python scripts/smoke_test.py."""
import json
import time
import urllib.request


BASE = "http://localhost:8000/api/v1"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(path: str, method: str = "GET", payload=None):
    body = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(BASE + path, data=body, method=method, headers={"Content-Type": "application/json"})
    with OPENER.open(request, timeout=10) as response:
        return json.load(response)


created = call("/tasks", "POST", {"text": "人工智能帮助团队理解数据。内容创作者可以选择最合适的素材。"})
task_id = created["task_id"]
for _ in range(20):
    task = call(f"/tasks/{task_id}")
    if task["status"] in {"SUCCESS", "FAILED"}:
        break
    time.sleep(0.25)
assert task["status"] == "SUCCESS", task
assert task["segments"] and all(len(item["matches"]) >= 3 for item in task["segments"])
segment = task["segments"][0]
asset_id = segment["matches"][0]["asset"]["id"]
call(f"/segments/{segment['id']}/selection", "PUT", {"asset_id": asset_id})
assert call(f"/tasks/{task_id}")["segments"][0]["selected_asset_id"] == asset_id
print(f"PASS: task={task_id}, segments={len(task['segments'])}, selection={asset_id}")
