# Digital-Worker 数字员工平台技术方案

MVP 0.2 可在本地单工作区运行。配置并启用员工后，可导入业务文档、选择检索范围并指派知识问答，随后在运行记录中核对答案和引用。首页计数取自后端。原有 18 页静态原型保存在 `digital-workforce-prototype/`，供后续模块核对交互。

## 需求与本期边界

| 需求依据 | 当前可用 | 下一阶段接入点 |
| --- | --- | --- |
| [员工团队](digital-workforce-prototype/员工团队-需求.md) | 目录筛选、员工草稿、带版本校验的配置编辑、启停及答复要求 | 模板、工具授权审批、完整配置版本历史与审计 |
| [能力中心](digital-workforce-prototype/能力中心-需求.md) | 已接入能力的只读目录 | 技能发布、MCP 发现、白名单和调用质量 |
| [模型配置](digital-workforce-prototype/模型配置-需求.md) | 供应商和模型注册，官方 API 与兼容中转站，真实健康检查和文本试跑 | 生产模型路由、预算、降级与用量归集 |
| [知识库与 RAG](digital-workforce-prototype/RAG-需求.md) | 本地批量选择文件，逐文件导入和反馈；按文档召回、版本与片段引用 | 后台智库同步、权限指纹、原文回跳、关键词召回与重排 |
| [平台原型总览](digital-workforce-prototype/README.md) | 指挥中心和最近 50 次已指派问答的运行记录 | 通用任务编排、审批、接入渠道、租户与治理 |

## GitHub 项目调研

