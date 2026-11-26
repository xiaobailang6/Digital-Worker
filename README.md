# Digital-Worker 数字员工工作台

Digital-Worker 是本机、单用户、单进程运行的数字员工工作台。你可以导入业务文档，指派已启用且获授权的员工回答问题，再从运行记录核对答案和引用片段。

## 已有功能

| 模块 | 可以做什么 |
| --- | --- |
| 指挥中心 | 从实际员工目录和文档列表汇总工作区计数。 |
| 员工团队 | 创建员工草稿，编辑角色和答复要求，启用或停用员工。更新配置时校验版本，停用后停止接收新指派。 |
| 知识库 · RAG | 批量选择 PDF、UTF-8 TXT 或 Markdown，逐文件查看导入结果。可按文档测试召回，直接问答或指派员工问答。单文件上限为 8 MiB。 |
| 运行记录 | 查看最近 50 次员工问答的状态、答案和引用。 |
| 能力中心与治理 | 登记并审核发布问答技能和 Streamable HTTP MCP 服务，审核已发现的工具，按能力版本配置员工白名单和风险上限，查看审批及调用记录。MCP 工具的 L2 调用逐次审批，L3 和 L4 调用在单用户模式下阻断。 |
| 模型配置 | 接入官方 API 或兼容中转站，注册模型、执行健康检查和文本试跑。知识库问答使用本地 Ollama。 |

后台智库同步、多租户 ACL、生产模型路由和通用任务调度属于后续工作。

## 界面预览

### 员工团队

![员工团队页面，展示员工状态筛选与员工卡片](docs/screenshots/employee-team.png)

### 能力中心

![能力中心页面，展示能力分类与技能目录](docs/screenshots/capability-center.png)

## 本机启动

下面的命令均从仓库根目录在 PowerShell 执行。准备 Python 3.11 或 3.12、Node.js 20.19+（20.x）或 22.12+、npm 和 Docker Compose。

### 1. 启动 MySQL

首次启动时创建本地 `.env`，已有文件时沿用原配置。MySQL 默认监听本机 `13306` 端口，数据保存在 Docker 卷中。

```powershell
if (!(Test-Path .env)) {
    python -c "from pathlib import Path; import secrets; Path('.env').write_text('MYSQL_PASSWORD=' + secrets.token_hex(32) + chr(10), encoding='ascii')"
}
docker compose up -d --wait mysql
```

Compose 配置提供 MySQL。使用知识库时，请另外运行 Milvus 和 Ollama。Redis 用于目录缓存。各服务的连接地址可在根目录 `.env` 中调整。

| 服务 | 默认地址 | 用途 |
| --- | --- | --- |
| Redis | `REDIS_URL=redis://127.0.0.1:16379/0` | 缓存员工和文档目录。连接失败时回源 MySQL。 |
| Milvus | `MILVUS_URI=http://127.0.0.1:19531` | 存储文档向量。首次入库时创建默认集合 `openstaff_local_bgem3_v1`。 |
| Ollama | `OLLAMA_BASE_URL=http://127.0.0.1:11434` | 使用 `bge-m3` 嵌入，使用 `OLLAMA_CHAT_MODEL` 指定的模型生成回答，默认 `qwen2.5:7b`。 |

如缺少模型，在运行 Ollama 的机器上执行 `ollama pull bge-m3` 和 `ollama pull qwen2.5:7b`，也可以将聊天模型配置为该服务已安装的模型。

### 2. 启动后端

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-text.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --workers 1
```

`requirements-text.txt` 包含 TXT 和 Markdown 导入所需的 Docling。PDF 导入还需安装 MinerU 2.x、准备 pipeline 模型权重，并在启动后端前设置 `MINERU_BIN`。安装步骤和其他环境变量见 [技术方案](tech.md)。

### 3. 启动前端

另开一个 PowerShell 窗口，从仓库根目录执行。

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run dev
```

打开 [工作台](http://127.0.0.1:5173/) 或 [FastAPI 接口文档](http://127.0.0.1:8000/docs)。前端开发服务器将 `/api` 转发到 `127.0.0.1:8000`，业务接口使用 `/api/v1` 前缀。

## 试一次员工问答

1. 在「知识库 · RAG」导入一份包含已知信息的 UTF-8 TXT 或 Markdown 文件。导入成功后，选中文档并点「管理员测试召回」，核对是否命中预期片段。
2. 在「员工团队」创建并启用一名员工。
3. 从该员工行进入「白名单」，点「授予只读问答组合」，授权引用问答、全库检索、嵌入和本地聊天模型。如果只允许读取某份文档，逐项配置授权，并将「知识片段召回」的检索范围设为该文件。
4. 回到「知识库 · RAG」，选择文档和执行员工，点「指派员工问答」。打开「查看运行记录」，核对状态、答案与引用片段。

## 开发与验证

- [frontend/src](frontend/src/) 包含 Vue 3、Element Plus 页面和 hash 导航。请求统一通过 [api.js](frontend/src/api.js) 发出。
- [backend/app](backend/app/) 包含 FastAPI 路由、MySQL 事务、Redis 缓存与 RAG 链路。召回和 LangGraph 问答共享检索函数，向量写入完成后才更新 MySQL 中的生效版本。

启动前后端后，可检查开发代理并构建前端。

```powershell
Invoke-RestMethod http://127.0.0.1:5173/api/v1/health
npm.cmd --prefix frontend run build
```

运行能力中心的集成测试前，将 `MYSQL_DATABASE` 指向已创建的独立 `*_test` 数据库，并为应用账户配置该库的建表和读写权限。测试入口见 [test_capabilities.py](backend/tests/test_capabilities.py)。

```powershell
$env:PYTHONPATH = 'backend'
.\.venv\Scripts\python.exe -m unittest discover -s backend/tests
```

技术选型、完整连接配置和既往联调记录见 [tech.md](tech.md)，仓库开发和验收约定见 [AGENTS.md](AGENTS.md)。静态原型和模块需求保存在本地的 `digital-workforce-prototype/`，该目录由 Git 忽略。
