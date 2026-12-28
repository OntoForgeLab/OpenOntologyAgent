"""Private offline backup of the shared SQLite database and run directories.

Stop the Agent, ontology service and other writers first. Keep the original
MODEL_CONFIG_ENCRYPTION_KEY or .model-config.key separately. Restore the key
next to the new database (0600) or supply it via the original environment.
Backups contain private run data and encrypted credentials. Never distribute them.
"""
import argparse
from contextlib import closing, contextmanager, ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys

DATABASE = "workbench.db"
MANIFEST = "manifest.json"
RUN = re.compile(r"run-[a-zA-Z0-9_-]+")
TABLES = {"runs", "agent_records", "ontology_scene_revisions"}


class BackupError(ValueError):
    """Only constant messages are shown to avoid leaking local paths or records."""


def require(condition, message):
    if not condition:
        raise BackupError(message)


def checked_path(path):
    path = Path(path).absolute()
    require(".." not in path.parts, "请使用不含上级跳转的路径")
    for part in (*reversed(path.parents), path):
        require(not part.is_symlink(), "路径含符号链接")
    return path


def new_directory(path, source):
    path = checked_path(path)
    require(path.parent.is_dir(), "目标目录的上级须已存在")
    require(not path.exists(), "目标已存在，请另选全新目录")
    require(not any(parent.samefile(source) for parent in path.parents), "目标不可放进来源目录")
    return path


