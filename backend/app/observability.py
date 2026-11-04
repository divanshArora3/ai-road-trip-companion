"""Privacy-conscious workflow timing, usage, and outcome logging."""

from __future__ import annotations

import json
import logging
import math
import statistics
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
from uuid import uuid4

from app.config import settings


logger = logging.getLogger("roadwise.agent")
PROMPT_VERSION = "roadtrip-prompts-v1"
_write_lock = threading.Lock()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _usage(response: dict[str, Any]) -> dict[str, int]:
    validation = response.get("validation") or {}
    calls = validation.get("call_counts") or {}
    return {
        "model_calls": int(calls.get("model_calls", 0)),
        "provider_operations": int(calls.get("provider_operations", 0)),
        "route_plans": int(calls.get("route_plans", 0)),
    }


def _scores(response: dict[str, Any]) -> dict[str, Any]:
    validation = response.get("validation") or {}
    findings = validation.get("constraints") or []
    hard_findings = [finding for finding in findings if finding.get("category") == "hard"]
    passing_hard = sum(finding.get("status") == "passed" for finding in hard_findings)
    expenses = response.get("expenses") or {}
    route = response.get("route") or {}
    legs = route.get("legs") or []
    provider_legs = sum(
        bool(leg.get("source_provider")) and leg.get("source_provider") != "mock"
        for leg in legs
    )
    destinations = response.get("destinations") or []
    sourced_destinations = sum(
        bool(item.get("source_url")) and item.get("provider") not in (None, "mock")
        for item in destinations
    )
    itinerary = response.get("itinerary") or []
    expected_days = int(response.get("duration_days") or 0)
    revision_count = int(validation.get("revision_count", 0))
    within_budget = expenses.get("within_budget")
    return {
        "hard_constraints": {
            "passed": passing_hard,
            "total": len(hard_findings),
            "pass_rate": passing_hard / len(hard_findings) if hard_findings else None,
        },
        "budget_overrun": None if within_budget is None else not within_budget,
        "route_data_coverage": {
            "provider_legs": provider_legs,
            "total_legs": len(legs),
            "coverage": provider_legs / len(legs) if legs else 0.0,
        },
        "destination_source_coverage": {
            "sourced_destinations": sourced_destinations,
            "total_destinations": len(destinations),
            "coverage": sourced_destinations / len(destinations) if destinations else 0.0,
        },
        "itinerary_completeness": {
            "days_returned": len(itinerary),
            "days_requested": expected_days,
            "coverage": min(1.0, len(itinerary) / expected_days) if expected_days else 0.0,
        },
        "revision_success": (
            revision_count > 0 and validation.get("status") in ("passed", "revised")
            if revision_count else None
        ),
    }


def _tool_failures(response: dict[str, Any], node_failures: list[dict[str, str]]) -> dict[str, int]:
    data_mode = response.get("data_mode")
    route = response.get("route") or {}
    weather = response.get("weather") or {}
    warnings = " ".join(str(item).lower() for item in response.get("warnings", []))
    failures = {
        "node_exceptions": len(node_failures),
        "places_provider": int(data_mode == "unavailable" or "destination provider failed" in warnings),
        "route_provider": int(route.get("status") == "unavailable" and settings.route_provider != "none"),
        "weather_provider": int(weather.get("status") == "unavailable" and settings.weather_provider != "none"),
        "model": int("model failed" in warnings or "model response was invalid" in warnings),
    }
    return {key: value for key, value in failures.items() if value}


def _append_record(record: dict[str, Any]) -> None:
    path = Path(settings.observability_log_path).expanduser()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        with _write_lock, path.open("a", encoding="utf-8") as stream:
            stream.write(line + "\n")
    except OSError:
        logger.exception("Could not append the sanitized agent run record.")


