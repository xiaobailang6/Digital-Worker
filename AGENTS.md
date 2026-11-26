# Digital-Worker 仓库开发指南

本指南适用于整个仓库。当前交付面是本机、单用户、单进程的数字员工工作台。修改功能前，先读对应模块的验收场景，再沿实际页面、API 和存储路径核对行为。原型中的员工数、费用、调用量等是演示数据；正式页面从后端读取实际值。技术选型、环境变量和既往联调结果见 [tech.md](tech.md)，18 页原型的导航和跨模块关系见[原型总览](digital-workforce-prototype/README.md)。

## 按需求定位改动

| 模块与需求 | 当前入口与能力 | 扩展该模块时应保留的业务规则 |
| --- | --- | --- |
| [员工团队](digital-workforce-prototype/员工团队-需求.md) | `Employees.vue`、`/api/v1/agents`；员工目录、草稿、配置编辑和启停 | 发布配置时核对版本，待审配置单独保存；停用员工后停止分派新任务。 |
| [能力中心](digital-workforce-prototype/能力中心-需求.md) | `App.vue`、`/api/v1/capabilities`；只读能力目录 | 技能发布、MCP 接入和员工授权分别生效。执行工具前由服务端检查白名单、风险和所需审批，记录实际调用结果。 |
| [模型配置](digital-workforce-prototype/模型配置-需求.md) | `ModelSettings.vue`、`/api/v1/models` 和 `/api/v1/model-providers`；管理供应商和模型、按能力检查、试跑 | 健康检查按模型能力发起真实请求。生产路由先满足数据驻留，再匹配任务和预算；降级沿用授权与预算。沙箱按用户选定的模型试跑。 |
| [知识库与 RAG](digital-workforce-prototype/RAG-需求.md) | `Knowledge.vue`、`/api/v1/knowledge/*`；本地多文件导入、按文档召回和引用问答 | 接入智库批量同步时记录逐文件结果，失败项可重试。扩展双路召回时先按可见范围过滤候选，再合并、去重、重排；打开原文时复核权限。 |

指挥中心从员工目录和文档列表汇总计数。MVP 支持本地多文件导入、按文档召回、只读员工问答和运行记录。批量智库同步、多租户 ACL、通用任务调度和审批链属于后续工作。涉及需求中标为待确认的口径时，保留其状态，例如当前召回只展示本次耗时，p95 需要明确定义的多次检索样本。

## 代码入口

- 前端使用 Vue 3 单文件组件、Element Plus 和 Vite。页面与 hash 导航位于 [frontend/src](frontend/src)，请求复用 [api.js](frontend/src/api.js) 的 `/api/v1` 前缀。静态原型位于 [digital-workforce-prototype](digital-workforce-prototype)，供交互对照。
- 后端使用 FastAPI。在 [main.py](backend/app/main.py) 定义路由、请求约束与响应，在 [db.py](backend/app/db.py) 管理 MySQL 事务，在 [cache.py](backend/app/cache.py) 处理列表缓存。连接参数由 [config.py](backend/app/config.py) 读取；密码和令牌保存在本地环境或被 Git 忽略的根目录 `.env` 中。
- 文档格式分流在 [parsers.py](backend/app/parsers.py)，切片、嵌入、索引与检索在 [rag.py](backend/app/rag.py)。修改 Agent 时沿用 [agent.py](backend/app/agent.py) 的 LangGraph 工作流与 LangChain 模型调用。召回测试与问答共享检索函数，回答中的编号对应本次返回的命中列表。

## 存储与检索约定

1. **MySQL 8.4 保存业务事实。** 员工、文档指纹、生效版本及目录缓存版本写入 InnoDB。影响列表的业务写入与对应缓存版本推进在同一事务内提交。向量召回使用从 MySQL 读取的生效版本。
2. **Redis 缓存员工目录和文档列表。** 保持键格式 `openstaff:v1:<资源>:<版本>`，默认 TTL 为 60 秒。缓存未命中时，把同一 MySQL 快照中的列表写回对应版本键。Redis 不可用时回源 MySQL。这样并发读取即使延迟回填，也不会污染新版本。
3. **解析与嵌入按用途分流。** PDF 走 MinerU 2.x pipeline，UTF-8 TXT 和 Markdown 走 Docling。当前使用 800 字符窗口、100 字符重叠，Ollama 的 `bge-m3` 输出 1024 维向量，Milvus 使用 COSINE。聊天模型通过 `OLLAMA_CHAT_MODEL` 配置。调整向量模型或维度时，为已有文档安排兼容的集合与重建步骤。
4. **索引写完再发布版本。** 以最近成功的文件指纹为基准。文件相同则跳过解析，重新解析后正文相同则复用切片；正文变化时使用确定性的片段主键分批 upsert。所有批次成功后才发布 MySQL 生效版本。当前入库锁在进程内，运行后端时使用一个 worker。

## 本机运行与验证

从仓库根目录使用 PowerShell。首次开发按 [tech.md](tech.md) 准备 `.env`、Python 环境和依赖。根目录 [compose.yaml](compose.yaml) 启动项目专用 MySQL，默认端口为 `13306`；复用现有 Redis（`16379`）、Milvus（`19531`）和 Ollama（`11434`）。

```powershell
# 终端一
docker compose up -d --wait mysql
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000

# 终端二
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run dev
```

按改动范围选择验证场景：

- **页面或 API**：前端执行 `npm.cmd --prefix frontend run build`，通过工作台操作实际功能。用 `Invoke-RestMethod http://127.0.0.1:5173/api/v1/health` 检查开发代理，用后端 `/docs` 核对接口契约。
- **数据库或缓存**：创建员工并刷新目录，检查提交后立即可见；连续读取验证 Redis 命中与 TTL。用模拟连接失败验证回源，避免中断共享 Redis 服务。
- **模型配置**：添加供应商和模型后重新加载目录，确认 API 响应只显示凭据状态。用本地服务或模拟上游验证各协议的请求路径、鉴权、错误提示及试跑用量字段。
- **入库或检索**：用独立测试数据库与配套的 `OPENSTAFF_COLLECTION` 验证首次导入、重复上传、同名文件更新及失败重试。检查召回片段属于当前生效版本，问答引用能对应片段；空问题、空库和解析失败要有可辨认的反馈。
- **PDF**：先准备 `MINERU_BIN` 和 pipeline 模型权重，再用真实 PDF 核对正文与召回。现有联调记录覆盖 TXT；真实 PDF 的验证状态见 [tech.md](tech.md)。
