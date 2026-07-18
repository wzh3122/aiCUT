import base64
import hashlib
import hmac
import json
import os
import secrets
import time

from .db import connect
from .services import new_id, now


def _secret() -> bytes:
    return os.getenv("CLIPMATCH_AUTH_SECRET", "local-demo-secret-change-before-deploy").encode()


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000).hex()
    return f"pbkdf2_sha256${salt}${digest}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        _, salt, expected = encoded.split("$", 2)
        actual = hash_password(password, salt).split("$", 2)[2]
        return hmac.compare_digest(actual, expected)
    except ValueError:
        return False


def seed_demo_user() -> None:
    username = os.getenv("CLIPMATCH_DEMO_USER", "demo")
    password = os.getenv("CLIPMATCH_DEMO_PASSWORD", "clipmatch-demo")
    with connect() as db:
        db.execute(
            "INSERT OR IGNORE INTO users(id,username,password_hash,role,created_at) VALUES(?,?,?,?,?)",
            (new_id("user"), username, hash_password(password), "demo", now()),
        )


def issue_token(user_id: str, username: str) -> str:
    payload = {"sub": user_id, "username": username, "exp": int(time.time()) + 8 * 3600}
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).rstrip(b"=")
    signature = hmac.new(_secret(), body, hashlib.sha256).digest()
    return f"{body.decode()}.{base64.urlsafe_b64encode(signature).rstrip(b'=').decode()}"


def verify_token(token: str) -> dict | None:
    try:
        body_text, signature_text = token.split(".", 1)
        body = body_text.encode()
        signature = base64.urlsafe_b64decode(signature_text + "=" * (-len(signature_text) % 4))
        if not hmac.compare_digest(signature, hmac.new(_secret(), body, hashlib.sha256).digest()):
            return None
        payload = json.loads(base64.urlsafe_b64decode(body_text + "=" * (-len(body_text) % 4)))
        return payload if payload["exp"] >= int(time.time()) else None
    except (ValueError, KeyError, json.JSONDecodeError):
        return None
