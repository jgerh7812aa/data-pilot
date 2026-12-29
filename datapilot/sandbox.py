import asyncio
import base64
import json
import os
from uuid import uuid4

class InfrastructureError(RuntimeError):
    pass

async def execute(data: bytes, code: str):
    """Each invocation has its own memory-backed workspace, including verification."""
    image = os.getenv("DATAPILOT_IMAGE", "datapilot-python:1")
    name = "dp-" + uuid4().hex
    try:
        proc = await asyncio.create_subprocess_exec(
            "docker", "run", "--rm", "--pull=never", "-i", "--name", name,
            "--network=none", "--read-only", "--cap-drop=ALL",
            "--security-opt=no-new-privileges", "--user=10001:10001",
            "--pids-limit=64", "--memory=768m", "--cpus=1",
            "--tmpfs=/work:rw,noexec,nosuid,nodev,size=96m,mode=1777",
            "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=64m,mode=1777", image,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE)
    except OSError as exc:
        raise InfrastructureError("无法启动 Docker CLI，请检查安装和 PATH") from exc

    async def read_bounded(stream, limit):
        buf = bytearray()
        while chunk := await stream.read(65536):
            buf.extend(chunk)
            if len(buf) > limit:
                raise ValueError("容器输出超限")
        return bytes(buf)

    async def feed():
        proc.stdin.write(json.dumps(dict(data=base64.b64encode(data).decode(), code=code)).encode())
        try:
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            proc.stdin.close()

    try:
        async with asyncio.timeout(85):
            _, out, err, rc = await asyncio.gather(
                feed(), read_bounded(proc.stdout, 18 << 20),
                read_bounded(proc.stderr, 65536), proc.wait())
    except TimeoutError as exc:
        raise ValueError("沙箱运行超时，请降低计算量") from exc
    finally:
        if proc.returncode is None:
            proc.kill()
            cleanup = await asyncio.create_subprocess_exec(
                "docker", "rm", "-f", name, stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL)
            try:
                await asyncio.wait_for(cleanup.wait(), 10)
            except TimeoutError:
                cleanup.kill()
    if rc in (125, 126, 127):
        raise InfrastructureError("Docker 启动失败，请检查引擎、权限及镜像 " + image + " " +
                                  err.decode(errors="replace")[-500:])
    if rc:
        raise ValueError(f"容器退出码 {rc}: {err.decode(errors='replace')[-1500:]}")
    try:
        result = json.loads(out)
        if (type(result["exit_code"]) is not int or not isinstance(result["files"], dict)
                or not all(isinstance(result[k], str) for k in ("stdout", "stderr"))):
            raise TypeError
        return result
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("容器返回格式异常") from exc