def regular(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "拒绝链接及特殊文件")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def digest(path, target=None):
    """Copy only regular files into a freshly created directory, hashing as we go."""
    before = regular(path)
    hasher = sha256()
    with ExitStack() as files:
        reader = files.enter_context(os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb"))
        writer = None
        if target is not None:
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            writer = files.enter_context(os.fdopen(fd, "wb"))
        while chunk := reader.read(1024 * 1024):
            hasher.update(chunk)
            if writer:
                writer.write(chunk)
    require(regular(path) == before, "复制期间文件发生变化，请停止所有写入")
    return hasher.hexdigest()


def database_stamp(path):
    # immutable=1 prevents SQLite from creating -shm, but ignores WAL. Refuse
    # any uncheckpointed changes rather than silently restoring stale pages.
    for suffix in ("-wal", "-journal", "-shm"):
        part = path.with_name(path.name + suffix)
        if part.is_symlink() or part.exists():
            size = regular(part)[2]
            require(suffix == "-shm" or size == 0, "存在未合并的 WAL 或日志，请正常关闭服务并完成检查点")
    return regular(path)


@contextmanager
def read_database(path):
    before = database_stamp(path)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
                and db.execute("PRAGMA foreign_key_check").fetchone() is None, "SQLite 完整性检查失败")
        tables = {name for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        require(TABLES <= tables, "缺少 Agent 或本体数据表，请核对共用工作库")
        runs = {key for key, in db.execute("SELECT id FROM runs")}
        require(all(isinstance(key, str) and RUN.fullmatch(key) for key in runs), "工作库存在非法运行编号")
        yield db, runs
    require(database_stamp(path) == before, "复制期间 SQLite 发生变化，请停止所有写入")


def inventory(root, runs, *, archive=False):
    """The manifest is never used as an input list of paths."""
    entries = {}

    def walk(path):
        name = path.name.casefold()
        require(not path.is_symlink(), "运行目录含符号链接")
        require(name not in {".env", ".netrc", ".npmrc", ".pypirc", ".ssh", ".aws", "credentials.json"}
                and not name.startswith(".env.") and not name.endswith((".key", ".pem", ".p12")),
                "运行目录含疑似凭据文件，请单独保管")
        key = path.relative_to(root).as_posix()
        if path.is_dir():
            entries[key] = None
            for child in sorted(path.iterdir()):
                walk(child)
        else:
            entries[key] = regular(path)

    for path in sorted(root.iterdir()):
        require(not path.is_symlink(), "工作目录含符号链接")
        if RUN.fullmatch(path.name):
            require(path.is_dir(), "运行目录格式异常")
            walk(path)
        elif archive:
            require(path.name in (DATABASE, MANIFEST), "备份含清单外的文件或目录")
    require(runs <= entries.keys(), "工作库关联的运行目录缺失")
    return entries


def transfer(root, entries, target=None):
    hashes = {}
    for name, info in entries.items():
        output = target / name if target else None
        if info is None:
            if output:
                output.mkdir(mode=0o700)
        else:
            hashes[name] = digest(root / name, output)
    return hashes


def manifest(root, expected_runs=None):
    db = root / DATABASE
    with read_database(db) as (_, runs):
        require(expected_runs is None or expected_runs == runs, "备份运行记录与源库不符")
        entries = inventory(root, runs, archive=True)
        files = {DATABASE: digest(db), **transfer(root, entries)}
    return {"format": "workbench-v1", "runs": len(runs), "files": files,
            "directories": sorted(name for name, info in entries.items() if info is None)}


def encode(report):
    return (json.dumps(report, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def summary(report):
    return {"manifest_sha256": sha256(encode(report)).hexdigest(),
            "runs": report["runs"], "files": len(report["files"]), "key_included": False}


def backup(source, destination, *, stopped=False, database=None):
    require(stopped is True, "先停止所有写入，再用 --stopped 确认")
    source = checked_path(source)
    target = new_directory(destination, source)
    db = checked_path(database) if database is not None else source / DATABASE
    require(not any(RUN.fullmatch(p.name) and p.parent == source for p in db.parents),
            "数据库不可位于运行子目录中")
    with read_database(db) as (connection, runs):
        entries = inventory(source, runs)
        target.mkdir(mode=0o700)
        snapshot = target / DATABASE
        os.close(os.open(snapshot, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600))
        with closing(sqlite3.connect(snapshot.as_uri() + "?mode=rw", uri=True)) as out:
            out.execute("PRAGMA journal_mode=MEMORY")
            connection.backup(out)
        hashes = transfer(source, entries, target)
        report = manifest(target, expected_runs=runs)
        require(report["files"] == {DATABASE: report["files"][DATABASE], **hashes}
                and report["directories"] == sorted(k for k, v in entries.items() if v is None),
                "备份副本与源数据不一致")
        require(entries == inventory(source, runs), "备份期间工作库发生变化，请停止所有写入")
    # A directory without this final exclusive write is never a complete backup.
    fd = os.open(target / MANIFEST, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(encode(report))
    return verify(target)


def verify(source, expected=None):
    source = checked_path(source)
    checksum = digest(source / MANIFEST)
    require(expected is None or expected == checksum, "清单与外部保管的摘要不符")
    report = summary(manifest(source))
    require(report["manifest_sha256"] == checksum, "数据库、目录或文件与备份清单不符")
    return report


def restore(source, destination, expected=None):
    source = checked_path(source)
    target = new_directory(destination, source)
    report = verify(source, expected)
    entries = inventory(source, set(), archive=True)
    target.mkdir(mode=0o700)
    # Restore the consolidated, verified SQLite snapshot byte for byte. Opening
    # a second backup destination through SQLite could rewrite its page header.
    digest(source / DATABASE, target / DATABASE)
    transfer(source, entries, target)
    require(summary(manifest(target)) == report, "恢复副本与备份不一致，请勿使用此目录")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    create = commands.add_parser("backup", help="停写后创建私人本地备份")
    create.add_argument("runs_dir", type=Path)
    create.add_argument("new_backup_dir", type=Path)
    create.add_argument("--database", type=Path, help="默认读取 RUNS_DIR/workbench.db")
    create.add_argument("--stopped", action="store_true", required=True, help="确认 Agent、本体服务及其他写入均已停止")
    for name in ("verify", "restore"):
        command = commands.add_parser(name)
        command.add_argument("backup_dir", type=Path)
        if name == "restore":
            command.add_argument("new_runs_dir", type=Path)
        command.add_argument("--sha256", help="外部保管的清单 SHA-256")
    args = parser.parse_args(argv)
    try:
        if args.operation == "backup":
            report = backup(args.runs_dir, args.new_backup_dir, stopped=args.stopped, database=args.database)
        elif args.operation == "verify":
            report = verify(args.backup_dir, args.sha256)
        else:
            report = restore(args.backup_dir, args.new_runs_dir, args.sha256)
    except BackupError as exc:
        parser.exit(1, f"操作失败，{exc}。请勿使用未完成的副本。\n")
    except (OSError, sqlite3.Error, RecursionError, UnicodeError):
        parser.exit(1, "操作失败，请核对目录、磁盘空间、访问权限与 SQLite 完整性。请勿使用未完成的副本。\n")
    print(json.dumps({"operation": args.operation, **report}))


if __name__ == "__main__":
    main()
