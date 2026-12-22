"""Статическая проверка на Windows и Linux. Дополнительно нужны PyYAML и Jinja2."""
from pathlib import Path
import configparser
import tomllib
import ast
import xml.etree.ElementTree as ET
import yaml
import jinja2

BASE = Path(__file__).resolve().parents[1]
DEPLOY = BASE/"deploy"
ini=configparser.ConfigParser(allow_no_value=True,interpolation=None)
ini.read(DEPLOY/"inventory.example.ini",encoding="utf-8")
env_bool = lambda x: str(x).lower() in ("true", "1", "yes")
params=dict(ini["all:vars"])
params.update(web_ip=next(iter(ini["web"])), db_ip=next(iter(ini["db"])),
              keys={k:"a"*64 for k in ("dbpass","gateway","secret","archive_pass","portable_pass")},
              pg_data="/var/lib/pgsql/data",app_dir="/opt/abonement")
env=jinja2.Environment(undefined=jinja2.StrictUndefined,trim_blocks=True,keep_trailing_newline=True)


env.filters["bool"]=env_bool
class UniqueLoader(yaml.SafeLoader):
    def construct_mapping(self,node,deep=False):
        result=super().construct_mapping(node,deep)
        if len(node.value)!=len(result):
            raise ValueError(f"Повторный ключ возле {node.start_mark}")
        return result


def walk(obj):
    if isinstance(obj,dict):
        for k,v in obj.items():
            if k=="ansible.builtin.import_tasks":
                assert (DEPLOY/v).exists() or (DEPLOY/"tasks"/v).exists(),v
            if k=="src" and isinstance(v,str) and v.endswith(".j2"):
                assert (DEPLOY/"templates"/v).exists(),v
            walk(v)
    elif isinstance(obj,list):
        for v in obj:
            walk(v)
    elif isinstance(obj,str):
        env.parse(obj)


code=[p for folder in ("library","tests","deploy","scripts") for p in (BASE/folder).rglob("*.py")
      if "private" not in p.parts]
for p in code:
    ast.parse(p.read_text("utf8"),filename=str(p),feature_version=(3,11))
tomllib.loads((BASE/"pyproject.toml").read_text("utf8"))
for p in (BASE/"library/static").glob("*.svg"):
    ET.parse(p)
for p in [BASE/"scripts/local.sh",BASE/"deploy.sh"]:
    assert p.read_bytes().startswith(b"#!/usr/bin/env bash\n") and b"\r" not in p.read_bytes()
files=list(DEPLOY.rglob("*.yml"))
for f in files:
    obj=yaml.load(f.read_text("utf8"),Loader=UniqueLoader)
    walk(obj)
    assert obj and (isinstance(obj,list) or f.parent.name=="group_vars")
templates=list((DEPLOY/"templates").glob("*.j2"))
for f in templates:
    for item in ("queue","nightly"):
        t=env.from_string(f.read_text("utf8")).render(item=item,**params)
        assert "{{" not in t and "{%" not in t
        if f.name=="nginx.conf.j2":
            assert t.count("server {")==3 and t.count("X-Gateway-Key")==2
            assert 'X-Cert-Verify "";' in t and 'X-Cert-Verify $ssl_client_verify;' in t
            assert t.count("{")==t.count("}")
        if f.name=="app.env.j2":
            assert "sslmode=verify-full" in t and "AB_STAFF=https://staff.library.test" in t
        if f.name=="backup.timer.j2":
            assert ("OnCalendar" in t)==(item=="nightly")
print(f"OK: Python {len(code)}, YAML {len(files)}, Jinja {len(templates)}, SVG, TOML, LF")
