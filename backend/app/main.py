import json
import os
import asyncio
import importlib.util
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from .auth import issue_token, seed_demo_user, verify_password, verify_token
from .db import connect, decode_json, init_db
from .files import ASSET_EXTENSIONS, MAX_ASSET_BYTES, MAX_MEDIA_BYTES, MEDIA_EXTENSIONS, FileValidationError, find_ffmpeg, save_upload
from .runner import TaskRunner
from .services import add_log, keywords as extract_keywords, new_id, now, rematch_segment, seed_assets, task_payload


class TaskCreate(BaseModel):
    text: str = Field(min_length=4, max_length=20000)


class SegmentUpdate(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    version: int = Field(ge=1)


class ReorderRequest(BaseModel):
    segment_ids: list[str] = Field(min_length=1)


class SelectionRequest(BaseModel):
    asset_id: str


class AssetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    type: str = Field(pattern="^(image|video)$")
    description: str = Field(default="", max_length=500)
    keywords: list[str] = Field(default_factory=list, max_length=20)
    color: str = Field(default="#2563eb", pattern=r"^#[0-9a-fA-F]{6}$")


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=6, max_length=200)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    if os.getenv("CLIPMATCH_SEED_ASSETS", "true").lower() == "true":
        seed_assets()
    seed_demo_user()
    runner = TaskRunner(int(os.getenv("CLIPMATCH_WORKERS", "2")))
    app.state.runner = runner
    runner.recover()
    try:
        yield
    finally:
        runner.shutdown()


app = FastAPI(title="ClipMatch AI", version="0.1.0", lifespan=lifespan)
origins = [x.strip() for x in os.getenv("CLIPMATCH_ALLOWED_ORIGINS", "http://localhost:5173").split(",")]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def optional_auth(request: Request, call_next):
    request.state.trace_id = request.headers.get("X-Trace-Id") or secrets.token_hex(12)
    required = os.getenv("CLIPMATCH_REQUIRE_AUTH", "false").lower() == "true"
    public = request.url.path in {"/api/health", "/api/v1/auth/login", "/api/v1/auth/config"} or request.url.path.startswith(("/docs", "/openapi"))
    if required and not public:
        header = request.headers.get("Authorization", "")
        user = verify_token(header.removeprefix("Bearer ").strip()) if header.startswith("Bearer ") else None
        if not user:
            return JSONResponse(status_code=401, content={"error": {"code": "UNAUTHORIZED", "message": "请登录后继续", "trace_id": request.state.trace_id, "retryable": False}}, headers={"X-Trace-Id": request.state.trace_id})
        request.state.user = user
    response = await call_next(request)
    response.headers["X-Trace-Id"] = request.state.trace_id
    return response


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    detail = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
    code = detail.get("code") or {400: "BAD_REQUEST", 401: "UNAUTHORIZED", 404: "NOT_FOUND", 409: "CONFLICT"}.get(exc.status_code, "HTTP_ERROR")
    return JSONResponse(status_code=exc.status_code, content={"error": {"code": code, "message": detail.get("message", "请求失败"), "trace_id": request.state.trace_id, "retryable": bool(detail.get("retryable", False))}}, headers={"X-Trace-Id": request.state.trace_id})


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    fields = [{"location": list(item["loc"]), "message": item["msg"], "type": item["type"]} for item in exc.errors()]
    return JSONResponse(status_code=422, content={"error": {"code": "VALIDATION_ERROR", "message": "请求参数不符合要求", "trace_id": request.state.trace_id, "retryable": False, "fields": fields}}, headers={"X-Trace-Id": request.state.trace_id})


@app.get("/api/health")
def health():
    return {"status": "ok", "version": app.version}


