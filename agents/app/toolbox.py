"""Source revision hashing for a delivered application."""

import hashlib
from pathlib import Path


def source_hash(root: Path) -> str:
    ignored = {"node_modules", "dist", "__pycache__", ".pytest_cache", ".vite"}
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if not path.is_file() or ignored.intersection(path.parts):
            continue
        digest.update(str(path.relative_to(root)).encode())
        digest.update(path.read_bytes())
    return "sha256:" + digest.hexdigest()
