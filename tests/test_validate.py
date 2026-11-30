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
        match = re.search(r'severity \\(([^)]+)\\)', prompt)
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


if __name__ == '__main__':
    unittest.main()
