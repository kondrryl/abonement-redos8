"""Правила абонемента. Все методы получают открытую транзакцию."""
from dataclasses import dataclass
from datetime import datetime, date, timezone, timedelta
from zoneinfo import ZoneInfo
import hashlib
import hmac
import secrets
from threading import BoundedSemaphore
from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

MOSCOW = ZoneInfo("Europe/Moscow")
HASH_SLOTS = BoundedSemaphore(3)
READER, STAFF, ADMIN = "reader", "librarian", "admin"


def utcnow():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec="microseconds")


def midnight(d):
    return iso(datetime.combine(d, datetime.min.time(), MOSCOW))


def secret():
    return secrets.token_urlsafe(24)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def mac(key, value):
    return hmac.new(key.encode(), value.encode(), hashlib.sha256).hexdigest()


def hash_password(password):
    with HASH_SLOTS:
        return Argon2id(salt=secrets.token_bytes(16), length=32, iterations=3,
                        lanes=2, memory_cost=65536).derive_phc_encoded(password.encode())


def verify(password, encoded):
    with HASH_SLOTS:
        try:
            Argon2id.verify_phc_encoded(password.encode(), encoded)
            return True
        except (InvalidKey, ValueError):
            return False


class Denied(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def require(condition, message, status=409):
    if not condition:
        raise Denied(status, message)


@dataclass
class Settings:
    db: object
    key: str
    public: str = "http://127.0.0.1:8000"
    staff: str = "http://127.0.0.1:8000"
    gateway: str = ""
    demo_factor: str = ""
    clock: object = utcnow

    @property
    def secure(self):
        return bool(self.gateway)

    @property
    def cookie(self):
        return "__Host-abonement" if self.secure else "abonement"


class Service:
    def __init__(self, tx, cfg, request):
        self.t, self.cfg, self.req = tx, cfg, request
        self.actor = None
        self.target = "-"
        self.user = None
        self.token = request.cookies.get(cfg.cookie, "")
        self.now = cfg.clock()
        self.stamp = iso(self.now)
        self.today = self.now.astimezone(MOSCOW).date()

    def audit(self, action, result="ok"):
        return self.t.add("audit_event", at=self.stamp, actor_id=self.actor, action=action,
                          outcome=result, target=self.target, request_id=self.req.state.trace)

    def verify_zone(self, row, factor=""):
        if self.cfg.secure:
            if row["role"] != READER:
                require(self.req.state.origin == self.cfg.staff, "Используйте служебный адрес.", 403)
            if row["role"] == ADMIN:
                ok = self.req.headers.get("x-cert-verify") == "SUCCESS"
                dn = self.req.headers.get("x-cert-subject", "")
                require(ok and dn == "CN=" + row["login"], "Нужен личный сертификат администратора.", 403)
        elif row["role"] == ADMIN and not self.actor:
            require(self.cfg.demo_factor and hmac.compare_digest(factor.encode(), self.cfg.demo_factor.encode()),
                    "Введите локальный код администратора.", 403)

    def login(self, data, dummy):
        login = data.login.strip().lower()
        self.target = "auth:" + mac(self.cfg.key, login)[:32]
        row = self.t.one("SELECT * FROM account WHERE login=:login", login=login, lock=True)
        fails = self.t.one("""SELECT COUNT(*) AS n FROM audit_event WHERE action='login'
            AND target=:target AND outcome IN ('401','403') AND at>:since""",
            target=self.target, since=iso(self.now-timedelta(minutes=10)))["n"]
        require(fails < 5, "Слишком много попыток. Повторите вход через 10 минут.", 429)
        valid = verify(data.password, row["password_hash"] if row else dummy)
        require(valid and row and row["enabled"], "Неверные данные для входа.", 401)
        self.verify_zone(row, data.factor)
        self.actor = row["id"]
        if self.token:
            self.t.execute("UPDATE web_session SET revoked_at=:s WHERE token_hash=:h AND revoked_at IS NULL",
                           s=self.stamp, h=digest(self.token))
        self.token = secret()
        self.t.add("web_session", account_id=self.actor, token_hash=digest(self.token),
                   expires_at=iso(self.now + timedelta(hours=8)))
        self.user = row
        return self.profile()

    def authenticate(self, roles, action):
        bad = "Войдите в систему заново."
        require(self.token, bad, 401)
        params = dict(h=digest(self.token), s=self.stamp)
        check = """SELECT account_id FROM web_session
             WHERE token_hash=:h AND revoked_at IS NULL AND expires_at>:s"""
        session = self.t.one(check, **params)
        require(session, bad, 401)
        changed = self.req.method not in ("GET", "HEAD")
        self.actor = session["account_id"]
        row = self.t.one("SELECT * FROM account WHERE id=:id", id=self.actor, lock=changed)
        require(row and row["enabled"] and self.t.one(check, **params), bad, 401)
        self.user = row
        self.verify_zone(row)
        if changed:
            provided = self.req.headers.get("x-csrf-token", "").encode()
            require(hmac.compare_digest(provided, self.csrf().encode()), "Проверка формы не пройдена.", 403)
        if row["must_change"] and action not in ("password", "profile", "logout"):
            raise Denied(403, "Сначала замените временный пароль.")
        require(not roles or row["role"] in roles, "Недостаточно прав для этой операции.", 403)

    def csrf(self):
        return mac(self.cfg.key, "csrf:" + self.token)

    def profile(self):
        card = self.t.one("SELECT id,card_no,full_name,valid_to FROM reader WHERE account_id=:a", a=self.actor)
        return dict(id=self.actor, login=self.user["login"], role=self.user["role"], card=card,
                    csrf=self.csrf(), must_change=bool(self.user["must_change"]))

    def revoke(self, account_id):
        self.t.execute("UPDATE web_session SET revoked_at=:s WHERE account_id=:a AND revoked_at IS NULL",
                       s=self.stamp, a=account_id)

    def logout(self):
        self.t.execute("UPDATE web_session SET revoked_at=:s WHERE token_hash=:h", s=self.stamp,
                       h=digest(self.token))
        return {"ok": True}

    def password(self, data):
        require(verify(data.current, self.user["password_hash"]), "Неверный текущий пароль.", 403)
        new = data.new
        require(new != data.current and self.user["login"].casefold() not in new.casefold()
                and len(set(new)) >= 6 and new.strip().casefold() not in
                {"123456789012345", "password123456789", "qwertyuiopasdfgh", "пароль1234567890"},
                "Используйте новую фразу без логина и повторяющихся последовательностей.", 422)
        self.t.execute("UPDATE account SET password_hash=:p,must_change=FALSE WHERE id=:id",
                       p=hash_password(new), id=self.actor)
        self.revoke(self.actor)
        return {"ok": True}

    def create_account(self, login, role):
        temp = secret()
        uid = self.t.add("account", login=login.lower(), role=role, password_hash=hash_password(temp),
                         must_change=True)
        self.target = "account:" + str(uid)
        return {"id": uid, "login": login.lower(), "temporary": temp}

    def add_reader(self, data):
        require(data.valid_to >= self.today, "Срок билета уже истёк.", 422)
        account = self.create_account(data.login, READER)
        rid = self.t.add("reader", card_no=data.card_no, full_name=data.full_name,
                         valid_to=data.valid_to.isoformat(), account_id=account["id"])
        self.target = "reader:" + str(rid)
        return dict(account, reader_id=rid)

    def renew(self, rid, data):
        require(data.valid_to >= self.today, "Срок билета уже истёк.", 422)
        self.target = "reader:" + str(rid)
        row = self.t.one("UPDATE reader SET valid_to=:v WHERE id=:id RETURNING id",
                         v=data.valid_to.isoformat(), id=rid)
        require(row, "Билет не найден.", 404)
        return row

    def change_account(self, uid, data):
        require(uid != self.actor, "Изменять собственные полномочия нельзя.", 403)
        self.target = f"account:{uid}/{data.ticket}"
        row = self.t.one("SELECT * FROM account WHERE id=:u", u=uid, lock=True)
        require(row, "Пользователь не найден.", 404)
        role = data.role or row["role"]
        enabled = data.enabled if data.enabled is not None else bool(row["enabled"])
        require(data.role or data.enabled is not None or data.reset, "Не выбрано действие.", 422)
        require((role == READER) == (row["role"] == READER),
                "Для обслуживания оформите отдельную учётную запись работника.")
        before = row["role"] + ("+" if row["enabled"] else "-")
        self.target += ":" + before + ">" + role + ("+" if enabled else "-")
        self.t.execute("UPDATE account SET role=:r,enabled=:e WHERE id=:u", r=role,e=enabled,u=uid)
        self.revoke(uid)
        out = {"id": uid, "login": row["login"]}
        if data.reset:
            out["temporary"] = secret()
            self.t.execute("UPDATE account SET password_hash=:p,must_change=TRUE WHERE id=:u",
                           p=hash_password(out["temporary"]), u=uid)
        return out

    def readers(self, q):
        return self.t.all("""SELECT r.id,r.card_no,r.valid_to,r.full_name,a.enabled,a.login,
           (SELECT COUNT(*) FROM loan l WHERE l.reader_id=r.id AND l.returned_at IS NULL) AS books
           FROM reader r JOIN account a ON a.id=r.account_id
           WHERE lower(r.full_name || ' ' || r.card_no || ' ' || a.login) LIKE lower(:q)
           ORDER BY r.id DESC LIMIT 200""",q="%"+q+"%")

    def add_copy(self, data):
        if data.edition_id is None:
            require(data.title and data.authors, "Укажите автора и заглавие.", 422)
            require(not data.year or data.year <= self.today.year+1, "Проверьте год издания.", 422)
            eid = self.t.add("edition", title=data.title, authors=data.authors, year=data.year, isbn=data.isbn)
        else:
            eid = data.edition_id
            require(self.t.one("SELECT id FROM edition WHERE id=:eid", eid=eid), "Издание не найдено.", 404)
        cid = self.t.add("copy", edition_id=eid, inv_no=data.inv_no, shelf=data.shelf,
                         received=self.today.isoformat())
        self.target = "copy:" + str(cid)
        return {"id": cid, "edition_id": eid}

    def edit_edition(self, eid, data):
        self.target = f"edition:{eid}"
        require(not data.year or data.year <= self.today.year+1, "Проверьте год издания.", 422)
        row = self.t.one("""UPDATE edition SET title=:title,authors=:authors,year=:year,isbn=:isbn
                    WHERE id=:id RETURNING id""", id=eid, **data.model_dump())
        require(row, "Издание не найдено.", 404)
        return row

    def expire_holds(self):
        # Время окончания фиксируется по сроку брони, даже если просмотр выполнен позже.
        self.t.execute("""UPDATE hold SET closed_at=expires_at, reason='expired'
            WHERE closed_at IS NULL AND expires_at<=:s""", s=self.stamp)

    def catalog(self, q, page):
        self.expire_holds()
        show_all = self.user["role"] == STAFF
        result = self.t.all("""SELECT c.id,c.edition_id,c.inv_no,c.shelf,e.title,e.authors,e.year,e.isbn,
            CASE WHEN c.retired IS NOT NULL THEN 'retired' WHEN l.id IS NOT NULL THEN 'loan'
            WHEN h.id IS NOT NULL THEN 'hold' ELSE 'free' END AS status
            FROM copy c JOIN edition e ON c.edition_id=e.id
            LEFT JOIN loan l ON l.copy_id=c.id AND l.returned_at IS NULL
            LEFT JOIN hold h ON h.copy_id=c.id AND h.closed_at IS NULL AND h.expires_at>:s
            WHERE (c.retired IS NULL OR :staff) AND
             lower(e.title || ' ' || e.authors || ' ' || c.inv_no || ' ' || coalesce(e.isbn,'') || ' ' ||
               coalesce(CAST(e.year AS TEXT),'')) LIKE lower(:q)
            ORDER BY e.id,c.inv_no LIMIT 49 OFFSET :skip""",
            s=self.stamp,staff=show_all,q="%"+q+"%",skip=(page-1)*48)
        counts = self.t.one("""SELECT COUNT(*) AS total, COUNT(l.id) AS loans, COUNT(h.id) AS holds
            FROM copy c LEFT JOIN loan l ON l.copy_id=c.id AND l.returned_at IS NULL
            LEFT JOIN hold h ON h.copy_id=c.id AND h.closed_at IS NULL AND h.expires_at>:s
            WHERE c.retired IS NULL""",s=self.stamp)
        return dict(items=result[:48], more=len(result)>48, **counts)

    def lock_copy(self, cid):
        row = self.t.one("SELECT * FROM copy WHERE id=:id", id=cid, lock=True)
        require(row, "Экземпляр не найден.", 404)
        self.now = self.cfg.clock()
        self.stamp = iso(self.now)
        self.today = self.now.astimezone(MOSCOW).date()
        self.t.execute("""UPDATE hold SET closed_at=expires_at,reason='expired'
            WHERE copy_id=:id AND closed_at IS NULL AND expires_at<=:s""", id=cid, s=self.stamp)
        return row

    def circulation(self, data, mode):
        cid = data.copy_id
        self.target = "copy:" + str(cid)
        if mode != "retire":
            if self.user["role"] == READER:
                require(data.card_no is None, "Бронировать можно только для себя.", 403)
                lookup = self.t.one("SELECT account_id FROM reader WHERE account_id=:a", a=self.actor)
            else:
                lookup = self.t.one("SELECT account_id FROM reader WHERE card_no=:n", n=data.card_no or "")
            require(lookup, "Читательский билет не найден.", 404)
            aid = lookup["account_id"]
            acc = self.t.one("SELECT * FROM account WHERE id=:id",id=aid,lock=True)
            require(acc["enabled"] and acc["role"] == READER, "Билет заблокирован.")
            reader = self.t.one("SELECT * FROM reader WHERE account_id=:a",a=aid,lock=True)
        item = self.lock_copy(cid)
        require(not item["retired"], "Экземпляр уже списан.")
        require(not self.t.one("SELECT id FROM loan WHERE copy_id=:c AND returned_at IS NULL", c=cid),
                "Экземпляр уже на руках.")
        hold = self.t.one("SELECT * FROM hold WHERE copy_id=:c AND closed_at IS NULL", c=cid)
        if mode == "retire":
            require(not hold, "Сначала отмените бронь.")
            self.t.execute("UPDATE copy SET retired=:d,act_no=:n WHERE id=:c",
                           d=self.today.isoformat(), n=data.act_no, c=cid)
            return {"id": cid}
        require(reader["valid_to"] >= self.today.isoformat(), "Срок действия билета истёк.")
        rid = reader["id"]
        if mode == "hold":
            require(not hold, "Экземпляр уже забронирован.")
            expiry = iso(self.now + timedelta(hours=24))
            op = self.t.add("hold",copy_id=cid,reader_id=rid,created_at=self.stamp,expires_at=expiry)
            self.target = "hold:" + str(op)
            return dict(id=op, expires_at=expiry)
        if hold:
            require(hold["reader_id"] == rid, "Книга забронирована другим читателем.")
            self.t.execute("UPDATE hold SET closed_at=:s,reason='issued' WHERE id=:id",
                           s=self.stamp, id=hold["id"])
        due = (self.today + timedelta(days=14)).isoformat()
        lid = self.t.add("loan",copy_id=cid,reader_id=rid,issued_by=self.actor,issued_at=self.stamp,due_on=due)
        self.target = "loan:" + str(lid)
        return dict(id=lid, due_on=due)

    def cancel(self, hid):
        self.target = f"hold:{hid}"
        row = self.t.one("""SELECT h.copy_id,r.account_id FROM hold h JOIN reader r ON h.reader_id=r.id
                            WHERE h.id=:id AND h.closed_at IS NULL""",id=hid)
        require(row and (self.user["role"] == STAFF or row["account_id"] == self.actor),
                "Бронь не найдена.",404)
        self.lock_copy(row["copy_id"])
        res = self.t.one("""UPDATE hold SET closed_at=:s,reason='cancelled'
                    WHERE id=:id AND closed_at IS NULL RETURNING id""",id=hid,s=self.stamp)
        require(res, "Бронь уже закрыта.")
        return res

    def give_back(self, lid):
        self.target = f"loan:{lid}"
        link = self.t.one("SELECT copy_id FROM loan WHERE id=:id",id=lid)
        require(link, "Выдача не найдена.",404)
        self.lock_copy(link["copy_id"])
        res = self.t.one("""UPDATE loan SET returned_at=:s,returned_by=:a
            WHERE id=:id AND returned_at IS NULL RETURNING id,returned_at""",s=self.stamp,a=self.actor,id=lid)
        require(res, "Возврат уже оформлен.")
        return res

    def records(self, q="", mine=False):
        self.expire_holds()
        scope = "r.account_id=:uid" if mine else "lower(r.card_no || ' ' || c.inv_no || ' ' || r.full_name || ' ' || e.title) LIKE lower(:q)"
        who = "" if mine else ",r.full_name,r.card_no"
        params = dict(uid=self.actor) if mine else dict(q="%"+q+"%")
        loans = self.t.all(f"""SELECT l.id,l.due_on,l.issued_at,l.returned_at,e.title,c.inv_no,c.id AS copy_id{who}
            FROM loan l JOIN reader r ON l.reader_id=r.id JOIN copy c ON c.id=l.copy_id
            JOIN edition e ON e.id=c.edition_id WHERE {scope}
            ORDER BY CASE WHEN l.returned_at IS NULL THEN 0 ELSE 1 END,l.id DESC LIMIT 300""", **params)
        holds = self.t.all(f"""SELECT h.id,h.expires_at,e.title,c.inv_no,c.id AS copy_id{who}
            FROM hold h JOIN reader r ON h.reader_id=r.id JOIN copy c ON c.id=h.copy_id
            JOIN edition e ON e.id=c.edition_id WHERE {scope} AND h.closed_at IS NULL AND h.expires_at>:s
            ORDER BY h.expires_at LIMIT 300""", s=self.stamp, **params)
        return dict(holds=holds, loans=loans, today=self.today.isoformat())

    def reports(self, start, end):
        end = end or self.today
        start = start or end.replace(day=1)
        require(start <= end <= self.today, "Проверьте даты отчёта.",422)
        lo, hi = midnight(start), midnight(end + timedelta(days=1))
        totals = self.t.one("""SELECT
            COUNT(CASE WHEN issued_at>=:lo AND issued_at<:hi THEN 1 END) AS issued,
            COUNT(CASE WHEN returned_at>=:lo AND returned_at<:hi THEN 1 END) AS returned,
            COUNT(CASE WHEN issued_at<:hi AND (returned_at IS NULL OR returned_at>=:hi) THEN 1 END) AS active
            FROM loan""", lo=lo, hi=hi)
        late = self.t.all("""SELECT r.card_no,r.full_name,c.inv_no,e.title,l.due_on FROM loan l
            JOIN reader r ON r.id=l.reader_id JOIN copy c ON c.id=l.copy_id
            JOIN edition e ON e.id=c.edition_id WHERE l.issued_at<:hi AND l.due_on<:day
            AND (l.returned_at IS NULL OR l.returned_at>=:hi) ORDER BY l.due_on,l.id""",
            hi=hi, day=end.isoformat())
        for item in late:
            item["days"] = (end - date.fromisoformat(item["due_on"])).days
        return dict(start=start.isoformat(),end=end.isoformat(),late=late,**totals)
