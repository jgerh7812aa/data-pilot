import asyncio
import csv
import hashlib
import json
from importlib.resources import files as resources
from zipfile import ZipFile, ZIP_DEFLATED

from PIL import Image

from . import checks
from .agent import Analyst, PLAN, CODE
from .sandbox import execute

RETRIES = 3
INVALID = (ValueError, TypeError, csv.Error, OverflowError, ArithmeticError, SyntaxError,
           OSError, Image.DecompressionBombError, RecursionError)

def dump(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False).encode()

def deliver(root, data, code, outputs, info, plan, question):
    manifest = dict(question=question, plan=plan, audit=info["audit"],
                    input_sha256=hashlib.sha256(data).hexdigest(),
                    outputs={k: hashlib.sha256(v).hexdigest() for k,v in outputs.items()})
    artifacts = dict(outputs)
    artifacts.update({
        "analysis.py": code.encode(), "verification.json": dump(manifest),
        "requirements.txt": resources("datapilot").joinpath("requirements-analysis.txt").read_bytes(),
    })
    dest = root / "artifacts"
    dest.mkdir()
    for name, body in artifacts.items():
        (dest / name).write_bytes(body)
    with ZipFile(dest / "reproduce.zip", "w", ZIP_DEFLATED) as z:
        for name, body in artifacts.items():
            z.writestr(name, body)
        z.writestr("input.csv", data)
        z.writestr("README.txt", "包内含原始数据，请妥善保存。审阅 analysis.py 后，在隔离的 Python 3.12 "
                   "环境执行 pip install -r requirements.txt 和 python -I analysis.py。"
                   "对照 verification.json 核对统计值。")
    return dict(info, files=[*artifacts, "reproduce.zip"])

async def analyze(root, question, emit, analyst=Analyst, runner=execute):
    data = (root / "input.csv").read_bytes()
    emit("progress", dict(steps=["探索数据", "制定计划"], active=[0]))
    emit("tool", "profile_csv")
    source = await asyncio.to_thread(checks.table, data)
    profile = await asyncio.to_thread(checks.profile, *source)
    emit("result", f"读取 {profile['rows']} 行，{len(profile['columns'])} 列")
    emit("progress", dict(steps=["探索数据", "制定计划"], active=[1]))
    context = dict(question=question, profile=profile)
    async with analyst(root / "harness", emit) as agent:
        for attempt in range(RETRIES):
            try:
                plan = checks.validate_plan(await agent.ask(PLAN, context), source[0])
                for check in plan["checks"]:
                    await asyncio.to_thread(checks.compute, *source, check)
                break
            except INVALID as exc:
                context["feedback"] = str(exc)[:1000]
                emit("error", "计划校验失败：" + context["feedback"])
        else:
            raise RuntimeError("未能生成有效计划")
        context.pop("feedback", None)
        context["plan"] = plan
        steps = ["探索数据", "制定计划", "生成 Python", *plan["steps"], "独立复验", "交付结果"]
        for attempt in range(1, RETRIES + 1):
            emit("progress", dict(steps=steps, active=[2], attempt=attempt))
            logs = []
            try:
                proposal = await agent.ask(CODE, context)
                code = proposal.get("code")
                if not isinstance(code, str) or not code.strip():
                    raise ValueError("缺少完整 code 字符串")
                context["previous_code"] = code
                (root / f"attempt-{attempt}.py").write_text(code, encoding="utf-8")
                for replay in (False, True):
                    emit("progress", dict(steps=steps, active=[6] if replay else [3,4,5],
                                          attempt=attempt))
                    emit("tool", "docker.replay" if replay else "docker.run")
                    result = await runner(data, code)
                    log = {k: result[k] for k in ("exit_code", "stdout", "stderr")}
                    logs.append(log)
                    emit("result", log)
                    if log["exit_code"] != 0:
                        raise ValueError(f"脚本退出码 {log['exit_code']}")
                    emit("tool", "verify_artifacts")
                    outputs, info = await asyncio.to_thread(checks.inspect_output, result, source, plan)
                    if replay and outputs != original:
                        raise ValueError("独立重跑输出不一致，请检查随机种子、时间和排序")
                    original = outputs
                    emit("result", info["audit"])
                break
            except INVALID as exc:
                context["feedback"] = dict(error=str(exc)[:1500], executions=logs)
                emit("error", f"第 {attempt} 次失败：{str(exc)[:1500]}")
        else:
            raise RuntimeError("已达到三次生成上限，未发布未验证的文件")
    emit("progress", dict(steps=steps, active=[7]))
    result = await asyncio.to_thread(deliver, root, data, code, outputs, info, plan, question)
    emit("progress", dict(steps=steps, active=[]))
    return result
