from time import perf_counter
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from pymysql.err import IntegrityError

from . import rag
from .capability_store import sync_registered_models
from .config import CHAT, EMBED
from .db import database
from .model_gateway import generate, protect_key

router = APIRouter(tags=["模型配置"])


class ProviderSettings(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=80)
    protocol: Literal["openai_chat", "openai_responses", "anthropic"]
    base_url: str = Field(min_length=1, max_length=512)
    chat_token_field: Literal["max_tokens", "max_completion_tokens"] = "max_tokens"
    api_key: SecretStr | None = None
    clear_key: bool = False
    enabled: bool = True

    @field_validator("base_url")
    @classmethod
    def url_prefix(cls, url):
        prefix = url.rstrip("/")
        parsed = urlsplit(prefix)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None
                or not (parsed.port is None or 0 < parsed.port < 65536)
                or any(c.isspace() or c in "\\?#" or ord(c) < 32 for c in prefix)):
            raise ValueError("Base URL 应为 HTTP(S) 前缀，省略凭据、查询参数和片段。")
        if parsed.path.endswith(("/chat/completions", "/responses", "/messages")):
            raise ValueError("Base URL 请填写接口前缀，省略具体调用路径。")
        return prefix


class ModelSettings(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    provider_id: int = Field(gt=0)
    model_id: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=100)
    enabled: bool = True


