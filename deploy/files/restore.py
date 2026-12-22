#!/usr/bin/env python3
"""Восстановление только в новую БД со случайным именем, через локальный сокет."""
import argparse
import os
import json
import subprocess as sp
import tempfile
import time
import uuid
from pathlib import Path

CHECKS = {
    "inventory":"SELECT inv_no,edition_id,shelf,retired FROM copy ORDER BY inv_no",
    "loans":"SELECT c.inv_no,l.reader_id,l.due_on FROM loan l JOIN copy c ON l.copy_id=c.id WHERE l.returned_at IS NULL ORDER BY c.inv_no",
    "holds":"SELECT c.inv_no,h.reader_id,h.expires_at FROM hold h JOIN copy c ON h.copy_id=c.id WHERE h.closed_at IS NULL ORDER BY c.inv_no",
}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("archive",type=Path)
    parser.add_argument("--key",type=Path,default=Path("/etc/pgbackrest/portable.key"))
    parser.add_argument("--bin",type=Path,default=Path("/usr/bin"))
    parser.add_argument("--check-live",action="store_true",help="Сравнить с текущим состоянием рабочей базы")
    parser.add_argument("--keep",action="store_true",help="Сохранить новую базу для осмотра")
    args=parser.parse_args()
    os.umask(0o077)
    # Подключение только к локальному выделенному кластеру, без PGHOST и PGSERVICE.
    for name in list(os.environ):
        if name.startswith("PG"):
            os.environ.pop(name)
    name="ab_restore_"+uuid.uuid4().hex
    start=time.monotonic()

    def sql(database,stmt):
        return sp.check_output([args.bin/"psql","-XAt","-v","ON_ERROR_STOP=1","-d",database,
                                "-c",stmt],text=True).strip()

    def summarize(database):
        out={}
        for label,query in CHECKS.items():
            value=sql(database,f"""SELECT count(*), encode(sha256(convert_to(
                coalesce(json_agg(t)::text,'[]'),'UTF8')),'hex') FROM ({query}) t""")
            count,checksum=value.split("|")
            out[label]={"count":int(count),"sha256":checksum}
        return out

    # GnuPG сначала проверяет целостность всего архива. В pg_restore попадают проверенные данные.
    with tempfile.TemporaryFile() as temp:
        with args.key.open("rb") as password:
            sp.run(["gpg","--batch","--no-symkey-cache","--pinentry-mode","loopback",
                    "--passphrase-fd",str(password.fileno()),"--decrypt",str(args.archive)],
                    pass_fds=(password.fileno(),),stdout=temp,check=True)
        temp.seek(0)
        sp.run([args.bin/"createdb","-T","template0",name],check=True)
        success=False
        try:
            sql("postgres",f"REVOKE ALL ON DATABASE {name} FROM PUBLIC")
            sp.run([args.bin/"pg_restore","--no-owner","--no-privileges","--single-transaction",
                    "--exit-on-error","-d",name],stdin=temp,check=True)
            if sql(name,"SELECT count(*) FROM web_session")!="0":
                raise RuntimeError("В копии найдены сеансы")
            result=summarize(name)
            if args.check_live and result!=summarize("abonement"):
                raise RuntimeError("Состояния расходятся. При проверке исключите параллельные операции.")
            success=True
            print(json.dumps({"database":name,"kept":args.keep,"sessions":0,
                "matched_live":args.check_live,"seconds":round(time.monotonic()-start,3),**result}))
        finally:
            if not (success and args.keep):
                sp.run([args.bin/"dropdb",name],check=True)


if __name__=="__main__":
    main()
