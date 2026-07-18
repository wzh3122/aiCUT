import json
import math
import os
import re
import shutil
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from .db import connect, decode_json
from .files import storage_root, transcribe_media


STOPWORDS = {
    "我们", "你们", "他们", "一个", "这个", "那个", "以及", "可以", "通过", "进行",
    "就是", "不是", "什么", "如何", "现在", "然后", "因为", "所以", "如果", "已经",
    "the", "and", "for", "with", "that", "this", "from", "are", "is",
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def tokens(text: str) -> list[str]:
    latin = re.findall(r"[A-Za-z][A-Za-z0-9_-]{1,}", text.lower())
    chinese_chunks = re.findall(r"[\u4e00-\u9fff]{2,}", text)
    chinese: list[str] = []
    for chunk in chinese_chunks:
        if len(chunk) <= 4:
            chinese.append(chunk)
        else:
            chinese.extend(chunk[i:i + 2] for i in range(len(chunk) - 1))
    return [item for item in latin + chinese if item not in STOPWORDS]


def keywords(text: str, limit: int = 6) -> list[str]:
    counts = Counter(tokens(text))
    return [item for item, _ in counts.most_common(limit)]


def segment_text(text: str, max_length: int = 90) -> list[str]:
    cleaned = re.sub(r"[ \t]+", " ", text.replace("\r", "\n"))
    raw = [part.strip() for part in re.split(r"(?<=[。！？!?；;])|\n+", cleaned) if part.strip()]
    result: list[str] = []
    for part in raw:
        while len(part) > max_length:
            split_at = max(part.rfind("，", 0, max_length), part.rfind(",", 0, max_length), part.rfind(" ", 0, max_length))
            split_at = split_at + 1 if split_at > max_length // 3 else max_length
            result.append(part[:split_at].strip())
            part = part[split_at:].strip()
        if part:
            if result and len(part) < 8 and len(result[-1]) + len(part) <= max_length:
                result[-1] += part
            else:
                result.append(part)
    return result or [cleaned.strip()]


def add_log(db, task_id: str, stage: str, message: str, level: str = "INFO") -> None:
    db.execute(
        "INSERT INTO task_logs(task_id, level, stage, message, created_at) VALUES(?,?,?,?,?)",
        (task_id, level, stage, message, now()),
    )


def set_progress(db, task_id: str, status: str, stage: str, progress: int) -> None:
    db.execute(
        "UPDATE tasks SET status=?, stage=?, progress=?, heartbeat_at=?, updated_at=? WHERE id=?",
        (status, stage, progress, now(), now(), task_id),
    )


def similarity(segment_words: list[str], asset_words: list[str]) -> tuple[float, list[str]]:
    a, b = set(segment_words), set(asset_words)
    overlap = sorted(a & b)
    lexical = len(overlap) / max(1, len(a | b))
    partial = sum(1 for x in a for y in b if x in y or y in x) / max(1, len(a) * len(b))
    return min(1.0, lexical * 0.8 + partial * 0.2), overlap


def external_topic(text: str, fallback: str) -> tuple[str, bool, str | None]:
    url = os.getenv("CLIPMATCH_EXTERNAL_AI_URL", "").strip()
    if not url:
        return fallback, False, None
    try:
        import httpx
        headers = {"Content-Type": "application/json"}
        if key := os.getenv("CLIPMATCH_EXTERNAL_AI_KEY"):
            headers["Authorization"] = f"Bearer {key}"
        response = httpx.post(url, json={"text": text, "fallback_topic": fallback}, headers=headers, timeout=3.0)
        response.raise_for_status()
        topic = str(response.json().get("topic", "")).strip()
        if not topic:
            raise ValueError("外部服务未返回 topic")
        return topic[:200], False, None
    except Exception:
        return fallback, True, "外部 AI 服务不可用，已使用本地规则结果"


class TaskCancelled(Exception):
    pass


class TaskTimedOut(Exception):
    pass


def check_control(db, task_id: str) -> None:
    task = db.execute("SELECT cancel_requested,deadline_at FROM tasks WHERE id=?", (task_id,)).fetchone()
    if task and task["cancel_requested"]:
        raise TaskCancelled("用户取消任务")
    if task and task["deadline_at"] and now() > task["deadline_at"]:
        raise TaskTimedOut("任务超过执行时限")


def _match_segment(db, segment_id: str, text: str, segment_keywords: list[str]) -> None:
    assets = db.execute("SELECT * FROM assets ORDER BY created_at, id").fetchall()
    if len(assets) < 3:
        raise RuntimeError("素材库不足 3 条，无法生成候选")
    scored = []
    for asset in assets:
        asset_words = decode_json(asset["keywords"]) + tokens(asset["name"] + " " + asset["description"])
        score, overlap = similarity(segment_keywords + tokens(text), asset_words)
        scored.append((score, asset, overlap))
    scored.sort(key=lambda item: (-item[0], item[1]["name"]))
    db.execute("DELETE FROM matches WHERE segment_id=?", (segment_id,))
    for rank, (score, asset, overlap) in enumerate(scored[:3], 1):
        matched = overlap[:4] or segment_keywords[:2]
        reason = f"素材“{asset['name']}”与片段主题相关"
        if matched:
            reason += f"，关联关键词：{'、'.join(matched)}"
        db.execute(
            "INSERT INTO matches(segment_id, asset_id, rank, score, matched_keywords, reason) VALUES(?,?,?,?,?,?)",
            (segment_id, asset["id"], rank, round(score, 4), json.dumps(matched, ensure_ascii=False), reason),
        )


def rematch_segment(db, segment_id: str, text: str) -> tuple[list[str], str]:
    task = db.execute("SELECT t.source_text,t.topic FROM tasks t JOIN segments s ON s.task_id=t.id WHERE s.id=?", (segment_id,)).fetchone()
    segment_keywords = keywords(text)
    topic = task["topic"] or " / ".join(keywords(task["source_text"], 3)) or "通用主题"
    _match_segment(db, segment_id, text, segment_keywords)
    return segment_keywords, topic


def run_pipeline(task_id: str) -> None:
    with connect() as db:
        task = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not task:
            return
        try:
            db.execute(
                "INSERT OR REPLACE INTO task_attempts(task_id,attempt,started_at,status) VALUES(?,?,?,'PROCESSING')",
                (task_id, task["attempt"], now()),
            )
            if task["input_type"] in {"audio", "video"}:
                set_progress(db, task_id, "PROCESSING", "asr", 15)
                add_log(db, task_id, "asr", "开始本地语音识别")
                db.commit()
                check_control(db, task_id)
                media = db.execute("SELECT stored_path FROM media_files WHERE id=?", (task["media_file_id"],)).fetchone()
                if not media:
                    raise RuntimeError("MEDIA_DECODE_FAILED: 媒体文件不存在")
                transcript, model_name, language = transcribe_media(media["stored_path"])
                db.execute("UPDATE tasks SET source_text=?,model_name=?,model_version='1.0',updated_at=? WHERE id=?", (transcript, model_name, now(), task_id))
                add_log(db, task_id, "asr", f"语音识别完成，语言：{language}")
                db.commit()
                task = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            set_progress(db, task_id, "PROCESSING", "segmentation", 35)
            add_log(db, task_id, "segmentation", "开始清洗并分割字幕")
            db.commit()
            check_control(db, task_id)
            parts = segment_text(task["source_text"])
            db.execute("DELETE FROM segments WHERE task_id=?", (task_id,))

            all_keywords = keywords(task["source_text"], 8)
            topic = " / ".join(all_keywords[:3]) or "通用主题"
            topic, degraded, degradation_message = external_topic(task["source_text"], topic)
            if degraded:
                db.execute("UPDATE tasks SET degraded=1,degradation_message=? WHERE id=?", (degradation_message, task_id))
                add_log(db, task_id, "fallback", degradation_message, "WARNING")
            set_progress(db, task_id, "PROCESSING", "keywords", 60)
            add_log(db, task_id, "keywords", f"提取主题：{topic}")
            db.commit()
            check_control(db, task_id)

            for position, part in enumerate(parts):
                segment_id = new_id("seg")
                segment_keywords = keywords(part)
                db.execute(
                    "INSERT INTO segments(id, task_id, position, text, keywords, topic) VALUES(?,?,?,?,?,?)",
                    (segment_id, task_id, position, part, json.dumps(segment_keywords, ensure_ascii=False), topic),
                )
                _match_segment(db, segment_id, part, segment_keywords)
                db.commit()
                check_control(db, task_id)
            set_progress(db, task_id, "PROCESSING", "matching", 90)
            add_log(db, task_id, "matching", f"已为 {len(parts)} 个片段生成候选")
            db.execute(
                "UPDATE tasks SET status='SUCCESS', stage='completed', progress=100, topic=?, error_code=NULL, error_message=NULL, retryable=0,result_version=result_version+1,heartbeat_at=?,updated_at=? WHERE id=?",
                (topic, now(), now(), task_id),
            )
            db.execute("UPDATE task_attempts SET status='SUCCESS',finished_at=? WHERE task_id=? AND attempt=?", (now(), task_id, task["attempt"]))
            add_log(db, task_id, "completed", "处理完成")
        except TaskCancelled as exc:
            db.execute("UPDATE tasks SET status='CANCELLED',stage='cancelled',error_code=NULL,error_message=?,retryable=0,updated_at=? WHERE id=?", (str(exc), now(), task_id))
            db.execute("UPDATE task_attempts SET status='CANCELLED',finished_at=? WHERE task_id=? AND attempt=?", (now(), task_id, task["attempt"]))
            add_log(db, task_id, "cancelled", str(exc), "WARNING")
        except TaskTimedOut as exc:
            db.execute("UPDATE tasks SET status='TIMED_OUT',stage='timed_out',error_code='TASK_TIMEOUT',error_message=?,retryable=1,updated_at=? WHERE id=?", (str(exc), now(), task_id))
            db.execute("UPDATE task_attempts SET status='TIMED_OUT',finished_at=?,error_code='TASK_TIMEOUT' WHERE task_id=? AND attempt=?", (now(), task_id, task["attempt"]))
            add_log(db, task_id, "timed_out", str(exc), "ERROR")
        except Exception as exc:
            raw = str(exc)
            error_code = raw.split(":", 1)[0] if ":" in raw and raw.split(":", 1)[0].isupper() else "MATCHING_FAILED"
            message = raw.split(":", 1)[1].strip() if error_code != "MATCHING_FAILED" else raw
            db.execute(
                "UPDATE tasks SET status='FAILED', stage='failed', error_code=?, error_message=?, retryable=1, updated_at=? WHERE id=?",
                (error_code, message, now(), task_id),
            )
            db.execute("UPDATE task_attempts SET status='FAILED',finished_at=?,error_code=? WHERE task_id=? AND attempt=?", (now(), error_code, task_id, task["attempt"]))
            add_log(db, task_id, "failed", message, "ERROR")


def task_payload(task_id: str) -> dict | None:
    with connect() as db:
        task = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not task:
            return None
        segments = []
        for segment in db.execute("SELECT * FROM segments WHERE task_id=? ORDER BY position", (task_id,)):
            matches = []
            for match in db.execute(
                """SELECT m.*, a.name, a.type, a.description, a.keywords AS asset_keywords, a.color, a.file_path
                   FROM matches m JOIN assets a ON a.id=m.asset_id
                   WHERE m.segment_id=? ORDER BY m.rank""",
                (segment["id"],),
            ):
                matches.append({
                    "asset": {"id": match["asset_id"], "name": match["name"], "type": match["type"], "description": match["description"], "keywords": decode_json(match["asset_keywords"]), "color": match["color"], "preview_url": f"/api/v1/assets/{match['asset_id']}/content" if match["file_path"] else None},
                    "rank": match["rank"], "score": match["score"], "matched_keywords": decode_json(match["matched_keywords"]), "reason": match["reason"],
                })
            selection = db.execute("SELECT * FROM selections WHERE segment_id=?", (segment["id"],)).fetchone()
            segments.append({
                "id": segment["id"], "position": segment["position"], "text": segment["text"],
                "keywords": decode_json(segment["keywords"]), "topic": segment["topic"], "version": segment["version"],
                "matches": matches, "selected_asset_id": selection["asset_id"] if selection else None,
                "selection_version": selection["version"] if selection else None,
            })
        logs = [dict(row) for row in db.execute("SELECT level, stage, message, created_at FROM task_logs WHERE task_id=? ORDER BY id", (task_id,))]
        attempts = [dict(row) for row in db.execute("SELECT attempt,started_at,finished_at,status,error_code FROM task_attempts WHERE task_id=? ORDER BY attempt", (task_id,))]
        result = dict(task)
        result["retryable"] = bool(result["retryable"])
        result["cancel_requested"] = bool(result["cancel_requested"])
        result["degraded"] = bool(result["degraded"])
        result["segments"] = segments
        result["logs"] = logs
        result["attempts"] = attempts
        return result


SEED_ASSETS = [
    ("城市天际线", "image", "现代城市、建筑与商务氛围", ["城市", "建筑", "商务", "未来"], "#2563eb", "city-skyline.jpg"),
    ("团队讨论", "image", "团队围桌讨论项目方案", ["团队", "沟通", "会议", "项目"], "#7c3aed", "team-discussion.jpg"),
    ("人工智能芯片", "image", "发光芯片与数字网络", ["人工智能", "科技", "芯片", "数据"], "#0891b2", "ai-chip.jpg"),
    ("自然森林", "image", "阳光穿过绿色森林", ["自然", "环境", "绿色", "生态"], "#16a34a", "green-forest.jpg"),
    ("数据仪表盘", "image", "商业数据图表与分析界面", ["数据", "分析", "增长", "商业"], "#0f766e", "data-analytics.jpg"),
    ("移动办公", "image", "使用笔记本电脑远程工作", ["工作", "电脑", "远程", "效率"], "#ea580c", None),
    ("教育课堂", "image", "教师与学生互动学习", ["教育", "学习", "知识", "成长"], "#ca8a04", "education-classroom.jpg"),
    ("健康运动", "image", "户外跑步与健康生活", ["健康", "运动", "生活", "活力"], "#dc2626", "healthy-running.jpg"),
    ("全球连接", "image", "地球与全球网络连接", ["全球", "网络", "连接", "互联网"], "#4f46e5", "global-network.jpg"),
    ("创意设计", "image", "设计师绘制创意草图", ["创意", "设计", "灵感", "产品"], "#db2777", "creative-design.jpg"),
    ("智能制造", "image", "自动化机械臂生产线", ["制造", "自动化", "工业", "机器"], "#475569", "smart-manufacturing.jpg"),
    ("金融市场", "image", "市场趋势与金融图表", ["金融", "市场", "投资", "趋势"], "#65a30d", None),
    ("云计算中心", "video", "服务器机房与云端基础设施", ["云计算", "服务器", "基础设施", "科技"], "#0284c7", None),
    ("食品烹饪", "video", "厨师准备健康餐食", ["食品", "烹饪", "健康", "生活"], "#b45309", None),
    ("旅行风景", "image", "山川湖泊与旅行目的地", ["旅行", "风景", "自然", "探索"], "#059669", None),
    ("客户服务", "image", "客服人员通过耳机沟通", ["客户", "服务", "沟通", "支持"], "#9333ea", None),
]


def seed_assets() -> int:
    bundled_root = Path(__file__).resolve().parent / "demo_assets"
    target_root = storage_root()
    with connect() as db:
        count = 0
        for index, (name, kind, description, words, color, filename) in enumerate(SEED_ASSETS, 1):
            stored_path = None
            size_bytes = None
            if filename:
                source = bundled_root / filename
                if not source.is_file():
                    raise RuntimeError(f"缺少内置演示素材: {filename}")
                destination = target_root / f"seed_asset_{index:02d}.jpg"
                if not destination.is_file() or destination.stat().st_size != source.stat().st_size:
                    shutil.copyfile(source, destination)
                stored_path = str(destination)
                size_bytes = destination.stat().st_size
            cursor = db.execute(
                """INSERT INTO assets(id,name,type,description,keywords,color,created_at,file_path,mime_type,size_bytes,tags)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET
                     type=excluded.type,
                     file_path=COALESCE(excluded.file_path,assets.file_path),
                     mime_type=COALESCE(excluded.mime_type,assets.mime_type),
                     size_bytes=COALESCE(excluded.size_bytes,assets.size_bytes)""",
                (f"asset_{index:02d}", name, kind, description, json.dumps(words, ensure_ascii=False), color, now(), stored_path, "image/jpeg" if stored_path else None, size_bytes, json.dumps(["内置演示"], ensure_ascii=False)),
            )
            count += cursor.rowcount
        return count
