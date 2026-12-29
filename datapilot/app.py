import asyncio
import csv
import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, Request
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .checks import table
from .agent import AnalysisError
from .pipeline import analyze

load_dotenv(Path.cwd() / ".env")
ROOT = Path(os.getenv("DATAPILOT_DIR", ".data")).resolve()
STATIC = Path(__file__).with_name("static")
app = FastAPI(title="DataPilot")
app.mount("/static", StaticFiles(directory=STATIC), name="static")
tasks = {}
slots = asyncio.Semaphore(2)
logger = logging.getLogger("datapilot")

def directory(key):
    if not re.fullmatch("[0-9a-f]{32}", key) or not (ROOT / key).is_dir():
        raise HTTPException(404, "任务不存在")
    return ROOT / key

def save_record(root, record):
    tmp = root / "job.tmp"
    tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    tmp.replace(root / "job.json")

def read_record(root, active):
    path = root / "job.json"
    if path.is_file():
        record = json.loads(path.read_text(encoding="utf-8"))
    else:
        # Older tasks only recorded their question on successful delivery.
        record = dict(id=root.name, filename="input.csv", question=None, status="interrupted",
                      created_at=datetime.fromtimestamp((root/"input.csv").stat().st_mtime, timezone.utc).isoformat())
    if record["status"] in ("queued", "running", "interrupted") and root.name not in active:
        record["status"] = "interrupted"
        result = root / "result.json"
        if result.is_file():
            data = json.loads(result.read_text(encoding="utf-8"))
            record.update(status="done", question=data.get("question") or record["question"],
                          feedback=data.get("summary", "")[:180])
        else:
            # Only the last event is needed for a legacy failure.
            with (root / "events.jsonl").open("rb") as log:
                size = log.seek(0, 2)
                log.seek(max(0, size - 16384))
                tail = log.read().splitlines()
            if tail:
                try:
                    event = json.loads(tail[-1])
                except ValueError:
                    event = {}
                if event.get("kind") == "failed":
                    record.update(status="failed", feedback=str(event["value"])[:180])
    return record

def list_records(active):
    records = []
    for root in ROOT.glob("*"):
        if not re.fullmatch("[0-9a-f]{32}", root.name) or not (root/"events.jsonl").is_file():
            continue
        try:
            records.append(read_record(root, active))
        except (OSError, ValueError, KeyError, TypeError):
            logger.warning("无法读取任务历史 %s", root.name, exc_info=True)
    return sorted(records, key=lambda r: r["created_at"], reverse=True)

@app.get("/api/jobs")
async def history():
    return JSONResponse(await asyncio.to_thread(list_records, set(tasks)),
                        headers={"Cache-Control":"private, no-store"})

async def process(key, record):
    root = directory(key)
    question = record["question"]
    with (root / "events.jsonl").open("a", encoding="utf-8") as log:
        def emit(kind, value):
            log.write(json.dumps(dict(kind=kind, value=value), ensure_ascii=True) + "\n")
            log.flush()
            if kind in ("done", "failed"):
                record.update(status=kind, feedback=(value["summary"] if kind=="done" else value)[:180])
                try:
                    save_record(root, record)
                except OSError:
                    logger.exception("历史摘要更新失败 %s", key)
        try:
            emit("status", "等待执行")
            async with slots, asyncio.timeout(600):
                record["status"] = "running"
                save_record(root, record)
                result = await analyze(root, question, emit)
                tmp = root / "result.tmp"
                tmp.write_text(json.dumps(result), encoding="utf-8")
                tmp.replace(root / "result.json")
                emit("done", result)
        except TimeoutError:
            emit("failed", "任务超过 10 分钟")
        except AnalysisError as exc:
            logger.exception("任务失败 %s", key)
            emit("failed", str(exc)[:800])
        except Exception:
            logger.exception("任务异常 %s", key)
            emit("failed", "任务异常，请检查模型连接、依赖及服务日志")

@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")

@app.post("/api/jobs", status_code=202)
async def submit(file: UploadFile = File(...), question: str = Form(...)):
    question = question.strip()
    if not question or len(question) > 3000:
        raise HTTPException(422, "请输入 1–3000 字的分析需求")
    if not (file.filename or "").lower().endswith(".csv"):
        raise HTTPException(415, "仅接受 UTF-8 CSV")
    data = await file.read((4 << 20) + 1)
    if len(data) > 4 << 20:
        raise HTTPException(413, "文件超过 4 MiB")
    try:
        await asyncio.to_thread(table, data)
    except (ValueError, csv.Error) as exc:
        raise HTTPException(422, "请检查 UTF-8 CSV 格式：" + str(exc)[:200]) from exc
    if len(tasks) >= 10:
        raise HTTPException(429, "队列已满，请稍后提交")
    key = uuid4().hex
    root = ROOT / key
    root.mkdir(mode=0o700, parents=True)
    (root / "input.csv").write_bytes(data)
    (root / "events.jsonl").touch()
    record = dict(id=key, question=question, status="queued",
                  filename=file.filename.replace("\\", "/").split("/")[-1],
                  created_at=datetime.now(timezone.utc).isoformat())
    save_record(root, record)
    tasks[key] = asyncio.create_task(process(key, record))
    tasks[key].add_done_callback(lambda _: tasks.pop(key, None))
    return {"id": key}

@app.get("/api/jobs/{key}/events")
async def events(key: str, request: Request):
    root = directory(key)
    start = request.headers.get("last-event-id", "0")
    offset = int(start) if re.fullmatch(r"\d{1,10}", start) else 0

    async def stream():
        with (root / "events.jsonl").open(encoding="utf-8") as log:
            i = idle = 0
            while True:
                line = log.readline()
                if line and line.endswith("\n"):
                    i += 1
                    if i > offset:
                        yield f"id: {i}\ndata: {line.strip()}\n\n"
                    if json.loads(line)["kind"] in ("done", "failed"):
                        return
                    continue
                if key not in tasks:
                    if (root / "result.json").is_file():
                        result = json.loads((root / "result.json").read_text(encoding="utf-8"))
                        yield f"id: {i+1}\ndata: {json.dumps(dict(kind='done',value=result))}\n\n"
                        return
                    yield 'data: {"kind":"failed","value":"服务已重启，任务中断，请重新提交"}\n\n'
                    return
                idle += 1
                if idle % 40 == 0:
                    yield ": keepalive\n\n"
                await asyncio.sleep(.25)
    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control":"no-cache", "X-Accel-Buffering":"no"})

@app.get("/api/jobs/{key}/files/{name}")
def download(key: str, name: str):
    root = directory(key)
    manifest = root / "result.json"
    if not manifest.exists() or name not in json.loads(manifest.read_text(encoding="utf-8"))["files"]:
        raise HTTPException(404, "文件尚未通过验证或不存在")
    image = name == "chart.png"
    return FileResponse(root / "artifacts" / name, filename=name,
                        media_type="image/png" if image else "application/octet-stream",
                        content_disposition_type="inline" if image else "attachment",
                        headers={"X-Content-Type-Options":"nosniff", "Cache-Control":"private, no-store"})
