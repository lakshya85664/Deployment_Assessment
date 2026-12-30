import asyncio
import json
from dataclasses import replace
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableLambda
from src.api import create_app,RateLimiter
from src.config import Settings
from src.service import Service,LocalModel,Failure,ROOT
from tasks.verify_deployment import accepted

@pytest.fixture
def service(tmp_path):
    return Service(directory=tmp_path)

def test_invoke(service):
    with TestClient(create_app(service)) as c:
        r=c.post("/v1/ask",json={"question":"Deployment"})
        assert r.status_code==200 and r.json()["answer"]
        trace=json.loads((service.directory/f"trace_{r.json()['request_id']}.json").read_text())
        assert {"model","tool","request"}<={e["step"] for e in trace["events"]}

@pytest.mark.parametrize("data",[{"question":""},{"question":"  "},{"question":123},{"question":"x"*2001},{"question":"valid","extra":"no"}])
def test_bad_schema(service,data):
    with TestClient(create_app(service)) as c:
        r=c.post("/v1/ask",json=data)
        assert r.status_code==422 and r.json()=={"error":{"code":"INVALID_REQUEST"}}

def test_sse(service):
    with TestClient(create_app(service)) as c:
        r=c.post("/v1/stream",json={"question":"Deployment"})
        assert "text/event-stream" in r.headers["content-type"]
        assert r.text.count("event: delta")>1 and "event: done" in r.text
        assert "event: error" not in r.text

def test_sse_failure(tmp_path):
    s=Service(model=LocalModel(answer=""),directory=tmp_path)
    with TestClient(create_app(s)) as c:
        r=c.post("/v1/stream",json={"question":"Deployment"})
        assert "event: error" in r.text and "INVALID_OUTPUT" in r.text and "event: done" not in r.text

def test_liveness_readiness(service):
    with TestClient(create_app(service)) as c:
        assert c.get("/healthz").status_code==200
        assert c.get("/readyz").status_code==200
    assert not service.accepting

def test_bad_release(tmp_path):
    with TestClient(create_app(Service(Settings(force_unready=True),directory=tmp_path))) as c:
        assert c.get("/healthz").status_code==200
        assert c.get("/readyz").status_code==503
        assert c.post("/v1/ask",json={"question":"test"}).status_code==503

def test_missing_live_credentials(tmp_path,monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY",raising=False)
    with TestClient(create_app(Service(Settings(mode="live"),directory=tmp_path))) as c:
        assert c.get("/readyz").status_code==503

def test_rate_limit(tmp_path):
    with TestClient(create_app(Service(Settings(requests_per_minute=1),directory=tmp_path))) as c:
        assert c.post("/v1/ask",json={"question":"test"}).status_code==200
        r=c.post("/v1/ask",json={"question":"test"},headers={"X-Forwarded-For":"new-client"})
        assert r.status_code==429 and r.headers["retry-after"]=="60"

def test_rate_independent_ips_and_recovery():
    l=RateLimiter(1,window=10)
    assert l.allow("A",0) and not l.allow("A",1)
    assert l.allow("B",1) and l.allow("A",10)

def test_rate_table_bounded():
    l=RateLimiter(1,window=10,max_ips=1)
    assert l.allow("A",0) and not l.allow("B",1) and l.allow("B",11)

def test_body_limit(tmp_path):
    with TestClient(create_app(Service(Settings(max_body=256),directory=tmp_path))) as c:
        assert c.post("/v1/ask",content=b"x"*257).status_code==413

def test_timeout(tmp_path):
    async def slow(_):
        await asyncio.sleep(1)
        return "note"
    s=Service(Settings(call_timeout=.01,request_timeout=.1,attempts=1),tool_=RunnableLambda(slow),directory=tmp_path)
    with TestClient(create_app(s)) as c:
        assert c.post("/v1/ask",json={"question":"test"}).status_code==504

@pytest.mark.parametrize("settings,answer,code",[
    (Settings(max_hops=1),"valid","STEP_LIMIT"),
    (Settings(input_tokens=32),"valid","INPUT_BUDGET"),
    (Settings(),"","INVALID_OUTPUT"),
    (Settings(output_tokens=1),"one two three","OUTPUT_BUDGET"),
])
def test_guardrails(tmp_path,settings,answer,code):
    s=Service(settings,model=LocalModel(answer=answer),directory=tmp_path)
    with pytest.raises(Failure,match=code):
        asyncio.run(s.invoke("Explain deployment"))

def test_retry(tmp_path):
    count=[]
    async def flaky(_):
        count.append(1)
        if len(count)==1:raise ConnectionError("synthetic")
        return "safe note"
    s=Service(Settings(backoff=0),tool_=RunnableLambda(flaky),directory=tmp_path)
    assert asyncio.run(s.invoke("retry"))["answer"]
    assert len(count)==2

def test_capped_retry(tmp_path):
    count=[]
    async def broken(_):
        count.append(1);raise ConnectionError("synthetic")
    s=Service(Settings(backoff=0,attempts=2),tool_=RunnableLambda(broken),directory=tmp_path)
    with pytest.raises(Failure,match="TRANSIENT"):asyncio.run(s.invoke("retry"))
    assert len(count)==2

def test_secret_suppressed(tmp_path,capsys):
    secret="CANARY_PRIVATE_PAYLOAD"
    async def broken(_):raise RuntimeError(secret)
    s=Service(tool_=RunnableLambda(broken),directory=tmp_path)
    with pytest.raises(Failure):asyncio.run(s.invoke(secret))
    assert secret not in capsys.readouterr().err
    assert all(secret not in p.read_text() for p in tmp_path.glob("*.json"))

def test_container_contract():
    d=(ROOT/"Dockerfile").read_text()
    assert "python:3.13.9-slim" in d and "USER 10001:10001" in d and "HEALTHCHECK" in d
    assert ".env" in (ROOT/".dockerignore").read_text()

def test_invalid_config():
    with pytest.raises(ValueError):Settings(requests_per_minute=0)
    with pytest.raises(ValueError):Settings(mode="unknown")

def test_rollout_gate():
    assert accepted(200,200,200)
    assert not accepted(200,503,503)
    assert not accepted(200,200,500)
