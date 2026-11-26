from contextlib import asynccontextmanager
from pathlib import Path
from time import perf_counter
from typing import Annotated

import httpx
from fastapi import APIRouter, FastAPI, HTTPException, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints

from . import capabilities, employees, models, rag, runs
from .cache import cached_list
from .db import initialize


@asynccontextmanager
async def lifespan(app):
    initialize()
    yield


app = FastAPI(title="Digital-Worker 数字员工平台", version="0.2.0", lifespan=lifespan)
api = APIRouter(prefix="/api/v1")
api.include_router(employees.router)
api.include_router(runs.router)
api.include_router(models.router)
api.include_router(capabilities.router)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    if request.url.path == "/api/v1/runs/order-review":
        return JSONResponse(status_code=422, content={"detail": "请选择执行员工并提交最多 100,000 字符的 CSV。"})
    if request.url.path.startswith("/api/v1/model-providers"):
        fields = "、".join(dict.fromkeys(str(error["loc"][-1]) for error in exc.errors()))
        return JSONResponse(status_code=422, content={
            "detail": f"请检查供应商配置字段：{fields}。Base URL 应为 HTTP(S) 接口前缀。",
        })
    return await request_validation_exception_handler(request, exc)


@app.exception_handler(httpx.HTTPError)
async def service_error(request, exc):
    upstream = exc.request.url
    return JSONResponse(status_code=503, content={"detail": f"调用 {upstream.host}:{upstream.port}{upstream.path} 失败，请检查服务和模型。"})


class Question(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    top_k: int = Field(default=3, ge=1, le=10)
    source: str | None = Field(default=None, min_length=1, max_length=255)


class AskQuestion(Question):
    agent_id: int | None = Field(default=None, gt=0)
    skill: str | None = Field(None, pattern=r"^[a-z][a-z0-9_.-]{1,79}$")


@api.get("/health")
def health():
    return {"status": "ok"}


@api.get("/knowledge/documents")
def documents():
    return cached_list("documents", "SELECT source, version, parser, chunks FROM documents ORDER BY source")


@api.post("/knowledge/documents")
def upload(file: UploadFile):
    source = Path((file.filename or "").replace("\\", "/")).name
    if len(source) > 255 or Path(source).suffix.lower() not in {".pdf", ".txt", ".md"}:
        raise HTTPException(415, "支持 PDF、UTF-8 TXT 和 Markdown 文件。")
    data = file.file.read(8 * 1024 * 1024 + 1)
    if len(data) > 8 * 1024 * 1024:
        raise HTTPException(413, "单个文件上限为 8 MiB。")
    if not data:
        raise HTTPException(422, "文件为空。")
    return rag.ingest(source, data)


@api.post("/knowledge/search")
def search(query: Question):
    start = perf_counter()
    hits = rag.search(query.question, query.top_k, query.source)
    return {"hits": hits, "elapsed_ms": round((perf_counter() - start) * 1000)}


@api.post("/knowledge/ask")
def ask(query: AskQuestion):
    from .agent import knowledge_graph
    return runs.execute_question(query, knowledge_graph())


app.include_router(api)
