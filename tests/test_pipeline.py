import asyncio
import base64
from io import BytesIO
import json
import os
from zipfile import ZipFile

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from datapilot import app as web
from datapilot import pipeline
from datapilot.agent import PLAN
from datapilot.sandbox import execute

DATA = b"region,amount\nEast,10\nEast,15\nWest,5\n"
PLAN_DATA = dict(steps=["清洗金额", "计算分组总额", "绘制柱状图"],
                 checks=[dict(column="amount", op="sum", where={"region":"East"},
                              result_column="total", row=0)])
SCRIPT = """import pandas as pd
import matplotlib.pyplot as plt
import json
df = pd.read_csv('input.csv')
res = df.groupby('region', as_index=False).amount.sum().rename(columns={'amount':'total'})
res.to_csv('result.csv',index=False)
plt.bar(res.region,res.total)
plt.savefig('chart.png')
with open('report.json','w') as f:
    json.dump(dict(input_rows=len(df),summary=f'East: {res.total.iloc[0]}'),f)
print('finished')
"""

class FakeAnalyst:
    def __init__(self, directory, emit):
        self.emit = emit

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def ask(self, instruction, context):
        self.emit("model", "generating")
        if instruction == PLAN:
            return PLAN_DATA
        if "feedback" in context and context["feedback"]["executions"][0]["exit_code"]:
            assert "NameError" in context["feedback"]["executions"][0]["stderr"]
            assert context["previous_code"] == SCRIPT
            return {"code": SCRIPT + "\n# repaired"}
        return {"code": SCRIPT}

def valid(total=25, summary="East: 25"):
    buffer = BytesIO()
    img = Image.new("RGB", (128,128), "white")
    img.putpixel((20,20), (0,0,0))
    img.save(buffer, "PNG")
    files = {"chart.png":buffer.getvalue(), "result.csv":f"total\n{total}\n".encode(),
             "report.json":json.dumps(dict(input_rows=3,summary=summary)).encode()}
    return dict(exit_code=0, stdout="ok", stderr="",
                files={k:base64.b64encode(v).decode() for k,v in files.items()})

def test_web_retry_export(tmp_path, monkeypatch):
    calls = []
    async def run(data, code):
        calls.append(code)
        if len(calls) == 1:
            return dict(exit_code=1, stdout="before", stderr="NameError", files={})
        return valid()
    async def analyze(*args):
        return await pipeline.analyze(*args, analyst=FakeAnalyst, runner=run)
    monkeypatch.setattr(web,"ROOT",tmp_path)
    monkeypatch.setattr(web,"analyze",analyze)
    with TestClient(web.app) as client:
        response = client.post("/api/jobs", files={"file":("../../input.csv",DATA)},
                               data={"question":"按地区汇总金额"})
        assert response.status_code == 202
        url = "/api/jobs/" + response.json()["id"]
        stream = client.get(url+"/events").text
        events = [json.loads(line[6:]) for line in stream.splitlines() if line.startswith("data: ")]
        assert {"model","tool","result","progress","error","done"} <= {e["kind"] for e in events}
        assert events[-1]["kind"] == "done"
        assert len(calls) == 3 and calls[1] == calls[2] != calls[0]
        assert client.get(url+"/files/input.csv").status_code == 404
        assert client.get(url+"/files/chart.png").headers["content-type"] == "image/png"
        archive = client.get(url+"/files/reproduce.zip").content
        with ZipFile(BytesIO(archive)) as z:
            assert z.read("input.csv") == DATA
            assert z.read("analysis.py").decode() == calls[-1]
            assert json.loads(z.read("verification.json"))["audit"][0]["expected"] == 25
        resumed = client.get(url+"/events",headers={"Last-Event-ID":str(len(events)-1)})
        assert resumed.text.count("data: ") == 1

@pytest.mark.parametrize("case",["wrong","unstable","missing","invalid_png"])
def test_never_publish_bad_results(tmp_path, case):
    (tmp_path/"input.csv").write_bytes(DATA)
    calls = []
    async def run(data, code):
        calls.append(code)
        result = valid()
        if case == "wrong":
            return valid(26)
        if case == "unstable":
            return valid(summary=str(len(calls)))
        if case == "missing":
            del result["files"]["report.json"]
        if case == "invalid_png":
            result["files"]["chart.png"] = "YWJj"
        return result
    with pytest.raises(RuntimeError, match="上限"):
        asyncio.run(pipeline.analyze(tmp_path,"sum",lambda *args:None,FakeAnalyst,run))
    assert len(calls) == (6 if case=="unstable" else 3)
    assert not (tmp_path/"artifacts").exists()

@pytest.mark.parametrize("name,data,status",[
    ("a.exe", DATA,415), ("a.csv", b"a,a\n1,2",422), ("a.csv",b"x\n",422),
    ("a.csv", b"x"*(4*1024*1024+1),413)])
def test_upload_rejected(name,data,status):
    with TestClient(web.app) as client:
        assert client.post("/api/jobs",files={"file":(name,data)},
                           data={"question":"sum"}).status_code == status

@pytest.mark.skipif(os.getenv("TEST_DOCKER")!="1",reason="requires Docker image")
def test_container(tmp_path):
    (tmp_path/"input.csv").write_bytes(DATA)
    result = asyncio.run(pipeline.analyze(tmp_path,"sum",lambda *args:None,FakeAnalyst,execute))
    assert result["audit"][0]["actual"] == 25

@pytest.mark.skipif(os.getenv("TEST_LIVE")!="1",reason="requires configured model and Docker")
def test_live(tmp_path):
    (tmp_path/"input.csv").write_bytes(DATA)
    result = asyncio.run(pipeline.analyze(tmp_path,"按 region 升序汇总 amount 并绘制柱状图，"
                                        "结果表仅保留 region,total 两列。",lambda *args:None))
    assert result["columns"] == ["region","total"]
    assert [(r[0],float(r[1])) for r in result["preview"]] == [("East",25),("West",5)]
