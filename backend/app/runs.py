import json
import logging
from contextlib import ExitStack
from time import perf_counter

import httpx
from fastapi import APIRouter, HTTPException
from ollama import ResponseError

from .config import CHAT
from .capability_policy import employee_step
from .capability_store import QA
from .db import database
from .employees import get_employee

router = APIRouter(prefix="/runs", tags=["运行记录"])
logger = logging.getLogger(__name__)
RUN_FIELDS = """
    id, agent_id, agent_name, profile_version, model, question, source, status, error, elapsed_ms, created_at
"""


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


def execute_question(query, graph):
    inputs = query.model_dump(exclude={"agent_id", "skill"})
    if query.skill and query.agent_id is None:
        raise HTTPException(422, "使用登记的问答技能时请选择执行员工。")
    run_id = None
    if query.agent_id is not None:
        with database() as db:
            employee = get_employee(db, query.agent_id, for_update=True)
            if employee["status"] != "active":
                raise HTTPException(409, "请先启用该员工，再发起问答。")
            db.execute("""
                INSERT INTO knowledge_runs
                    (agent_id, agent_name, profile_version, model, question, source, status)
                VALUES (%s,%s,%s,%s,%s,%s,'running')
            """, (employee["id"], employee["name"], employee["version"], CHAT, query.question, query.source))
            run_id = db.lastrowid
        inputs["instructions"] = f"{employee['role']}\n{employee['instructions']}"
        inputs.update(agent_id=employee["id"], run_id=run_id)

    start = perf_counter()
    error = None
    result = None
    try:
        with ExitStack() as steps:
            if query.skill:
                skill = steps.enter_context(employee_step(query.agent_id, run_id, query.skill, adapter="qa_skill"))
                inputs["instructions"] += "\n" + json.loads(skill["settings"])["instructions"]
            steps.enter_context(employee_step(query.agent_id, run_id, QA))
            state = graph.invoke(inputs)
        result = {"answer": state["answer"], "hits": state["hits"]}
        return {**result, "run_id": run_id, "elapsed_ms": round((perf_counter() - start) * 1000)}
    except HTTPException as exc:
        error = str(exc.detail)
        raise
    except (ConnectionError, ResponseError, httpx.HTTPError) as exc:
        error = "问答链路连接失败，请检查 Ollama 和 Milvus。"
        logger.warning("知识问答连接失败 %s", type(exc).__name__)
        raise HTTPException(503, error) from exc
    except Exception:
        error = "执行失败，请检查服务日志。"
        raise
    finally:
        if run_id is not None:
            with database() as db:
                db.execute("""
                    UPDATE knowledge_runs SET status=%s, result=%s, error=%s, elapsed_ms=%s WHERE id=%s
                """, ("failed" if error else "succeeded",
                      json.dumps(result, ensure_ascii=False) if result is not None else None,
                      error[:255] if error else None, round((perf_counter() - start) * 1000), run_id))
