"""Временный транспорт для ui-flow.cjs. Только stdin/stdout и случайная учебная база."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import httpx
from library.api import create_app
from library.demo import local


async def run():
    with tempfile.TemporaryDirectory() as work:
        cfg=local(work)
        app=create_app(cfg)
        creds=json.loads((Path(work)/"demo-credentials.json").read_text("utf8"))
        print(json.dumps(creds),flush=True)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                base_url=cfg.public,headers={"origin":cfg.public}) as client:
            for line in sys.stdin:
                req=json.loads(line)
                response=await client.request(req["method"],req["path"],headers=req["headers"],
                                               content=req.get("body","").encode())
                print(json.dumps([response.status_code,response.json()]),flush=True)


if __name__=="__main__":
    asyncio.run(run())
