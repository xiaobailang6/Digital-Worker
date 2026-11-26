import json
from contextlib import contextmanager

from fastapi import HTTPException

from .capability_store import encode
from .db import database


def policy(db, employee_id, cap, resource):
    db.execute("SELECT status FROM agent_profiles WHERE agent_id=%s", (employee_id,))
    employee = db.fetchone()
    if not employee or employee["status"] != "active":
        return "blocked", "执行员工未启用"
    if not cap or cap["status"] != "active" or cap["adapter"] not in ("knowledge", "qa_skill", "mcp_tool", "order_review"):
        return "blocked", "能力未生效或尚无员工执行适配器"
    if cap["adapter"] == "mcp_tool":
        parent = json.loads(cap["settings"])["parent_id"]
        db.execute("SELECT status FROM capability_versions WHERE id=%s", (parent,))
        if db.fetchone()["status"] != "active":
            return "blocked", "MCP 服务版本已变更，请重新登记工具"
    db.execute("""
        SELECT id FROM capability_grants WHERE cap_id=%s AND (agent_id=%s OR agent_id IS NULL)
          AND (resource IS NULL OR resource=%s) LIMIT 1
    """, (cap["id"], employee_id, resource))
    if not db.fetchone():
        return "denied", "员工、动作或资源未在白名单内"
    db.execute("SELECT max_risk FROM agent_risk_limits WHERE agent_id=%s", (employee_id,))
    limit = db.fetchone()
    if cap["risk"] > (limit["max_risk"] if limit else 1):
        return "blocked", "操作超过员工风险上限"
    if cap["risk"] >= 3:
        return "blocked", "L3/L4 需要独立复核，单用户工作台已阻断"
    if cap["risk"] == 2:
        return "pending", "L2 操作等待管理员审批"
    return "running", None


def begin(employee_id, key, resource=None, run_id=None, request=None, adapter=None):
    with database() as db:
        db.execute("SELECT * FROM capability_versions WHERE cap_key=%s AND status='active'", (key,))
        cap = db.fetchone()
        status, reason = policy(db, employee_id, cap, resource)
        if cap and adapter and cap["adapter"] != adapter:
            status, reason = "blocked", "能力不适用于本次操作"
        db.execute("""
            INSERT INTO capability_calls(agent_id,cap_id,cap_key,run_id,status,reason,request_data)
            VALUES(%s,%s,%s,%s,%s,%s,%s)
        """, (employee_id, cap and cap["id"], key, run_id, status, reason,
              encode(request) if status == "pending" else None))
        call_id = db.lastrowid
    if status in ("blocked", "denied"):
        raise HTTPException(403, f"{key}：{reason}")
    return cap, call_id, status


@contextmanager
def record_result(call_id, *, outcome=None):
    try:
        yield
    except BaseException as exc:
        denied = isinstance(exc, HTTPException) and exc.status_code == 403
        status, reason = ("dependency", "依赖调用被拦截") if denied else ("failed", "调用未完成")
        with database() as db:
            db.execute("UPDATE capability_calls SET status=%s,reason=%s WHERE id=%s", (status, reason, call_id))
        raise
    else:
        status, reason = outcome() if outcome else ("succeeded", None)
        with database() as db:
            db.execute("UPDATE capability_calls SET status=%s,reason=%s WHERE id=%s", (status, reason, call_id))


@contextmanager
def employee_step(agent_id, run_id, key, source=None, *, adapter="knowledge"):
    if agent_id is None:
        yield
        return
    cap, call_id, status = begin(agent_id, key, source, run_id, adapter=adapter)
    if status != "running":
        raise HTTPException(403, "当前工作流需要审批")
    with record_result(call_id):
        yield cap
