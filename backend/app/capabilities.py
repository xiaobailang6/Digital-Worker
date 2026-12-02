import json
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from pymysql.err import IntegrityError

from . import mcp_tools
from .capability_policy import begin, policy, record_result
from .capability_store import BUILTINS, CHAT_KEY, EMBED_KEY, QA, SEARCH, encode, fingerprint
from .db import database
from .employees import get_employee

router = APIRouter(prefix="/capabilities", tags=["能力中心"])
FIELDS = "id,cap_key,version,kind,name,provider,action,risk,adapter,status,base_id"


class Registration(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    key: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,79}$")
    version: str = Field(min_length=1, max_length=80)
    kind: Literal["技能", "MCP", "工具", "模型", "记忆", "搜索", "插件"]
    name: str = Field(min_length=1, max_length=120)
    provider: str = Field(min_length=1, max_length=180)
    action: str = Field(pattern=r"^[a-z][a-z0-9_.-]{0,63}$")
    risk: int = Field(ge=0, le=4)
    url: str = Field(default="", max_length=512)
    instructions: str = Field(default="", max_length=2000)


class Decision(BaseModel):
    approve: bool
    risk: int | None = Field(None, ge=2, le=4)


class Grant(BaseModel):
    cap_id: int = Field(gt=0)
    agent_id: int | None = Field(None, gt=0)
    resource: str | None = Field(None, min_length=1, max_length=255)


class ToolRequest(BaseModel):
    agent_id: int = Field(gt=0)
    arguments: dict = Field(default_factory=dict)


class RiskLimit(BaseModel):
    max_risk: int = Field(ge=0, le=4)


@router.put("/agents/{agent_id}/risk")
def risk_limit(agent_id: int, payload: RiskLimit):
    with database() as db:
        get_employee(db, agent_id, for_update=True)
        db.execute("""INSERT INTO agent_risk_limits VALUES(%s,%s) AS incoming
            ON DUPLICATE KEY UPDATE max_risk=incoming.max_risk""", (agent_id, payload.max_risk))
    return payload


@router.get("")
def catalog():
    with database() as db:
        db.execute(f"SELECT {FIELDS} FROM capability_versions WHERE status='active' ORDER BY kind,name")
        return list(db.fetchall())


@router.get("/management")
def management():
    with database() as db:
        db.execute(f"SELECT {FIELDS},settings FROM capability_versions WHERE status='pending' ORDER BY id")
        changes = list(db.fetchall())
        for row in changes:
            row["settings"] = json.loads(row["settings"])
        db.execute("""
            SELECT g.id,g.agent_id,g.cap_id,g.resource,a.name AS employee,c.name,c.action,c.version
            FROM capability_grants g JOIN capability_versions c ON c.id=g.cap_id
            LEFT JOIN agents a ON a.id=g.agent_id WHERE c.status='active' ORDER BY g.id DESC
        """)
        grants = list(db.fetchall())
        db.execute("""
            SELECT c.id,c.cap_key,c.agent_id,a.name AS employee,c.run_id,c.status,c.reason,c.created_at
            FROM capability_calls c LEFT JOIN agents a ON a.id=c.agent_id ORDER BY c.id DESC LIMIT 100
        """)
        calls = list(db.fetchall())
        db.execute("""SELECT c.id,c.agent_id,c.cap_key,c.request_data,a.name AS employee,v.name,v.version
            FROM capability_calls c JOIN agents a ON a.id=c.agent_id JOIN capability_versions v ON v.id=c.cap_id
            WHERE c.status='pending' ORDER BY c.id""")
        approvals = list(db.fetchall())
        db.execute("""SELECT status,COUNT(*) AS n FROM capability_calls WHERE
            created_at >= CURRENT_TIMESTAMP - INTERVAL 24 HOUR GROUP BY status""")
        counts = {r["status"]: r["n"] for r in db.fetchall()}
        db.execute("SELECT agent_id,max_risk FROM agent_risk_limits")
        limits = {r["agent_id"]: r["max_risk"] for r in db.fetchall()}
        return dict(changes=changes, grants=grants, calls=calls, approvals=approvals, counts=counts, limits=limits)


