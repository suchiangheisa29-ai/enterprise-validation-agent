# Enterprise Validation Agent + Eval Harness

Portfolio project: validate messy purchase orders with deterministic rules,
explain violations with an LLM, and measure accuracy with an eval harness.

## Rules of the project
- Python rules decide pass/fail. The LLM only explains and suggests fixes.
- No LangChain. Small functions, simple comments. Secrets only via `.env`.
- Ask before adding any feature outside the spec.
- Build in blocks and stop after each for approval. Do not print full files.
- Never invent results.

## Run (PowerShell, from the project folder)
    python -m venv .venv; .venv\Scripts\python -m pip install -r requirements.txt
    .venv\Scripts\python data\generate_data.py
    .venv\Scripts\python -m pytest -q
    .venv\Scripts\python -m eval.run_eval

## Done: Block A
- `data/generate_data.py`: seed 42, 150 rows, 53 bad (35.3%), 61 violations.
  Labels are written at injection time; it never imports the rules.
- `src/schemas.py`: strict `Violation` and `NotChecked` models.
- `src/rules.py`: R1-R6, one `check_*` function each; `run_all_rules(df)`
  returns `(violations, not_checked)`; `RULE_VERSION = "1.0"`.
- `tests/test_rules.py`: 44 tests passing.
- `eval/run_eval.py`: rule precision/recall/F1 only (all 1.000, 61 TP, 0 FP, 0 FN).

## Decisions
- Slash and dash dates are day-first.
- Missing or unreadable values that stop a rule go in the not-checked list
  (R1, R4, R5, R6). A missing GSTIN is an R3 violation.
- R1 flags later records only, ordered by `record_id`, not by table order.
- R4 tolerance is 0.01; R6 is strictly above 500000 and uses the recorded total.
- GSTIN check is format only: no checksum or registry lookup.

## Known limit
Data and rules come from the same spec, so 1.000 scores show the rules match the
spec, not real-world accuracy. Say this in the README.

## Next
- Block B: `src/agent.py` (mock mode, retry once, template fallback), `Explanation`
  schema, `prompts/v1.txt`, `v2.txt`, `src/db.py`, `app.py`, `.env.example`.
- Block C: full eval harness, `eval/results.md`, Evals tab.
- Block D: README, resume bullets, interview script.
