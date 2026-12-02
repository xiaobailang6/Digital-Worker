from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import UUID4, BaseModel, ConfigDict, Field
from pymysql.err import IntegrityError

from .cache import cached_list
from .capability_store import ORDER_REVIEW, ORDER_SUMMARY
from .db import advance_revision, database

router = APIRouter(prefix="/agents", tags=["员工"])
DIRECTORY = """
    SELECT a.id, a.name, a.role, a.owner,
           COALESCE(p.instructions, '') AS instructions,
           COALESCE(p.status, 'draft') AS status,
           COALESCE(p.version, 1) AS version,
           IF(o.agent_id IS NULL, 'knowledge', 'order_processing') AS workflow
    FROM agents a LEFT JOIN agent_profiles p ON p.agent_id=a.id
    LEFT JOIN agent_order_profiles o ON o.agent_id=a.id
"""
ORDER_TEMPLATE = {
    "name": "小单",
    "role": "订单处理专员",
    "owner": "订单履约组",
    "instructions": (
        "核对订单与面单的归属关系，标记缺失字段、重复订单和重复运单。"
        "打单失败且校验通过时，列入人工重试建议。"
        "批量导入或重打前先报告影响条数，由人工复核。"
        "删除请求交由人工审批。只使用当前提交的业务数据。"
    ),
}


class EmployeeDraft(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=60)
    role: str = Field(min_length=1, max_length=120)
    owner: str = Field(min_length=1, max_length=60)
    instructions: str = Field(default="", max_length=2000)


class EmployeeUpdate(EmployeeDraft):
    version: int = Field(ge=1)
    status: Literal["draft", "active", "disabled"]


class OrderEmployeeDraft(EmployeeDraft):
    creation_key: UUID4
    enabled: bool = False


class EmployeeNotesUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    notes: str = Field(max_length=2000)
    version: int = Field(ge=0)


def get_employee_notes(db, employee_id):
    db.execute("SELECT notes,version,updated_at FROM employee_notes WHERE agent_id=%s", (employee_id,))
    return db.fetchone() or {"notes": "", "version": 0, "updated_at": None}


def get_employee(db, employee_id, *, for_update=False):
    sql = DIRECTORY + " WHERE a.id=%s"
    db.execute(sql + (" FOR UPDATE" if for_update else ""), (employee_id,))
    row = db.fetchone()
    if not row:
        raise HTTPException(404, "员工不存在。")
    return row


@router.get("")
def list_agents():
    return cached_list("agent_directory", DIRECTORY + " ORDER BY a.id DESC")


@router.post("", status_code=201)
def create_agent(draft: EmployeeDraft):
    with database() as db:
        agent_id = insert_employee(db, draft, "draft")
        advance_revision(db, "agent_directory")
        return get_employee(db, agent_id)


def insert_employee(db, draft, status):
    db.execute("INSERT INTO agents(name,role,owner) VALUES(%s,%s,%s)",
               (draft.name, draft.role, draft.owner))
    agent_id = db.lastrowid
    db.execute("INSERT INTO agent_profiles (agent_id,instructions,status,version) VALUES (%s,%s,%s,1)",
               (agent_id, draft.instructions, status))
    return agent_id


@router.get("/templates/order-processing")
def order_template():
    return ORDER_TEMPLATE


@router.post("/templates/order-processing", status_code=201)
def create_order_employee(draft: OrderEmployeeDraft):
    key = str(draft.creation_key)
    try:
        with database() as db:
            agent_id = insert_employee(db, draft, "active" if draft.enabled else "draft")
            db.execute("INSERT INTO agent_order_profiles (agent_id,creation_key) VALUES (%s,%s)", (agent_id, key))
            for key in (ORDER_REVIEW, ORDER_SUMMARY):
                db.execute("SELECT id FROM capability_versions WHERE cap_key=%s AND status='active' FOR UPDATE", (key,))
                cap = db.fetchone()
                if not cap:
                    raise HTTPException(409, "订单模板所需能力暂不可用。")
                db.execute("INSERT INTO capability_grants (agent_id,cap_id) VALUES (%s,%s)", (agent_id, cap["id"]))
            advance_revision(db, "agent_directory")
            return get_employee(db, agent_id)
    except IntegrityError as exc:
        if exc.args[0] != 1062:
            raise
        with database() as db:
            db.execute(DIRECTORY + " WHERE o.creation_key=%s", (key,))
            previous = db.fetchone()
            if previous:
                return previous
        raise


@router.get("/{employee_id}/notes")
def read_notes(employee_id: int):
    with database() as db:
        get_employee(db, employee_id)
        return get_employee_notes(db, employee_id)


@router.put("/{employee_id}/notes")
def save_notes(employee_id: int, update: EmployeeNotesUpdate):
    with database() as db:
        get_employee(db, employee_id, for_update=True)
        previous = get_employee_notes(db, employee_id)
        if previous["version"] != update.version:
            raise HTTPException(409, "作业备忘已更新，请重新加载后再保存。")
        db.execute("""
            INSERT INTO employee_notes (agent_id,notes,version) VALUES (%s,%s,%s) AS incoming
            ON DUPLICATE KEY UPDATE notes=incoming.notes, version=incoming.version
        """, (employee_id, update.notes, update.version + 1))
        return get_employee_notes(db, employee_id)


@router.put("/{employee_id}")
def update_agent(employee_id: int, update: EmployeeUpdate):
    with database() as db:
        previous = get_employee(db, employee_id, for_update=True)
        if previous["version"] != update.version:
            raise HTTPException(409, "员工配置已更新，请重新加载后再修改。")
        db.execute("UPDATE agents SET name=%s,role=%s,owner=%s WHERE id=%s",
                   (update.name, update.role, update.owner, employee_id))
        db.execute("""
            INSERT INTO agent_profiles (agent_id,instructions,status,version) VALUES (%s,%s,%s,%s) AS incoming
            ON DUPLICATE KEY UPDATE instructions=incoming.instructions, status=incoming.status, version=incoming.version
        """, (employee_id, update.instructions, update.status, update.version + 1))
        advance_revision(db, "agent_directory")
        return get_employee(db, employee_id)
