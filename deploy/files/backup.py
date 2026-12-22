#!/usr/bin/env python3
"""Запуск от postgres. В файле сохранены только зашифрованные данные."""
from datetime import datetime, timezone
from pathlib import Path
import argparse
import fcntl
import json
import os
import subprocess as sp
import uuid

PG = Path("/usr/bin")
DEST = Path("/var/lib/pgsql/portable")
KEY = Path("/etc/pgbackrest/portable.key")


def sql(statement):
    return sp.check_output([PG/"psql", "-XAtq", "-v", "ON_ERROR_STOP=1", "-d", "abonement"],
                           input=statement, text=True).strip()


def pending():
    row = sql("""SELECT r.id FROM audit_event r
        WHERE r.action='backup.request' AND r.outcome='ok'
        AND NOT EXISTS (SELECT 1 FROM audit_event t
          WHERE t.action IN ('backup.done','backup.error') AND t.target='job:' || r.id::text)
        ORDER BY r.id LIMIT 1""")
    return int(row) if row else None


def audit(job, status):
    if status not in ("done","error"):
        raise ValueError(status)
    target = "job:"+str(int(job)) if isinstance(job,int) else "scheduled"
    sql(f"""INSERT INTO audit_event (at,action,target,outcome,request_id)
        VALUES (now(),'backup.{status}','{target}','{status}','{uuid.uuid4()}')""")


def dump():
    name = datetime.now(timezone.utc).strftime("abonement-%Y%m%d-%H%M%S-")+uuid.uuid4().hex[:8]+".dump.gpg"
    final = DEST/name
    partial = DEST/(name+".part")
    try:
        with KEY.open("rb") as key, partial.open("xb") as out:
            with sp.Popen([PG/"pg_dump","-Fc","--no-owner","--no-acl",
                           "--exclude-table-data=public.web_session","-d","abonement"],
                           stdout=sp.PIPE) as pg:
                try:
                    result = sp.run(["gpg","--batch","--quiet","--no-symkey-cache","--pinentry-mode","loopback",
                        "--passphrase-fd",str(key.fileno()),"--cipher-algo","AES256","--compress-algo","none",
                        "--symmetric","--output","-"],pass_fds=(key.fileno(),),stdin=pg.stdout,stdout=out)
                finally:
                    pg.stdout.close()
                if pg.wait() or result.returncode or not out.tell():
                    raise RuntimeError("Не удалось создать защищённый архив")
            out.flush()
            os.fsync(out.fileno())
        partial.rename(final)
        return final
    finally:
        partial.unlink(missing_ok=True)


def main(mode):
    os.umask(0o077)
    with (DEST/".lock").open("a") as latch:
        fcntl.flock(latch,fcntl.LOCK_EX)
        job = pending() if mode=="queue" else mode
        if not job:
            return
        try:
            if mode=="nightly" and os.getenv("AB_WAL")=="1":
                sp.run(["pgbackrest","--stanza=abonement","--type=full","backup"],check=True)
            file = dump()
        except Exception:
            audit(job,"error")
            raise
        audit(job,"done")
        print(json.dumps({"archive":str(file),"bytes":file.stat().st_size}))


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("mode",choices=("queue","nightly","portable"))
    main(cli.parse_args().mode)