def iter_observed_graph(
    graph,
    inputs: dict[str, Any],
    *,
    run_type: str = "plan",
    recursion_limit: int = 20,
) -> Iterator[dict[str, Any]]:
    """Yield real node events and the final response, then append a sanitized run record."""
    run_id = str(uuid4())
    started_at = _utc_now()
    run_started = time.perf_counter()
    active: dict[str, tuple[str, float]] = {}
    node_outcomes: list[dict[str, Any]] = []
    node_failures: list[dict[str, str]] = []
    response: dict[str, Any] | None = None
    usage_snapshot = {"model_calls": 0, "provider_operations": 0, "route_plans": 0}
    revision_snapshot = 0
    exception_type: str | None = None

    try:
        for mode, payload in graph.stream(
            inputs,
            config={"recursion_limit": recursion_limit},
            stream_mode=["tasks", "updates"],
        ):
            if mode == "tasks":
                if "input" in payload:
                    task_id = str(payload.get("id", uuid4()))
                    node = str(payload.get("name", "unknown"))
                    active[task_id] = (node, time.perf_counter())
                    yield {"kind": "stage", "node": node, "state": "started"}
                elif payload.get("error") is not None:
                    task_id = str(payload.get("id", ""))
                    node, node_started = active.pop(task_id, (str(payload.get("name", "unknown")), time.perf_counter()))
                    duration = round((time.perf_counter() - node_started) * 1000, 2)
                    failure_type = type(payload["error"]).__name__
                    node_failures.append({"node": node, "error_type": failure_type})
                    node_outcomes.append({"node": node, "outcome": "failed", "duration_ms": duration, "error_type": failure_type})
                    yield {"kind": "stage", "node": node, "state": "failed", "duration_ms": duration}
            elif mode == "updates":
                for node_value, update in payload.items():
                    node = str(node_value)
                    matches = [(task_id, start) for task_id, (active_node, start) in active.items() if active_node == node]
                    duration = None
                    for task_id, start in matches:
                        active.pop(task_id, None)
                        duration = round((time.perf_counter() - start) * 1000, 2)
                    if isinstance(update, dict) and update.get("response") is not None:
                        response = update["response"]
                    if isinstance(update, dict):
                        counts = update.get("call_counts")
                        if isinstance(counts, dict):
                            usage_snapshot.update({key: int(counts.get(key, 0)) for key in usage_snapshot})
                        if update.get("revision_count") is not None:
                            revision_snapshot = int(update["revision_count"])
                    node_outcomes.append({"node": node, "outcome": "completed", "duration_ms": duration})
                    yield {"kind": "stage", "node": node, "state": "completed", "duration_ms": duration}

        if response is None:
            raise RuntimeError("Planning graph completed without a response.")
        total_ms = round((time.perf_counter() - run_started) * 1000, 2)
        usage = _usage(response)
        validation = response.get("validation") or {}
        route_plans = usage["route_plans"]
        record = {
            "schema_version": 1,
            "run_id": run_id,
            "run_type": run_type,
            "started_at": started_at,
            "completed_at": _utc_now(),
            "outcome": validation.get("status", "unknown"),
            "duration_ms": total_ms,
            "model_provider": settings.llm_provider,
            "model_version": settings.groq_model if settings.llm_provider == "groq" else "none",
            "prompt_version": PROMPT_VERSION,
            "node_outcomes": node_outcomes,
            "tool_failures": _tool_failures(response, node_failures),
            "node_failures": node_failures,
            "usage": usage,
            "retries": {
                "workflow_revisions": int(validation.get("revision_count", 0)),
                "route_retries": max(0, route_plans - 1),
            },
            "scores": _scores(response),
        }
        _append_record(record)
        yield {"kind": "result", "response": response, "observation": record}
    except Exception as exc:
        exception_type = type(exc).__name__
        for node, node_started in active.values():
            duration = round((time.perf_counter() - node_started) * 1000, 2)
            node_failures.append({"node": node, "error_type": exception_type})
            node_outcomes.append({"node": node, "outcome": "failed", "duration_ms": duration, "error_type": exception_type})
            yield {"kind": "stage", "node": node, "state": "failed", "duration_ms": duration}
        _append_record({
            "schema_version": 1,
            "run_id": run_id,
            "run_type": run_type,
            "started_at": started_at,
            "completed_at": _utc_now(),
            "outcome": "error",
            "duration_ms": round((time.perf_counter() - run_started) * 1000, 2),
            "model_provider": settings.llm_provider,
            "model_version": settings.groq_model if settings.llm_provider == "groq" else "none",
            "prompt_version": PROMPT_VERSION,
            "node_outcomes": node_outcomes,
            "node_failures": node_failures,
            "exception_type": exception_type,
            "usage": usage_snapshot,
            "retries": {"workflow_revisions": revision_snapshot, "route_retries": max(0, usage_snapshot["route_plans"] - 1)},
        })
        raise


def execute_observed_graph(graph, inputs: dict[str, Any], *, run_type: str = "plan") -> tuple[dict[str, Any], dict[str, Any]]:
    response = None
    observation = None
    for event in iter_observed_graph(graph, inputs, run_type=run_type):
        if event["kind"] == "result":
            response = event["response"]
            observation = event["observation"]
    if response is None or observation is None:
        raise RuntimeError("Planning graph completed without an observed response.")
    return response, observation


def aggregate_metrics(records: list[dict[str, Any]]) -> dict[str, Any]:
    hard_passed = sum(record.get("scores", {}).get("hard_constraints", {}).get("passed", 0) for record in records)
    hard_total = sum(record.get("scores", {}).get("hard_constraints", {}).get("total", 0) for record in records)
    budget_known = [record.get("scores", {}).get("budget_overrun") for record in records if record.get("scores", {}).get("budget_overrun") is not None]
    route_legs = sum(record.get("scores", {}).get("route_data_coverage", {}).get("total_legs", 0) for record in records)
    provider_legs = sum(record.get("scores", {}).get("route_data_coverage", {}).get("provider_legs", 0) for record in records)
    latencies = [float(record.get("duration_ms", 0)) for record in records if record.get("outcome") != "error"]
    revision_results = [record.get("scores", {}).get("revision_success") for record in records if record.get("scores", {}).get("revision_success") is not None]
    total_model_calls = sum(record.get("usage", {}).get("model_calls", 0) for record in records)
    total_provider_operations = sum(record.get("usage", {}).get("provider_operations", 0) for record in records)
    total_route_plans = sum(record.get("usage", {}).get("route_plans", 0) for record in records)
    ordered_latencies = sorted(latencies)
    p95 = ordered_latencies[max(0, math.ceil(0.95 * len(ordered_latencies)) - 1)] if ordered_latencies else None
    return {
        "scenario_count": len(records),
        "hard_constraint_pass_rate": hard_passed / hard_total if hard_total else None,
        "budget_overrun_rate": sum(value is True for value in budget_known) / len(budget_known) if budget_known else None,
        "route_data_coverage": provider_legs / route_legs if route_legs else 0.0,
        "mean_planning_latency_ms": round(statistics.mean(latencies), 2) if latencies else None,
        "p95_planning_latency_ms": round(p95, 2) if p95 is not None else None,
        "model_calls_total": total_model_calls,
        "provider_operations_total": total_provider_operations,
        "route_plans_total": total_route_plans,
        "revision_success_rate": sum(value is True for value in revision_results) / len(revision_results) if revision_results else None,
    }
