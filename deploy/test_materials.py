"""Локальная проверка создания сертификатов и ключей без подключения к ВМ."""
from ipaddress import IPv4Address
import unittest
import json
from pathlib import Path
import tempfile
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID
from deploy.prepare import BASE, prepare, read_config


class Certificates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.folder=Path(cls.tmp.name)/"private"
        cls.ini=BASE/"inventory.example.ini"
        cls.cfg=read_config(cls.ini)
        prepare(cls.ini,cls.folder)
        cls.ca=cls.cert("ca")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def cert(cls,tag):
        return x509.load_pem_x509_certificate((cls.folder/(tag+".crt")).read_bytes())

    def test_servers(self):
        for tag,names in (("web",[x509.DNSName(self.cfg[k]) for k in ("public","staff")]),
                           ("db",[x509.IPAddress(IPv4Address(self.cfg["db"]))])):
            cert=self.cert(tag)
            cert.verify_directly_issued_by(self.ca)
            self.assertEqual(list(cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value),names)
            self.assertIn(ExtendedKeyUsageOID.SERVER_AUTH,cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value)
            key=serialization.load_pem_private_key((self.folder/(tag+".key")).read_bytes(),password=None)
            self.assertEqual(key.public_key(),cert.public_key())

    def test_client(self):
        for login in ("admin","second.admin"):
            if login!="admin":
                prepare(self.ini,self.folder,login)
            p=(self.folder/(login+".password")).read_bytes().strip()
            key,cert,chain=pkcs12.load_key_and_certificates((self.folder/(login+".p12")).read_bytes(),p)
            self.assertEqual(key.public_key(),cert.public_key())
            self.assertEqual(chain,[self.ca])
            cert.verify_directly_issued_by(self.ca)
            self.assertIn(ExtendedKeyUsageOID.CLIENT_AUTH,cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value)
            self.assertEqual(cert.subject.rfc4514_string(),"CN="+login)

    def test_rerun(self):
        before={p:p.read_bytes() for p in self.folder.iterdir()}
        prepare(self.ini,self.folder)
        self.assertEqual(before,{p:p.read_bytes() for p in self.folder.iterdir()})
        with self.assertRaises(FileExistsError):
            prepare(self.ini,self.folder,"admin")
        with self.assertRaises(ValueError):
            prepare(self.ini,self.folder,"../forbidden")
        keys=json.loads((self.folder/"secrets.json").read_text())
        self.assertEqual(len(set(keys.values())),5)
        self.assertEqual((self.folder/"portable.password").read_text().strip(),keys["portable_pass"])

    def test_inventory(self):
        text=self.ini.read_text("utf8")
        for a,b in (("192.168.56.11","192.168.56.12"),("staff.library.test","library.test"),
                    ("192.168.56.0/24","0.0.0.0/0"),("public_dns=library.test","public_dns=a.b;")):
            new=Path(self.tmp.name)/"wrong.ini"
            new.write_text(text.replace(a,b),"utf8")
            with self.assertRaises(ValueError):
                read_config(new)
        new.write_text(text.replace("192.168.56.11","192.168.56.20"),"utf8")
        with self.assertRaises(ValueError):
            prepare(new,self.folder)


if __name__=="__main__":
    unittest.main()
