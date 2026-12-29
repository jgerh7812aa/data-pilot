import asyncio
import io
import json
import os
from types import SimpleNamespace
from zipfile import ZipFile

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from datapilot import app as web, agent, verification
from datapilot.pipeline import analyze

DATA = b"region,amount\nEast,10\nEast,15\nWest,5\n"
METRIC = dict(column="amount", op="sum", where={"region":"East"}, result_column="total", row=0)
SCRIPT = b"""import json
import pandas as pd
import matplotlib.pyplot as plt
df = pd.read_csv('input.csv')
res = df.groupby('region', as_index=False).amount.sum().rename(columns={'amount':'total'})
res.to_csv('result.csv',index=False)
plt.bar(res.region,res.total)
plt.savefig('chart.png')
with open('report.json','w') as f:
    json.dump(dict(input_rows=len(df),summary=f'East: {res.total.iloc[0]}'),f)
"""

def sample(total=25):
    buf = io.BytesIO()
    im = Image.new("RGB",(128,128),"white")
    im.putpixel((20,20),(0,0,0))
    im.save(buf,"PNG")
    return {"/analysis.py":SCRIPT, "/chart.png":buf.getvalue(),
            "/result.csv":f"total\n{total}\n".encode(),
            "/report.json":json.dumps(dict(input_rows=3,summary="East 25")).encode()}

class Box:
    def __init__(self, **kwargs):
        self.files = {}

    def upload_files(self, pairs):
        self.files.update(pairs)
        return [SimpleNamespace(error=None) for _ in pairs]

    def read_bytes_range(self, path, offset, max_bytes):
        return self.files.get(path,b"")[offset:offset+max_bytes]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def execute(self, command, timeout):
        assert self.files == {"/input.csv":DATA,"/analysis.py":SCRIPT}
        self.files.update(sample())
        return SimpleNamespace(exit_code=0,output="ok")

def call(name, args, cid):
    return dict(type="state_update",node="model",data={"messages":[
        {"tool_calls":[dict(id=cid,name=name,args=args)]}]})

def answer(cid, output, exit_code=None):
    return dict(type="tool_result",messages=[dict(tool_call_id=cid,content=output,
                                                 artifact={"exit_code":exit_code})])

class Manager:
    early = False
    closed = False

    async def acreate_agent(self, config):
        assert config.todos_enabled and config.backend["type"]=="docker"
        self.verify = config.tools[0]
        self.box = Box()
        return SimpleNamespace(agent_id="task",agent=SimpleNamespace(backend=self.box))

    async def stream(self, key, request, protocol):
        assert set(request.allowed_tools) >= {"write_todos","execute","edit_file","verify_analysis"}
        assert self.box.files["/input.csv"] == DATA
        yield dict(type="token",content="开始分析")
        if self.early:
            return
        yield call("write_todos",{"todos":[dict(content="汇总金额",status="in_progress")]},"a")
        yield answer("a","ok")
        yield call("execute",{"command":"python -I analysis.py"},"b")
        yield answer("b","NameError",1)
        yield call("edit_file",{"file_path":"/analysis.py"},"c")
        yield answer("c","ok")
        for key, total in [("d",26),("e",25)]:
            self.box.files.update(sample(total))
            args = {"checks":[METRIC]}
            yield call("verify_analysis",args,key)
            result = await self.verify.ainvoke(args)
            assert ("复验通过" in result) == (total==25)
            yield answer(key,result)
        self.box.files["/analysis.py"] = b"changed after acceptance"
        yield dict(type="state_snapshot",data={"todos":[dict(content="汇总金额",status="completed")]})

    async def aclose(self):
        Manager.closed = True

@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(web,"ROOT",tmp_path)
    monkeypatch.setattr(agent,"HarnessAgentManager",Manager)
    monkeypatch.setattr(verification,"DockerSandbox",Box)
    monkeypatch.setenv("OPENAI_API_KEY","offline")
    monkeypatch.setenv("OPENAI_MODEL_NAME","offline")
    Manager.closed = False
    with TestClient(web.app) as http:
        yield http

def submit(client):
    r = client.post("/api/jobs",files={"file":("data.csv",DATA)},data={"question":"汇总金额"})
    assert r.status_code == 202
    url = "/api/jobs/"+r.json()["id"]
    lines = client.get(url+"/events").text.splitlines()
    return url,[json.loads(line[6:]) for line in lines if line.startswith("data: ")]

def test_replay_metadata_for_delivery(monkeypatch):
    monkeypatch.setattr(verification, "DockerSandbox", Box)
    verifier = verification.Verifier(DATA, lambda *args: None)
    verifier.box = Box()
    verifier.box.files.update(sample())
    code, outputs, info = verifier.replay([METRIC])
    assert code == SCRIPT
    assert outputs["result.csv"] == b"total\n25\n"
    assert isinstance(info, dict)
    assert info["audit"][0]["actual"] == 25
    assert info["summary"] == "East 25"
    json.dumps(info)

