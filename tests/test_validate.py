"""Repeatable negative and contract tests for scripts/validate.py."""
from __future__ import annotations

import importlib.util
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('validate', ROOT / 'scripts' / 'validate.py')
validate = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(validate)


class PlaybookValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        validate.errors.clear()
        validate.notes.clear()
        validate.seen_ids.clear()

    def test_wrong_prefix_is_rejected(self) -> None:
        validate.check_entry({'id': 'PB-AVD-0001', 'status': 'proposed'}, 'test', 'PAT')
        self.assertTrue(any('should use prefix PB-PAT-' in item for item in validate.errors))

    def test_duplicate_id_is_rejected(self) -> None:
        entry = {'id': 'PB-PAT-9999', 'status': 'proposed'}
        validate.check_entry(entry, 'first', 'PAT')
        validate.check_entry(entry, 'second', 'PAT')
        self.assertTrue(any('duplicate id PB-PAT-9999' in item for item in validate.errors))

    def test_active_entry_requires_decision_reference(self) -> None:
        validate.check_entry({'id': 'PB-QA-9999', 'status': 'active'}, 'test', 'QA')
        self.assertTrue(any('active but has no decision_ref' in item for item in validate.errors))

    def test_unknown_status_is_rejected(self) -> None:
        validate.check_entry({'id': 'PB-ARC-9999', 'status': 'approved'}, 'test', 'ARC')
        self.assertTrue(any('invalid status' in item for item in validate.errors))


class RepositoryContractTests(unittest.TestCase):
    def test_qa_prompt_matches_schema_severities(self) -> None:
        schema = json.loads((ROOT / 'schemas/experience-record.schema.json').read_text(encoding='utf-8'))
        allowed = set(schema['properties']['observed_outcome']['properties']['qa_findings']['items']['properties']['severity']['enum'])
        prompt = (ROOT / 'playbook/prompts/qa@1.0.0.md').read_text(encoding='utf-8')
        match = re.search(r'severity \(([^)]+)\)', prompt)
        self.assertIsNotNone(match)
        self.assertEqual(set(match.group(1).replace('`', '').split('|')), allowed)
        self.assertEqual(allowed, {'blocker', 'major', 'minor'})

    def test_example_versions_match_repository(self) -> None:
        example = json.loads((ROOT / 'schemas/experience-record.example.json').read_text(encoding='utf-8'))
        version = (ROOT / 'playbook/VERSION').read_text(encoding='utf-8').strip()
        self.assertEqual(example['features']['playbook_version'], version)
        prompt = ROOT / 'playbook/prompts' / f"{example['features']['prompt_version']}.md"
        self.assertTrue(prompt.is_file())

    def test_example_playbook_ids_exist(self) -> None:
        example = json.loads((ROOT / 'schemas/experience-record.example.json').read_text(encoding='utf-8'))
        self.assertEqual(example['features']['playbook_entries_used'], [])

    def test_schema_rejects_unexpected_free_text_property(self) -> None:
        import jsonschema
        schema = json.loads((ROOT / 'schemas/experience-record.schema.json').read_text(encoding='utf-8'))
        example = json.loads((ROOT / 'schemas/experience-record.example.json').read_text(encoding='utf-8'))
        example['unapproved_free_text'] = 'must be rejected'
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.validate(example, schema)


class WorkflowPolicyTests(unittest.TestCase):
    SAFE_WORKFLOW = """name: App Factory Runtime
permissions:
  contents: read
on:
  push: {}
  pull_request: {}
jobs:
  unit:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
      - run: python -m pip install -r requirements-dev.txt -c constraints-ci.txt
      - run: alembic upgrade head
      - run: python scripts/validate.py
      - run: python -m pytest -q tests/test_task_engine.py tests/test_worker_runtime.py tests/test_message_broker.py tests/test_inbox_outbox_cancellation.py tests/test_dag_definition.py tests/test_workflow_dispatcher.py tests/test_validate.py
  postgres-concurrency:
    runs-on: ubuntu-latest
    services:
      postgres:
        image: postgres:16
        env:
          POSTGRES_USER: appfactory
          POSTGRES_PASSWORD: appfactory
          POSTGRES_DB: appfactory_test
        ports:
          - "5432:5432"
        options: >-
          --health-cmd "pg_isready -U appfactory -d appfactory_test"
          --health-interval 10s
          --health-timeout 5s
          --health-retries 5
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
      - run: python -m pip install -r requirements-dev.txt -c constraints-ci.txt
      - run: alembic upgrade head
      - run: python -m pytest -q tests/test_postgres_concurrency.py
"""

    def _validate_workflow(self, workflow_text: str) -> list[str]:
        import tempfile
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            workflow_dir = root / ".github" / "workflows"
            workflow_dir.mkdir(parents=True)
            (workflow_dir / "app-factory-runtime.yml").write_text(workflow_text, encoding="utf-8")
            validate.errors.clear()
            with patch.object(validate, "ROOT", root):
                validate.check_no_unapproved_workflows()
            return list(validate.errors)

    def test_read_only_test_workflow_is_allowed(self) -> None:
        self.assertEqual(self._validate_workflow(self.SAFE_WORKFLOW), [])

    def test_additional_trigger_is_rejected(self) -> None:
        unsafe = self.SAFE_WORKFLOW.replace("  pull_request: {}", "  pull_request: {}\n  workflow_dispatch: {}")
        errors = self._validate_workflow(unsafe)
        self.assertTrue(any("only push and pull_request triggers" in item for item in errors))

    def test_unapproved_shell_command_is_rejected(self) -> None:
        unsafe = self.SAFE_WORKFLOW.replace("      - run: python scripts/validate.py", "      - run: git push origin main")
        errors = self._validate_workflow(unsafe)
        self.assertTrue(any("command outside the allowlist" in item for item in errors))


if __name__ == '__main__':
    unittest.main()
