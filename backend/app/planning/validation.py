"""Dependency validation, cycle detection, scheduling conflicts and overload warnings (deterministic)."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta


def find_cycles(edges: list[tuple[int, int]]) -> list[list[int]]:
    """edges: (task, depends_on). Returns list of cycles (as node lists)."""
    graph: dict[int, list[int]] = defaultdict(list)
    for a, b in edges:
        graph[a].append(b)
    color: dict[int, int] = {}
    stack: list[int] = []
    cycles: list[list[int]] = []

    def dfs(u: int) -> None:
        color[u] = 1
        stack.append(u)
        for v in graph.get(u, []):
            if color.get(v, 0) == 0:
                dfs(v)
            elif color.get(v) == 1:
                cycles.append(stack[stack.index(v):] + [v])
        stack.pop()
        color[u] = 2

    for n in list(graph):
        if color.get(n, 0) == 0:
            dfs(n)
    return cycles


def would_create_cycle(edges: list[tuple[int, int]], new_edge: tuple[int, int]) -> bool:
    return bool(find_cycles(edges + [new_edge]))


def validate_plan(tasks: list[dict], edges: list[tuple[int, int]], capacity: dict[int, float | None],
                  today: date | None = None) -> list[dict]:
    """tasks: {id, key, title, start_date, due_date, assignee_id, estimated_effort_hours, execution_status}."""
    today = today or date.today()
    by_id = {t["id"]: t for t in tasks}
    warnings: list[dict] = []
    for cyc in find_cycles(edges):
        warnings.append({"type": "circular_dependency", "severity": "high", "task_ids": cyc,
                         "message": "Circular dependency: " + " → ".join(by_id[i]["key"] for i in cyc if i in by_id)})
    for a, b in edges:
        ta, tb = by_id.get(a), by_id.get(b)
        if not ta or not tb:
            continue
        if tb.get("due_date") and ta.get("due_date") and tb["due_date"] > ta["due_date"]:
            warnings.append({"type": "schedule_conflict", "severity": "medium", "task_ids": [a, b],
                             "message": f"{ta['key']} is due {ta['due_date']} but depends on {tb['key']} due {tb['due_date']}"})
        elif tb.get("due_date") and ta.get("start_date") and tb["due_date"] > ta["start_date"]:
            warnings.append({"type": "dependency_overlap", "severity": "low", "task_ids": [a, b],
                             "message": f"{ta['key']} starts {ta['start_date']} before its dependency {tb['key']} is due ({tb['due_date']})"})
        if tb.get("execution_status") == "blocked":
            warnings.append({"type": "blocked_dependency", "severity": "medium", "task_ids": [a, b],
                             "message": f"{ta['key']} depends on blocked task {tb['key']}"})
    load: dict[int, float] = defaultdict(float)
    for t in tasks:
        if t.get("start_date") and t.get("due_date") and t["start_date"] > t["due_date"]:
            warnings.append({"type": "invalid_dates", "severity": "medium", "task_ids": [t["id"]],
                             "message": f"{t['key']} starts after its deadline"})
        if t.get("due_date") and t["due_date"] < today and t.get("execution_status") not in ("completed", "cancelled"):
            warnings.append({"type": "overdue", "severity": "medium", "task_ids": [t["id"]],
                             "message": f"{t['key']} is overdue (due {t['due_date']})"})
        if t.get("assignee_id") and t.get("execution_status") not in ("completed", "cancelled"):
            load[t["assignee_id"]] += t.get("estimated_effort_hours") or 0
    for emp, hours in load.items():
        cap = capacity.get(emp)
        if cap and hours > cap * 4:  # more than ~4 weeks of open work
            warnings.append({"type": "overload", "severity": "medium", "employee_id": emp, "task_ids": [],
                             "message": f"Employee #{emp} has {hours:.0f}h of open estimated work vs {cap:.0f}h/week capacity"})
    warnings += _window_overload(tasks, capacity, {w.get("employee_id") for w in warnings if w["type"] == "overload"})
    return warnings


def _workdays(a: date, b: date) -> int:
    return max(1, sum(1 for i in range((b - a).days + 1) if (a + timedelta(days=i)).weekday() < 5))


def _window_overload(tasks: list[dict], capacity: dict[int, float | None], already: set) -> list[dict]:
    """Scheduled-load check: on any working day, the daily rate of the employee's concurrent tasks
    (effort spread over each task's working days) must not exceed capacity/5."""
    out = []
    by_emp: dict[int, list[dict]] = defaultdict(list)
    for t in tasks:
        if t.get("assignee_id") and t.get("start_date") and t.get("due_date") and t["start_date"] <= t["due_date"] \
                and t.get("execution_status") not in ("completed", "cancelled") and t.get("estimated_effort_hours"):
            by_emp[t["assignee_id"]].append(t)
    for emp, ts in by_emp.items():
        cap = capacity.get(emp)
        if not cap or emp in already:
            continue
        daily_cap = cap / 5
        for day in sorted({t["start_date"] for t in ts}):
            active = [t for t in ts if t["start_date"] <= day <= t["due_date"]]
            rate = sum(t["estimated_effort_hours"] / _workdays(t["start_date"], t["due_date"]) for t in active)
            if rate > daily_cap * 1.05:
                out.append({"type": "overload", "severity": "medium", "employee_id": emp,
                            "task_ids": [t["id"] for t in active],
                            "message": f"Employee #{emp} is scheduled for {rate:.1f}h/day from {day} "
                                       f"({', '.join(t['key'] for t in active)}) vs {daily_cap:.1f}h/day capacity"})
                break
    return out
