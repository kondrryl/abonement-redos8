"""Минимальные разрешения и TLS глазами служебной роли. Данные не изменяются."""
from library.production import settings


def main():
    cfg = settings()
    with cfg.db.transaction() as t:
        row=t.one("""SELECT current_user AS role, ssl, version, cipher,
            has_schema_privilege(current_user,'public','CREATE') AS ddl,
            has_table_privilege('audit_event','UPDATE') AS edit,
            has_table_privilege('audit_event','DELETE') AS remove,
            has_table_privilege('audit_event','TRUNCATE') AS clear,
            has_table_privilege('audit_event','INSERT') AS append,
            has_table_privilege('loan','INSERT') AS issue,
            has_table_privilege('loan','DELETE') AS erase
            FROM pg_stat_ssl WHERE pid=pg_backend_pid()""")
        if not (row and row['ssl'] and row['role']=='abonement' and row['append'] and row['issue']
                and not any(row[k] for k in ('ddl','edit','remove','clear','erase'))):
            raise RuntimeError("Проверьте TLS и права роли")
        if not t.one("SELECT id FROM account WHERE role='admin' AND enabled LIMIT 1"):
            raise RuntimeError("Нет активного администратора")
        print(row)
    cfg.db.close()


if __name__=="__main__":
    main()
