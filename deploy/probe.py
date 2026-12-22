"""Проверка двух HTTPS-адресов стенда с управляющей машины внутри подсети сотрудников."""
import argparse
import getpass
import http.client
import json
from pathlib import Path
import socket
import ssl
import tempfile
from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.serialization import pkcs12
from prepare import BASE, read_config

PRIVATE = BASE/"private"


class Connection(http.client.HTTPSConnection):
    def __init__(self, cfg, zone, ctx):
        self.ip=cfg["web"]
        super().__init__(cfg[zone],timeout=8,context=ctx)

    def connect(self):
        raw=socket.create_connection((self.ip,self.port),timeout=self.timeout)
        self.sock=self._context.wrap_socket(raw,server_hostname=self.host)

    def call(self,path,method="GET",body=None,headers=None):
        h={"Origin":"https://"+self.host,"Content-Type":"application/json",**(headers or {})}
        self.request(method,path,body=json.dumps(body).encode() if body else None,headers=h)
        reply=self.getresponse()
        return reply.status,reply.headers,reply.read()


def context(client=False):
    ctx=ssl.create_default_context(cafile=str(PRIVATE/"ca.crt"))
    if client:
        key,cert,_=pkcs12.load_key_and_certificates((PRIVATE/"admin.p12").read_bytes(),
                                       (PRIVATE/"admin.password").read_bytes().strip())
        with tempfile.TemporaryDirectory() as work:
            path=Path(work)/"client.pem"
            path.write_bytes(cert.public_bytes(ser.Encoding.PEM)+key.private_bytes(
                ser.Encoding.PEM,ser.PrivateFormat.PKCS8,ser.NoEncryption()))
            ctx.load_cert_chain(str(path))
    return ctx


def require(ok,desc):
    if not ok:
        raise SystemExit("Проверка не пройдена. "+desc)
    print("OK",desc)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--limits",action="store_true",help="Короткая серия из 40 чтений главной страницы")
    parser.add_argument("--prompt",action="store_true",help="Ввести действующий пароль admin вручную")
    args=parser.parse_args()
    cfg=read_config(BASE/"inventory.ini")
    pwd=getpass.getpass("Пароль admin: ") if args.prompt else json.loads((PRIVATE/"users.json").read_text())["admin"]
    login={"login":"admin","password":pwd}
    public=Connection(cfg,"public",context())
    staff=Connection(cfg,"staff",context())
    admin=Connection(cfg,"staff",context(True))
    for conn in (public,staff):
        code,_,body=conn.call("/health")
        require(code==200 and json.loads(body)=={"status":"ok","demo":False},conn.host+" HTTPS и БД")
    status=staff.call("/sessions","POST",login)[0]
    require(status==403,"Вход администратора без сертификата закрыт")
    status,headers,body=admin.call("/sessions","POST",login)
    require(status==200 and json.loads(body)["role"]=="admin","Вход с персональным сертификатом")
    token=json.loads(body)["csrf"]
    cookie=headers["Set-Cookie"]
    require(all(x in cookie.lower() for x in ("httponly","secure","samesite=strict")),"Флаги cookie")
    h={"Cookie":cookie.split(";")[0],"X-CSRF-Token":token}
    require(admin.call("/me",headers=h)[0]==200,"Подтверждённый сеанс")
    require(staff.call("/me",headers=h)[0]==403,"Для продолжения сеанса также нужен сертификат")
    require(admin.call("/sessions/current","DELETE",headers=h)[0]==200,"Завершение сеанса")
    if args.limits:
        results=[public.call("/")[0] for _ in range(40)]
        print("HTTP 200 =",results.count(200),"HTTP 429 =",results.count(429))
        require(staff.call("/health")[0]==200,"Служебная точка остаётся доступной")
        require(429 in results,"Достигнут предел частоты. Если нет, зафиксируйте фактическую скорость сети.")
    for conn in (public,staff,admin):
        conn.close()


if __name__=="__main__":
    main()