class Trial(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    prompt: str = Field(min_length=1, max_length=12000)
    max_tokens: int = Field(default=1024, ge=32, le=8192)


PROVIDER_FIELDS = """
    p.id, p.name, p.base_url, p.protocol, p.chat_token_field, p.enabled,
    p.api_key_ciphertext IS NOT NULL AS has_key
"""
MODEL_FIELDS = """
    CAST(m.id AS CHAR) AS id, m.model_id, m.name, m.provider_id,
    p.name AS provider, p.protocol, m.enabled, p.enabled AS provider_enabled
"""
MODEL_TABLE = "FROM registered_models m JOIN model_providers p ON p.id=m.provider_id"


@router.get("/model-providers")
def list_providers():
    with database() as db:
        db.execute(f"""
            SELECT {PROVIDER_FIELDS},
                (SELECT COUNT(*) FROM registered_models WHERE provider_id=p.id) AS model_count
            FROM model_providers p ORDER BY p.id
        """)
        return list(db.fetchall())


def save_provider(settings, provider_id=None):
    clear = settings.clear_key
    key = settings.api_key.get_secret_value().strip() if settings.api_key else ""
    if key and (clear or len(key) > 4096 or any(ord(c) < 33 or ord(c) > 126 for c in key)):
        raise HTTPException(422, "API Key 含有无效字符，或同时选择了清除密钥。")
    ciphertext = protect_key(key) if key else None
    fields = (settings.name, settings.base_url, settings.protocol, settings.chat_token_field, settings.enabled)
    try:
        with database() as db:
            if provider_id is None:
                db.execute("""
                    INSERT INTO model_providers (name,base_url,protocol,chat_token_field,enabled,api_key_ciphertext)
                    VALUES (%s,%s,%s,%s,%s,%s)
                """, (*fields, ciphertext))
                provider_id = db.lastrowid
            else:
                db.execute("""
                    SELECT base_url,protocol,api_key_ciphertext FROM model_providers WHERE id=%s FOR UPDATE
                """, (provider_id,))
                old = db.fetchone()
                if old is None:
                    raise HTTPException(404, "供应商不存在。")
                if old["api_key_ciphertext"] and not (key or clear):
                    if (old["base_url"], old["protocol"]) != (settings.base_url, settings.protocol):
                        raise HTTPException(422, "变更地址或协议时，请重新填写或清除保存的 API Key。")
                    ciphertext = old["api_key_ciphertext"]
                db.execute("""
                    UPDATE model_providers
                    SET name=%s,base_url=%s,protocol=%s,chat_token_field=%s,enabled=%s,api_key_ciphertext=%s
                    WHERE id=%s
                """, (*fields, ciphertext, provider_id))
            sync_registered_models(db)
            db.execute(f"SELECT {PROVIDER_FIELDS} FROM model_providers p WHERE p.id=%s", (provider_id,))
            return db.fetchone()
    except IntegrityError as exc:
        raise HTTPException(409, "供应商名称已存在。") from exc


@router.post("/model-providers", status_code=201)
def add_provider(settings: ProviderSettings):
    return save_provider(settings)


@router.put("/model-providers/{provider_id}")
def edit_provider(provider_id: int, settings: ProviderSettings):
    return save_provider(settings, provider_id)


def builtin_models():
    shared = {"provider": "Ollama", "protocol": "ollama", "enabled": True, "provider_enabled": True}
    return [
        {**shared, "id": "ollama-embedding", "model_id": EMBED, "name": EMBED, "purpose": "知识嵌入"},
        {**shared, "id": "ollama-chat", "model_id": CHAT, "name": CHAT, "purpose": "知识问答"},
    ]


@router.get("/models")
def list_models():
    with database() as db:
        db.execute(f"SELECT {MODEL_FIELDS} {MODEL_TABLE} ORDER BY m.id")
        return builtin_models() + [{"purpose": "文本生成", **row} for row in db.fetchall()]


def save_model(settings, db_id=None):
    fields = (settings.provider_id, settings.model_id, settings.name, settings.enabled)
    try:
        with database() as db:
            db.execute("SELECT id FROM model_providers WHERE id=%s", (settings.provider_id,))
            if not db.fetchone():
                raise HTTPException(404, "供应商不存在。")
            if db_id is None:
                db.execute("""
                    INSERT INTO registered_models (provider_id,model_id,name,enabled) VALUES (%s,%s,%s,%s)
                """, fields)
                db_id = db.lastrowid
            else:
                db.execute("SELECT id FROM registered_models WHERE id=%s FOR UPDATE", (db_id,))
                if not db.fetchone():
                    raise HTTPException(404, "模型不存在。")
                db.execute("""
                    UPDATE registered_models SET provider_id=%s,model_id=%s,name=%s,enabled=%s WHERE id=%s
                """, (*fields, db_id))
            sync_registered_models(db)
            db.execute(f"SELECT {MODEL_FIELDS} {MODEL_TABLE} WHERE m.id=%s", (db_id,))
            return {"purpose": "文本生成", **db.fetchone()}
    except IntegrityError as exc:
        raise HTTPException(409, "该供应商已注册此模型 ID。") from exc


@router.post("/models", status_code=201)
def add_model(settings: ModelSettings):
    return save_model(settings)


@router.put("/models/{db_id}")
def edit_model(db_id: int, settings: ModelSettings):
    return save_model(settings, db_id)


def model_connection(model_ref):
    for model in builtin_models():
        if model["id"] == model_ref:
            return model
    if not (model_ref.isascii() and model_ref.isdigit() and len(model_ref) <= 19):
        raise HTTPException(404, "模型不存在。")
    with database() as db:
        db.execute(f"""
            SELECT {MODEL_FIELDS}, p.base_url, p.chat_token_field, p.api_key_ciphertext
            {MODEL_TABLE} WHERE m.id=%s
        """, (model_ref,))
        model = db.fetchone()
    if model is None:
        raise HTTPException(404, "模型不存在。")
    if not (model["enabled"] and model["provider_enabled"]):
        raise HTTPException(409, "请先启用该供应商和模型。")
    return model


@router.post("/models/{model_ref}/trial")
def trial(model_ref: str, payload: Trial):
    model = model_connection(model_ref)
    if model["id"] == "ollama-embedding":
        raise HTTPException(422, "嵌入模型请使用健康检查。")
    return generate(model, payload.prompt, payload.max_tokens)


@router.post("/models/{model_ref}/check")
def check_model(model_ref: str):
    start = perf_counter()
    try:
        model = model_connection(model_ref)
        if model_ref == "ollama-embedding":
            rag.embeddings(["OpenStaff 连通性探测"])
        else:
            generate(model, "Reply with OK.", 512)
        status, detail = "正常", None
    except HTTPException as exc:
        status, detail = "探测失败", exc.detail
    except Exception:
        status, detail = "探测失败", "模型服务无法完成探测，请检查运行状态。"
    return {"id": model_ref, "status": status, "detail": detail, "elapsed_ms": round((perf_counter() - start) * 1000)}


@router.post("/models/check")
def check_models():
    return [{**model, **check_model(model["id"])} for model in list_models()
            if model["enabled"] and model["provider_enabled"]]
