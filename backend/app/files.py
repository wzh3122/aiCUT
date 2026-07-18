import hashlib
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

from fastapi import UploadFile


MAX_MEDIA_BYTES = int(os.getenv("CLIPMATCH_MAX_MEDIA_BYTES", str(100 * 1024 * 1024)))
MAX_ASSET_BYTES = int(os.getenv("CLIPMATCH_MAX_ASSET_BYTES", str(50 * 1024 * 1024)))
MEDIA_EXTENSIONS = {".wav", ".mp3", ".m4a", ".aac", ".ogg", ".flac", ".mp4", ".mov", ".webm", ".mkv"}
ASSET_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".mp4", ".mov", ".webm"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".webm", ".mkv"}
MAGIC = {
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF87a", b"GIF89a"),
    ".wav": (b"RIFF",),
    ".ogg": (b"OggS",),
    ".flac": (b"fLaC",),
}


class FileValidationError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def storage_root() -> Path:
    root = Path(os.getenv("CLIPMATCH_STORAGE", "backend/data/uploads")).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def safe_name(name: str) -> str:
    base = Path(name).name
    return re.sub(r"[^A-Za-z0-9._\-\u4e00-\u9fff]", "_", base)[:120] or "upload"


async def save_upload(upload: UploadFile, identifier: str, allowed: set[str], max_bytes: int) -> dict:
    original = safe_name(upload.filename or "upload")
    extension = Path(original).suffix.lower()
    if extension not in allowed:
        raise FileValidationError("INVALID_FILE_TYPE", f"不支持 {extension or '无扩展名'} 文件")
    destination = storage_root() / f"{identifier}{extension}"
    digest = hashlib.sha256()
    size = 0
    head = b""
    try:
        with destination.open("wb") as output:
            while chunk := await upload.read(1024 * 1024):
                if not head:
                    head = chunk[:16]
                size += len(chunk)
                if size > max_bytes:
                    raise FileValidationError("FILE_TOO_LARGE", f"文件超过 {max_bytes // 1024 // 1024} MB 限制")
                digest.update(chunk)
                output.write(chunk)
        signatures = MAGIC.get(extension)
        if signatures and not any(head.startswith(item) for item in signatures):
            raise FileValidationError("INVALID_FILE_TYPE", "文件内容与扩展名不一致")
        if size == 0:
            raise FileValidationError("INVALID_FILE_TYPE", "文件内容为空")
        return {"original_name": original, "stored_path": str(destination), "size_bytes": size, "sha256": digest.hexdigest(), "extension": extension}
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await upload.close()


def find_ffmpeg() -> str | None:
    configured = os.getenv("CLIPMATCH_FFMPEG")
    if configured and Path(configured).is_file():
        return configured
    system = shutil.which("ffmpeg")
    if system:
        return system
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


_model_lock = threading.Lock()
_model = None


def transcribe_media(path: str) -> tuple[str, str, str]:
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError("ASR_MODEL_UNAVAILABLE: faster-whisper 未安装") from exc
    global _model
    with _model_lock:
        if _model is None:
            model_name = os.getenv("CLIPMATCH_ASR_MODEL", "tiny")
            _model = WhisperModel(model_name, device="cpu", compute_type="int8")
    segments, info = _model.transcribe(path, beam_size=3, vad_filter=True)
    text = "".join(segment.text for segment in segments).strip()
    if not text:
        raise RuntimeError("MEDIA_DECODE_FAILED: 未识别到有效语音")
    return text, f"faster-whisper-{os.getenv('CLIPMATCH_ASR_MODEL', 'tiny')}", getattr(info, "language", "unknown")