| 项目与一手资料 | 可借鉴的设计 | 在 Digital-Worker 中如何使用 |
| --- | --- | --- |
| [LangChain-Chatchat 项目说明](https://github.com/chatchat-space/Langchain-Chatchat/blob/master/README_en.md) | 中文本地知识库问答，把应用和模型推理服务分开部署 | FastAPI 管理文档版本，Ollama 单独运行；分别调用嵌入模型和聊天模型 |
| [Dify 知识检索节点](https://github.com/langgenius/dify-docs/blob/main/en/self-host/use-dify/nodes/knowledge-retrieval.mdx) | 检索节点把命中文段作为下游模型的上下文 | 召回测试和问答共用一个检索函数，界面可以单独检查片段和分数 |
| [RAGFlow Agent 工作流](https://github.com/infiniflow/ragflow/blob/main/docs/guides/agent/agent_workflow/basic_component.md) | Agent 能与知识检索组件组合，工具调用可以作为独立步骤 | 本期只编排本地知识问答；后续工具执行节点前接授权、风险判定和审批记录 |

以上项目用于架构对照。本项目的运行依赖列在前后端依赖清单中。

## 组件与数据流

```mermaid
flowchart LR
    UI[Vue 3 / Element Plus] --> API[FastAPI]
    API --> DB[(MySQL 员工与生效版本)]
    API --> CACHE[(Redis 员工目录与文档列表缓存)]
    API --> P{文件类型}
    P -->|PDF| M[MinerU pipeline]
    P -->|TXT / Markdown| D[Docling]
    M --> C[正文切片]
    D --> C
    C --> E[Ollama bge-m3]
    E --> V[(Docker Desktop Milvus)]
    API --> R[向量检索]
    R --> E
    R --> V
    API --> G[LangGraph 问答]
    G --> R
    G --> L[LangChain ChatOllama]
```

- **前端**使用 Vue 3 单文件组件、Element Plus 和 Vite。六个入口支持 hash 导航。开发服务器将 `/api` 转发至后端。
- **后端**在 `backend/app/main.py` 注册 HTTP 契约；`db.py` 维护 MySQL 事务，`cache.py` 缓存目录读取，`parsers.py` 实现解析分流，`rag.py` 管理索引与召回，`agent.py` 编排问答。接口定义随代码生成于 `/docs`。
- **文档处理**按文件名识别本地来源，通过 SHA-256 比对文件和解析正文。相同文件跳过，正文相同复用索引。TXT 与 Markdown 经 Docling 的 Markdown 输入接口统一导出正文。PDF 在独立临时目录内执行 MinerU 并读取 Markdown 结果。[Docling](https://github.com/docling-project/docling) · [MinerU 2.7.6](https://pypi.org/project/mineru/2.7.6/)
- **索引与一致性**以 800 字符为窗口、100 字符为重叠，调用 Ollama 批量嵌入，校验每条向量为 1024 维。Milvus 使用 COSINE 和确定性的片段主键。全部分批 upsert 成功后才更新 MySQL 生效版本；检索只查询生效版本。旧向量和失败批次残留的回收留待后台任务实现。[Ollama embed API](https://docs.ollama.com/api/embed) · [Milvus 2.4 集合接口](https://milvus.io/api-reference/restful/v2.4.x/v2/Collection%20%28v2%29/Create.md)
- **缓存一致性**。员工目录与文档列表分别使用 Redis 键 `openstaff:v1:<资源>:<版本>`，默认有效期 60 秒。每次列表读取先从 MySQL 获取当前版本；命中时从 Redis 返回完整列表。员工创建、文档版本切换与相应目录版本更新在同一个 InnoDB 事务中提交。并发读即使晚些回填旧版本，也只会写入即将过期的旧键。Redis 离线时列表直接从 MySQL 返回，检索时的生效版本也直接读取 MySQL。
- **问答**使用 LangGraph 的检索和回答两个节点。无命中时直接返回空结果；有命中时使用 LangChain 的 ChatOllama 生成带编号的答案，API 同时返回原始命中列表。聊天模型可独立替换，`bge-m3` 专用于向量化。
- **运行记录**。指定启用员工后，系统将其姓名、配置版本、模型、问题、检索范围及结果快照保存到 MySQL。停用会拒绝新指派，已开始的问答按启动时的配置执行。服务重启时将中断的运行标记为失败。直接问答适合临时检索，只有员工指派写入历史。
- **隔离范围**为本机、单用户、单进程开发。多租户部署前应在文档检索、片段引用、员工管理和工具执行入口接入统一身份、ACL、审批与审计。

## 本机启动

以下 PowerShell 命令从项目根目录执行。前端已用 Node 22.22 验证。后端可使用 Python 3.11 或 3.12 创建独立环境；本次文本链路实际运行在已有的 Python 3.13 环境。

**准备 MySQL 与 Redis**
    
本机项目使用 Docker Compose 启动专用 MySQL 8.4，数据保存在卷 `openstaff_mysql-data`；复用 Docker Desktop 上已有的 Redis（宿主端口 16379）和 Milvus（19531）。从根目录运行以下命令。首次运行时生成应用数据库密码，后续启动沿用同一个本地 `.env`。

```powershell
if (!(Test-Path .env)) {
    python -c "from pathlib import Path; import secrets; Path('.env').write_text('MYSQL_PASSWORD=' + secrets.token_hex(32) + chr(10), encoding='ascii')"
}
docker compose up -d --wait mysql
```

如需复用其他 MySQL 8.4 实例，可预先创建 utf8mb4 数据库和拥有该库建表及读写权限的应用账户，在根目录 `.env` 填入下表的连接参数后直接启动后端。FastAPI 启动时建立缺少的表。既有员工记录以版本 1 的草稿状态呈现。新的开发机需另行提供可连接的 Redis；连接参数支持带凭据的 Redis URL。

**终端一 · 后端**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-text.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

仅开发目录、API 和模型配置时，可安装较轻的 `backend/requirements.txt`。带文档导入时使用上面的文本依赖清单。

**终端二 · 前端**

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev
```

打开 [工作台](http://127.0.0.1:5173/) 或 [API 文档](http://127.0.0.1:8000/docs)。前端生产构建命令为 `npm.cmd run build`；部署静态产物时将同源 `/api/` 代理至 FastAPI。

**PDF 解析器**

当前适配器使用 MinerU **2.x** 的本地 CLI。从根目录用 Python 3.11 建立独立环境，将下列环境变量设在启动后端的终端中。首次解析还需准备对应的 pipeline 模型权重。安装后可以在「知识库 · RAG」导入 PDF，检查解析器、片段数及召回正文。

```powershell
py -3.11 -m venv .venv-mineru
.\.venv-mineru\Scripts\python.exe -m pip install "mineru[pipeline]==2.7.6"
$env:MINERU_BIN = (Resolve-Path .\.venv-mineru\Scripts\mineru.exe).Path
```

**连接与存储**

| 环境变量 | 默认值 | 用途 |
| --- | --- | --- |
| `MILVUS_URI` | `http://127.0.0.1:19531` | 实机容器 `edu_agent_milvus`，镜像 2.4.0，映射到容器内 19530 |
| `MILVUS_TOKEN` | 空 | 启用鉴权时由服务端读取 |
| `OPENSTAFF_COLLECTION` | `openstaff_local_bgem3_v1` | 项目专用集合，首次入库时创建；应与元数据库配套使用 |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Ollama 服务，需具备 `bge-m3`；缺失时在服务所在机器执行 `ollama pull bge-m3` |
| `OLLAMA_CHAT_MODEL` | `qwen2.5:7b` | 已在本机发现的问答模型；可换为 Ollama 已安装的聊天模型 |
| `MYSQL_HOST`、`MYSQL_PORT` | `127.0.0.1`、`13306` | 应用元数据库地址 |
| `MYSQL_DATABASE`、`MYSQL_USER` | 均为 `openstaff` | 数据库名和专用账户 |
| `MYSQL_PASSWORD` | 通过本地 `.env` 配置 | 应用账户密码；已有持久卷的密码需在 MySQL 中轮换 |
| `REDIS_URL` | `redis://127.0.0.1:16379/0` | 复用本机 Redis，使用 Digital-Worker 专用键前缀 |
| `OPENSTAFF_CACHE_TTL` | `60` | 目录缓存有效期，单位秒，须为正整数 |
| `MINERU_BIN` | `mineru` | 2.x CLI 名称或可执行文件绝对路径 |

环境变量在后端启动前设置。开发态从宿主机访问已运行的 Docker Desktop 服务；以后端容器方式运行时，宿主机地址可改为 `host.docker.internal`。本期索引写入锁在进程内生效，开发服务器使用一个 worker。

## API 与联调结果

接口统一使用 `/api/v1` 前缀。

| 方法与路径 | 作用 |
| --- | --- |
| `GET /health` | FastAPI 存活检查 |
| `GET /agents`、`POST /agents`、`PUT /agents/{id}` | 查询目录、创建草稿、按配置版本编辑或启停 |
| `GET /models`、`GET /capabilities` | 当前模型与能力目录 |
| `POST /models/check` | 按用途执行真实模型探测，逐项返回结果和耗时 |
| `GET /model-providers`、`POST /model-providers`、`PUT /model-providers/{id}` | 查询、接入和编辑供应商及凭据状态 |
| `POST /models`、`PUT /models/{id}` | 注册和编辑供应商模型，包括启停 |
| `POST /models/{id}/check`、`POST /models/{id}/trial` | 探测指定模型；试跑接受 `prompt` 和 `max_tokens`，返回正文、实际模型、Token 与耗时 |
| `GET /knowledge/documents`、`POST /knowledge/documents` | 有效文档列表、单文件入库；multipart 字段名为 `file` |
| `POST /knowledge/search` | 请求包含 `question`、可选的 `top_k` 和限定文件名的 `source`，返回命中和本次耗时 |
| `POST /knowledge/ask` | 同样支持 `source`，可携带 `agent_id` 指派已启用员工并返回 `run_id` |
| `GET /runs`、`GET /runs/{id}` | 查看最近 50 次指派记录与指定记录的答案和引用 |

本次切换前核对了本机旧 SQLite 文件，其中员工和文档均为 0 条。已使用 MySQL 8.4、Redis、Ollama 和独立 Milvus 测试集合验证员工写入、目录缓存命中与 TTL、数据写入后的缓存版本切换，以及模拟 Redis 连接失败时回源 MySQL。文本链路验证了 TXT 入库、重复上传跳过、同名文档正文变化后重新入库，以及检索只返回当前版本。测试记录和测试集合已清理。此前已验证 LangGraph 带引用问答和前端构建；真实 PDF 解析仍需准备 MinerU 可执行文件。

MVP 0.2 在独立 MySQL 与 Milvus 集合上验证了旧员工兼容、配置冲突检查、停用拒绝指派、TXT 与 Markdown 导入、指定文档召回、员工问答结果存档及失败记录。Ollama 的两种模型探测通过。

## 外部模型接入

在「模型配置 → 供应商」选接入预设或自定义中转站，填写接口前缀和供应商颁发的 API Key。随后在该供应商下添加模型，填写控制台有权调用的 API 模型 ID，先检查再试跑。可为同一供应商登记多个模型。

| 接入类型 | 协议 | Base URL |
| --- | --- | --- |
| Claude 官方 | Anthropic Messages | `https://api.anthropic.com/v1`。[接口文档](https://platform.claude.com/docs/en/api/messages/create) |
| OpenAI 官方 GPT 与可用的 Codex 系列模型 | OpenAI Responses | `https://api.openai.com/v1`。按账号可用模型注册。[模型目录](https://developers.openai.com/api/docs/models/all) · [Responses 文档](https://developers.openai.com/api/reference/resources/responses/methods/create) |
| DeepSeek 官方 | OpenAI 兼容 Chat Completions | `https://api.deepseek.com`。[接入文档](https://api-docs.deepseek.com/) |
| 阿里云百炼 Qwen | OpenAI 兼容 Chat Completions | 阿里云百炼工作空间的 `/compatible-mode/v1` 前缀。预设使用北京通用域名，实际按账号地域填写。[接入文档](https://www.alibabacloud.com/help/en/model-studio/compatibility-of-openai-with-dashscope) |
| 自定义中转站 | 由中转站支持的接口决定 | 填写中转站公布的 Base URL 前缀；模型 ID 使用中转站公布的名称。Chat Completions 可按服务选择 `max_tokens` 或 `max_completion_tokens`。 |

供应商 API Key 由后端加密后存入 MySQL。默认密钥文件为 Git 忽略的 `backend/data/model-credentials.key`，第一次保存凭据时生成。也可通过 `OPENSTAFF_MODEL_KEY` 指定 Fernet 密钥，并在迁移时同时保留业务库与解密密钥。读取接口仅返回凭据是否已配置。修改连接地址或协议时，需重新填写或清除旧 Key。

试跑只发起一次指定模型的文本调用，显示上游报告的模型和 Token 计数。知识库目前仍按本地 Ollama 工作流执行。健康检查会向启用的模型发送最小测试请求，外部供应商可对此计费。

## 能力中心 MVP

「能力中心」提供七类目录。「治理与维护」下可分别打开白名单、审批和调用记录。后端启动时在 MySQL 初始化能力目录。存量员工默认没有授权，可通过「员工团队 → 白名单」逐项确认授权。已明确需要全库问答的员工可使用「授予只读问答组合」，该操作会授权引用问答、全部文档检索、嵌入模型和本地聊天模型。限定文档时请逐项授权并为搜索指定文档。员工调用绑定生效版本，发布新版本后需为它重新授权。

通过「登记能力版本」可发布带答复指令的问答技能，或接入使用 Streamable HTTP 的 MCP 服务。MCP 服务发布后逐项审核发现的工具。调用需要员工白名单和风险上限均匹配，L2 工具按提交的参数逐次审核，执行前复核授权。L3–L4 在单用户模式下阻断。记忆、插件和没有执行适配器的目录条目可登记版本与授权。供应商模型从现有模型配置同步，员工问答使用本地 Ollama。

## 后续实现顺序

1. **知识接入**。将上传接口的同步处理拆为后台批次任务，记录逐文件进度、失败阶段和成功版本。接智库时以稳定的外部文档 ID 替代本地文件名，明确删除事件和权限变更的同步口径。
2. **检索验收**。在关键词和向量检索两路执行相同的租户及权限过滤，合并去重后重排。保存标题、页码或原文位置，为引用跳转做实时权限复核。用一组固定问题评估召回质量，再确定 Top K、切片长度和 p95 的统计窗口。
3. **员工执行**。把员工草稿扩为可发布的配置版本，继续接入员工自选模型、预算和通用任务调度，并扩展审批角色及执行适配器。
