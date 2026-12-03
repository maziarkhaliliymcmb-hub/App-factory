# Experiments

Each experiment tests one Playbook hypothesis on real projects before promotion.

File: `EXP-H-####.yaml`

```yaml
id: EXP-H-0001
status: proposed            # proposed | approved | running | concluded | cancelled
hypothesis: "Using PB-PAT-0002 reduces QA findings of category ui_state."
entries_under_test: [PB-PAT-0002]
arms:
  control: { entries: [] }
  treatment: { entries: [PB-PAT-0002] }
assignment: alternate_projects
primary_metric: qa_findings_per_feature
guardrails: [review_rounds_mean <= 2.5, ci_failed_ratio <= 0.3]
min_sample_per_arm: 5
decision_ref: null           # owner Decision approving the experiment
result_ref: null             # learning worker report when concluded
```

Rules:
- An experiment runs only after the owner approves it (`decision_ref` set).
- Results come from experience records (no free text, no code), aggregated by the learning worker.
- Concluding an experiment never promotes an entry by itself; promotion needs a separate owner Decision.
