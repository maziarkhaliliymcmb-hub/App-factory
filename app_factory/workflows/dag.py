"""Deterministic validation and canonicalization for versioned workflow DAGs.

This module validates data-only definitions. It never imports handlers, executes
nodes, starts workers, or performs network/filesystem operations.
"""
from __future__ import annotations

import hashlib
import heapq
import json
import math
import re
from dataclasses import dataclass
from typing import Any, Iterable


_NODE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_WORKFLOW_TYPE = re.compile(r"^[A-Za-z][A-Za-z0-9._:-]{0,99}$")
_TASK_TYPE = re.compile(r"^[A-Za-z][A-Za-z0-9._:-]{0,99}$")
_TOP_LEVEL_KEYS = {
    "schema_version", "workflow_type", "definition_version",
    "nodes", "edges", "max_concurrency", "failure_policy",
}
_NODE_KEYS = {"id", "task_type", "payload", "max_attempts"}


@dataclass(frozen=True)
class ValidatedDAG:
    """Canonical, immutable-by-interface result of validating a DAG definition."""

    definition: dict[str, Any]
    definition_digest: str
    topological_order: tuple[str, ...]


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_json_value(value: Any) -> bool:
    if value is None or isinstance(value, (str, bool, int)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, list):
        return all(_is_json_value(item) for item in value)
    if isinstance(value, dict):
        return all(isinstance(key, str) and _is_json_value(item)
                   for key, item in value.items())
    return False


def validate_workflow_definition(
    definition: dict[str, Any],
    *,
    registered_task_types: Iterable[str],
    max_nodes: int = 256,
    max_concurrency_limit: int = 32,
) -> ValidatedDAG:
    """Validate a workflow definition and return its canonical representation.

    The caller supplies the task types registered by the execution host. A
    definition cannot make an unregistered handler executable by naming it.
    """
    if not isinstance(definition, dict):
        raise ValueError("workflow definition must be a JSON object")
    unknown = set(definition) - _TOP_LEVEL_KEYS
    missing = _TOP_LEVEL_KEYS - set(definition)
    if unknown:
        raise ValueError(f"unsupported workflow definition keys: {sorted(unknown)}")
    if missing:
        raise ValueError(f"missing workflow definition keys: {sorted(missing)}")
    if definition["schema_version"] != "1.0":
        raise ValueError("unsupported workflow schema_version")
    workflow_type = definition["workflow_type"]
    if not isinstance(workflow_type, str) or not _WORKFLOW_TYPE.fullmatch(workflow_type):
        raise ValueError("workflow_type must be a valid 1..100 character identifier")
    version = definition["definition_version"]
    if not _is_int(version) or version < 1:
        raise ValueError("definition_version must be an integer >= 1")

    if not _is_int(max_nodes) or max_nodes < 1:
        raise ValueError("max_nodes must be an integer >= 1")
    if not _is_int(max_concurrency_limit) or max_concurrency_limit < 1:
        raise ValueError("max_concurrency_limit must be an integer >= 1")
    max_nodes = min(max_nodes, 256)
    max_concurrency_limit = min(max_concurrency_limit, 32)

    concurrency = definition["max_concurrency"]
    if (not _is_int(concurrency) or concurrency < 1
            or concurrency > max_concurrency_limit):
        raise ValueError("max_concurrency is outside the configured hard limit")
    if definition["failure_policy"] != "fail_fast_per_branch":
        raise ValueError("unsupported workflow failure_policy")

    raw_nodes = definition["nodes"]
    if not isinstance(raw_nodes, list) or not raw_nodes:
        raise ValueError("workflow must contain at least one node")
    if len(raw_nodes) > max_nodes:
        raise ValueError("workflow exceeds the maximum node count")

    registered = set(registered_task_types)
    normalized_nodes: list[dict[str, Any]] = []
    node_ids: set[str] = set()
    for raw in raw_nodes:
        if not isinstance(raw, dict):
            raise ValueError("each workflow node must be an object")
        unknown_node = set(raw) - _NODE_KEYS
        missing_node = {"id", "task_type", "payload"} - set(raw)
        if unknown_node:
            raise ValueError(f"unsupported node keys: {sorted(unknown_node)}")
        if missing_node:
            raise ValueError(f"missing node keys: {sorted(missing_node)}")
        node_id = raw["id"]
        task_type = raw["task_type"]
        payload = raw["payload"]
        attempts = raw.get("max_attempts", 3)
        if not isinstance(node_id, str) or not _NODE_ID.fullmatch(node_id):
            raise ValueError("node id must be a valid 1..128 character identifier")
        if node_id in node_ids:
            raise ValueError(f"duplicate node id: {node_id}")
        node_ids.add(node_id)
        if not isinstance(task_type, str) or not _TASK_TYPE.fullmatch(task_type):
            raise ValueError(f"invalid task_type for node {node_id}")
        if task_type not in registered:
            raise ValueError(f"unregistered task_type for node {node_id}: {task_type}")
        if not isinstance(payload, dict) or not _is_json_value(payload):
            raise ValueError(f"payload for node {node_id} must be a strict JSON object")
        if not _is_int(attempts) or not 1 <= attempts <= 20:
            raise ValueError(f"max_attempts for node {node_id} must be between 1 and 20")
        normalized_nodes.append({
            "id": node_id,
            "task_type": task_type,
            "payload": payload,
            "max_attempts": attempts,
        })

    raw_edges = definition["edges"]
    if not isinstance(raw_edges, list):
        raise ValueError("edges must be a list")
    normalized_edges: list[dict[str, str]] = []
    edge_pairs: set[tuple[str, str]] = set()
    adjacency: dict[str, set[str]] = {node_id: set() for node_id in node_ids}
    indegree: dict[str, int] = {node_id: 0 for node_id in node_ids}
    for edge in raw_edges:
        if not isinstance(edge, dict) or set(edge) != {"from", "to"}:
            raise ValueError("each edge must contain exactly 'from' and 'to'")
        source, target = edge["from"], edge["to"]
        if not isinstance(source, str) or not isinstance(target, str):
            raise ValueError("edge endpoints must be node identifiers")
        if source not in node_ids or target not in node_ids:
            raise ValueError("edge references an unknown node")
        if source == target:
            raise ValueError("self-dependencies are not allowed")
        pair = (source, target)
        if pair in edge_pairs:
            raise ValueError("duplicate dependency edge")
        edge_pairs.add(pair)
        adjacency[source].add(target)
        indegree[target] += 1
        normalized_edges.append({"from": source, "to": target})

    ready = [node_id for node_id, degree in indegree.items() if degree == 0]
    heapq.heapify(ready)
    order: list[str] = []
    while ready:
        node_id = heapq.heappop(ready)
        order.append(node_id)
        for child in sorted(adjacency[node_id]):
            indegree[child] -= 1
            if indegree[child] == 0:
                heapq.heappush(ready, child)
    if len(order) != len(node_ids):
        raise ValueError("workflow graph contains a cycle")

    canonical = {
        "schema_version": "1.0",
        "workflow_type": workflow_type,
        "definition_version": version,
        "nodes": sorted(normalized_nodes, key=lambda node: node["id"]),
        "edges": sorted(normalized_edges, key=lambda edge: (edge["from"], edge["to"])),
        "max_concurrency": concurrency,
        "failure_policy": "fail_fast_per_branch",
    }
    try:
        encoded = json.dumps(
            canonical, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError("workflow definition contains non-JSON data") from exc
    digest = hashlib.sha256(encoded).hexdigest()
    return ValidatedDAG(
        definition=canonical,
        definition_digest=digest,
        topological_order=tuple(order),
    )
