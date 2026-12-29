import base64
import csv
import io
import json
import math
import statistics

from PIL import Image

def table(raw):
    rows = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    header = next((row for row in rows if row), [])
    if not 1 <= len(header) <= 128 or len(set(header)) != len(header) or any(
        not x.strip() or len(x) > 120 or "\0" in x for x in header
    ):
        raise ValueError("CSV 需要 1–128 个唯一非空列名，每列名最长 120 字符")
    records = []
    for row in rows:
        if not row:
            continue
        if len(row) != len(header) or any("\0" in x for x in row):
            raise ValueError(f"CSV 第 {rows.line_num} 行列数异常或包含空字符")
        records.append(row)
        if len(records) > 100000 or len(records) * len(header) > 500000:
            raise ValueError("CSV 超出 10 万行或 50 万个单元格")
    if not records:
        raise ValueError("CSV 至少需要一行数据")
    return header, records

def number(value):
    try:
        n = float(value)
        if math.isfinite(n):
            return n
    except (ValueError, TypeError, OverflowError):
        pass
    return None

def profile(header, rows):
    columns = []
    for idx, name in enumerate(header):
        values = (r[idx] for r in rows)
        present = [v for v in values if v.strip()]
        columns.append(dict(name=name, missing=len(rows)-len(present),
                            numeric=sum(number(v) is not None for v in present),
                            distinct=len(set(present)), sample=[v[:60] for v in present[:2]]))
    return dict(rows=len(rows), columns=columns)

def validate_plan(plan, header):
    steps = plan.get("steps")
    if not isinstance(steps, list) or len(steps) != 3 or not all(
        isinstance(s, str) and 0 < len(s.strip()) <= 180 for s in steps
    ):
        raise ValueError("需要三条具体计划")
    checks = plan.get("checks")
    if not isinstance(checks, list) or not 1 <= len(checks) <= 8:
        raise ValueError("请提供 1–8 条关键统计校验")
    for check in checks:
        if (not isinstance(check, dict) or check.get("column") not in header
                or check.get("op") not in ("sum", "mean", "min", "max", "median", "count", "distinct")
                or not isinstance(check.get("result_column"), str)
                or type(check.get("row")) is not int or check["row"] < 0):
            raise ValueError("校验项字段错误")
        where = check.get("where", {})
        if not isinstance(where, dict) or any(
            k not in header or not isinstance(v, str) for k, v in where.items()
        ):
            raise ValueError("分组条件需要原始列名及字符串值")
    return dict(steps=steps, checks=checks)

def compute(header, rows, check):
    conditions = [(header.index(k), v) for k, v in check.get("where", {}).items()]
    idx = header.index(check["column"])
    cells = [r[idx] for r in rows if all(r[i] == v for i, v in conditions) and r[idx].strip()]
    if check["op"] == "count":
        return len(cells)
    if check["op"] == "distinct":
        return len(set(cells))
    nums = [n for v in cells if (n := number(v)) is not None]
    if not nums:
        raise ValueError("校验列没有有效数字，请改用 count 或 distinct")
    return {"sum": math.fsum, "mean": statistics.fmean, "min": min, "max": max,
            "median": statistics.median}[check["op"]](nums)

def inspect_output(result, source, plan):
    files = {}
    for name in ("result.csv", "chart.png", "report.json"):
        encoded = result["files"].get(name)
        if not isinstance(encoded, str) or not encoded:
            raise ValueError(f"缺失或过大: {name}")
        files[name] = base64.b64decode(encoded, validate=True)
        if len(files[name]) > 4 << 20:
            raise ValueError(f"{name} 超过 4 MiB")
    with Image.open(io.BytesIO(files["chart.png"]), formats=["PNG"]) as im:
        if min(im.size) < 100 or im.width * im.height > 6000000 or im.is_animated:
            raise ValueError("PNG 尺寸不符合要求")
        im.load()
        if im.convert("L").getextrema()[0] == im.convert("L").getextrema()[1]:
            raise ValueError("空白图表")
    header, rows = table(files["result.csv"])
    report = json.loads(files["report.json"])
    if (not isinstance(report, dict) or report.get("input_rows") != len(source[1])
            or not isinstance(report.get("summary"), str)
            or not 1 <= len(report["summary"].strip()) <= 5000):
        raise ValueError("report.json 需要原始行数 input_rows 和非空字符串 summary")
    audit = []
    for check in plan["checks"]:
        key, index = check["result_column"], check["row"]
        if key not in header or index >= len(rows):
            raise ValueError(f"缺少验收单元格 {key}[{index}]")
        actual = number(rows[index][header.index(key)])
        expected = compute(*source, check)
        if actual is None or not math.isclose(actual, expected, rel_tol=1e-7, abs_tol=1e-8):
            raise ValueError(f"{key}[{index}] 得到 {actual}，独立复算应为 {expected}")
        audit.append(dict(check=check, expected=expected, actual=actual))
    return files, dict(summary=report["summary"], columns=header, rows=len(rows),
                       preview=[[v[:256] for v in r] for r in rows[:20]], audit=audit)
