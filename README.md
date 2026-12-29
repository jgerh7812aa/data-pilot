# DataPilot

单用户数据分析工作台。FastAPI 提供 Web API 和静态前端，浏览器无须安装 Node。后端通过 Git 依赖安装 [nexus-harness](https://github.com/ssxfc/nexus-harness) 的 docker 扩展，固定提交 649b83fe77881c25978571a7a957ea5a7c854742。

## 启动

在项目根目录执行。推荐 Linux、Python 3.12、Git 和 Docker Engine。运行用户需要 Docker 权限，首次安装需要访问 GitHub、PyPI 和 Docker 镜像源。Windows 使用 Docker Desktop Linux 容器模式，使用 py -3.12 -m venv .venv-dp 建环境，以下 python 换成 .\.venv-dp\Scripts\python.exe。

```bash
python3.12 -m venv .venv-dp
source .venv-dp/bin/activate
python -m pip install -U pip
python -m pip install -e ".[test]"
docker build -t datapilot-python:2 .
cp -n .env.example .env
```

编辑 .env，填入 OPENAI_API_KEY、OPENAI_BASE_URL 和 OPENAI_MODEL_NAME。模型需支持多轮工具调用和流式输出。环境变量优先。升级旧版本请重新安装依赖、重建镜像并更新 DATAPILOT_IMAGE=datapilot-python:2。旧镜像中的 worker 入口与 Harness 的长驻容器不兼容。旧版任务事件格式也有变化，建议为新版指定新的 DATAPILOT_DIR。

```bash
python -m uvicorn datapilot.app:app --host 127.0.0.1 --port 8000 --workers 1
```

打开 http://127.0.0.1:8000 。在远端运行时可用 ssh -L 8000:127.0.0.1:8000 用户名@服务器地址 转发。点击“载入示例”后开始分析。示例来自 datapilot/static/example.csv，East 2750、West 2100、North 1630，总额 6480。首页为静态样例。提交后根据真实 SSE 事件展示，保存带任务 ID 的页面地址可以回看。

## 从请求到交付

1. datapilot/app.py 接收 POST /api/jobs，multipart 字段 file 和 question。仅支持 UTF-8 CSV，最多 4 MiB、10 万行、128 列、50 万单元格。单进程最多同时运行两个任务，含等待最多十个，执行超时十分钟。
2. pipeline.analyze 创建任务级 Verifier。agent.run_agent 用 HarnessAgentConfig 打开 todos_enabled，注册 verify_analysis，配置 docker 后端。通过 entry.agent.backend.upload_files 上传输入。每个任务独立 Manager、容器、thread_id、目录。
3. HarnessAgentManager.stream 驱动一个 Agent 会话。TodoListMiddleware 提供 write_todos。模型用 ls、read_file、write_file、edit_file、execute 探索数据、生成、运行和修改脚本。工具消息直接进入后续模型上下文。退出码可从工具消息 artifact 获取时展示。DockerSandbox 合并 stdout 和 stderr。受递归上限 100 和总超时约束，实际纠错次数由 Agent 决定。
4. verification.Verifier.tool 返回 LangChain 工具 verify_analysis。它通过 Harness 有界读取脚本和产物，用新 DockerSandbox 只上传原始输入及脚本，重新执行，复算选定单元格，核对 PNG、报告、CSV 及三项产物的完整字节。失败返回 ToolMessage 供模型继续修复。通过时保存复验快照。Agent 结束后只发布通过的快照。若从未通过或最后一次复验失败，不发布文件。容器通过 auto_remove 和关闭 Manager 回收。
5. checks.py 支持等值过滤后的 count、distinct、sum、mean、min、max、median。模型选择 1–8 个统计单元格，无法覆盖全部语义和图表正确性。不要使用随机时间戳或不稳定排序。
6. GET /api/jobs/{id}/events 返回 SSE，支持 Last-Event-ID。事件为 status、progress、model、tool、result、error、done、failed。前端展示 Harness 原始任务状态。GET /api/jobs/{id}/files/{name} 仅允许下载已发布的文件。复现 ZIP 含原始数据、脚本、依赖、报告、图表、表格和核验记录。

## 历史记录

顶部“历史记录”可按问题、原文件名、任务 ID 和反馈摘要搜索，左侧展示最近四条分析。打开旧任务会回放已保存的事件，不会重新调用模型。任务运行期间刷新也能继续接收事件。服务重启后未完成的任务会显示为中断。

GET /api/jobs 按提交时间倒序列出当前 DATAPILOT_DIR 下的分析。每个任务的 job.json 保存问题、文件名、提交时间、状态和反馈摘要，events.jsonl 保存执行反馈，result.json 保存成功结果。旧任务尽量从结果和日志恢复，无法补回从未保存的问题。升级时请沿用原数据目录，服务账户需有读写权限。所有能访问该服务的人均可浏览全部记录和下载已交付文件，请仅供单用户私有访问。

## 测试

```bash
python -m pytest -q
TEST_DOCKER=1 python -m pytest -q -k test_docker
TEST_LIVE=1 python -m pytest -q -k test_live
```

默认测试使用真实请求类型和 LangChain 工具，替换 Manager 和 DockerSandbox。第二条使用真实 Harness 沙箱，第三条需要可用模型和 Docker，可能产生费用。以上为待执行步骤。

## 运行边界

仅供受信任的单用户使用。Docker 禁网，镜像使用非 root 用户，无宿主挂载，容器内存 768 MiB、CPU 1 核、进程数上限 64、命令超时 60 秒。当前 Harness Docker 后端未提供只读根文件系统和磁盘限额配置，需在部署层限制磁盘与 Docker 权限。服务未实现登录、租户隔离或公网防护。进程重启不能续跑，异常停机后需检查残留容器。工作目录保存文件和模型事件，任务地址可访问结果，勿公开分享。数据样本、工具结果和日志可能发送给模型，提交前请脱敏。仅在隔离环境复现，经审阅再运行脚本。