def stage(db, key, version, kind, name, provider, action, risk, adapter, settings):
    db.execute("SELECT id,kind FROM capability_versions WHERE cap_key=%s AND status='active' FOR UPDATE", (key,))
    old = db.fetchone()
    if old and old["kind"] != kind:
        raise HTTPException(409, "同一能力的类别必须一致")
    db.execute("""
        INSERT INTO capability_versions(cap_key,version,kind,name,provider,action,risk,adapter,settings,status,base_id)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending',%s)
    """, (key, version, kind, name, provider, action, risk, adapter, encode(settings), old and old["id"]))
    return db.lastrowid


def retire_tools(db, parent_id):
    db.execute("""UPDATE capability_versions SET status='archived' WHERE adapter='mcp_tool'
        AND settings->>'$.parent_id'=%s AND status IN ('active','pending')""", (str(parent_id),))


@router.post("/versions/{entry_id}/retire")
def retire(entry_id: int):
    with database() as db:
        db.execute("SELECT * FROM capability_versions WHERE id=%s FOR UPDATE", (entry_id,))
        row = db.fetchone()
        if not row or row["status"] != "active" or row["adapter"] in ("knowledge", "admin", "order_review"):
            raise HTTPException(409, "请选择通过能力中心发布的生效版本")
        db.execute("UPDATE capability_versions SET status='archived' WHERE id=%s", (entry_id,))
        if row["adapter"] == "mcp":
            retire_tools(db, entry_id)
    return {"status": "archived"}


@router.post("/registrations", status_code=201)
def register(item: Registration):
    if item.key.startswith(("model.", "mcp-tool.")) or item.key in {b[0] for b in BUILTINS}:
        raise HTTPException(422, "该标识由系统维护，请选择其他标识")
    adapter, settings = "catalog", {}
    if item.instructions:
        if item.kind != "技能" or item.action != "ask" or item.risk != 1:
            raise HTTPException(422, "问答技能须使用 ask 动作和 L1 风险等级")
        adapter = "qa_skill"
        settings = {"instructions": item.instructions, "dependencies": [QA, SEARCH, EMBED_KEY, CHAT_KEY]}
    if item.kind == "MCP":
        try:
            url = urlsplit(item.url)
            valid = url.scheme in ("http", "https") and url.hostname and url.port != 0
        except ValueError:
            valid = False
        if not valid or url.username is not None or url.password or url.query or url.fragment:
            raise HTTPException(422, "请填写不含凭据的 HTTP(S) MCP 服务地址")
        settings = {"url": item.url, "tools": mcp_tools.contact(item.url)}
        adapter = "mcp"
    try:
        with database() as db:
            return {"id": stage(db, item.key, item.version, item.kind, item.name, item.provider,
                                item.action, item.risk, adapter, settings)}
    except IntegrityError as exc:
        raise HTTPException(409, "相同标识和版本已登记") from exc


@router.post("/registrations/{entry_id}/review")
def review(entry_id: int, decision: Decision):
    with database() as db:
        db.execute("SELECT * FROM capability_versions WHERE id=%s FOR UPDATE", (entry_id,))
        row = db.fetchone()
        if not row or row["status"] != "pending":
            raise HTTPException(409, "该版本已处理或不存在")
        if not decision.approve:
            db.execute("UPDATE capability_versions SET status='rejected' WHERE id=%s", (entry_id,))
            return {"status": "rejected"}
        key = row["cap_key"]
        db.execute("SELECT id FROM capability_versions WHERE cap_key=%s AND status='active' FOR UPDATE", (key,))
        current = db.fetchone()
        if row["base_id"] != (current and current["id"]):
            raise HTTPException(409, "生效版本已变化，请驳回并重新登记新版本")
        settings = json.loads(row["settings"])
        if row["adapter"] == "mcp_tool":
            db.execute("SELECT status FROM capability_versions WHERE id=%s", (settings["parent_id"],))
            if db.fetchone()["status"] != "active":
                raise HTTPException(409, "所属 MCP 版本已失效")
        if current:
            db.execute("UPDATE capability_versions SET status='archived' WHERE id=%s", (current["id"],))
        risk = decision.risk if row["adapter"] == "mcp_tool" and decision.risk is not None else row["risk"]
        db.execute("UPDATE capability_versions SET status='active',risk=%s WHERE id=%s", (risk, entry_id))
        if row["adapter"] == "mcp":
            # Retire old tools, including tools removed by the new service version.
            if current:
                retire_tools(db, current["id"])
            for tool in settings["tools"]:
                stage(db, "mcp-tool." + fingerprint([key, tool["name"]]), str(entry_id), "工具",
                      tool["name"][:120], row["name"], "call", 4, "mcp_tool",
                      {"url": settings["url"], "parent_id": entry_id, "tool": tool})
        return {"status": "active"}


