"""One-time, read-only import of a legacy MySQL installation into an empty SQLite file."""
import argparse
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import unquote, urlsplit

PLATFORM = Path(__file__).resolve().parents[1]


def source_connection(dsn):
    # PyMySQL is only required on the old installation when exporting its data.
    import pymysql

    if dsn.startswith("mysql://"):
        url = urlsplit(dsn)
        options = dict(user=unquote(url.username or ""), password=unquote(url.password or ""),
                       host=url.hostname, port=url.port or 3306, database=unquote(url.path.lstrip("/")))
    else:
        match = re.fullmatch(r"([^:]+)(?::(.*))?@tcp\(([^:()]+)(?::(\d+))?\)/([^?]+)(?:\?.*)?", dsn)
        if not match:
            raise ValueError("A legacy MYSQL_DSN or mysql:// DATABASE_URL is required.")
        user, password, host, port, database = match.groups()
        options = dict(user=user, password=password or "", host=host, port=int(port or 3306), database=database)
    return pymysql.connect(**options, charset="utf8mb4")


def migrate(dsn, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with closing(source_connection(dsn)) as source, source.cursor() as cursor:
        cursor.execute("SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        cursor.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
        cursor.execute("SHOW TABLES")
        available = {row[0] for row in cursor}
        if not {"runs", "agent_records", "ontology_scene_revisions"} <= available:
            raise ValueError("The source does not contain the workbench database.")
        with closing(sqlite3.connect(destination)) as db, db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
                raise ValueError("Choose an empty destination. Existing workbench data was retained.")
            db.execute("BEGIN IMMEDIATE")
            for schema in [PLATFORM / "agents/app/schema.sql", PLATFORM / "ontology/sqlite.sql"]:
                for statement in schema.read_text().split(";"):
                    if statement.strip():
                        db.execute(statement)
            tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
            for table in tables:
                if table not in available:
                    continue
                columns = [r[1] for r in db.execute(f"PRAGMA table_info({table})")]
                names = ",".join(columns)
                cursor.execute(f"SELECT {names} FROM {table}")
                count = 0
                while rows := cursor.fetchmany(250):
                    db.executemany(f"INSERT INTO {table} ({names}) VALUES ({','.join('?' for _ in columns)})", rows)
                    count += len(rows)
                print(f"{table}: {count} records")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    migrate(os.getenv("DATABASE_URL") or os.environ["MYSQL_DSN"], args.destination)