@app.get("/api/v1/system/health")
def system_health(request: Request):
    """Report real dependency readiness without exposing paths or credentials."""
    components: dict[str, dict] = {
        "api": {"status": "ok", "detail": f"Web API {app.version}"},
        "matching": {"status": "ok", "detail": "本地可解释规则匹配可用"},
    }
    try:
        with connect() as db:
            db.execute("SELECT 1").fetchone()
            asset_count = db.execute("SELECT COUNT(*) AS count FROM assets").fetchone()["count"]
        components["database"] = {"status": "ok", "detail": f"SQLite 可读写，{asset_count} 条素材", "asset_count": asset_count}
    except Exception:
        components["database"] = {"status": "error", "detail": "数据库探测失败"}

    runner = getattr(request.app.state, "runner", None)
    if runner:
        snapshot = runner.status()
        components["runner"] = {"status": "ok", "detail": f"{snapshot['active_tasks']} 个任务执行中", **snapshot}
    else:
        components["runner"] = {"status": "error", "detail": "任务执行器尚未启动"}

    asr_package = importlib.util.find_spec("faster_whisper") is not None
    ffmpeg_ready = find_ffmpeg() is not None
    asr_ready = asr_package and ffmpeg_ready
    components["asr"] = {
        "status": "ok" if asr_ready else "unavailable",
        "detail": "语音识别依赖已就绪" if asr_ready else "缺少 faster-whisper 或 ffmpeg，文本任务不受影响",
        "model": os.getenv("CLIPMATCH_ASR_MODEL", "tiny"),
    }
    external_configured = bool(os.getenv("CLIPMATCH_EXTERNAL_AI_URL", "").strip())
    components["external_ai"] = {
        "status": "configured" if external_configured else "optional",
        "detail": "已配置，失败时自动降级" if external_configured else "未配置，使用本地规则链路",
    }
    core_keys = ("api", "database", "runner", "matching")
    overall = "ok" if all(components[key]["status"] == "ok" for key in core_keys) else "degraded"
    return {"status": overall, "checked_at": datetime.now(timezone.utc).isoformat(), "components": components}


@app.get("/api/v1/auth/config")
def auth_config():
    return {"required": os.getenv("CLIPMATCH_REQUIRE_AUTH", "false").lower() == "true"}


@app.post("/api/v1/auth/login")
def login(payload: LoginRequest):
    with connect() as db:
        user = db.execute("SELECT * FROM users WHERE username=?", (payload.username,)).fetchone()
    if not user or not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(401, "用户名或密码错误")
    return {"access_token": issue_token(user["id"], user["username"]), "token_type": "bearer", "expires_in": 28800}


