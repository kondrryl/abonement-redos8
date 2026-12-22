"""HTTP-интерфейс. Ошибки откатывают операцию до отдельной записи об отказе."""
from datetime import date, timedelta
from types import SimpleNamespace
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4
import logging
import hmac
from fastapi import FastAPI, Request, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from .core import ADMIN, READER, STAFF, Denied, Service, Settings, hash_password, secret, require, iso
from .store import Conflict

ROOT = Path(__file__).parent / "static"
BOTH = (READER, STAFF)
log = logging.getLogger("abonement")
Id = Annotated[int, Field(gt=0, le=9223372036854775807)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{2,49}$")]
Ticket = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[a-zA-Z0-9А-Яа-яЁё._/-]{2,32}$")]
Year = Annotated[int, Field(ge=1, le=9999)]
Search = Annotated[str, Query(max_length=100)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Input):
    login: Name
    password: str = Field(min_length=1,max_length=256)
    factor: str = Field(default="",max_length=128)


class Password(Input):
    current: str = Field(min_length=1,max_length=256)
    new: str = Field(min_length=15,max_length=256)


class Edition(Input):
    title: Text
    authors: Text
    year: Year | None = None
    isbn: Short | None = None


class Copy(Input):
    edition_id: Id | None = None
    title: Text | None = None
    authors: Text | None = None
    year: Year | None = None
    isbn: Short | None = None
    shelf: Short
    inv_no: Short


class Operation(Input):
    copy_id: Id
    card_no: Short | None = None


class Retire(Input):
    act_no: Short


class Renew(Input):
    valid_to: date


class Reader(Renew):
    login: Name
    full_name: Text
    card_no: Short


class Staff(Input):
    login: Name
    ticket: Ticket
    role: Literal["librarian","admin"] = STAFF


class Rights(Input):
    role: Literal["librarian","admin"] | None = None
    enabled: bool | None = None
    reset: bool = False
    ticket: Ticket


def create_app(cfg: Settings):
    if cfg.secure and (not cfg.staff.startswith("https://") or
                       not cfg.public.startswith("https://") or cfg.public == cfg.staff or
                       len(cfg.gateway)<32 or len(cfg.key)<32):
        raise RuntimeError("Проверьте параметры веб-узла")
    app = FastAPI(title="Абонемент", docs_url=None, redoc_url=None, openapi_url=None)
    dummy = hash_password(secret())

    def failure(r, status, message):
        return JSONResponse({"detail":message, "request_id":r.state.trace},status_code=status)

    def rejected(r, action, actor, target, status):
        try:
            with cfg.db.transaction() as tx:
                s = Service(tx,cfg,r)
                s.actor, s.target = actor, target
                s.audit(action, str(status))
        except Exception as exc:
            log.error("audit.failure %s %s",r.state.trace,type(exc).__name__)

    @app.middleware("http")
    async def boundary(r: Request, call_next):
        r.state.trace = str(uuid4())
        prefix = "https://" if cfg.secure else "http://"
        r.state.origin = prefix + r.headers.get("host","")
        changed = r.method not in ("GET","HEAD")
        gateway_ok = not cfg.secure or hmac.compare_digest(
            r.headers.get("x-gateway-key","").encode(), cfg.gateway.encode())
        length = r.headers.get("content-length","0")
        if not gateway_ok or r.state.origin not in (cfg.public, cfg.staff):
            response = failure(r,403,"Доступ через этот адрес закрыт.")
        elif not length.isdigit() or len(length)>6 or int(length)>32768:
            response = failure(r,413,"Превышен размер запроса.")
        elif changed and r.headers.get("origin") != r.state.origin:
            response = failure(r,403,"Источник запроса не подтверждён.")
        elif changed and int(length) and r.headers.get("content-type","").split(";")[0]!="application/json":
            response = failure(r,415,"Требуется JSON.")
        else:
            response = await call_next(r)
        response.headers.update({
            "Cache-Control":"no-store", "X-Request-ID":r.state.trace,
            "X-Content-Type-Options":"nosniff", "X-Frame-Options":"DENY",
            "Content-Security-Policy":"default-src 'self'; base-uri 'none'; frame-ancestors 'none'; object-src 'none'; form-action 'self'",
            "Referrer-Policy":"same-origin"
        })
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(r: Request, exc):
        return failure(r,422,"Проверьте поля формы, формат и длину значений.")

    def run(r, action, roles, fn):
        ctx = None
        try:
            with cfg.db.transaction() as t:
                ctx = Service(t,cfg,r)
                if action != "login":
                    ctx.authenticate(roles, action)
                result = fn(ctx)
                if action != "profile":
                    event_id = ctx.audit(action)
                    if action == "backup.request":
                        result["job"] = event_id
                response = JSONResponse(result)
                if action == "login":
                    response.set_cookie(cfg.cookie,ctx.token,max_age=28800,secure=cfg.secure,
                                        httponly=True,samesite="strict",path="/")
                elif action in ("logout","password"):
                    response.delete_cookie(cfg.cookie,path="/",secure=cfg.secure,httponly=True,samesite="strict")
            return response
        except Denied as exc:
            status, message = exc.status, str(exc)
        except Conflict:
            status, message = 409, "Запись уже существует или состояние изменилось. Обновите список."
        except Exception as exc:
            log.error("operation.failure %s %s %s",action,r.state.trace,type(exc).__name__)
            status, message = 503, "Не удалось завершить операцию. Проверьте состояние записи."
        if ctx and (action != "profile" or ctx.actor):
            rejected(r,action,ctx.actor,ctx.target,status)
        return failure(r,status,message)

    @app.get("/")
    def page():
        return FileResponse(ROOT / "index.html")

    app.mount("/static",StaticFiles(directory=ROOT), name="static")

    @app.get("/health")
    def health():
        try:
            with cfg.db.transaction() as t:
                t.one("SELECT id FROM account LIMIT 1")
            return {"status":"ok","demo":not cfg.secure}
        except Exception:
            return JSONResponse({"status":"unavailable"},status_code=503)

    @app.post("/sessions")
    def login(r: Request, data: Login):
        return run(r,"login",(),lambda s:s.login(data,dummy))

    @app.get("/me")
    def profile(r: Request):
        return run(r,"profile",(),lambda s:s.profile())

    @app.delete("/sessions/current")
    def logout(r: Request):
        return run(r,"logout",(),lambda s:s.logout())

    @app.post("/password")
    def password(r: Request, data: Password):
        return run(r,"password",(),lambda s:s.password(data))

    @app.get("/catalog")
    def catalog(r: Request, q: Search="", page: Annotated[int,Query(ge=1,le=50000)]=1):
        return run(r,"catalog",BOTH,lambda s:s.catalog(q,page))

    @app.post("/copies")
    def add_copy(r: Request, data: Copy):
        return run(r,"copy.add",(STAFF,),lambda s:s.add_copy(data))

    @app.patch("/editions/{eid}")
    def edit_edition(r: Request,eid: Id,data: Edition):
        return run(r,"edition.edit",(STAFF,),lambda s:s.edit_edition(eid,data))

    @app.post("/copies/{cid}/retire")
    def retire(r: Request,cid: Id,data: Retire):
        return run(r,"copy.retire",(STAFF,),lambda s:s.circulation(
            SimpleNamespace(copy_id=cid,act_no=data.act_no),"retire"))

    @app.get("/readers")
    def readers(r: Request,q: Search=""):
        return run(r,"readers",(STAFF,),lambda s:s.readers(q))

    @app.post("/readers")
    def issue_card(r: Request,data: Reader):
        return run(r,"reader.add",(STAFF,),lambda s:s.add_reader(data))

    @app.patch("/readers/{rid}")
    def renew(r: Request,rid: Id,data: Renew):
        return run(r,"reader.renew",(STAFF,),lambda s:s.renew(rid,data))

    @app.get("/me/loans")
    def personal(r: Request):
        return run(r,"personal",(READER,),lambda s:s.records(mine=True))

    @app.get("/loans")
    def loans(r: Request,q: Search=""):
        return run(r,"loans",(STAFF,),lambda s:s.records(q))

    @app.post("/loans")
    def checkout(r: Request,data: Operation):
        return run(r,"loan.issue",(STAFF,),lambda s:s.circulation(data,"loan"))

    @app.post("/loans/{lid}/return")
    def give_back(r: Request,lid: Id):
        return run(r,"loan.return",(STAFF,),lambda s:s.give_back(lid))

    @app.post("/holds")
    def reserve(r: Request,data: Operation):
        return run(r,"hold.create",BOTH,lambda s:s.circulation(data,"hold"))

    @app.delete("/holds/{hid}")
    def cancel(r: Request,hid: Id):
        return run(r,"hold.cancel",BOTH,lambda s:s.cancel(hid))

    @app.get("/reports")
    def reports(r: Request,start:date|None=None,end:date|None=None):
        return run(r,"report",(STAFF,),lambda s:s.reports(start,end))

    @app.get("/accounts")
    def accounts(r: Request,q: Search=""):
        return run(r,"accounts",(ADMIN,),lambda s:s.t.all("""SELECT id,login,role,enabled,must_change
            FROM account WHERE lower(login) LIKE lower(:q) ORDER BY id DESC LIMIT 200""",q="%"+q+"%"))

    @app.post("/accounts")
    def add_staff(r: Request,data: Staff):
        def new(s):
            info = s.create_account(data.login,data.role)
            s.target += "/" + data.ticket + ":" + data.role
            return info
        return run(r,"account.add",(ADMIN,),new)

    @app.patch("/accounts/{uid}")
    def change(r: Request, uid: Id, data: Rights):
        return run(r,"account.change",(ADMIN,),lambda s:s.change_account(uid,data))

    @app.get("/audit")
    def audit(r: Request,q: Search=""):
        return run(r,"audit",(ADMIN,),lambda s:s.t.all("""SELECT id,at,actor_id,action,target,outcome,request_id
            FROM audit_event WHERE lower(action || ' ' || target || ' ' || outcome || ' ' ||
            CAST(request_id AS TEXT)) LIKE lower(:q) ORDER BY id DESC LIMIT 200""",q="%"+q+"%"))

    @app.get("/backups")
    def jobs(r: Request):
        return run(r,"backup.list",(ADMIN,),lambda s:s.t.all("""SELECT id,at,action,target,outcome
            FROM audit_event WHERE (action='backup.request' AND outcome='ok') OR action IN ('backup.done','backup.error')
            ORDER BY id DESC LIMIT 30"""))

    @app.post("/backups")
    def backup(r: Request):
        def queue(s):
            require(not s.t.one("""SELECT id FROM audit_event WHERE action='backup.request'
                AND outcome='ok' AND at>:start""",start=iso(s.now-timedelta(minutes=1))),
                "Запрос уже отправлен. Подождите минуту.",429)
            return {}
        response=run(r,"backup.request",(ADMIN,),queue)
        if not cfg.secure and response.status_code == 200:
            from .demo import local_backup
            local_backup(cfg)
        return response

    return app
