"""Real isolated container build, smoke test, bad-release rollout, rollback."""
import argparse
import json
from pathlib import Path
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from src.service import ROOT
from tasks.verify_local import report

def docker(*args,timeout=60,check=True):
    result=subprocess.run(["docker",*args],cwd=ROOT,text=True,encoding="utf-8",errors="replace",capture_output=True,timeout=timeout)
    if check and result.returncode:raise RuntimeError("Docker command failed: "+args[0]+"\n"+result.stderr[-3000:])
    return result

def http(port,path,payload=None):
    req=urllib.request.Request(f"http://127.0.0.1:{port}{path}",data=json.dumps(payload).encode() if payload is not None else None,headers={"Content-Type":"application/json"})
    try:
        with urllib.request.urlopen(req,timeout=8) as response:return response.status,json.loads(response.read())
    except urllib.error.HTTPError as exc:return exc.code,json.loads(exc.read())

def wait_alive(port,seconds=80):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        try:
            code,data=http(port,"/healthz")
            if code==200:return data
        except (OSError,ValueError):pass
        time.sleep(1)
    raise RuntimeError("Container never became alive")

def accepted(health,ready,invoke):
    return health==ready==invoke==200

def main(port):
    # Unique names; no stops/removals outside containers created here.
    marker=uuid.uuid4().hex[:10]
    stable=f"deployment-lab:{marker}-stable"
    bad=f"deployment-lab:{marker}-candidate"
    names=[f"deploylab-{marker}-stable",f"deploylab-{marker}-candidate",f"deploylab-{marker}-rollback"]
    evidence=ROOT/"evidence";evidence.mkdir(exist_ok=True)
    owned=[];history=[]
    def run(name,image,fault=False):
        docker("create","--name",name,"--label",f"deployment-lab.run={marker}","-p",f"127.0.0.1:{port}:8000","-e",f"FORCE_NOT_READY={int(fault)}",image)
        owned.append(name)
        docker("start",name)
        return wait_alive(port)
    def stop(name):
        docker("stop","--time","40",name,timeout=55)
        result=docker("logs",name)
        (evidence/f"{name}.log").write_text(result.stdout+result.stderr,encoding="utf-8")
        assert "shutdown" in result.stdout+result.stderr,"Graceful shutdown evidence absent"
        docker("rm",name)
        owned.remove(name)
    def checks(phase):
        h,hbody=http(port,"/healthz")
        r,rbody=http(port,"/readyz")
        a,abody=http(port,"/v1/ask",{"question":"Deployment verification"})
        row={"phase":phase,"health":h,"ready":r,"invoke":a,"version":hbody["version"],"readiness_reason":rbody["reason"]}
        history.append(row)
        print(json.dumps(row),flush=True)
        return accepted(h,r,a)
    try:
        docker("info")
        base_tag="python:3.13.9-slim"
        docker("pull",base_tag,timeout=300)
        digest=docker("image","inspect","--format","{{index .RepoDigests 0}}",base_tag).stdout.strip()
        assert "@sha256:" in digest
        for tag,version in [(stable,"1.0.0"),(bad,"1.1.0-bad")]:
            build=docker("build","--build-arg",f"BASE_IMAGE={digest}","--build-arg",f"APP_VERSION={version}","-t",tag,".",timeout=1500)
            (evidence/f"build_{version}.txt").write_text(build.stdout+build.stderr,encoding="utf-8")
        stable_id=docker("image","inspect","--format","{{.Id}}",stable).stdout.strip()
        candidate_id=docker("image","inspect","--format","{{.Id}}",bad).stdout.strip()
        run(names[0],stable)
        uid=docker("exec",names[0],"python","-c","import os;print(os.getuid())").stdout.strip()
        assert uid=="10001"
        # Actual resolved Linux dependencies, in addition to pinned direct requirements.
        frozen=docker("exec",names[0],"python","-m","pip","freeze").stdout
        (evidence/"container_dependency_lock.txt").write_text(frozen,encoding="utf-8")
        assert checks("stable")
        report("task2_container",{"base_image":digest,"stable_image_id":stable_id,"candidate_image_id":candidate_id,"uid":int(uid),"non_root":True,"stable_http_success":True,"resolved_dependencies":"evidence/container_dependency_lock.txt"})
        stop(names[0])
        run(names[1],bad,True)
        assert not checks("bad_candidate")
        assert history[-1]["ready"]==503 and history[-1]["health"]==200
        stop(names[1])
        run(names[2],stable_id)
        assert checks("rollback")
        assert history[-1]["version"]=="1.0.0"
        stop(names[2])
        report("task5_rollout",{"history":history,"rollback_image_id":stable_id,"rollback_success":True,"graceful_shutdown_verified":True})
    finally:
        for name in owned[:]:
            result=docker("logs",name,check=False)
            (evidence/f"{name}.log").write_text(result.stdout+result.stderr,encoding="utf-8")
            docker("stop","--time","40",name,timeout=55,check=False)
            docker("rm",name,check=False)
        # Keep the built images for inspection; no global prune.

if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--port",type=int,default=18117)
    args=parser.parse_args();main(args.port)
