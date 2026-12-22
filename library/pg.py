"""Адаптер рабочего PostgreSQL и изолированная схема интеграционных испытаний."""
from contextlib import contextmanager
from uuid import uuid4
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from .store import Tx, Conflict, SCHEMA


class PgTx(Tx):
    pg = True

    def execute(self, query, **params):
        result = self.conn.execute(text(query), params)
        return result.mappings() if result.returns_rows else result


class Postgres:
    def __init__(self, dsn, schema="public"):
        self.engine = create_engine(
            dsn, pool_pre_ping=True, pool_size=5, max_overflow=5, pool_timeout=12,
            hide_parameters=True, connect_args={
                "connect_timeout": 6,
                "options": f"-c timezone=UTC -c search_path={schema} -c statement_timeout=15000 -c lock_timeout=10000",
            })

    @contextmanager
    def transaction(self):
        try:
            with self.engine.begin() as conn:
                yield PgTx(conn)
        except IntegrityError as exc:
            raise Conflict() from exc

    def close(self):
        self.engine.dispose()


class TestSchema(Postgres):
    """DDL тестов разрешён только в специально выделенной базе."""
    def __init__(self, dsn):
        if make_url(dsn).database != "abonement_tests":
            raise ValueError("Для тестов требуется отдельная база abonement_tests")
        self.schema = "test_" + uuid4().hex
        super().__init__(dsn, self.schema)

    def init(self):
        with self.transaction() as t:
            t.execute(f"CREATE SCHEMA {self.schema}")
            for stmt in SCHEMA.read_text(encoding="utf-8").split(";"):
                if stmt.strip():
                    t.execute(stmt)

    def reset(self):
        tables = "account reader edition copy hold loan web_session audit_event".split()
        with self.transaction() as t:
            names = ",".join(self.schema + "." + table for table in tables)
            t.execute(f"TRUNCATE TABLE {names} RESTART IDENTITY")

    def close(self):
        try:
            with self.transaction() as t:
                t.execute(f"DROP SCHEMA {self.schema} CASCADE")
        finally:
            super().close()
