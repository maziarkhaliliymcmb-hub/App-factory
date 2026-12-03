import copy

import pytest

from app_factory.workflows.dag import validate_workflow_definition


@pytest.fixture
def definition():
    return {
        "schema_version": "1.0",
        "workflow_type": "mobile.release",
        "definition_version": 1,
        "nodes": [
            {"id": "build", "task_type": "build", "payload": {"target": "android"}},
            {"id": "test", "task_type": "test", "payload": {"suite": "smoke"}},
            {"id": "package", "task_type": "package", "payload": {"format": "apk"}},
        ],
        "edges": [
            {"from": "build", "to": "test"},
            {"from": "test", "to": "package"},
        ],
        "max_concurrency": 2,
        "failure_policy": "fail_fast_per_branch",
    }


def validate(definition):
    return validate_workflow_definition(
        definition, registered_task_types={"build", "test", "package"}
    )


def test_valid_definition_returns_digest_and_topological_order(definition):
    result = validate(definition)
    assert len(result.definition_digest) == 64
    assert result.topological_order == ("build", "test", "package")
    assert result.definition["nodes"][0]["id"] == "build"
    assert result.definition["nodes"][0]["max_attempts"] == 3


def test_digest_is_independent_of_node_and_edge_input_order(definition):
    reordered = copy.deepcopy(definition)
    reordered["nodes"].reverse()
    reordered["edges"].reverse()
    assert validate(definition).definition_digest == validate(reordered).definition_digest


def test_topological_sort_includes_disconnected_components(definition):
    definition["nodes"].append(
        {"id": "independent", "task_type": "build", "payload": {}}
    )
    result = validate(definition)
    assert set(result.topological_order) == {"build", "test", "package", "independent"}
    assert result.topological_order.index("build") < result.topological_order.index("test")
    assert result.topological_order.index("test") < result.topological_order.index("package")


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda d: d.update(schema_version="2.0"), "schema_version"),
        (lambda d: d.update(definition_version=True), "definition_version"),
        (lambda d: d.update(max_concurrency=0), "max_concurrency"),
        (lambda d: d.update(failure_policy="continue"), "failure_policy"),
        (lambda d: d.update(extra=True), "unsupported"),
        (lambda d: d.update(edges=[{"from": "missing", "to": "build"}]), "unknown node"),
        (lambda d: d.update(edges=[{"from": "build", "to": "build"}]), "self-dependencies"),
        (
            lambda d: d.update(edges=[
                {"from": "build", "to": "test"},
                {"from": "test", "to": "build"},
            ]),
            "cycle",
        ),
        (
            lambda d: d.update(edges=[
                {"from": "build", "to": "test"},
                {"from": "build", "to": "test"},
            ]),
            "duplicate",
        ),
    ],
)
def test_invalid_graph_and_contracts_are_rejected(definition, mutate, message):
    mutate(definition)
    with pytest.raises(ValueError, match=message):
        validate(definition)


def test_duplicate_node_id_is_rejected(definition):
    definition["nodes"].append(copy.deepcopy(definition["nodes"][0]))
    with pytest.raises(ValueError, match="duplicate node"):
        validate(definition)


def test_unregistered_task_type_is_rejected(definition):
    definition["nodes"][0]["task_type"] = "shell"
    with pytest.raises(ValueError, match="unregistered"):
        validate(definition)


def test_non_object_payload_and_non_json_payload_are_rejected(definition):
    definition["nodes"][0]["payload"] = ["not", "an", "object"]
    with pytest.raises(ValueError, match="JSON object"):
        validate(definition)
    definition["nodes"][0]["payload"] = {"not_json": object()}
    with pytest.raises(ValueError, match="strict JSON"):
        validate(definition)


def test_boolean_attempt_limit_is_not_accepted(definition):
    definition["nodes"][0]["max_attempts"] = True
    with pytest.raises(ValueError, match="max_attempts"):
        validate(definition)


def test_hard_node_and_concurrency_limits_are_enforced(definition):
    with pytest.raises(ValueError, match="maximum node count"):
        validate_workflow_definition(
            definition, registered_task_types={"build", "test", "package"}, max_nodes=2
        )
    with pytest.raises(ValueError, match="hard limit"):
        validate_workflow_definition(
            definition,
            registered_task_types={"build", "test", "package"},
            max_concurrency_limit=1,
        )


def test_payload_rejects_non_string_keys_and_non_finite_numbers(definition):
    definition["nodes"][0]["payload"] = {1: "numeric key"}
    with pytest.raises(ValueError, match="strict JSON"):
        validate(definition)
    definition["nodes"][0]["payload"] = {"not_finite": float("nan")}
    with pytest.raises(ValueError, match="strict JSON"):
        validate(definition)
