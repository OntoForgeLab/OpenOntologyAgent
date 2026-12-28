"""Fingerprint the source inputs to the Agent, ontology and generated application."""
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
RUNTIME_ROOTS = ("agents/app", "ontology", "templates/static")
RUNTIME_FILES = ("agents/requirements.txt", "scripts/build_static.py",
                 "scripts/test_static.py")
SKIP = {"node_modules", "dist", "__pycache__", "coverage"}
EXTENSIONS = {".py", ".sql", ".json", ".lock", ".cjs", ".js", ".sh",
              ".css", ".html", ".ts", ".tsx", ".mjs", ".svg", ".png", ".md", ".ini", ".txt"}


def source_paths(root, directory):
    """Never recurse into local dependencies, secrets, state or symlinks."""
    folder = root / directory
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError(f"源码目录缺失或为符号链接 {directory}")
    for parent, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in SKIP and not d.startswith(".") and not (Path(parent) / d).is_symlink()]
        for name in files:
            path = Path(parent) / name
            if name.startswith(".") or path.is_symlink() or not path.is_file():
                continue
            if path.suffix in EXTENSIONS or name in {"LICENSE", "NOTICE"}:
                yield path.relative_to(root).as_posix()


def is_runtime(path):
    if path in RUNTIME_FILES:
        return True
    file = PurePosixPath(path)
    return (any(path.startswith(folder + "/") for folder in RUNTIME_ROOTS)
            and "tests" not in file.parts
            and not file.name.startswith("test_") and file.suffix not in {".md", ""})


def digest_index(digests):
    return sha256(json.dumps(digests, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def runtime_sha256(root=ROOT):
    files = {name for folder in RUNTIME_ROOTS for name in source_paths(root, folder) if is_runtime(name)}
    return digest_index({name: sha256((root / name).read_bytes()).hexdigest() for name in files.union(RUNTIME_FILES)})


if __name__ == "__main__":
    print(runtime_sha256())
