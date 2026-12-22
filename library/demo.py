"""Воспроизводимые учебные данные. Пароли создаются на месте."""
from pathlib import Path
from uuid import uuid4
from datetime import timedelta
import json
import sqlite3
from .core import ADMIN, STAFF, READER, MOSCOW, Settings, hash_password, iso, secret
from .store import Database


def seed(db, now, credentials, demo=True):
    today = now.astimezone(MOSCOW).date()
    with db.transaction() as t:
        if t.one("SELECT id FROM account LIMIT 1"):
            return False
        ids = {}
        readers = {}
        for login,role in [("admin",ADMIN), ("staff",STAFF), ("staff2",STAFF),
                           ("reader",READER), ("reader2",READER), ("reader3",READER)]:
            if not demo and login not in ("admin","staff"):
                continue
            ids[login] = t.add("account",login=login, role=role,
                        password_hash=hash_password(credentials[login]), must_change=not demo)
        if not demo:
            return True
        for n,(login,fullname) in enumerate([("reader","Мария Лебедева"),("reader2","Иван Орлов"),
                                             ("reader3","Елена Волкова")],1):
            expires = today + timedelta(days=365 if n<3 else -1)
            readers[n] = t.add("reader", account_id=ids[login], card_no=f"Ч-0{n}", full_name=fullname,
                               valid_to=expires.isoformat())
        books = [
            ("Основы учёта","Учебное пособие И-01",2026,"А-01",3),
            ("Мастер и Маргарита","Михаил Булгаков",2020,"Л-04",2),
            ("Преступление и наказание","Фёдор Достоевский",2021,"Л-07",1),
            ("PostgreSQL 16 изнутри","Егор Рогов",2024,"ИТ-02",2),
            ("Война и мир","Лев Толстой",2019,"Л-03",1),
            ("Капитанская дочка","Александр Пушкин",2022,"Л-01",1),
            ("Алгоритмы. Построение и анализ","Томас Кормен и др.",2013,"ИТ-04",2),
            ("Мы","Евгений Замятин",2022,"Л-09",1)]
        copies = {}
        for title,author,year,shelf,amount in books:
            edition = t.add("edition",title=title,authors=author,year=year)
            for _ in range(amount):
                inv = len(copies)+125
                copies[inv]=t.add("copy",edition_id=edition,inv_no=f"{inv:05d}",shelf=shelf,
                                  received=(today-timedelta(days=60)).isoformat())
        t.add("hold",copy_id=copies[126],reader_id=readers[2],created_at=iso(now-timedelta(hours=1)),
              expires_at=iso(now+timedelta(hours=23)))
        t.add("loan",copy_id=copies[127],reader_id=readers[1],issued_by=ids["staff"],
              issued_at=iso(now-timedelta(days=15)), due_on=(today-timedelta(days=1)).isoformat())
        return True


def local_backup(cfg):
    name = "copy-" + uuid4().hex + ".sqlite3"
    folder = cfg.db.path.parent / "backups"
    with cfg.db.transaction() as tx:
        job = tx.one("SELECT id FROM audit_event WHERE action='backup.request' AND outcome='ok' ORDER BY id DESC LIMIT 1")
    try:
        folder.mkdir(exist_ok=True)
        cfg.db.snapshot(folder / name)
        outcome = "done"
    except (OSError, sqlite3.Error, RuntimeError):
        (folder / name).unlink(missing_ok=True)
        outcome = "error"
    with cfg.db.transaction() as tx:
        tx.add("audit_event", at=iso(cfg.clock()), action="backup."+outcome,
               target="job:"+str(job["id"]), outcome=outcome,request_id=str(uuid4()))


def local(folder="state"):
    base = Path(folder)
    base.mkdir(exist_ok=True,parents=True)
    file = base / "demo-credentials.json"
    db = Database(base/"demo.sqlite3")
    if not file.exists():
        if db.path.exists():
            raise SystemExit("Для существующей демобазы не найден файл доступа.")
        data={login:secret() for login in ("admin","staff","staff2","reader","reader2","reader3","factor","key")}
        with file.open("x", encoding="utf-8") as f:
            json.dump(data,f,indent=2)
    data=json.loads(file.read_text(encoding="utf-8"))
    cfg=Settings(db,data["key"],demo_factor=data["factor"])
    db.init()
    seed(db,cfg.clock(),data)
    return cfg
