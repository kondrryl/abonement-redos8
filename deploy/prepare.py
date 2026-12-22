"""Подготовка закрытого каталога на управляющем узле. Повторный запуск сохраняет ключи."""
import argparse
import configparser
from datetime import datetime, timedelta, timezone
from ipaddress import IPv4Address, IPv4Network
import json
import os
from pathlib import Path
import re
import secrets
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization as ser
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID as Usage, NameOID

BASE = Path(__file__).resolve().parent
PEM = ser.Encoding.PEM


def read_config(path):
    ini = configparser.ConfigParser(allow_no_value=True,interpolation=None)
    with path.open(encoding="utf-8-sig") as src:
        ini.read_file(src)
    web, = ini["web"].keys()
    db, = ini["db"].keys()
    cfg = dict(ini["all:vars"])
    IPv4Address(db)
    IPv4Address(web)
    network = IPv4Network(cfg["staff_cidr"])
    if web == db or network.prefixlen == 0:
        raise ValueError("Разделите узлы и задайте выделенную сеть сотрудников")
    names = [cfg["public_dns"],cfg["staff_dns"]]
    if names[0] == names[1] or any(len(n)>63 or not re.fullmatch(
            r"(?:[a-z0-9][a-z0-9-]*\.)+[a-z]{2,}", n) for n in names):
        raise ValueError("Укажите два разных DNS-имени строчными буквами")
    if not re.fullmatch(r"[a-zA-Z0-9_-]+",cfg["firewall_zone"]):
        raise ValueError("Недопустимая зона")
    if cfg["sample_data"] not in ("true","false"):
        raise ValueError("sample_data=true или false")
    return dict(web=web,db=db,public=names[0],staff=names[1],sample=cfg["sample_data"]=="true")


def write(path,content):
    with path.open("xb") as file:
        file.write(content)
    path.chmod(0o600)


def sign(cn,issuer=None,names=(),client=False):
    key = rsa.generate_private_key(public_exponent=65537,key_size=3072)
    now = datetime.now(timezone.utc)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,cn)])
    is_ca = issuer is None
    builder = (x509.CertificateBuilder().subject_name(subject)
        .issuer_name(subject if is_ca else issuer[0].subject)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now-timedelta(minutes=10)).not_valid_after(now+timedelta(days=1825 if is_ca else 365))
        .add_extension(x509.BasicConstraints(ca=is_ca,path_length=0 if is_ca else None),critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),critical=False)
        .add_extension(x509.KeyUsage(digital_signature=True,content_commitment=False,
            key_encipherment=not is_ca,data_encipherment=False,key_agreement=False,
            key_cert_sign=is_ca,crl_sign=is_ca,encipher_only=None,decipher_only=None),critical=True))
    if not is_ca:
        builder = (builder.add_extension(x509.ExtendedKeyUsage(
            [Usage.CLIENT_AUTH if client else Usage.SERVER_AUTH]),critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer[1].public_key()),critical=False))
        if names:
            builder=builder.add_extension(x509.SubjectAlternativeName(names),critical=False)
    return builder.sign(key if is_ca else issuer[1],hashes.SHA256()),key


def export_pair(dest,tag,pair):
    cert,key=pair
    write(dest/(tag+".crt"),cert.public_bytes(PEM))
    write(dest/(tag+".key"),key.private_bytes(PEM,ser.PrivateFormat.PKCS8,ser.NoEncryption()))


def issue(dest,login,ca):
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,49}",login):
        raise ValueError("Нужен логин в нижнем регистре")
    cert,key=sign(login,issuer=ca,client=True)
    password=secrets.token_urlsafe(24)
    content=pkcs12.serialize_key_and_certificates(login.encode(),key,cert,[ca[0]],
                                                 ser.BestAvailableEncryption(password.encode()))
    write(dest/(login+".p12"),content)
    write(dest/(login+".password"),password.encode()+b"\n")


def prepare(ini,dest,extra=None):
    info=read_config(ini)
    if dest.exists():
        manifest=json.loads((dest/"hosts.json").read_text(encoding="utf-8"))
        if info!=manifest:
            raise ValueError("Имена узлов, адреса или режим данных изменились. Сохраните исходные ключи и проверьте параметры стенда.")
        for name in ("ca.crt","ca.key","db.crt","db.key","web.crt","web.key","secrets.json","users.json","portable.password"):
            if not (dest/name).is_file():
                raise FileNotFoundError(name)
        if extra:
            ca=(x509.load_pem_x509_certificate((dest/"ca.crt").read_bytes()),
                ser.load_pem_private_key((dest/"ca.key").read_bytes(),password=None))
            issue(dest,extra,ca)
        return
    if extra:
        raise ValueError("Сначала выполните init")
    dest.mkdir(mode=0o700)
    ca=sign("Abonement Lab Root")
    export_pair(dest,"ca",ca)
    export_pair(dest,"web",sign(info["public"],ca,[x509.DNSName(info["public"]),x509.DNSName(info["staff"])]))
    export_pair(dest,"db",sign("database",ca,[x509.IPAddress(IPv4Address(info["db"]))]))
    issue(dest,"admin",ca)
    keys={k:secrets.token_hex(32) for k in ("dbpass","gateway","secret","archive_pass","portable_pass")}
    users=["admin","staff"]+(["staff2","reader","reader2","reader3"] if info["sample"] else [])
    credentials={u:secrets.token_urlsafe(24) for u in users}
    write(dest/"portable.password",keys["portable_pass"].encode()+b"\n")
    for name,obj in [("secrets",keys),("users",credentials),("hosts",info)]:
        write(dest/(name+".json"),json.dumps(obj,indent=2).encode())


if __name__=="__main__":
    os.umask(0o077)
    cli=argparse.ArgumentParser()
    cli.add_argument("--client",help="Выпустить отдельный PKCS#12 для нового администратора")
    args=cli.parse_args()
    prepare(BASE/"inventory.ini",BASE/"private",args.client)
    print("Ключи и пароли подготовлены в deploy/private. Храните их отдельно от проекта.")
