import csv
from collections import Counter, OrderedDict
from functools import lru_cache
from io import StringIO
from threading import Lock
from time import monotonic
from typing import TypedDict

from fastapi import HTTPException
from langgraph.graph import END, START, StateGraph

HEADERS = ("订单号", "面单订单号", "运单号", "打单状态")
PRINT_STATES = {"未打单", "成功", "失败"}
MAX_ROWS = 200
RULE_VERSION = "订单校验规则 v1"
SESSION_TTL = 30 * 60
SESSION_LIMIT = 256
sessions = OrderedDict()
session_lock = Lock()


def remember_batch(agent_id, session_id, run_id, review):
    key = (agent_id, session_id)
    with session_lock:
        now = monotonic()
        while sessions and next(iter(sessions.values()))[0] <= now:
            sessions.popitem(last=False)
        previous = sessions.get(key)
        if previous and previous[1]["run_id"] > run_id:
            return None
        sessions[key] = (now + SESSION_TTL, {
            "run_id": run_id, "total": review["total"], "counts": review["counts"],
        })
        sessions.move_to_end(key)
        if len(sessions) > SESSION_LIMIT:
            sessions.popitem(last=False)
        return previous[1] if previous else None


class OrderRow(TypedDict):
    line: int
    order_id: str
    waybill_order_id: str
    tracking_number: str
    print_status: str


class OrderState(TypedDict, total=False):
    rows: list[OrderRow]
    review: dict


def issue_summary(review: dict):
    issues = Counter(issue for row in review["rows"] for issue in row["issues"])
    return [{"name": name, "count": count} for name, count in issues.most_common()]


def read_orders(data: str) -> list[OrderRow]:
    reader = csv.reader(StringIO(data.removeprefix("\ufeff"), newline=""), strict=True)
    try:
        headers = [value.strip() for value in next(reader, [])]
        if len(headers) != len(HEADERS) or set(headers) != set(HEADERS):
            raise HTTPException(422, "CSV 表头须包含订单号、面单订单号、运单号和打单状态，各一列。")
        positions = [headers.index(header) for header in HEADERS]
        rows = []
        while True:
            line = reader.line_num + 1
            cells = next(reader, None)
            if cells is None:
                break
            if not cells or (len(cells) == 1 and not cells[0].strip()):
                continue
            if len(cells) != len(HEADERS):
                raise HTTPException(422, f"CSV 第 {line} 行应包含四列，请检查逗号和引号。")
            if len(rows) == MAX_ROWS:
                raise HTTPException(422, f"每次最多校验 {MAX_ROWS} 条订单。")
            order, waybill_order, tracking, status = (cells[index].strip() for index in positions)
            rows.append(OrderRow(line=line, order_id=order, waybill_order_id=waybill_order,
                                 tracking_number=tracking, print_status=status))
    except csv.Error as exc:
        raise HTTPException(422, f"CSV 第 {reader.line_num} 行附近格式有误，请检查列值与引号。") from exc
    if not rows:
        raise HTTPException(422, "请在 CSV 表头下提供至少一条订单。")
    return rows


def validate_orders(state: OrderState):
    rows = state["rows"]
    orders = Counter(row["order_id"] for row in rows)
    tracking_numbers = Counter(row["tracking_number"] for row in rows)
    results = []
    for row in rows:
        order, waybill_order, tracking = row["order_id"], row["waybill_order_id"], row["tracking_number"]
        issues = []
        for label, value in zip(HEADERS, (order, waybill_order, tracking)):
            if not value:
                issues.append(f"缺少{label}")
            elif len(value) > 80 or any(char.isspace() for char in value):
                issues.append(f"{label}格式有误（最多 80 字符且无空白）")
        if order and waybill_order and order != waybill_order:
            issues.append("面单归属的订单号与订单号不一致")
        if order and orders[order] > 1:
            issues.append("批次中存在重复订单号")
        if tracking and tracking_numbers[tracking] > 1:
            issues.append("批次中存在重复运单号")
        if row["print_status"] not in PRINT_STATES:
            issues.append("打单状态须为未打单、成功或失败")

        if issues:
            status, action = "review", "修正来源数据后重新校验"
        elif row["print_status"] == "失败":
            status, action = "retry", "确认失败原因及面单状态后，人工重试"
            issues.append("打单失败，订单与面单校验已通过")
        elif row["print_status"] == "成功":
            status, action = "passed", "保留已成功的面单"
        else:
            status, action = "passed", "可提交人工复核后处理"
        results.append({"line": row["line"], "status": status, "issues": issues, "action": action})

    counts = Counter(row["status"] for row in results)
    return {"review": {"total": len(results), "counts": {key: counts[key] for key in ("passed", "review", "retry")},
                       "rows": results}}


@lru_cache
def order_graph():
    graph = StateGraph(OrderState)
    graph.add_node("validate_orders", validate_orders)
    graph.add_edge(START, "validate_orders")
    graph.add_edge("validate_orders", END)
    return graph.compile()
