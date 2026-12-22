"""SQLite для локального запуска. Та же граница транзакции для PostgreSQL."""
import sqlite3
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime, date, timezone
from uuid import UUID

SCHEMA = Path(__file__).with_name("schema.sql")


class Conflict(Exception):
    pass


def normalized(val):
    if isinstance(val, datetime):
        return val.astimezone(timezone.utc).isoformat(timespec="microseconds")
    if isinstance(val, date):
        return val.isoformat()
    if isinstance(val, UUID):
        return str(val)
    return val


class Tx:
    pg = False

    def __init__(self, conn):
        self.conn = conn

    def execute(self, query, **params):
        return self.conn.execute(query, params)

    def all(self, query, **params):
        rows = self.execute(query, **params)
        return [{k: normalized(v) for k, v in dict(r).items()} for r in rows]

    def one(self, query, *, lock=False, **params):
        if self.pg and lock:
            query += " FOR UPDATE"
        rows = self.all(query, **params)
        return rows[0] if rows else None

    def add(self, table, **values):
        # Имена таблиц и полей задаются только кодом приложения.
        cols = ",".join(values)
        names = ",".join(":" + k for k in values)
        return self.one(f"INSERT INTO {table} ({cols}) VALUES ({names}) RETURNING id", **values)["id"]


class Database:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self):
        c = sqlite3.connect(self.path, isolation_level=None, timeout=15)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.create_function("lower", 1, lambda s: s.casefold() if s else s, deterministic=True)
        return c

    def init(self):
        c = self.connect()
        try:
            c.execute("PRAGMA journal_mode=WAL")
            sql = SCHEMA.read_text(encoding="utf-8").replace(
                "BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY", "INTEGER PRIMARY KEY")
            c.executescript(sql)
            for verb in ("UPDATE", "DELETE"):
                c.execute(f"""CREATE TRIGGER IF NOT EXISTS audit_no_{verb}
                    BEFORE {verb} ON audit_event BEGIN SELECT RAISE(ABORT,'append-only'); END""")
        finally:
            c.close()

    @contextmanager
    def transaction(self):
        c = self.connect()
        try:
            c.execute("BEGIN IMMEDIATE")
            yield Tx(c)
            c.commit()
        except sqlite3.IntegrityError as e:
            c.rollback()
            raise Conflict() from e
        finally:
            c.close()

    def snapshot(self, target):
        source = self.connect()
        dest = sqlite3.connect(target)
        try:
            source.backup(dest)
            if dest.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("Нарушена целостность копии")
            dest.execute("DELETE FROM web_session")
            dest.commit()
        finally:
            dest.close()
            source.close()