def test_workbench(client):
    assert client.get("/").status_code == 200
    assert b"region" in client.get("/static/example.csv").content
    url,events = submit(client)
    assert Manager.closed
    assert events[-1]["kind"]=="done"
    assert [e["value"]["id"] for e in events if e["kind"]=="error"] == ["b","d"]
    assert [e["value"][0]["status"] for e in events if e["kind"]=="progress"] == ["in_progress","completed"]
    assert client.get(url+"/files/input.csv").status_code == 404
    with ZipFile(io.BytesIO(client.get(url+"/files/reproduce.zip").content)) as z:
        assert z.read("analysis.py")==SCRIPT
        assert json.loads(z.read("verification.json"))["audit"][0]["expected"]==25
    resumed = client.get(url+"/events",headers={"Last-Event-ID":str(len(events)-1)})
    assert resumed.text.count("data: ")==1

def test_early_stop(client,monkeypatch):
    monkeypatch.setattr(Manager,"early",True)
    url,events = submit(client)
    assert events[-1]["kind"]=="failed" and Manager.closed
    assert client.get(url+"/files/analysis.py").status_code==404

def test_history_and_replay(client,monkeypatch):
    assert client.get("/api/jobs").json() == []
    first, events = submit(client)
    monkeypatch.setattr(Manager,"early",True)
    second, failed = submit(client)
    records = client.get("/api/jobs").json()
    assert [r["id"] for r in records] == [second.split("/")[-1],first.split("/")[-1]]
    assert all(r["question"]=="汇总金额" and r["filename"]=="data.csv" for r in records)
    assert records[0]["status"]=="failed" and records[0]["feedback"]==failed[-1]["value"]
    assert records[1]["status"]=="done" and records[1]["feedback"]=="East 25"
    replay = client.get(first+"/events").text.splitlines()
    assert [json.loads(s[6:]) for s in replay if s.startswith("data: ")] == events

def test_legacy_and_interrupted_history(client,tmp_path):
    url,_ = submit(client)
    task = tmp_path/url.split("/")[-1]
    (task/"job.json").unlink()
    old = client.get("/api/jobs").json()[0]
    assert old["question"]=="汇总金额" and old["status"]=="done"
    interrupted = tmp_path/("a"*32)
    interrupted.mkdir()
    web.save_record(interrupted,dict(id=interrupted.name,question="未完成的问题",
                    created_at="2001-01-01T00:00:00+00:00",status="running",filename="data.csv"))
    (interrupted/"events.jsonl").write_bytes(b'{"kind":"model","value":"partial')
    assert client.get("/api/jobs").json()[-1]["status"]=="interrupted"
    assert "任务中断" in client.get("/api/jobs/"+interrupted.name+"/events").text

@pytest.mark.parametrize("bad",["missing","invalid_png","unstable"])
def test_replay_rejected(monkeypatch,bad):
    monkeypatch.setattr(verification,"DockerSandbox",Box)
    verifier = verification.Verifier(DATA,lambda *args:None)
    verifier.box = Box()
    verifier.box.files.update(sample())
    if bad=="missing":
        del verifier.box.files["/result.csv"]
    elif bad=="invalid_png":
        verifier.box.files["/chart.png"]=b"not png"
    else:
        verifier.box.files["/result.csv"]+=b"\n"
    result = asyncio.run(verifier.tool().ainvoke({"checks":[METRIC]}))
    assert "复验失败" in result and verifier.accepted is None

@pytest.mark.parametrize("name,data,status",[
    ("a.exe",DATA,415),("a.csv",b"a,a\n1,2",422),("a.csv",b"x\n",422),
    ("a.csv",b"x"*(4*1024*1024+1),413)])
def test_invalid(client,name,data,status):
    assert client.post("/api/jobs",files={"file":(name,data)},data={"question":"sum"}).status_code==status

@pytest.mark.skipif(os.getenv("TEST_DOCKER")!="1",reason="requires Docker image")
def test_docker():
    verifier = verification.Verifier(DATA,lambda *args:None)
    with verification.DockerSandbox(**verifier.options) as box:
        verifier.box = box
        verification.upload(box,{"/input.csv":DATA,"/analysis.py":SCRIPT})
        assert box.execute("python -I analysis.py").exit_code==0
        assert verifier.replay([METRIC])[2]["audit"][0]["actual"]==25

@pytest.mark.skipif(os.getenv("TEST_LIVE")!="1",reason="requires model and Docker")
def test_live(tmp_path):
    (tmp_path/"input.csv").write_bytes(DATA)
    events = []
    result = asyncio.run(analyze(tmp_path,"按 region 升序汇总 amount 并画柱状图，"
                                "结果表仅保留 region,total 两列。",lambda k,v:events.append((k,v))))
    assert {"write_todos","execute","verify_analysis"} <= {v["name"] for k,v in events if k=="tool"}
    assert [(r[0],float(r[1])) for r in result["preview"]] == [("East",25),("West",5)]
