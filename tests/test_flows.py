"""Воспроизводимые HTTP-проверки. Синтетические данные и отдельная БД на каждый тест."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
import asyncio
import json
import os
import tempfile
import threading
import unittest
import httpx
from library.api import create_app
from library.core import Settings, Service, iso, secret
from library.demo import seed
from library.store import Database, Conflict

ORIGIN = "http://127.0.0.1:8000"
T0 = datetime(2026,11,10,7,tzinfo=timezone.utc)
PG = os.getenv("AB_TEST_DSN","")


class Client:
    def __init__(self, app, origin=ORIGIN, headers=None):
        self.app, self.origin = app,origin
        self.cookies = httpx.Cookies()
        self.headers = {"origin":origin, **(headers or {})}

    def call(self, method, path, body=None, expect=200, headers=None):
        async def send():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                   base_url=self.origin,cookies=self.cookies,headers=self.headers) as client:
                r=await client.request(method,path,json=body,headers=headers)
                self.cookies=client.cookies
                return r
        r=asyncio.run(send())
        if r.status_code!=expect:
            raise AssertionError(f"{method} {path}: {r.status_code} вместо {expect} ({r.text[:150] if r.is_error else 'успех'})")
        assert "no-store" in r.headers["cache-control"]
        if path=="/" or path.startswith("/static/"):
            return r.text
        data=r.json()
        if path=="/sessions" and r.is_success:
            self.headers["x-csrf-token"]=data["csrf"]
        return data

    def get(self,path,**kw):
        return self.call("GET",path,**kw)

    def post(self,path,body=None,**kw):
        return self.call("POST",path,body,**kw)


class Flow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir=tempfile.TemporaryDirectory()
        cls.base=Path(cls.dir.name)
        cls.creds={n:secret() for n in ("reader","reader2","reader3","staff","staff2","admin")}
        cls.factor=secret()
        if PG:
            from library.pg import TestSchema
            cls.fixture=TestSchema(PG)
        else:
            cls.fixture=Database(cls.base/"source.sqlite3")
        cls.fixture.init()
        if not PG:
            seed(cls.fixture,T0,cls.creds)
        cls.cfg=Settings(cls.fixture,secret(),demo_factor=cls.factor)
        cls.app=create_app(cls.cfg)

    @classmethod
    def tearDownClass(cls):
        if PG:
            cls.fixture.close()
        cls.dir.cleanup()

    def setUp(self):
        self.now=T0
        if PG:
            self.db=self.fixture
            self.db.reset()
            seed(self.db,T0,self.creds)
        else:
            self.db=Database(self.base/(self._testMethodName+".sqlite3"))
            self.fixture.snapshot(self.db.path)
        self.cfg.db=self.db
        self.cfg.clock=lambda:self.now

    def user(self,name="staff"):
        client=Client(self.app)
        client.post("/sessions",{"login":name,"password":self.creds[name],"factor":self.factor})
        return client

    def row(self,sql):
        with self.db.transaction() as t:
            return t.one(sql)

    def test_T01_catalog_privacy(self):
        c=self.user("reader")
        rows=c.get("/catalog?q=И-01")["items"]
        self.assertEqual([x["status"] for x in rows],["free","hold","loan"])
        self.assertNotIn("reader_id",rows[1])
        self.assertNotIn("Ч-02",json.dumps(rows,ensure_ascii=False))
        self.assertEqual(len(c.get("/catalog?q=мастер")["items"]),2)

    def test_T02_unique(self):
        c=self.user()
        c.post("/copies",dict(title="Повтор",authors="Автор",shelf="А",inv_no="00125"),expect=409)
        self.assertEqual(len(c.get("/catalog?q=И-01")["items"]),3)
        self.assertFalse(self.row("SELECT id FROM edition WHERE title='Повтор'"))

    def test_T03_issue(self):
        c=self.user()
        data=c.post("/loans",dict(copy_id=1,card_no="Ч-01"))
        self.assertEqual(data["due_on"],"2026-11-24")
        self.assertEqual(len(c.get("/loans?q=00125")["loans"]),1)

    def test_T04_foreign_hold(self):
        self.user().post("/loans",dict(copy_id=2,card_no="Ч-01"),expect=409)
        self.assertEqual(len(self.user("reader2").get("/me/loans")["holds"]),1)

    def test_T05_own_hold(self):
        self.user().post("/loans",dict(copy_id=2,card_no="Ч-02"))
        data=self.user("reader2").get("/me/loans")
        self.assertEqual((len(data["holds"]),len(data["loans"])),(0,1))

    def test_T06_return_twice(self):
        c=self.user()
        c.post("/loans/1/return")
        self.now+=timedelta(minutes=4)
        c.post("/loans/1/return",expect=409)
        self.assertEqual(self.row("SELECT returned_at FROM loan WHERE id=1")["returned_at"], iso(T0))

    def test_T07_expired_card(self):
        self.user().post("/loans",dict(copy_id=1,card_no="Ч-03"),expect=409)

    def test_T08_race(self):
        clients=[self.user(),self.user("staff2")]
        barrier=threading.Barrier(2)
        def job(i):
            barrier.wait(timeout=10)
            try:
                clients[i].post("/loans",dict(copy_id=1,card_no=f"Ч-0{i+1}"))
                return 200
            except AssertionError as e:
                if ": 409 " not in str(e):
                    raise
                return 409
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(job,[0,1])),[200,409])
        self.assertEqual(self.row("SELECT COUNT(*) AS n FROM loan WHERE copy_id=1 AND returned_at IS NULL")["n"],1)
        self.assertEqual(self.row("SELECT COUNT(*) AS n FROM audit_event WHERE action='loan.issue'")["n"],2)

    def test_T09_retire_issued(self):
        self.user().post("/copies/3/retire",dict(act_no="А-42"),expect=409)
        self.assertIsNone(self.row("SELECT retired FROM copy WHERE id=3")["retired"])

    def test_T10_debts(self):
        late=self.user().get("/reports?end=2026-11-10")["late"]
        self.assertEqual([(x["card_no"],x["inv_no"],x["days"]) for x in late],[("Ч-01","00127",1)])

    def test_T11_expiry(self):
        self.now=T0+timedelta(hours=23)
        c=self.user("reader")
        self.assertEqual(c.get("/catalog?q=00126")["items"][0]["status"],"free")
        closed=self.row("SELECT closed_at,expires_at,reason FROM hold WHERE id=1")
        self.assertEqual((closed["closed_at"],closed["reason"]),(closed["expires_at"],"expired"))
        c.post("/holds",dict(copy_id=2))

    def test_T12_cancel_foreign(self):
        c=self.user("reader")
        one=c.call("DELETE","/holds/1",expect=404)
        two=c.call("DELETE","/holds/3333",expect=404)
        self.assertEqual(one["detail"],two["detail"])
        self.assertIsNone(self.row("SELECT closed_at FROM hold WHERE id=1")["closed_at"])

    def test_T13_reader_issue(self):
        c=self.user("reader")
        c.post("/loans",dict(copy_id=1,card_no="Ч-01"),expect=403)
        self.assertEqual(self.row("SELECT outcome FROM audit_event WHERE action='loan.issue'")["outcome"],"403")

    def test_T14_revoke(self):
        c=self.user("reader")
        d=self.user("reader")
        uid=c.get("/me")["id"]
        self.user("admin").call("PATCH",f"/accounts/{uid}",dict(enabled=False,ticket="З-20"))
        for who in (c,d):
            who.get("/me",expect=401)

    def test_T15_csrf(self):
        c=self.user("reader")
        c.headers.pop("x-csrf-token")
        c.post("/holds",dict(copy_id=1),expect=403)
        c.post("/holds",dict(copy_id=1),headers={"origin":"https://outside.invalid"},expect=403)
        self.assertIsNone(self.row("SELECT id FROM hold WHERE copy_id=1"))

    def test_T16_log_minimization(self):
        c=self.user("reader")
        c.get("/catalog?q=PRIVATE_QUERY")
        events=self.user("admin").get("/audit")
        dump=json.dumps(events,ensure_ascii=False)
        for val in (self.creds["reader"],c.cookies.get("abonement"),c.headers["x-csrf-token"],
                    "PRIVATE_QUERY","Мария Лебедева"):
            self.assertNotIn(val,dump)

    @unittest.skipIf(PG,"PG: используется отдельный сценарий проверки восстановления")
    def test_T17_sqlite_snapshot(self):
        c=self.user("admin")
        c.post("/backups")
        c.post("/backups",expect=429)
        self.assertEqual(c.get("/backups")[0]["action"],"backup.done")
        saved=Database(next((self.base/"backups").glob("*.sqlite3")))
        with saved.transaction() as t:
            self.assertIsNone(t.one("SELECT id FROM web_session"))
            for table in ("copy","loan","hold"):
                self.assertEqual(t.all(f"SELECT id FROM {table} ORDER BY id"),
                                 self._all(f"SELECT id FROM {table} ORDER BY id"))

    def _all(self,sql):
        with self.db.transaction() as tx:
            return tx.all(sql)

    def test_T18_permissions(self):
        self.user("admin").get("/catalog",expect=403)
        self.user().get("/audit",expect=403)
        self.user("reader").get("/reports",expect=403)
        if not PG:
            with self.assertRaises(Conflict):
                with self.db.transaction() as t:
                    t.execute("UPDATE audit_event SET action='forbidden'")

    def test_T19_rollback(self):
        c=self.user()
        real=Service.audit
        def fail(s,action,result="ok"):
            if action=="loan.issue" and result=="ok":
                raise RuntimeError("искусственный отказ сохранения")
            return real(s,action,result)
        with patch.object(Service,"audit",fail), self.assertLogs("abonement",level="ERROR") as errors:
            c.post("/loans",dict(copy_id=2,card_no="Ч-02"),expect=503)
        self.assertIn("operation.failure loan.issue",errors.output[0])
        self.assertIsNone(self.row("SELECT closed_at FROM hold WHERE id=1")["closed_at"])
        self.assertIsNone(self.row("SELECT id FROM loan WHERE copy_id=2"))
        self.assertEqual(self.row("SELECT outcome FROM audit_event WHERE action='loan.issue'")["outcome"],"503")

    def test_T20_app_rate_window(self):
        c=Client(self.app)
        for _ in range(5):
            c.post("/sessions",dict(login="reader",password="incorrect"),expect=401)
        c.post("/sessions",dict(login="reader",password=self.creds["reader"]),expect=429)
        self.user("staff")
        self.now+=timedelta(minutes=11)
        self.user("reader")

    def test_T21_admin_factor(self):
        data={"login":"admin","password":self.creds["admin"]}
        Client(self.app).post("/sessions",data,expect=403)
        cfg=Settings(self.db,secret(),public="https://library.test",staff="https://staff.library.test",
                     gateway=secret(),clock=lambda:self.now)
        app=create_app(cfg)
        Client(app,cfg.staff).post("/sessions",data,expect=403)
        headers={"x-gateway-key":cfg.gateway}
        c=Client(app,cfg.staff,headers)
        c.post("/sessions",data,expect=403)
        c.headers.update({"x-cert-verify":"SUCCESS","x-cert-subject":"CN=admin"})
        c.post("/sessions",data)
        c.get("/accounts")
        c.headers.pop("x-cert-subject")
        c.get("/accounts",expect=403)
        Client(app,cfg.public,c.headers | {"origin":cfg.public,"x-cert-subject":"CN=admin"}).post("/sessions",data,expect=403)

    def test_full_lifecycle(self):
        c=self.user()
        created=c.post("/readers",dict(full_name="Тест",login="user1",card_no="005",valid_to="2027-01-02"))
        person=Client(self.app)
        person.post("/sessions",dict(login="user1",password=created["temporary"]))
        person.get("/catalog",expect=403)
        new=secret()
        person.post("/password",dict(current=created["temporary"],new=new))
        person.get("/me",expect=401)
        person.post("/sessions",dict(login="user1",password=new))
        book=c.post("/copies",dict(title="Учебник",authors="Автор",inv_no="000",shelf="А-01"))
        person.post("/holds",dict(copy_id=book["id"]))
        lid=c.post("/loans",dict(copy_id=book["id"],card_no="005"))["id"]
        c.post(f"/loans/{lid}/return")
        c.post(f"/copies/{book['id']}/retire",dict(act_no="А-12"))
        self.assertEqual(person.get("/catalog?q=Учебник")["items"],[])
        person.call("DELETE","/sessions/current")
        person.get("/me",expect=401)

    def test_admin_lifecycle(self):
        a=self.user("admin")
        out=a.post("/accounts",dict(login="helper",ticket="A-11"))
        a.call("PATCH",f"/accounts/{out['id']}",dict(ticket="A-12",role="admin",reset=True))
        a.call("PATCH","/accounts/1",dict(ticket="A-13",enabled=False),expect=403)
        a.get("/audit?q=account.change")

    def test_assets_and_validation(self):
        c=self.user()
        self.assertIn("Абонемент",c.get("/"))
        self.assertIn("catalog",c.get("/static/app.js"))
        c.post("/copies",dict(inv_no=" ",shelf="А"),expect=422)
        c.post("/holds",dict(copy_id=-1),expect=422)
        c.get("/reports?start=2026-12-10",expect=422)
        c.get("/readers?q=мария")
        c.call("PATCH","/readers/3",dict(valid_to="2027-05-01"))
        c.call("PATCH","/editions/1",dict(title="Пособие",authors="Автор",year=2020))
        c.post("/holds",dict(copy_id=1,card_no="Ч-03"))
        c.call("DELETE","/holds/2")
 
    def test_session_timeout_and_exit(self):
        c=self.user("reader")
        self.now+=timedelta(hours=8)
        c.get("/me",expect=401)
        c.post("/holds",{"copy_id":1},expect=401)
        d=self.user("staff")
        old=httpx.Cookies(d.cookies)
        d.call("DELETE","/sessions/current")
        d.cookies=old
        d.get("/catalog",expect=401)

    def test_account_rights_and_reset(self):
        a=self.user("admin")
        reader=self.user("reader")
        rid=reader.get("/me")["id"]
        a.call("PATCH",f"/accounts/{rid}",dict(role="admin",ticket="A-51"),expect=409)
        before=self.user("staff")
        uid=before.get("/me")["id"]
        out=a.call("PATCH",f"/accounts/{uid}",dict(ticket="A-52",reset=True))
        before.get("/me",expect=401)
        other=Client(self.app)
        other.post("/sessions",dict(login="staff",password=self.creds["staff"]),expect=401)
        other.post("/sessions",dict(login="staff",password=out["temporary"]))
        other.get("/catalog",expect=403)
        other.post("/password",{"current":out["temporary"],"new":"aaaaaaaaaaaaaaaa"},expect=422)
        self.assertNotIn(out["temporary"],json.dumps(a.get("/audit")))

    def test_parallel_reservations(self):
        clients=[self.user("reader"),self.user("reader2")]
        barrier=threading.Barrier(2)
        def reserve(client):
            barrier.wait(timeout=10)
            try:
                client.post("/holds",{"copy_id":1})
                return 200
            except AssertionError as exc:
                if ": 409 " not in str(exc):
                    raise
                return 409
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(reserve,clients)),[200,409])
        self.assertEqual(self.row("SELECT count(*) AS n FROM hold WHERE copy_id=1 AND closed_at IS NULL")["n"],1)

    def test_history_at_midnight(self):
        self.now=datetime(2026,11,10,20,59,59,tzinfo=timezone.utc)
        c=self.user()
        record=c.post("/loans",dict(card_no="Ч-01",copy_id=1))
        self.now+=timedelta(seconds=1)
        c.post(f"/loans/{record['id']}/return")
        past=c.get("/reports?start=2026-11-10&end=2026-11-10")
        self.assertEqual((past["active"],past["issued"],past["returned"]),(2,1,0))
        today=c.get("/reports?start=2026-11-11&end=2026-11-11")
        self.assertEqual((today["active"],today["issued"],today["returned"]),(1,0,1))

    def test_pagination_and_duplicate_number(self):
        c=self.user()
        with self.db.transaction() as tx:
            for n in range(40):
                tx.add("copy",inv_no="T-"+str(n),edition_id=1,shelf="A",received="2026-10-01")
        result=c.get("/catalog")
        self.assertTrue(result["more"])
        a=result["items"]
        b=c.get("/catalog?page=2")["items"]
        self.assertEqual((len(a),len(b),len({i["id"] for i in a+b})),(48,5,53))
        c.post("/copies",dict(inv_no="00125",shelf="А",edition_id=1),expect=409)
        c.post("/copies/1/retire",dict(act_no="A-50"))
        c.post("/copies",dict(inv_no="00125",shelf="A",edition_id=1),expect=409)
        c.post("/loans",dict(copy_id=1,card_no="Ч-01"),expect=409)
        self.assertEqual(self.user("reader").get("/catalog?q=00125")["items"],[])

    def test_secure_cookie_and_boundaries(self):
        cfg=Settings(self.db,secret(),public="https://library.test",staff="https://staff.library.test",
                     gateway=secret(),clock=lambda:self.now)
        app=create_app(cfg)
        c=Client(app,cfg.public,{"x-gateway-key":cfg.gateway})
        c.post("/sessions",dict(login="reader",password=self.creds["reader"]))
        cookie=list(c.cookies.jar)[0]
        self.assertTrue(cookie.secure)
        self.assertTrue(cookie.has_nonstandard_attr("HttpOnly"))
        self.assertEqual(cookie.name,"__Host-abonement")
        c.get("/me",expect=403,headers={"host":"unlisted.test"})
        c.post("/holds",dict(copy_id=1),expect=415,headers={"content-type":"text/plain"})
        c.post("/holds",dict(copy_id=1,extra="z"*33000),expect=413)
        c.post("/holds",dict(copy_id=1,card_no="Ч-01"),expect=403)
        c.post("/holds",dict(copy_id=1,reader_id=2),expect=422)
        c.get("/audit",expect=403)

    def test_local_reopen_and_initialization(self):
        from library.demo import local
        location=self.base/"bootstrap"
        cfg=local(location)
        account_path=location/"demo-credentials.json"
        creds=json.loads(account_path.read_text(encoding="utf-8"))
        self.assertFalse(seed(cfg.db,T0,self.creds))
        second=local(location)
        self.assertEqual(cfg.key,second.key)
        with second.db.transaction() as tx:
            self.assertEqual(tx.one("SELECT count(*) AS n FROM account")["n"],6)
            self.assertNotEqual(tx.one("SELECT password_hash FROM account WHERE login='staff'")["password_hash"],creds["staff"])
        clean=Database(location/"new.sqlite3")
        clean.init()
        self.assertTrue(seed(clean,T0,creds,demo=False))
        with clean.transaction() as tx:
            self.assertEqual(tx.one("SELECT count(*) AS n FROM account WHERE must_change")["n"],2)
            self.assertIsNone(tx.one("SELECT id FROM reader"))
