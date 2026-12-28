"""Only use synthetic data in isolated pytest directories."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import stat

import pytest

import workbench_backup as wb

PLATFORM = Path(__file__).resolve().parents[1]


def make_database(path, run_id="run-1"):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA journal_mode=WAL")
        for schema in ("agents/app/schema.sql", "ontology/sqlite.sql"):
            db.executescript((PLATFORM / schema).read_text(encoding="utf-8"))
        db.execute("INSERT INTO runs(id,scene_id,status) VALUES(?, 'test','completed')", (run_id,))
        db.execute("INSERT INTO agent_records VALUES('llm_profile','local',1,?)", ('{"sealed_key":"ciphertext"}',))
        db.execute("INSERT INTO ontology_scene_revisions VALUES('test','old','{}','now')")


@pytest.fixture
def source(tmp_path):
    root = tmp_path / "私有工作库 ?#"
    root.mkdir()
    make_database(root / wb.DATABASE)
    for subdir in ("workspace/data", "workspace/dist", "replay", "artifacts"):
        (root / "run-1" / subdir).mkdir(parents=True)
    (root / "run-1/workspace/data/snapshot.json").write_text('{"例子":1}', encoding="utf-8")
    (root / "run-1/workspace/dist/index.html").write_bytes(b"<html>test</html>")
    (root / "run-1/artifacts/binary").write_bytes(bytes(range(256)))
    (root / ".model-config.key").write_text("separate-test-key")
    (root / ".env").write_text("MODEL_API_KEY=test-only-value")
    return root


def tree(root):
    return {item.relative_to(root): item.read_bytes() if item.is_file() else None for item in root.rglob("*")}


def test_cli_round_trip_and_read_only_source(source, tmp_path, capsys, monkeypatch):
    before = tree(source)
    archive, restored = tmp_path / "backup", tmp_path / "restored"
    monkeypatch.setenv("WORKBENCH_DB", str(tmp_path / "wrong-database"))
    monkeypatch.setenv("MODEL_CONFIG_ENCRYPTION_KEY", "separate-test-key")
    wb.main(["backup", str(source), str(archive), "--stopped"])
    report = json.loads(capsys.readouterr().out)
    assert report["runs"] == 1 and report["files"] == 4 and report["key_included"] is False
    checksum = sha256((archive / wb.MANIFEST).read_bytes()).hexdigest()
    assert report["manifest_sha256"] == checksum
    assert tree(source) == before
    assert not (tmp_path / "wrong-database").exists()
    saved = tree(archive)
    assert not (archive / ".model-config.key").exists() and not (archive / ".env").exists()
    assert all(b"separate-test-key" not in data and b"test-only-value" not in data
               for data in saved.values() if data is not None)
    wb.main(["verify", str(archive), "--sha256", checksum])
    wb.main(["restore", str(archive), str(restored), "--sha256", checksum])
    output = capsys.readouterr()
    assert all(s not in output.out + output.err for s in ("separate-test-key", "ciphertext", str(source), "test-only-value"))
    assert tree(archive) == saved
    assert tree(restored) == {key: val for key, val in saved.items() if str(key) != wb.MANIFEST}
    for root in (archive, restored):
        for item in (root, *root.rglob("*")):
            assert stat.S_IMODE(item.stat().st_mode) == (0o700 if item.is_dir() else 0o600)
    with closing(sqlite3.connect(restored / wb.DATABASE)) as db:
        assert db.execute("SELECT id FROM runs").fetchall() == [("run-1",)]
        assert db.execute("SELECT revision FROM ontology_scene_revisions").fetchall() == [("old",)]
        assert db.execute("SELECT content FROM agent_records").fetchone()[0] == '{"sealed_key":"ciphertext"}'


def test_separate_custom_database_and_empty_run_directory(tmp_path):
    runs, database = tmp_path / "runs", tmp_path / "db # ?.sqlite"
    runs.mkdir()
    make_database(database)
    (runs / "run-1").mkdir()
    archive = tmp_path / "copy"
    report = wb.backup(runs, archive, stopped=True, database=database)
    assert wb.verify(archive) == report
    assert not (runs / wb.DATABASE).exists()
    assert (archive / "run-1").is_dir()


def test_corrupt_database_rejected_even_when_hash_matches(source, tmp_path, capsys):
    archive = tmp_path / "backup"
    wb.backup(source, archive, stopped=True)
    corrupt = b"not a valid sqlite file"
    (archive / wb.DATABASE).write_bytes(corrupt)
    report = json.loads((archive / wb.MANIFEST).read_bytes())
    report["files"][wb.DATABASE] = sha256(corrupt).hexdigest()
    (archive / wb.MANIFEST).write_bytes(wb.encode(report))
    dest = tmp_path / "restored"
    with pytest.raises(SystemExit) as fail:
        wb.main(["restore", str(archive), str(dest)])
    assert fail.value.code == 1 and not dest.exists()
    assert "完整性" in capsys.readouterr().err


def test_source_connection_rejects_writes(source):
    with wb.read_database(source / wb.DATABASE) as (db, runs):
        assert runs == {"run-1"}
        assert db.execute("PRAGMA query_only").fetchone() == (1,)
        with pytest.raises(sqlite3.OperationalError):
            db.execute("INSERT INTO runs(id) VALUES('run-unexpected')")


def test_no_stopped_attestation_or_wrong_database(source, tmp_path):
    target = tmp_path / "archive"
    with pytest.raises(wb.BackupError, match="stopped"):
        wb.backup(source, target)
    with pytest.raises(SystemExit):
        wb.main(["backup", str(source), str(target)])
    other = tmp_path / "other.sqlite"
    with closing(sqlite3.connect(other)) as db:
        db.execute("CREATE TABLE runs(id)")
    with pytest.raises(wb.BackupError, match="数据表"):
        wb.backup(source, target, stopped=True, database=other)
    assert not target.exists()


def test_uncheckpointed_wal_rejected_without_reading_stale_data(source, tmp_path):
    with closing(sqlite3.connect(source / wb.DATABASE)) as db:
        db.execute("INSERT INTO runs(id) VALUES('run-more')")
        db.commit()
        assert (source / "workbench.db-wal").stat().st_size > 0
        with pytest.raises(wb.BackupError, match="WAL"):
            wb.backup(source, tmp_path / "backup", stopped=True)
        assert db.execute("SELECT count(*) FROM runs").fetchone()[0] == 2


@pytest.mark.parametrize("target_kind", ["self", "recursive", "existing", "symlink", "ancestor", "dotdot"])
def test_reject_unsafe_destinations(source, tmp_path, target_kind):
    archive = tmp_path / "backup"
    wb.backup(source, archive, stopped=True)
    existing = tmp_path / "existing"
    existing.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(existing, target_is_directory=True)
    for root, operation in ((source, lambda dest: wb.backup(source, dest, stopped=True)),
                            (archive, lambda dest: wb.restore(archive, dest))):
        dest = {"self": root, "recursive": root / "nested", "existing": existing,
                "symlink": alias, "ancestor": alias / "inside", "dotdot": root / ".." / "new"}[target_kind]
        with pytest.raises(wb.BackupError):
            operation(dest)
    assert not list(existing.iterdir())


@pytest.mark.parametrize("change", ["changed", "added", "database", "manifest", "link", "empty", "extra", "root-key"])
def test_restore_rejects_tampering_before_writing(source, tmp_path, change):
    archive, dest = tmp_path / "backup", tmp_path / "restore"
    wb.backup(source, archive, stopped=True)
    if change == "changed":
        (archive / "run-1/workspace/dist/index.html").write_bytes(b"changed")
    elif change == "added":
        (archive / "run-1/extra").write_bytes(b"new")
    elif change == "database":
        with closing(sqlite3.connect(archive / wb.DATABASE)) as db, db:
            db.execute("UPDATE runs SET status='other'")
    elif change == "manifest":
        (archive / wb.MANIFEST).write_text('{"files":{"../evil":"abc"}}')
    elif change == "link":
        (archive / "run-1/link").symlink_to(source / ".model-config.key")
    elif change == "empty":
        (archive / "run-1/empty").mkdir()
    elif change == "extra":
        (archive / "added").mkdir()
    else:
        (archive / ".model-config.key").write_text("test-private-key")
    with pytest.raises(wb.BackupError):
        wb.restore(archive, dest)
    assert not dest.exists() and not (tmp_path / "evil").exists()


def test_expected_external_hash_binds_updated_manifest(source, tmp_path):
    archive = tmp_path / "backup"
    trusted = wb.backup(source, archive, stopped=True)["manifest_sha256"]
    (archive / "run-1/artifacts/binary").write_bytes(b"changed")
    (archive / wb.MANIFEST).write_bytes(wb.encode(wb.manifest(archive)))
    assert wb.verify(archive)["manifest_sha256"] != trusted
    with pytest.raises(wb.BackupError, match="摘要"):
        wb.restore(archive, tmp_path / "restored", trusted)


@pytest.mark.parametrize("kind", ["source", "database", "sidecar", "run", "folder", "file", "hardlink", "key", "env"])
def test_reject_links_and_nested_secrets(source, tmp_path, kind):
    target = tmp_path / "copy"
    db = source / wb.DATABASE
    private = source / ".model-config.key"
    if kind == "source":
        alias = tmp_path / "alias"
        alias.symlink_to(source)
        source = alias
    elif kind == "database":
        alias = tmp_path / "db"
        alias.symlink_to(db)
        db = alias
    elif kind == "sidecar":
        (source / "workbench.db-wal").symlink_to(private)
    elif kind == "run":
        (source / "run-link").symlink_to(source / "run-1")
    elif kind == "folder":
        (source / "run-1/loop").symlink_to(source)
    elif kind == "file":
        (source / "run-1/data").symlink_to(private)
    elif kind == "hardlink":
        (source / "run-1/data").hardlink_to(private)
    else:
        (source / "run-1" / (".env.local" if kind == "env" else ".model-config.key")).write_text("test-secret")
    with pytest.raises(wb.BackupError):
        wb.backup(source, target, stopped=True, database=db)
    assert not target.exists()


def test_missing_run_or_invalid_id(source, tmp_path):
    for key in ("run-absent", "../other"):
        with closing(sqlite3.connect(source / wb.DATABASE)) as db, db:
            db.execute("UPDATE runs SET id=?", (key,))
        with pytest.raises(wb.BackupError):
            wb.backup(source, tmp_path / "backup", stopped=True)


def test_file_change_during_backup_leaves_no_valid_manifest(source, tmp_path, monkeypatch):
    target = tmp_path / "copy"
    original = wb.transfer

    def change(root, entries, dest=None):
        result = original(root, entries, dest)
        if dest:
            (source / "run-1/new").mkdir()
        return result

    monkeypatch.setattr(wb, "transfer", change)
    with pytest.raises(wb.BackupError, match="发生变化"):
        wb.backup(source, target, stopped=True)
    assert not (target / wb.MANIFEST).exists()


def test_error_output_does_not_echo_sensitive_paths(tmp_path, capsys):
    with pytest.raises(SystemExit):
        wb.main(["verify", str(tmp_path / "private-test-value")])
    captured = capsys.readouterr()
    assert "操作失败" in captured.err and "private-test-value" not in captured.err
