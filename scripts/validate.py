#!/usr/bin/env python3
"""Validate the App Factory repository structure.

Checks:
  1. Playbook entries (Markdown front-matter and YAML lists) have valid ids,
     statuses and kind-specific prefixes; ids are unique.
  2. Entries with status `active` carry a decision_ref.
  3. Role prompts are named <role>@<semver>.md.
  4. playbook/VERSION is semver.
  5. The experience-record example validates against the schema
     (requires the development dependencies in requirements-dev.txt).
  6. The sole test workflow matches the explicit trigger, action and command allowlist.

Usage: python3 scripts/validate.py    (exit code 0 = ok, 1 = errors)
Requires PyYAML and jsonschema from requirements-dev.txt.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLAYBOOK = ROOT / "playbook"

STATUSES = {"proposed", "experimental", "active", "deprecated"}
ID_RE = re.compile(r"^PB-(ARC|STK|PAT|AVD|QA)-[0-9]{4}$")
SEMVER_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
PROMPT_RE = re.compile(r"^(architect|builder|qa)@[0-9]+\.[0-9]+\.[0-9]+\.md$")

EXPECTED_PREFIX = {
    "architecture/recipes": "ARC",
    "patterns/preferred": "PAT",
    "patterns/avoid": "AVD",
    "stack/choices.yaml": "STK",
    "qa/checklist.yaml": "QA",
}

errors: list[str] = []
notes: list[str] = []
seen_ids: dict[str, str] = {}


def err(msg: str) -> None:
    errors.append(msg)


try:
    import yaml  # type: ignore
except ImportError:  # minimal fallback parser for our simple files
    yaml = None


def parse_simple_yaml_mapping(text: str) -> dict:
    """Very small parser for flat `key: value` front-matter (fallback only)."""
    out: dict = {}
    for line in text.splitlines():
        if not line or line.startswith((" ", "\t", "#")) or ":" not in line:
            continue
        key, _, value = line.partition(":")
        value = value.strip()
        out[key.strip()] = None if value in ("", "null", "~") else value.strip("'\"")
    return out


def parse_simple_yaml_list(text: str) -> list[dict]:
    """Fallback: parse a top-level list of flat mappings (`- id: ...`)."""
    items: list[dict] = []
    current: dict | None = None
    for raw in text.splitlines():
        if raw.lstrip().startswith("#") or not raw.strip():
            continue
        if raw.startswith("- "):
            current = {}
            items.append(current)
            raw = raw[2:]
        elif current is None:
            continue
        line = raw.strip()
        if ":" in line:
            key, _, value = line.partition(":")
            value = value.strip()
            current[key.strip()] = None if value in ("", "null", "~") else value.strip("'\"")
    return items


def check_entry(entry: dict, where: str, prefix: str) -> None:
    eid = entry.get("id")
    if not isinstance(eid, str) or not ID_RE.match(eid):
        err(f"{where}: invalid or missing id {eid!r}")
        return
    if eid.split("-")[1] != prefix:
        err(f"{where}: id {eid} should use prefix PB-{prefix}-")
    if eid in seen_ids:
        err(f"{where}: duplicate id {eid} (also in {seen_ids[eid]})")
    seen_ids[eid] = where
    status = entry.get("status")
    if status not in STATUSES:
        err(f"{where}: {eid} has invalid status {status!r}")
    if status == "active" and not entry.get("decision_ref"):
        err(f"{where}: {eid} is active but has no decision_ref")


def check_markdown_entries(subdir: str) -> None:
    prefix = EXPECTED_PREFIX[subdir]
    for path in sorted((PLAYBOOK / subdir).glob("*.md")):
        rel = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
        if not m:
            err(f"{rel}: missing YAML front-matter")
            continue
        meta = yaml.safe_load(m.group(1)) if yaml else parse_simple_yaml_mapping(m.group(1))
        if not isinstance(meta, dict):
            err(f"{rel}: front-matter is not a mapping")
            continue
        if path.stem != meta.get("id"):
            err(f"{rel}: file name must equal id ({meta.get('id')})")
        check_entry(meta, rel, prefix)


def check_yaml_list(relpath: str) -> None:
    prefix = EXPECTED_PREFIX[relpath]
    path = PLAYBOOK / relpath
    rel = path.relative_to(ROOT).as_posix()
    if not path.exists():
        err(f"{rel}: missing")
        return
    text = path.read_text(encoding="utf-8")
    items = yaml.safe_load(text) if yaml else parse_simple_yaml_list(text)
    if not isinstance(items, list):
        err(f"{rel}: must be a YAML list")
        return
    for item in items:
        if not isinstance(item, dict):
            err(f"{rel}: list item is not a mapping")
            continue
        check_entry(item, rel, prefix)


def check_prompts() -> None:
    pdir = PLAYBOOK / "prompts"
    roles = set()
    for path in sorted(pdir.glob("*.md")):
        if not PROMPT_RE.match(path.name):
            err(f"{path.relative_to(ROOT)}: prompt file must be named <role>@x.y.z.md")
        else:
            roles.add(path.name.split("@")[0])
    for role in ("architect", "builder", "qa"):
        if role not in roles:
            err(f"playbook/prompts: no prompt for role {role}")


def check_version() -> None:
    vfile = PLAYBOOK / "VERSION"
    if not vfile.exists() or not SEMVER_RE.match(vfile.read_text().strip()):
        err("playbook/VERSION: missing or not semver")


def check_schema_example() -> None:
    schema_path = ROOT / "schemas" / "experience-record.schema.json"
    example_path = ROOT / "schemas" / "experience-record.example.json"
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        example = json.loads(example_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        err(f"schemas: cannot load JSON ({exc})")
        return
    try:
        import jsonschema  # type: ignore
    except ImportError:
        err("jsonschema is required; install requirements-dev.txt")
        return
    validator = jsonschema.Draft202012Validator(schema)
    for e in validator.iter_errors(example):
        path = "/".join(str(p) for p in e.absolute_path) or "(root)"
        err(f"schemas/experience-record.example.json: {path}: {e.message}")
    features = example.get("features", {})
    version_file = PLAYBOOK / "VERSION"
    version = version_file.read_text(encoding="utf-8").strip() if version_file.is_file() else None
    if version and features.get("playbook_version") != version:
        err("schemas/experience-record.example.json: playbook_version must match playbook/VERSION")
    prompt_version = features.get("prompt_version")
    if isinstance(prompt_version, str) and not (PLAYBOOK / "prompts" / f"{prompt_version}.md").is_file():
        err(f"schemas/experience-record.example.json: prompt_version {prompt_version!r} has no prompt file")
    for entry in features.get("playbook_entries_used", []):
        if entry not in seen_ids:
            err(f"schemas/experience-record.example.json: unknown Playbook entry {entry}")



def check_severity_contract() -> None:
    schema_path = ROOT / "schemas" / "experience-record.schema.json"
    qa_prompt = PLAYBOOK / "prompts" / "qa@1.0.0.md"
    pipeline = ROOT / "docs" / "pipeline.md"
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        schema_values = set(schema["properties"]["observed_outcome"]["properties"]["qa_findings"]["items"]["properties"]["severity"]["enum"])
        qa_text = qa_prompt.read_text(encoding="utf-8")
        pipeline_text = pipeline.read_text(encoding="utf-8").lower()
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        err(f"severity contract: cannot inspect sources ({exc})")
        return
    expected = {"blocker", "major", "minor"}
    match = re.search(r"severity \(([^)]+)\)", qa_text)
    prompt_values = set(match.group(1).replace("`", "").split("|")) if match else set()
    if schema_values != expected:
        err(f"schema QA severities must be {sorted(expected)}")
    if prompt_values != schema_values:
        err(f"QA prompt severities {sorted(prompt_values)} do not match schema {sorted(schema_values)}")
    if "no open `blocker` or `major`" not in pipeline_text:
        err("pipeline definition of done must use blocker/major severity terms")


def check_ci_templates() -> None:
    template_dir = ROOT / "ci-templates"
    files = sorted(template_dir.glob("*.yml")) + sorted(template_dir.glob("*.yaml"))
    if not files:
        err("ci-templates: no YAML templates found")
        return
    if yaml is None:
        err("PyYAML is required to parse CI templates; install requirements-dev.txt")
        return
    for path in files:
        try:
            parsed = yaml.safe_load(path.read_text(encoding="utf-8"))
        except Exception as exc:
            err(f"{path.relative_to(ROOT)}: invalid YAML ({exc})")
            continue
        if not isinstance(parsed, dict) or not parsed.get("jobs"):
            err(f"{path.relative_to(ROOT)}: expected a workflow mapping with jobs")

def check_no_unapproved_workflows() -> None:
    """Allow only the narrowly-scoped, read-only test workflow."""
    wf = ROOT / ".github" / "workflows"
    if not wf.exists():
        return
    allowed = {"app-factory-runtime.yml"}
    active_paths = sorted(
        path for path in wf.iterdir()
        if path.is_file() and path.suffix in {".yml", ".yaml"}
    )
    unexpected = sorted(path.name for path in active_paths if path.name not in allowed)
    if unexpected:
        err(f".github/workflows: unapproved active workflow(s): {', '.join(unexpected)}")
    target = wf / "app-factory-runtime.yml"
    if not target.is_file():
        return
    if yaml is None:
        err(".github/workflows: PyYAML is required to inspect active workflow contents")
        return
    try:
        # BaseLoader keeps the on key as a string instead of YAML 1.1 boolean True.
        workflow = yaml.load(target.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    except Exception as exc:
        err(f".github/workflows/app-factory-runtime.yml: invalid YAML ({exc})")
        return
    if not isinstance(workflow, dict):
        err(".github/workflows/app-factory-runtime.yml: workflow must be a mapping")
        return
    if set(workflow) != {"name", "permissions", "on", "jobs"}:
        err(".github/workflows/app-factory-runtime.yml: unexpected top-level workflow keys")
    if workflow.get("name") != "App Factory Runtime":
        err(".github/workflows/app-factory-runtime.yml: unexpected workflow name")
    if workflow.get("permissions") != {"contents": "read"}:
        err(".github/workflows/app-factory-runtime.yml: permissions must be exactly contents: read")
    triggers = workflow.get("on")
    if not isinstance(triggers, dict) or set(triggers) != {"push", "pull_request"}:
        err(".github/workflows/app-factory-runtime.yml: only push and pull_request triggers are allowed")
    jobs = workflow.get("jobs")
    expected_jobs = {"unit", "postgres-concurrency"}
    if not isinstance(jobs, dict) or set(jobs) != expected_jobs:
        err(".github/workflows/app-factory-runtime.yml: expected only unit and postgres-concurrency jobs")
        return

    allowed_actions = {"actions/checkout@v4", "actions/setup-python@v5"}
    expected_job_keys = {
        "unit": {"runs-on", "steps"},
        "postgres-concurrency": {"runs-on", "services", "steps"},
    }
    allowed_step_keys = {"uses", "with", "run", "name", "env"}
    allowed_commands = {
        "python -m pip install -r requirements-dev.txt -c constraints-ci.txt",
        "alembic upgrade head",
        "python scripts/validate.py",
        "python -m pytest -q tests/test_task_engine.py tests/test_worker_runtime.py tests/test_message_broker.py tests/test_inbox_outbox_cancellation.py tests/test_dag_definition.py tests/test_workflow_dispatcher.py tests/test_validate.py",
        "python -m pytest -q tests/test_postgres_concurrency.py",
    }
    for job_name, job in jobs.items():
        if not isinstance(job, dict) or set(job) != expected_job_keys[job_name]:
            err(f".github/workflows/app-factory-runtime.yml: {job_name} has unexpected job configuration")
            continue
        if job.get("runs-on") != "ubuntu-latest":
            err(f".github/workflows/app-factory-runtime.yml: {job_name} must run on ubuntu-latest")
            continue
        steps = job.get("steps")
        if not isinstance(steps, list) or not steps:
            err(f".github/workflows/app-factory-runtime.yml: {job_name} has no steps")
            continue
        for index, step in enumerate(steps):
            where = f".github/workflows/app-factory-runtime.yml: {job_name} step {index + 1}"
            if not isinstance(step, dict):
                err(f"{where} must be a mapping")
                continue
            if set(step) - allowed_step_keys:
                err(f"{where} contains unsupported step configuration")
            if "uses" in step and step["uses"] not in allowed_actions:
                err(f"{where} uses an action outside the allowlist")
            if "uses" in step and "run" in step:
                err(f"{where} cannot combine uses and run")
            if "run" in step and step["run"] not in allowed_commands:
                err(f"{where} runs a command outside the allowlist")
            if "uses" not in step and "run" not in step:
                err(f"{where} must declare an allowlisted action or command")
            if "with" in step and (
                step.get("uses") != "actions/setup-python@v5"
                or step["with"] != {"python-version": "3.12"}
            ):
                err(f"{where} has unsupported action inputs")
            if "env" in step and step["env"] not in (
                {"APP_FACTORY_DATABASE_URL": "sqlite:///./ci_app_factory.db"},
                {"APP_FACTORY_DATABASE_URL": "postgresql+psycopg://appfactory:appfactory@localhost:5432/appfactory_test"},
            ):
                err(f"{where} has unsupported environment variables")
    services = jobs["postgres-concurrency"].get("services", {})
    postgres = services.get("postgres", {}) if isinstance(services, dict) else {}
    expected_postgres = {
        "image": "postgres:16",
        "env": {
            "POSTGRES_USER": "appfactory",
            "POSTGRES_PASSWORD": "appfactory",
            "POSTGRES_DB": "appfactory_test",
        },
        "ports": ["5432:5432"],
        "options": '--health-cmd "pg_isready -U appfactory -d appfactory_test" --health-interval 10s --health-timeout 5s --health-retries 5',
    }
    if postgres != expected_postgres:
        err(".github/workflows/app-factory-runtime.yml: postgres service configuration differs from the disposable test database policy")


def main() -> int:
    for subdir in ("architecture/recipes", "patterns/preferred", "patterns/avoid"):
        check_markdown_entries(subdir)
    for relpath in ("stack/choices.yaml", "qa/checklist.yaml"):
        check_yaml_list(relpath)
    check_prompts()
    check_version()
    check_schema_example()
    check_severity_contract()
    check_ci_templates()
    check_no_unapproved_workflows()

    for n in notes:
        print(f"note: {n}")
    if errors:
        for e in errors:
            print(f"error: {e}")
        print(f"FAILED: {len(errors)} error(s)")
        return 1
    print(f"OK: {len(seen_ids)} Playbook entries, prompts, versions, schema example, severity contract and CI templates")
    return 0


if __name__ == "__main__":
    sys.exit(main())
