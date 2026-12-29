"""One domain tool. Harness owns both the active workspace and the replay sandbox."""
import asyncio
import csv
import os
from typing import Literal
from uuid import uuid4

from langchain.tools import tool
from nexus_harness.backends.docker_sandbox import DockerSandbox
from PIL import Image
from pydantic import BaseModel, Field

from . import checks
from .agent import AnalysisError

class Metric(BaseModel):
    column: str = Field(description="原始 CSV 列名")
    op: Literal["count","distinct","sum","mean","median","min","max"]
    where: dict[str, str] = Field(default_factory=dict, description="原始列名到等值字符串")
    result_column: str = Field(description="结果表中的统计列")
    row: int = Field(ge=0, description="从 0 起算的结果数据行")

def upload(box, files):
    responses = box.upload_files(list(files.items()))
    if len(responses) != len(files) or any(r.error for r in responses):
        raise AnalysisError("Harness 无法写入工作区，请检查镜像和目录权限。")

def read(box, name, limit=4 << 20):
    data = box.read_bytes_range("/" + name, offset=0, max_bytes=limit+1)
    if not data or len(data) > limit:
        raise ValueError(f"{name} 缺失、为空或超过 {limit} 字节")
    return data

def outputs(box):
    return {name:read(box,name) for name in ("result.csv","chart.png","report.json")}

class Verifier:
    def __init__(self, data, emit):
        self.data = data
        self.emit = emit
        self.lock = asyncio.Lock()
        self.accepted = None
        self.options = dict(image=os.getenv("DATAPILOT_IMAGE","datapilot-python:2"),
                            workspace_path="/workspace", allow_network=False, memory="768m",
                            cpus=1.0, pids_limit=64, command_timeout=60,
                            max_output_bytes=131072, auto_remove=True,
                            container_name="dp-"+uuid4().hex)

    async def attach(self, box):
        self.box = box
        await asyncio.to_thread(upload, box, {"/input.csv":self.data})

    def replay(self, metrics):
        source = checks.table(self.data)
        if not 1 <= len(metrics) <= 8:
            raise ValueError("请提供 1–8 条关键统计校验")
        for metric in metrics:
            for name in (metric["column"], *metric.get("where", {})):
                if name not in source[0]:
                    raise ValueError(f"原始 CSV 中不存在列 {name}")
        code = read(self.box, "analysis.py", 256 << 10)
        original = outputs(self.box)
        checks.inspect_output(original, source, metrics)
        options = dict(self.options, container_name="dp-check-"+uuid4().hex)
        with DockerSandbox(**options) as clean:
            upload(clean, {"/input.csv":self.data, "/analysis.py":code})
            run = clean.execute("python -I analysis.py", timeout=60)
            if run.exit_code != 0:
                raise ValueError(f"复跑退出码 {run.exit_code}\n{run.output[-4000:]}")
            files = outputs(clean)
            info = checks.inspect_output(files, source, metrics)
            if files != original:
                raise ValueError("复跑产物与工作区不一致，检查随机性、隐藏依赖、旧文件及排序")
            return code, files, info

    def tool(self):
        @tool
        async def verify_analysis(checks: list[Metric]) -> str:
            """实际运行 analysis.py 后调用。独立重跑并核对输出，传入 1–8 个关键统计单元格。"""
            async with self.lock:
                self.accepted = None
                self.emit("status", "正在独立复验")
                try:
                    metrics = [c.model_dump() if isinstance(c, Metric) else Metric.model_validate(c).model_dump()
                               for c in checks]
                    self.accepted = await asyncio.to_thread(self.replay, metrics)
                except (ValueError, csv.Error, ArithmeticError, SyntaxError, OSError, TypeError,
                        RecursionError, Image.DecompressionBombError) as exc:
                    return "复验失败，请修正后重新运行并提交：" + str(exc)[:4500]
                return "复验通过，已封存可交付版本。请完成任务清单并总结。"
        return verify_analysis
