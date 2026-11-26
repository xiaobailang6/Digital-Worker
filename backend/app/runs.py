import json
import logging
from contextlib import ExitStack, contextmanager
from time import perf_counter

import httpx
from fastapi import APIRouter, HTTPException
from ollama import ResponseError
from pydantic import BaseModel, Field

from .config import CHAT
from .capability_policy import employee_step
from .capability_store import ORDER_REVIEW, QA
from .db import database
from .employees import get_employee

router = APIRouter(prefix="/runs", tags=["运行记录"])
logger = logging.getLogger(__name__)
RUN_FIELDS = """
    id, agent_id, agent_name, profile_version, model, question, source, status, error, elapsed_ms, created_at
"""


class OrderBatch(BaseModel):
    agent_id: int = Field(gt=0)
    csv: str = Field(min_length=1, max_length=100_000)


@router.get("")
def list_runs():
    with database() as db:
        db.execute(f"SELECT {RUN_FIELDS} FROM knowledge_runs ORDER BY id DESC LIMIT 50")
        return list(db.fetchall())


@router.get("/{run_id}")
def get_run(run_id: int):
    with database() as db:
        db.execute(f"SELECT {RUN_FIELDS}, result FROM knowledge_runs WHERE id=%s", (run_id,))
        run = db.fetchone()
    if not run:
        raise HTTPException(404, "运行记录不存在。")
    run["result"] = json.loads(run["result"]) if run["result"] is not None else None
    return run


def start_run(agent_id, question, model, source=None, *, workflow=None):
    with database() as db:
        employee = get_employee(db, agent_id, for_update=True)
        if employee["status"] != "active":
            raise HTTPException(409, "请先启用该员工，再发起问答。" if workflow is None else "请先启用该员工，再执行校验。")
        if workflow and employee["workflow"] != workflow:
            raise HTTPException(422, "请选择通过订单处理模板创建的员工。")
        db.execute("""
            INSERT INTO knowledge_runs (agent_id, agent_name, profile_version, model, question, source, status)
            VALUES (%s,%s,%s,%s,%s,%s,'running')
        """, (employee["id"], employee["name"], employee["version"], model, question, source))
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
    from .order_review import RULE_VERSION, order_graph, read_orders

    rows = read_orders(batch.csv)
    _, run_id = start_run(batch.agent_id, f"订单与面单校验 · {len(rows)} 条", RULE_VERSION, workflow="order_processing")
    with record_run(run_id, "订单校验失败，请重试。") as result:
        with employee_step(batch.agent_id, run_id, ORDER_REVIEW, adapter="order_review"):
            result["order_review"] = order_graph().invoke({"rows": rows})["review"]
    return result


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
            state = graph.invoke(inputs)
        result.update(answer=state["answer"], hits=state["hits"])
    return result
