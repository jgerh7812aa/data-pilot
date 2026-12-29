"""Runs only inside the disposable image. The host treats all output as untrusted."""
import base64
import json
import os
from pathlib import Path
import resource
import subprocess
import sys

def main():
    request = json.load(sys.stdin)
    Path("input.csv").write_bytes(base64.b64decode(request["data"]))
    Path("analysis.py").write_text(request["code"], encoding="utf-8")
    resource.setrlimit(resource.RLIMIT_FSIZE, (8 << 20, 8 << 20))
    with open("stdout.log", "w+b") as out, open("stderr.log", "w+b") as err:
        proc = subprocess.run([sys.executable, "-I", "analysis.py"],
                              stdin=subprocess.DEVNULL, stdout=out, stderr=err, timeout=60)
        out.seek(0)
        err.seek(max(0, err.tell() - 8192))
        result = dict(exit_code=proc.returncode, stdout=out.read(8192).decode(errors="replace"),
                      stderr=err.read(8192).decode(errors="replace"), files={})
    if proc.returncode == 0:
        for name in ("result.csv", "chart.png", "report.json"):
            path = Path(name)
            if path.is_file() and not path.is_symlink() and path.stat().st_size <= 4 << 20:
                with path.open("rb") as f:
                    result["files"][name] = base64.b64encode(f.read((4 << 20) + 1)).decode()
    print(json.dumps(result))

if __name__ == "__main__":
    main()
