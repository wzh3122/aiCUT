import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP = {".git", ".venv", "node_modules", "dist", "data", "__pycache__", ".pytest_cache", "test-results", "playwright-report"}
entries = []
for path in sorted(ROOT.rglob("*")):
    if path.is_file() and not any(part in SKIP for part in path.parts) and path.name != "RELEASE_MANIFEST.sha256":
        entries.append(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.relative_to(ROOT).as_posix()}")
(ROOT / "RELEASE_MANIFEST.sha256").write_text("\n".join(entries) + "\n", encoding="utf-8")
print(f"Wrote {len(entries)} entries to RELEASE_MANIFEST.sha256")