@app.post("/api/v1/tasks", status_code=status.HTTP_202_ACCEPTED)
def create_task(payload: TaskCreate, request: Request, idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
    if idempotency_key and len(idempotency_key) > 128:
        raise HTTPException(400, "Idempotency-Key 过长")
    with connect() as db:
        if idempotency_key:
            existing = db.execute("SELECT id FROM tasks WHERE idempotency_key=?", (idempotency_key,)).fetchone()
            if existing:
                return {"task_id": existing["id"], "deduplicated": True}
        task_id = new_id("task")
        timestamp = now()
        deadline = (datetime.now(timezone.utc) + timedelta(seconds=int(os.getenv("CLIPMATCH_TASK_TIMEOUT", "300")))).isoformat()
        db.execute(
            "INSERT INTO tasks(id,source_text,status,stage,progress,idempotency_key,input_type,deadline_at,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (task_id, payload.text.strip(), "PENDING", "queued", 0, idempotency_key, "text", deadline, timestamp, timestamp),
        )
        add_log(db, task_id, "queued", "任务已创建，等待处理")
    request.app.state.runner.submit(task_id)
    return {"task_id": task_id, "deduplicated": False}


@app.post("/api/v1/tasks/media", status_code=status.HTTP_202_ACCEPTED)
async def create_media_task(
    request: Request,
    file: UploadFile = File(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    if idempotency_key:
        with connect() as db:
            existing = db.execute("SELECT id FROM tasks WHERE idempotency_key=?", (idempotency_key,)).fetchone()
            if existing:
                return {"task_id": existing["id"], "deduplicated": True}
    media_id, task_id = new_id("media"), new_id("task")
    try:
        saved = await save_upload(file, media_id, MEDIA_EXTENSIONS, MAX_MEDIA_BYTES)
    except FileValidationError as exc:
        raise HTTPException(400, detail={"code": exc.code, "message": str(exc), "retryable": False}) from exc
    media_type = "video" if saved["extension"] in {".mp4", ".mov", ".webm", ".mkv"} else "audio"
    timestamp = now()
    deadline = (datetime.now(timezone.utc) + timedelta(seconds=int(os.getenv("CLIPMATCH_TASK_TIMEOUT", "300")))).isoformat()
    with connect() as db:
        db.execute(
            "INSERT INTO media_files(id,original_name,stored_path,media_type,mime_type,size_bytes,sha256,created_at) VALUES(?,?,?,?,?,?,?,?)",
            (media_id, saved["original_name"], saved["stored_path"], media_type, file.content_type or "application/octet-stream", saved["size_bytes"], saved["sha256"], timestamp),
        )
        db.execute(
            "INSERT INTO tasks(id,source_text,status,stage,progress,idempotency_key,input_type,media_file_id,deadline_at,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (task_id, "", "PENDING", "queued", 0, idempotency_key, media_type, media_id, deadline, timestamp, timestamp),
        )
        add_log(db, task_id, "queued", f"{media_type} 文件校验通过，等待识别")
    request.app.state.runner.submit(task_id)
    return {"task_id": task_id, "deduplicated": False, "media_type": media_type}


@app.get("/api/v1/tasks")
def list_tasks(limit: int = Query(20, ge=1, le=100)):
    with connect() as db:
        rows = db.execute("SELECT id,status,stage,progress,topic,error_message,created_at,updated_at FROM tasks ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return {"items": [dict(row) for row in rows]}


@app.get("/api/v1/tasks/{task_id}")
def get_task(task_id: str):
    payload = task_payload(task_id)
    if not payload:
        raise HTTPException(404, "任务不存在")
    return payload


@app.post("/api/v1/tasks/{task_id}/retry", status_code=status.HTTP_202_ACCEPTED)
def retry_task(task_id: str, request: Request):
    with connect() as db:
        task = db.execute("SELECT status,retryable FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not task:
            raise HTTPException(404, "任务不存在")
        if task["status"] not in {"FAILED", "TIMED_OUT"} or not task["retryable"]:
            raise HTTPException(409, "当前任务不可重试")
        deadline = (datetime.now(timezone.utc) + timedelta(seconds=int(os.getenv("CLIPMATCH_TASK_TIMEOUT", "300")))).isoformat()
        db.execute("UPDATE tasks SET status='PENDING',stage='queued',progress=0,attempt=attempt+1,cancel_requested=0,deadline_at=?,updated_at=? WHERE id=?", (deadline, now(), task_id))
        add_log(db, task_id, "queued", "用户发起重试")
    request.app.state.runner.submit(task_id)
    return {"task_id": task_id}


@app.post("/api/v1/tasks/{task_id}/cancel", status_code=status.HTTP_202_ACCEPTED)
def cancel_task(task_id: str):
    with connect() as db:
        task = db.execute("SELECT status FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not task:
            raise HTTPException(404, "任务不存在")
        if task["status"] not in {"PENDING", "PROCESSING"}:
            raise HTTPException(409, "当前任务不可取消")
        if task["status"] == "PENDING":
            db.execute("UPDATE tasks SET status='CANCELLED',stage='cancelled',cancel_requested=1,updated_at=? WHERE id=?", (now(), task_id))
        else:
            db.execute("UPDATE tasks SET stage='cancel_requested',cancel_requested=1,updated_at=? WHERE id=?", (now(), task_id))
        add_log(db, task_id, "cancel_requested", "用户请求取消", "WARNING")
    return {"task_id": task_id, "status": "CANCEL_REQUESTED"}


@app.get("/api/v1/tasks/{task_id}/events")
async def task_events(task_id: str):
    if not task_payload(task_id):
        raise HTTPException(404, "任务不存在")

    async def stream():
        last = None
        while True:
            payload = task_payload(task_id)
            snapshot = json.dumps({"status": payload["status"], "stage": payload["stage"], "progress": payload["progress"], "logs": payload["logs"]}, ensure_ascii=False)
            if snapshot != last:
                yield f"event: task\ndata: {snapshot}\n\n"
                last = snapshot
            if payload["status"] in {"SUCCESS", "FAILED", "TIMED_OUT", "CANCELLED"}:
                break
            await asyncio.sleep(0.5)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.patch("/api/v1/segments/{segment_id}")
def update_segment(segment_id: str, payload: SegmentUpdate):
    with connect() as db:
        current = db.execute("SELECT version FROM segments WHERE id=?", (segment_id,)).fetchone()
        if not current:
            raise HTTPException(404, "字幕片段不存在")
        if current["version"] != payload.version:
            raise HTTPException(409, detail={"code": "VERSION_CONFLICT", "message": "字幕已被更新，请刷新"})
        new_keywords, topic = rematch_segment(db, segment_id, payload.text.strip())
        db.execute("UPDATE segments SET text=?,keywords=?,topic=?,version=version+1 WHERE id=?", (payload.text.strip(), json.dumps(new_keywords, ensure_ascii=False), topic, segment_id))
        row = db.execute("SELECT id,text,version FROM segments WHERE id=?", (segment_id,)).fetchone()
        return dict(row)


@app.put("/api/v1/tasks/{task_id}/segments/order")
def reorder_segments(task_id: str, payload: ReorderRequest):
    with connect() as db:
        existing = [row["id"] for row in db.execute("SELECT id FROM segments WHERE task_id=?", (task_id,))]
        if len(existing) != len(payload.segment_ids) or set(existing) != set(payload.segment_ids):
            raise HTTPException(400, "segment_ids 必须完整且不可重复")
        db.execute("UPDATE segments SET position=position+10000 WHERE task_id=?", (task_id,))
        for position, segment_id in enumerate(payload.segment_ids):
            db.execute("UPDATE segments SET position=? WHERE id=? AND task_id=?", (position, segment_id, task_id))
        return {"segment_ids": payload.segment_ids}


@app.put("/api/v1/segments/{segment_id}/selection")
def select_asset(segment_id: str, payload: SelectionRequest):
    with connect() as db:
        if not db.execute("SELECT 1 FROM segments WHERE id=?", (segment_id,)).fetchone():
            raise HTTPException(404, "字幕片段不存在")
        if not db.execute("SELECT 1 FROM assets WHERE id=?", (payload.asset_id,)).fetchone():
            raise HTTPException(404, "素材不存在")
        db.execute(
            """INSERT INTO selections(segment_id,asset_id,version,updated_at) VALUES(?,?,1,?)
               ON CONFLICT(segment_id) DO UPDATE SET asset_id=excluded.asset_id,version=selections.version+1,updated_at=excluded.updated_at""",
            (segment_id, payload.asset_id, now()),
        )
        row = db.execute("SELECT segment_id,asset_id,version,updated_at FROM selections WHERE segment_id=?", (segment_id,)).fetchone()
        return dict(row)


@app.get("/api/v1/assets")
def list_assets(q: str = Query("", max_length=100), type: str | None = Query(default=None, pattern="^(image|video)$")):
    with connect() as db:
        sql, args = "SELECT * FROM assets WHERE 1=1", []
        if type:
            sql += " AND type=?"
            args.append(type)
        if q:
            sql += " AND (name LIKE ? OR description LIKE ? OR keywords LIKE ?)"
            args.extend([f"%{q}%"] * 3)
        sql += " ORDER BY name"
        items = []
        for row in db.execute(sql, args):
            item = dict(row)
            item["keywords"] = decode_json(item["keywords"])
            item["tags"] = decode_json(item.get("tags") if hasattr(item, "get") else row["tags"])
            item["preview_url"] = f"/api/v1/assets/{item['id']}/content" if item.get("file_path") else None
            item.pop("file_path", None)
            items.append(item)
        return {"items": items}


@app.get("/api/v1/assets/{asset_id}/content")
def asset_content(asset_id: str):
    with connect() as db:
        asset = db.execute("SELECT name,file_path,mime_type FROM assets WHERE id=?", (asset_id,)).fetchone()
    if not asset:
        raise HTTPException(404, "素材不存在")
    if not asset["file_path"] or not os.path.isfile(asset["file_path"]):
        raise HTTPException(404, "素材文件不存在")
    return FileResponse(
        asset["file_path"],
        media_type=asset["mime_type"] or "application/octet-stream",
        filename=os.path.basename(asset["file_path"]),
        content_disposition_type="inline",
        headers={"Cache-Control": "private, max-age=3600"},
    )


@app.delete("/api/v1/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_asset(asset_id: str):
    with connect() as db:
        asset = db.execute("SELECT file_path FROM assets WHERE id=?", (asset_id,)).fetchone()
        if not asset:
            raise HTTPException(404, "素材不存在")
        selected_count = db.execute("SELECT COUNT(*) FROM selections WHERE asset_id=?", (asset_id,)).fetchone()[0]
        if selected_count:
            raise HTTPException(409, detail={
                "code": "ASSET_IN_USE",
                "message": f"该素材正被 {selected_count} 个字幕片段采用，请先替换对应素材",
                "retryable": False,
            })
        file_path = asset["file_path"]
        db.execute("DELETE FROM assets WHERE id=?", (asset_id,))
    if file_path:
        try:
            os.unlink(file_path)
        except FileNotFoundError:
            pass


@app.post("/api/v1/assets", status_code=status.HTTP_201_CREATED)
def create_asset(payload: AssetCreate):
    asset_id = new_id("asset")
    generated = not payload.keywords
    words = payload.keywords or extract_keywords(f"{payload.name} {payload.description}")
    if not words:
        words = [payload.name]
    with connect() as db:
        db.execute(
            "INSERT INTO assets(id,name,type,description,keywords,color,created_at) VALUES(?,?,?,?,?,?,?)",
            (asset_id, payload.name, payload.type, payload.description, json.dumps(words, ensure_ascii=False), payload.color, now()),
        )
    return {"id": asset_id, **payload.model_dump(exclude={"keywords"}), "keywords": words, "keywords_generated": generated}


@app.post("/api/v1/assets/upload", status_code=status.HTTP_201_CREATED)
async def upload_asset(
    file: UploadFile = File(...),
    name: str = Form(..., min_length=1, max_length=100),
    type: str = Form(..., pattern="^(image|video)$"),
    description: str = Form("", max_length=500),
    keywords: str = Form(...),
    tags: str = Form(""),
):
    asset_id = new_id("asset")
    try:
        saved = await save_upload(file, asset_id, ASSET_EXTENSIONS, MAX_ASSET_BYTES)
    except FileValidationError as exc:
        raise HTTPException(400, detail={"code": exc.code, "message": str(exc), "retryable": False}) from exc
    actual_type = "video" if saved["extension"] in {".mp4", ".mov", ".webm"} else "image"
    if actual_type != type:
        os.unlink(saved["stored_path"])
        raise HTTPException(400, detail={"code": "INVALID_FILE_TYPE", "message": "素材类型与文件不一致", "retryable": False})
    word_list = [item.strip() for item in keywords.replace("，", ",").split(",") if item.strip()][:20]
    tag_list = [item.strip() for item in tags.replace("，", ",").split(",") if item.strip()][:20]
    generated = not word_list
    word_list = word_list or extract_keywords(f"{name} {description}") or [name]
    with connect() as db:
        db.execute(
            "INSERT INTO assets(id,name,type,description,keywords,tags,color,file_path,mime_type,size_bytes,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (asset_id, name, type, description, json.dumps(word_list, ensure_ascii=False), json.dumps(tag_list, ensure_ascii=False), "#2563eb", saved["stored_path"], file.content_type, saved["size_bytes"], now()),
        )
    return {"id": asset_id, "name": name, "type": type, "description": description, "keywords": word_list, "tags": tag_list, "keywords_generated": generated, "preview_url": f"/api/v1/assets/{asset_id}/content"}
