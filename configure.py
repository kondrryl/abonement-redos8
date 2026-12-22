"""Создать локальный инвентарь web + db. Не заменяет существующие настройки."""
from pathlib import Path
from ipaddress import IPv4Address, IPv4Network
import argparse,os,re
os.umask(0o077)
p=argparse.ArgumentParser()
p.add_argument("db",type=IPv4Address)
p.add_argument("--web",type=IPv4Address,default="10.251.85.170")
p.add_argument("--staff",default=os.getenv("SSH_CONNECTION","").split(" ")[0])
p.add_argument("--zone",default="public")
a=p.parse_args()
if not a.staff: p.error("Передайте --staff IP_ПК/32")
staff=IPv4Network(a.staff)
if a.web==a.db or not staff.prefixlen or not re.fullmatch("[a-zA-Z0-9_-]+",a.zone): p.error("Проверьте адреса и зону")
base=Path(__file__).resolve().parent/"deploy"
s=(base/"inventory.example.ini").read_text("utf8")
for k,v in [("192.168.56.11",a.web),("192.168.56.12",a.db),("192.168.56.0/24",staff),("firewall_zone=public","firewall_zone="+a.zone)]:
    s=s.replace(k,str(v))
f=base/"inventory.ini"
if f.exists() and f.read_text("utf8")!=s:p.error("Инвентарь уже существует. Проверьте его вручную.")
if not f.exists(): f.write_text(s,"utf8")
print(s)
