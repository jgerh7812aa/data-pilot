"""Persist only the exact bytes accepted by the analysis tool."""
import asyncio
import hashlib
import json
import os
from importlib.resources import files as resources
from zipfile import ZipFile, ZIP_DEFLATED

from .agent import AnalysisError, run_agent
from .verification import Verifier

def deliver(root, data, question, todos, snapshot):
    code, outputs, info = snapshot
    manifest = dict(question=question, todos=todos, audit=info["audit"],
                    input_sha256=hashlib.sha256(data).hexdigest(),
                    code_sha256=hashlib.sha256(code).hexdigest(),
                    outputs={k:hashlib.sha256(v).hexdigest() for k,v in outputs.items()})
    artifacts = {**outputs, "analysis.py":code,
                 "verification.json":json.dumps(manifest, ensure_ascii=False, indent=2).encode(),
                 "requirements.txt":resources("datapilot").joinpath("requirements-analysis.txt").read_bytes()}
    dest = root/"artifacts"
    dest.mkdir()
    for name, body in artifacts.items():
        (dest/name).write_bytes(body)
    with ZipFile(dest/"reproduce.zip", "w", ZIP_DEFLATED) as z:
        for name, body in artifacts.items():
            z.writestr(name, body)
        z.writestr("input.csv", data)
        z.writestr("README.txt", "含原始数据。审阅脚本后，在隔离 Python 3.12 环境中执行 "
                   "pip install -r requirements.txt 和 python -I analysis.py，核对 verification.json。")
    return dict(info, files=[*artifacts,"reproduce.zip"], question=question)

async def analyze(root, question, emit):
    if not os.getenv("OPENAI_API_KEY") or not os.getenv("OPENAI_MODEL_NAME"):
        raise AnalysisError("请在 .env 配置 OPENAI_API_KEY 和 OPENAI_MODEL_NAME")
    data = (root/"input.csv").read_bytes()
    verifier = Verifier(data, emit)
    emit("status", "正在创建 Harness 工作区")
    todos = await run_agent(root/"harness", question, verifier, emit)
    if verifier.accepted is None:
        raise AnalysisError("Agent 已结束，但没有通过独立复验的版本。请检查执行记录。")
    return await asyncio.to_thread(deliver, root, data, question, todos, verifier.accepted)
