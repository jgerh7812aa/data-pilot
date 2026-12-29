# DataPilot

单用户数据分析工作台。FastAPI 同时提供原生 HTML/CSS/JavaScript 前端和 API，无需 Node 构建。模型由 [nexus-harness](https://github.com/ssxfc/nexus-harness) 的 HarnessAgentManager 调用，固定 Git 提交 649b83fe77881c25978571a7a957ea5a7c854742。无需克隆同级源码或修改 Harness。

## 启动

在本目录操作。推荐 Linux、Python 3.12、Git 和可用的本机 Docker Engine，运行账户需要 Docker 权限。Windows 使用 Docker Desktop Linux 容器模式。首次安装需要访问 GitHub、PyPI 和 Docker 镜像源。

Linux

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -U pip
python -m pip install -e ".[test]"
docker build -t datapilot-python:1 .
cp -n .env.example .env
```

Windows PowerShell（使用独立的新环境，避免旧环境影响）

```powershell
py -3.12 -m venv .venv-dp
.\.venv-dp\Scripts\python.exe -m pip install -U pip
.\.venv-dp\Scripts\python.exe -m pip install -e ".[test]"
docker build -t datapilot-python:1 .
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

编辑 .env，填写 OPENAI_API_KEY、OPENAI_BASE_URL 和 OPENAI_MODEL_NAME。选择支持流式聊天、工具参数和足够输出长度的 OpenAI 兼容模型。已有进程环境变量优先。请在干净环境运行，避免其他 Harness 供应商配置干扰。

```bash
python -m uvicorn datapilot.app:app --host 127.0.0.1 --port 8000 --workers 1
```

Windows 将以上及下文 python 替换为 .\.venv-dp\Scripts\python.exe。在 Linux 服务器上运行时，可在本机用 ssh -L 8000:127.0.0.1:8000 用户名@服务器地址 转发。浏览器访问 http://127.0.0.1:8000 。

上传 example.csv，输入“按 region 汇总 revenue，按总额降序展示，给出最高地区及其占比，绘制柱状图”。预期 East 2750、West 2100、North 1630，总计 6480。检查事件、表格、图片和下载包。保存带 #任务ID 的地址可在同一服务上重新查看。

## 架构与执行路径

- datapilot/app.py 接收 POST /api/jobs，multipart 字段 file、question。UTF-8 CSV 最大 4 MiB，最多 10 万行、128 列、50 万单元格。UUID 隔离目录，单进程最多同时执行两个任务，含等待最多十个，执行限时十分钟。
- datapilot/agent.py 每任务创建独立 Harness 工作区，使用 state 后端和空工具许可列表，通过 ChatRequest 和 manager.stream 接收模型文本。每轮显式传入数据概况、需求及必要的历史代码和反馈。平台控制工具调用与验收。模型提出三项具体计划及统计检查，后端维护进度。三项分析步骤合并为一次脚本执行，进度按阶段显示。
- datapilot/pipeline.py 计划和代码各最多尝试三次。服务端捕获退出码、标准输出前 8 KiB、标准错误末 8 KiB 和验收错误供模型修正。只有通过复验的版本会被发布。
- datapilot/sandbox.py 通过 Docker CLI 将原始数据和脚本经标准输入送入容器。worker.py 在 /work 运行，非 root、禁网、根文件系统只读，临时工作区限额，不挂载宿主目录或 Docker socket。每次调用都使用新容器，脚本限时 60 秒。无 Docker 时不会在宿主执行模型代码。
- datapilot/checks.py 检查结果 CSV、PNG、报告和原始行数，从原始 CSV 独立复算计划选定的 1–8 个结果单元格。支持等值分组过滤和 sum、mean、min、max、median、count、distinct。全新容器重跑后比较三份产物的完整字节。随机性、时间戳和不稳定排序可能导致拒收。复验无法保证所有自然语言结论、图意或模型选择的验收条件正确。
- GET /api/jobs/{id}/events 为 SSE，支持 Last-Event-ID。事件包括 model、tool、result、error、progress、done、failed、status。GET /api/jobs/{id}/files/{name} 只开放已发布清单。reproduce.zip 包含输入、脚本、依赖、图表、结果表、报告和核验记录。审阅代码后在隔离环境复现。

## 测试

```bash
python -m pytest -q
TEST_DOCKER=1 python -m pytest -q -k test_container
TEST_LIVE=1 python -m pytest -q -k test_live
```

默认测试替换模型和容器，不调用外部服务。第二条用真实镜像执行固定脚本，第三条调用真实模型和 Docker，可能产生费用。PowerShell 通过 $env:TEST_DOCKER="1" 或 $env:TEST_LIVE="1" 设置开关。以上为待执行的验收步骤。

## 运行边界

仅用于受信任的单用户环境，未提供账号、租户权限或公网防护。任务地址具有访问能力，请勿分享。不要对公网直接开放，也不要用多 worker。进程重启后可查看已完成记录，未完成任务需重新提交。.data 保存上传文件、模型输出、失败脚本和结果，按需在停服后清理。列名、样本、错误日志等可能包含敏感内容，提交前先脱敏。模型生成的脚本、表格和结论均需审阅。对于不可信用户应使用独立隔离的执行节点并增加认证、请求体限制、配额及清理策略。
