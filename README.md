<div align="center">

# DataPilot

**用自然语言分析 CSV，交付可复现的 Python 脚本、图表与报告。**

[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](./pyproject.toml)
[![FastAPI](https://img.shields.io/badge/Web-FastAPI-009688?logo=fastapi&logoColor=white)](./datapilot/app.py)
[![Nexus Harness](https://img.shields.io/badge/Agent-Nexus%20Harness-6148DF)](https://github.com/ssxfc/nexus-harness)
[![Docker](https://img.shields.io/badge/Sandbox-Docker-2496ED?logo=docker&logoColor=white)](./Dockerfile)
[![License](https://img.shields.io/badge/License-Apache%202.0-525866)](./LICENSE)

[分析示例](#demo) · [快速开始](#start) · [独立复验](#verify) · [项目结构](#code) · [测试](#tests)

</div>

DataPilot 是一个面向单用户的智能数据分析工作台。上传一份表格，写下想回答的问题，Agent 会探索数据、制定计划，在 Docker 中编写和运行 Python，并根据报错修改脚本。你可以实时查看每次工具调用，也可以在任务结束后下载源码，自己复算报告里的数字。

<a id="demo"></a>

## 从一个销售问题开始

> 按 region 汇总 revenue，按销售额降序展示，比较各地区的贡献并绘制柱状图。

![DataPilot 分析报告，左侧为已完成的五项任务，右侧为地区销售额柱状图、分析结论和结果表](./images/a.png)

截图使用内置的 [example.csv](./datapilot/static/example.csv)。这张表只有 6 条记录，适合第一次运行时手动核对结果。

| 地区 | 销售额 | 销售额占比 | 订单数 |
| :--- | ---: | ---: | ---: |
| East | 2,750 | 42.44% | 26 |
| West | 2,100 | 32.41% | 21 |
| North | 1,630 | 25.15% | 15 |
| **合计** | **6,480** | **100.00%** | **62** |

**East 的销售额最高，比 North 多 1,120。** 这份数据只覆盖 2026 年 1 月和 2 月，能说明这两个月的地区差异，不能据此推断全年趋势。

### 从结论追溯到代码

<table>
<tr>
<td width="50%" valign="top">
<strong>01 · 查看执行过程</strong>
<p>跟随任务清单查看模型输出、工具参数、执行结果和异常。脚本出错时，可以看到 Agent 如何根据反馈修改代码。</p>
<a href="./images/d.png"><img src="./images/d.png" alt="执行记录中展示 verify_analysis 复验结果和 write_todos 工具参数"></a>
</td>
<td width="50%" valign="top">
<strong>02 · 下载交付文件</strong>
<p>在浏览器里审阅 Python 源码，单独下载图表或结果表，也可以一次带走包含原始输入和依赖清单的复现包。</p>
<a href="./images/b.png"><img src="./images/b.png" alt="交付文件页展示 ZIP、脚本、依赖、复验记录和源码预览"></a>
</td>
</tr>
</table>

### 回看当时的问题和反馈

工作台展示最近四条分析。打开 **历史记录**，可按问题、原文件名、任务 ID 或反馈摘要搜索。点开旧任务即可回放已保存的执行过程，查看成功报告或失败原因，无需再次调用模型。

<p align="center">
  <a href="./images/c.png"><img src="./images/c.png" width="720" alt="分析历史弹窗，按时间展示原始问题、文件名、任务状态与反馈摘要"></a>
</p>

<a id="start"></a>

## 快速开始

准备 **Python 3.12、Git、Docker Engine**，确保当前账户可以访问 Docker。模型服务需兼容 OpenAI 接口，支持流式输出与多轮工具调用。FastAPI 同时提供前端和 API，无需安装 Node.js。

### 1. 安装项目并构建分析镜像

以下命令适用于 Linux 或 macOS。已克隆仓库时，从项目根目录的虚拟环境创建步骤开始。

```bash
git clone https://github.com/jgerh7812aa/data-pilot.git
cd data-pilot

python3.12 -m venv .venv-dp
source .venv-dp/bin/activate
python -m pip install -U pip
python -m pip install -e ".[test]"

docker build -t datapilot-python:2 .
cp -n .env.example .env
```

<details>
<summary><strong>Windows PowerShell 安装命令</strong></summary>

使用 Docker Desktop 的 Linux 容器模式，在仓库根目录执行。

```powershell
py -3.12 -m venv .venv-dp
.\.venv-dp\Scripts\python.exe -m pip install -U pip
.\.venv-dp\Scripts\python.exe -m pip install -e ".[test]"
docker build -t datapilot-python:2 .
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

在下文的启动和测试命令中，用 `.\.venv-dp\Scripts\python.exe` 替换 `python`。

</details>

### 2. 配置模型

编辑项目根目录的 [`.env` 模板](./.env.example) 副本，填入模型服务的密钥、接口地址和模型名称。

```dotenv
OPENAI_API_KEY=your-api-key
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_MODEL_NAME=gpt-4.1-mini

DATAPILOT_IMAGE=datapilot-python:2
DATAPILOT_DIR=.data
```

进程环境变量优先于 `.env`。请让 `DATAPILOT_IMAGE` 与上一步的镜像标签保持一致，分析脚本依赖镜像中预装的 pandas、NumPy、SciPy 和 Matplotlib。

### 3. 启动工作台

```bash
python -m uvicorn datapilot.app:app --host 127.0.0.1 --port 8000 --workers 1
```

浏览器打开 **[http://127.0.0.1:8000](http://127.0.0.1:8000)**，点击 **载入示例 → 开始分析**。首页展示静态样例，提交后可在「执行过程」中查看本次运行的实时反馈。

若服务部署在 Linux 服务器，在本机建立 SSH 隧道后访问同一地址。

```bash
ssh -N -L 8000:127.0.0.1:8000 用户名@服务器地址
```

还可以上传仓库中的 [demo.csv](./demo.csv)，试试这个问题：

> 按产品类别分别计算销量占比和销售额占比，把两组占比画在同一张图中。销量最高的类别，销售额也最高吗？

<a id="verify"></a>

## 一份报告如何通过复验

DataPilot 使用 [Nexus Harness](https://github.com/ssxfc/nexus-harness/tree/649b83fe77881c25978571a7a957ea5a7c854742) 提供的任务规划、工具调度和 Docker 沙箱。项目为 Agent 注册了一个专用工具 [`verify_analysis`](./datapilot/verification.py)，在交付前检查脚本能否独立运行、结果能否重复生成，以及选定的统计值能否从原始数据复算。

```mermaid
flowchart TD
    A["CSV + 分析问题"] --> B["Nexus Harness · 规划任务"]
    B --> C["工作容器 · 探索数据、编写并运行 Python"]
    C -->|执行异常| D["Agent 读取反馈并修正脚本"]
    D --> C
    C -->|提交复验| E["全新容器 · 仅放入原始 CSV 和脚本"]
    E --> F{"产物一致且关键统计值通过复算？"}
    F -->|失败| D
    F -->|通过| G["保存已复验版本"]
    G --> H["报告 · 图表 · 结果表 · 复现包"]
    classDef agent fill:#f1eeff,stroke:#7654da,color:#30215c
    classDef pass fill:#e2f7f1,stroke:#198574,color:#125145
    class B,C,D agent
    class G,H pass
```

| 检查 | 如何验收 |
| :--- | :--- |
| 文件完整性 | 解析 CSV，检查 PNG 可解码且非空白，核对报告中的原始行数和结论字段。 |
| 关键统计值 | Agent 指定 1–8 个结果单元格，后端从原始 CSV 独立复算。支持等值筛选及 `sum`、`mean`、`median`、`min`、`max`、`count`、`distinct`。 |
| 可复现性 | 在新容器中重新运行脚本，逐字节比较两次生成的 `result.csv`、`chart.png` 和 `report.json`。 |
| 交付版本 | 只发布通过复验时保存的文件快照。Agent 提前结束且没有通过复验的版本时，不开放下载。 |

例如，若选择核验 East 的销售额，后端会筛选 `region = East` 的原始记录，计算 `1,200 + 1,550 = 2,750`，再与结果表中指定的单元格比较。

> [!NOTE]
> 复验只覆盖选定的统计值和输出文件，不能保证所有文字解释或图表都符合业务意图。随机数、时间戳和不稳定排序也可能导致两次输出不一致。

### 复现包里有什么

```text
reproduce.zip
├── input.csv           原始数据
├── analysis.py         通过复验的 Python 脚本
├── requirements.txt    分析环境依赖
├── result.csv          结构化结果表
├── chart.png           分析图表
├── report.json         原始行数与分析结论
├── verification.json   问题、任务清单、复算结果及文件哈希
└── README.txt          复现说明
```

<a id="code"></a>

## 项目结构

| 模块 | 职责 |
| :--- | :--- |
| [Web 工作台](./datapilot/static/) | 原生 HTML、CSS 和 JavaScript，负责上传、实时事件、历史搜索、报告预览与下载。 |
| [app.py](./datapilot/app.py) | FastAPI 路由、任务队列、SSE 推送与历史存储。 |
| [agent.py](./datapilot/agent.py) | 配置 Harness Agent，接入 `write_todos`、文件工具和 `execute`，转换模型与工具事件。 |
| [verification.py](./datapilot/verification.py) · [checks.py](./datapilot/checks.py) | 管理独立复验容器，检查文件与统计值。 |
| [pipeline.py](./datapilot/pipeline.py) | 启动分析，将已复验的快照写入交付目录并打包。 |

<details>
<summary><strong>HTTP 接口与历史存储</strong></summary>

| 方法 | 路径 | 用途 |
| :--- | :--- | :--- |
| POST | `/api/jobs` | 提交 multipart 表单，字段为 `file` 和 `question`，返回任务 ID。 |
| GET | `/api/jobs` | 按提交时间倒序列出历史任务。 |
| GET | `/api/jobs/{id}/events` | SSE 事件流，支持 `Last-Event-ID` 断线续传。 |
| GET | `/api/jobs/{id}/files/{name}` | 下载已发布清单中的文件。 |

每个任务独占一个 `DATAPILOT_DIR/<id>/` 目录。`job.json` 记录问题、文件名、状态与反馈摘要，`events.jsonl` 记录执行过程，`result.json` 保存成功结果，`artifacts/` 存放交付文件。

页面刷新后可继续接收运行中的事件。服务重启后，已保存的历史仍可查看，未完成任务会标记为中断。升级时请保留原数据目录。

</details>

<a id="tests"></a>

## 测试

[测试用例](./tests/test_datapilot.py) 分为三层。默认测试替换模型管理器和 Docker 沙箱，覆盖异常反馈、复验拒收、交付快照、历史回放等场景。

```bash
# 离线测试
python -m pytest -q

# 使用已构建的 Docker 镜像执行固定脚本
TEST_DOCKER=1 python -m pytest -q -k test_docker

# 使用真实模型和 Docker 完成分析，可能产生模型调用费用
TEST_LIVE=1 python -m pytest -q -k test_live
```

## 使用边界

- **输入** · 单个 UTF-8 CSV，最大 4 MiB，最多 10 万行、128 列、50 万个数据单元格。列名须唯一且非空。
- **调度** · 使用单个 Uvicorn worker，同时执行 2 个任务，含排队最多 10 个。单任务执行时限 10 分钟，沙箱命令时限 60 秒。
- **隔离** · 默认分析镜像以非 root 用户运行，容器禁网、无宿主目录挂载，限制为 1 核 CPU、768 MiB 内存和 64 个进程。磁盘配额需在部署层设置。

> [!WARNING]
> 当前版本仅供受信任的单用户使用。服务没有登录或租户隔离，能访问工作台的人也能查看历史和下载交付文件。数据样本、工具结果和日志可能发送给模型服务，上传前请脱敏。复现包包含原始数据，请妥善保管，并在隔离环境中审阅和运行生成的代码。

---

<div align="center">

[Apache License 2.0](./LICENSE) · [Nexus Harness](https://github.com/ssxfc/nexus-harness) · [返回顶部](#datapilot)

</div>