def grant(db, payload):
    db.execute("SELECT * FROM capability_versions WHERE id=%s AND status='active' FOR UPDATE", (payload.cap_id,))
    cap = db.fetchone()
    if not cap:
        raise HTTPException(409, "请选择已发布的能力版本")
    if payload.agent_id is not None:
        get_employee(db, payload.agent_id)
    if payload.resource is not None and cap["cap_key"] != SEARCH:
        raise HTTPException(422, "文档范围仅适用于知识检索")
    db.execute("SELECT id FROM capability_grants WHERE agent_id <=> %s AND cap_id=%s AND resource <=> %s",
               (payload.agent_id, payload.cap_id, payload.resource))
    if not db.fetchone():
        db.execute("INSERT INTO capability_grants(agent_id,cap_id,resource) VALUES(%s,%s,%s)",
                   (payload.agent_id, payload.cap_id, payload.resource))


@router.post("/grants")
def add_grant(payload: Grant):
    with database() as db:
        grant(db, payload)
    return {"status": "granted"}


class KnowledgeGrant(BaseModel):
    resource: str | None = Field(default=None, min_length=1, max_length=255)


@router.post("/agents/{agent_id}/knowledge-grants")
def grant_knowledge(agent_id: int, payload: KnowledgeGrant | None = None):
    resource = payload.resource if payload else None
    with database() as db:
        get_employee(db, agent_id)
        if resource is not None:
            db.execute("SELECT source FROM documents WHERE source=%s", (resource,))
            if db.fetchone() is None:
                raise HTTPException(404, "请选择已入库的文档。")
        for key in (QA, SEARCH, EMBED_KEY, CHAT_KEY):
            db.execute("SELECT id FROM capability_versions WHERE cap_key=%s AND status='active'", (key,))
            grant(db, Grant(agent_id=agent_id, cap_id=db.fetchone()["id"],
                            resource=resource if key == SEARCH else None))
    return {"status": "granted"}


@router.delete("/grants/{grant_id}")
def revoke(grant_id: int):
    with database() as db:
        db.execute("DELETE FROM capability_grants WHERE id=%s", (grant_id,))
    return {"status": "revoked"}


@router.post("/tools/{key}/requests")
def invoke_tool(key: str, payload: ToolRequest):
    if not key.startswith("mcp-tool.") or len(key) != 73:
        raise HTTPException(422, "请选择已登记的 MCP 工具")
    try:
        size = len(encode(payload.arguments).encode())
    except (ValueError, RecursionError) as exc:
        raise HTTPException(422, "工具参数必须是有限的 JSON 值") from exc
    if size > 16000:
        raise HTTPException(422, "工具参数过长")
    _, call_id, status = begin(payload.agent_id, key, request=payload.arguments, adapter="mcp_tool")
    return {"id": call_id, "status": status}


@router.post("/calls/{call_id}/review")
def review_call(call_id: int, decision: Decision):
    with database() as db:
        db.execute("SELECT * FROM capability_calls WHERE id=%s FOR UPDATE", (call_id,))
        call = db.fetchone()
        if not call or call["status"] != "pending":
            raise HTTPException(409, "该调用已处理或不存在")
        status, reason = "rejected", "管理员驳回"
        if decision.approve:
            db.execute("SELECT * FROM capability_versions WHERE id=%s", (call["cap_id"],))
            cap = db.fetchone()
            status, reason = policy(db, call["agent_id"], cap, None)
            if status == "pending":
                status, reason = "running", None
        db.execute("UPDATE capability_calls SET status=%s,reason=%s WHERE id=%s", (status, reason, call_id))
    if status != "running":
        return {"status": status, "reason": reason}
    settings = json.loads(cap["settings"])
    final_status, final_reason = "succeeded", None

    def still_approved():
        nonlocal final_status, final_reason
        with database() as db:
            db.execute("SELECT * FROM capability_versions WHERE id=%s", (call["cap_id"],))
            current, reason = policy(db, call["agent_id"], db.fetchone(), None)
        if current == "pending":
            return True
        final_status, final_reason = current, reason
        return False

    with record_result(call_id, outcome=lambda: (final_status, final_reason)):
        result = mcp_tools.contact(settings["url"], settings["tool"], json.loads(call["request_data"]),
                                   before_call=still_approved)
    return {"status": final_status, "reason": final_reason, "result": result}
