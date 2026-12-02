import json
import logging
from contextlib import ExitStack, contextmanager
from time import perf_counter
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Query
from ollama import ResponseError
from pydantic import UUID4, BaseModel, Field

from .config import CHAT
from .capability_policy import employee_step
from .capability_store import ORDER_REVIEW, ORDER_SUMMARY, QA
from .db import database
from .employees import get_employee, get_employee_notes

router = APIRouter(prefix="/runs", tags=["运行记录"])
logger = logging.getLogger(__name__)
RUN_FIELDS = """
    id, agent_id, agent_name, profile_version, model, question, source, status, error, elapsed_ms, created_at
"""

RunStatus = Literal["running", "succeeded", "failed"]
RunType = Literal["knowledge", "order_review"]


class OrderBatch(BaseModel):
    agent_id: int = Field(gt=0)
    csv: str = Field(min_length=1, max_length=100_000)
    session_id: UUID4 | None = None


@router.get("")
def list_runs():
    with database() as db:
        db.execute(f"SELECT {RUN_FIELDS} FROM knowledge_runs ORDER BY id DESC LIMIT 50")
        return list(db.fetchall())


@router.get("/tasks")
def list_tasks(
    status: RunStatus | None = None,
    run_type: RunType | None = None,
    agent_id: int | None = Query(None, gt=0, le=2**63 - 1),
    q: str = Query("", max_length=200),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    filters = []
    params = []
    if run_type is not None:
        filters.append("run_type=%s")
        params.append(run_type)
    if agent_id is not None:
        filters.append("agent_id=%s")
        params.append(agent_id)
    if keyword := q.strip():
        filters.append("(CAST(id AS CHAR)=%s OR LOCATE(%s,question)>0)")
        params.extend((keyword.removeprefix("#"), keyword))

    where = " WHERE " + " AND ".join(filters) if filters else ""
    with database() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        db.execute(f"SELECT status, COUNT(*) AS total FROM knowledge_runs{where} GROUP BY status", params)
        counts = {row["status"]: row["total"] for row in db.fetchall()}
        total = sum(counts.values()) if status is None else counts.get(status, 0)
        page = min(page, max(1, (total + page_size - 1) // page_size))
        if status is not None:
            filters.append("status=%s")
            params.append(status)
            where = " WHERE " + " AND ".join(filters)
        db.execute(f"""
            SELECT {RUN_FIELDS}, run_type FROM knowledge_runs{where}
            ORDER BY id DESC LIMIT %s OFFSET %s
        """, (*params, page_size, (page - 1) * page_size))
        return {"items": list(db.fetchall()), "total": total, "page": page, "status_counts": counts}


@router.get("/{run_id}")
def get_run(run_id: int):
    with database() as db:
        db.execute(f"SELECT {RUN_FIELDS}, run_type, result FROM knowledge_runs WHERE id=%s", (run_id,))
        run = db.fetchone()
        if not run:
            raise HTTPException(404, "运行记录不存在。")
        db.execute("""
            SELECT c.id, c.cap_key, COALESCE(v.name,c.cap_key) AS name, c.status, c.reason, c.created_at
            FROM capability_calls c LEFT JOIN capability_versions v ON v.id=c.cap_id
            WHERE c.run_id=%s AND c.agent_id=%s ORDER BY c.id
        """, (run_id, run["agent_id"]))
        run["calls"] = list(db.fetchall())
    run["result"] = json.loads(run["result"]) if run["result"] is not None else None
    return run


def start_run(agent_id, question, model, source=None, *, run_type: RunType = "knowledge"):
    order_review = run_type == "order_review"
    with database() as db:
        employee = get_employee(db, agent_id, for_update=True)
        if employee["status"] != "active":
            raise HTTPException(409, "请先启用该员工，再发起问答。" if not order_review else "请先启用该员工，再执行校验。")
        if order_review and employee["workflow"] != "order_processing":
            raise HTTPException(422, "请选择通过订单处理模板创建的员工。")
        db.execute("""
            INSERT INTO knowledge_runs (agent_id, agent_name, profile_version, model, question, source, run_type, status)
            VALUES (%s,%s,%s,%s,%s,%s,%s,'running')
        """, (employee["id"], employee["name"], employee["version"], model, question, source, run_type))
        return employee, db.lastrowid


@contextmanager
def record_run(run_id, connection_error):
    start = perf_counter()
    error = None
    result = {}
    try:
        yield result
    except HTTPException as exc:
        error = str(exc.detail)
        raise
    except (ConnectionError, ResponseError, httpx.HTTPError) as exc:
        error = connection_error
        logger.warning("员工运行连接失败 %s", type(exc).__name__)
        raise HTTPException(503, error) from exc
    except Exception:
        error = "执行失败，请检查服务日志。"
        raise
    finally:
        elapsed = round((perf_counter() - start) * 1000)
        if run_id is not None:
            with database() as db:
                db.execute("""
                    UPDATE knowledge_runs SET status=%s, result=%s, error=%s, elapsed_ms=%s WHERE id=%s
                """, ("failed" if error else "succeeded", json.dumps(result, ensure_ascii=False) if not error else None,
                      error[:255] if error else None, elapsed, run_id))
        if not error:
            result.update(run_id=run_id, elapsed_ms=elapsed)


@router.post("/order-review")
def execute_order_review(batch: OrderBatch):
    from .order_review import RULE_VERSION, order_graph, read_orders, remember_batch

    rows = read_orders(batch.csv)
    _, run_id = start_run(batch.agent_id, f"订单与面单校验 · {len(rows)} 条", RULE_VERSION, run_type="order_review")
    with record_run(run_id, "订单校验失败，请重试。") as result:
        with employee_step(batch.agent_id, run_id, ORDER_REVIEW, adapter="order_review"):
            result["order_review"] = order_graph().invoke({"rows": rows})["review"]
    if batch.session_id is not None:
        result["previous_batch"] = remember_batch(batch.agent_id, batch.session_id, run_id, result["order_review"])
    return result


@router.post("/{run_id}/order-summary")
def summarize_order_run(run_id: int):
    from .order_review import issue_summary

    with database() as db:
        db.execute("SELECT agent_id,status,result FROM knowledge_runs WHERE id=%s AND run_type='order_review'", (run_id,))
        run = db.fetchone()
    if not run:
        raise HTTPException(404, "订单校验记录不存在。")
    if run["status"] != "succeeded" or run["result"] is None:
        raise HTTPException(409, "仅可统计已完成的订单校验。")
    with employee_step(run["agent_id"], run_id, ORDER_SUMMARY, adapter="order_review"):
        return {"issues": issue_summary(json.loads(run["result"])["order_review"])}


def execute_question(query, graph):
    inputs = query.model_dump(exclude={"agent_id", "skill"})
    if query.skill and query.agent_id is None:
        raise HTTPException(422, "使用登记的问答技能时请选择执行员工。")
    run_id = None
    if query.agent_id is not None:
        employee, run_id = start_run(query.agent_id, query.question, CHAT, query.source)
        inputs["instructions"] = f"{employee['role']}\n{employee['instructions']}"
        inputs.update(agent_id=employee["id"], run_id=run_id)

    with record_run(run_id, "问答链路连接失败，请检查 Ollama 和 Milvus。") as result:
        with ExitStack() as steps:
            if query.skill:
                skill = steps.enter_context(employee_step(query.agent_id, run_id, query.skill, adapter="qa_skill"))
                inputs["instructions"] += "\n" + json.loads(skill["settings"])["instructions"]
            steps.enter_context(employee_step(query.agent_id, run_id, QA))
            if query.agent_id is not None:
                with database() as db:
                    inputs["work_notes"] = get_employee_notes(db, query.agent_id)["notes"]
            state = graph.invoke(inputs)
        result.update(answer=state["answer"], hits=state["hits"])
    return result
