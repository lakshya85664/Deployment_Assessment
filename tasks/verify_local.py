"""Run actual ASGI requests and guardrail cases; persist only safe evidence."""
import asyncio
import json
import os
from pathlib import Path
import re
import time

from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableLambda
from src.api import create_app
from src.config import Settings
from src.service import Service,LocalModel,ROOT,Failure

def report(name,results):
    p=ROOT/"reports"/f"{name}.json"
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(results,indent=2),encoding="utf-8")
    print(json.dumps(results,indent=2))

def local():
    s=Service()
    with TestClient(create_app(s)) as client:
        start=time.perf_counter()
        ok=client.post("/v1/ask",json={"question":"Explain deployment"})
        assert ok.status_code==200 and ok.json()["answer"]
        elapsed=(time.perf_counter()-start)*1000
        stream=client.post("/v1/stream",json={"question":"Explain streaming"})
        assert stream.status_code==200 and "event: delta" in stream.text and "event: done" in stream.text and "event: error" not in stream.text
        invalid=client.post("/v1/ask",json={"question":""})
        assert invalid.status_code==422
        report("task1_http",{"invoke":200,"stream":200,"sse_delta_events":stream.text.count("event: delta"),"invalid":422,"invoke_latency_ms":round(elapsed,3),"request_id":ok.json()["request_id"]})
        assert client.get("/healthz").status_code==200
        assert client.get("/readyz").status_code==200
    with TestClient(create_app(Service(Settings(force_unready=True)))) as client:
        h,r=client.get("/healthz"),client.get("/readyz")
        assert (h.status_code,r.status_code)==(200,503)
    report("task3_health",{"healthy_liveness":200,"healthy_readiness":200,"bad_liveness":200,"bad_readiness":503})
    with TestClient(create_app(Service(Settings(requests_per_minute=2,max_body=256)))) as client:
        one=client.post("/v1/ask",json={"question":"test"})
        large=client.post("/v1/ask",content=b"x"*257)
        limited=client.post("/v1/ask",json={"question":"test"})
        assert (one.status_code,large.status_code,limited.status_code)==(200,413,429)
    async def slow(value):
        await asyncio.sleep(2)
        return "note"
    settings=Settings(call_timeout=.02,request_timeout=.1,attempts=1)
    with TestClient(create_app(Service(settings,tool_=RunnableLambda(slow)))) as client:
        late=client.post("/v1/ask",json={"question":"test"})
        assert late.status_code==504
    report("task4_limits",{"allowed":200,"size_cap":413,"per_ip_limit":429,"timeout":504})

async def guards():
    calls=0
    async def flaky(value):
        nonlocal calls
        calls+=1
        if calls==1:raise ConnectionError("synthetic transient")
        return "safe deployment notes"
    cases=[
        ("STEP_LIMIT",Service(Settings(max_hops=1))),
        ("INPUT_BUDGET",Service(Settings(input_tokens=32))),
        ("INVALID_OUTPUT",Service(model=LocalModel(answer=""))),
        ("OUTPUT_BUDGET",Service(Settings(output_tokens=1),model=LocalModel(answer="one two three"))),
    ]
    rows=[]
    for code,s in cases:
        trace=s.trace()
        try:await s.invoke("Explain deployment",trace)
        except Failure as e:assert e.code==code,(e.code,code)
        else:raise AssertionError(code)
        rows.append({"code":code,"request_id":trace.rid})
    s=Service(Settings(backoff=.001),tool_=RunnableLambda(flaky))
    r=await s.invoke("Retry")
    assert calls==2 and r["answer"]
    pattern=re.compile(r"\b"+"sk"+"-"+r"[A-Za-z0-9_-]{20,}")
    files=[p for folder in ("src","tasks","tests","docs") for p in (ROOT/folder).rglob("*") if p.suffix in {".py",".md",".html",".txt"}]
    files+=[ROOT/"README.md",ROOT/".env.example",ROOT/"Dockerfile"]
    assert not any(pattern.search(p.read_text(encoding="utf-8")) for p in files)
    report("guardrails",{"rejected":rows,"retry_calls":calls,"retry_request_id":r["request_id"],"secret_pattern_matches":0,"files_scanned":len(files)})

async def live():
    from dotenv import load_dotenv
    load_dotenv(ROOT/".env")
    s=Service(Settings(mode="live"))
    r=await s.invoke("What is a readiness probe?")
    assert r["answer"]
    report("live_integration",{"success":True,"request_id":r["request_id"],"version":r["version"]})

if __name__=="__main__":
    import sys
    local()
    asyncio.run(guards())
    if "--live" in sys.argv:asyncio.run(live())
