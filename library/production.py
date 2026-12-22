"""Точка запуска systemd и однократное заполнение пустой базы через stdin."""
import json
import os
import sys
from .api import create_app
from .core import Settings, utcnow
from .demo import seed


def settings():
    from .pg import Postgres
    from sqlalchemy.engine import make_url
    url = make_url(os.environ["AB_DSN"])
    gateway = os.environ["AB_GATEWAY"]
    key = os.environ["AB_SECRET"]
    if (url.drivername != "postgresql+psycopg" or url.database != "abonement" or
            url.username != "abonement" or not url.host or not url.password or
            url.query.get("sslmode") != "verify-full" or not url.query.get("sslrootcert")):
        raise RuntimeError("Нужна служебная роль PostgreSQL с проверкой TLS")
    if len(gateway) < 32 or len(key) < 32 or key == gateway:
        raise RuntimeError("Недопустимые параметры доступа")
    return Settings(Postgres(url), key, public=os.environ["AB_PUBLIC"],
                    staff=os.environ["AB_STAFF"], gateway=gateway)


def factory():
    return create_app(settings())


def initialize():
    cfg = settings()
    data = json.load(sys.stdin)
    try:
        inserted = seed(cfg.db, utcnow(), data["credentials"], demo=data["demo"] is True)
        print("initialized" if inserted else "unchanged")
    finally:
        cfg.db.close()


if __name__ == "__main__":
    initialize()
