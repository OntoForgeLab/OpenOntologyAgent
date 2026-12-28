"""Select a verified public application. Never read client-supplied paths, URLs or source."""

from hashlib import sha256
import io
import json
from pathlib import Path
import re
import zipfile

from . import settings
from .ontology_functions import data_digest
from .toolbox import source_hash


class MissingCase(Exception):
    pass


class InvalidCase(Exception):
    pass


def _check(condition):
    if not condition:
        raise InvalidCase()


def _file(folder, name, limit):
    path = folder / name
    _check(not path.is_symlink() and path.is_file() and path.stat().st_size <= limit)
    return path.read_bytes()


def _release(folder, scene, run):
    if not folder.is_dir():
        raise MissingCase()
    manifest = json.loads(_file(folder, "run-manifest.json", 65536))
    _check(manifest["run_id"] == run and manifest["scene_id"] == scene and manifest["status"] == "completed")
    source = _file(folder, "source.zip", 16 * 1024**2)
    _check(sha256(source).hexdigest() == manifest["files"]["source.zip"])
    # The release UI checks all four files. Bind the server-side snapshot to
    # the same application and source digests before allowing any model call.
    html = _file(folder, "index.html", 32 * 1024**2)
    _check(sha256(html).hexdigest() == manifest["files"]["index.html"])
    with zipfile.ZipFile(io.BytesIO(source)) as archive:
        entries = [entry for entry in archive.infolist() if entry.filename == "data/snapshot.json"]
        _check(len(entries) == 1 and entries[0].file_size <= 12 * 1024**2)
        snapshot = json.loads(archive.read(entries[0]))
    _check(snapshot["scene"]["revision"] == manifest["scene_revision"])
    return snapshot, manifest["files"]["index.html"]


def _record(store, folder, scene, run):
    try:
        run_info = store.get_run(run)
    except KeyError:
        raise MissingCase() from None
    if run_info["scene_id"] != scene or run_info["status"] != "completed":
        raise MissingCase()
    root = folder / "workspace"
    _check(not root.is_symlink() and not (root / "data").is_symlink() and not (root / "dist").is_symlink())
    snapshot = json.loads(_file(root, "data/snapshot.json", 12 * 1024**2))
    config = store.record("run_config", run)
    _check(
        snapshot["scene"]["revision"] == run_info["scene_revision"]
        and data_digest(snapshot) == config["data_sha256"]
    )
    build = store.latest_artifact(run, "BuildArtifact")["content"]
    _check(build["ok"] and build["source_revision"] == run_info["source_revision"] == source_hash(root))
    _check(build["sha256"] == sha256(_file(root, "dist/index.html", 32 * 1024**2)).hexdigest())
    return snapshot, build["sha256"]


def read_application(store, source, scene, run):
    if any(not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,96}", key) for key in (scene, run)):
        raise MissingCase()
    try:
        if source == "release":
            folder = Path(settings.EVIDENCE) / scene / run
            _check(not any(p.is_symlink() for p in (folder, folder.parent, folder.parent.parent)))
            snapshot, digest = _release(folder, scene, run)
        elif source == "run":
            folder = Path(settings.RUNS) / run
            _check(not folder.is_symlink())
            snapshot, digest = _record(store, folder, scene, run)
        else:
            raise MissingCase()
        _check(snapshot["scene"]["id"] == scene)
        return snapshot, digest
    except (
        AttributeError,
        KeyError,
        TypeError,
        IndexError,
        OSError,
        ValueError,
        RuntimeError,
        zipfile.BadZipFile,
    ):
        raise InvalidCase() from None
