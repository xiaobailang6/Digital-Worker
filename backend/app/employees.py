from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .cache import cached_list
from .db import advance_revision, database

router = APIRouter(prefix="/agents", tags=["员工"])
DIRECTORY = """
    SELECT a.id, a.name, a.role, a.owner,
           COALESCE(p.instructions, '') AS instructions,
           COALESCE(p.status, 'draft') AS status,
           COALESCE(p.version, 1) AS version
    FROM agents a LEFT JOIN agent_profiles p ON p.agent_id=a.id
"""


class EmployeeDraft(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=60)
    role: str = Field(min_length=1, max_length=120)
    owner: str = Field(min_length=1, max_length=60)
    instructions: str = Field(default="", max_length=2000)


class EmployeeUpdate(EmployeeDraft):
    version: int = Field(ge=1)
    status: Literal["draft", "active", "disabled"]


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
        db.execute("INSERT INTO agents(name,role,owner) VALUES(%s,%s,%s)",
                   (draft.name, draft.role, draft.owner))
        agent_id = db.lastrowid
        db.execute("INSERT INTO agent_profiles VALUES (%s,%s,'draft',1)",
                   (agent_id, draft.instructions))
        advance_revision(db, "agent_directory")
        return get_employee(db, agent_id)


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
