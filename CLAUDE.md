# Enterprise Validation Agent + Eval Harness

Portfolio project: validate messy purchase orders with deterministic rules,
explain violations with an LLM, and measure accuracy with an eval harness.

## Rules of the project
- Python rules decide pass/fail. The LLM only explains and suggests fixes.
- Explanations use Sonnet (`claude-sonnet-5-6`) by default; `CLAUDE_MODEL` in
  `.env` overrides it. Opus is never used per-violation because of cost.
- No LangChain. Small functions, simple comments. Secrets only via `.env`.
- Ask before adding any feature outside the spec.
- Build in blocks and stop after each for approval. Do not print full files.
- Never invent results.

## Run (PowerShell, from the project folder)
    python -m venv .venv; .venv\Scripts\python -m pip install -r requirements.txt
    .venv\Scripts\python data\generate_data.py
    .venv\Scripts\python -m pytest -q
    .venv\Scripts\python -m eval.run_eval --mock   (no API calls)
    .venv\Scripts\python -m eval.run_eval          (live if a provider and key are set)
    .venv\Scripts\python -m eval.run_eval --cache-only
    .venv\Scripts\python -m streamlit run app.py

## Layout
- `data/generate_data.py`: seed 42, 150 rows, 53 bad (35.3%), 61 violations.
  Labels are written at injection time; it never imports the rules.
- `src/schemas.py` strict models; `src/rules.py` R1-R6, `RULE_VERSION = "1.0"`.
- `src/agent.py`: one call per violation; invalid reply retries once, then
  template. Stops after a fatal API error or 3 errors in a row.
- `LLM_PROVIDER` = mock (default) | openrouter | anthropic; no key means mock.
- `src/db.py`: one row per run in `data/runs.db`. `app.py`: Validate and Evals tabs.
- `eval/run_eval.py`: rules P/R/F1, 20 cases x v1 and v2, LLM judge, at most
  44 requests, replies cached in `eval/cache.json` (gitignored).
- `README.md`, `docs/demo_script.md`, `docs/interview_qa.md`.
- 95 tests; `tests/conftest.py` blocks `.env` and real API calls.

## Decisions
- Slash and dash dates are day-first.
- Missing or unreadable values that stop a rule go in the not-checked list
  (R1, R4, R5, R6). A missing GSTIN is an R3 violation.
- R1 flags later records only, ordered by `record_id`, not by table order.
- R4 tolerance is 0.01; R6 is strictly above 500000 and uses the recorded total.
- GSTIN check is format only: no checksum or registry lookup.
- Template explanations have confidence 0.0; UI and report show it blank.
- No structured outputs on purpose, so v1 and v2 validity can be compared.
  No server-side refusal fallback; a refusal uses the template.
- Live app runs explain at most 10 violations (`MAX_LIVE`), the rest use
  templates. OpenRouter spacing: 3 s in the app, 10 s in the eval.

## Known limit
Data and rules come from the same spec, so 1.000 scores show the rules match the
spec, not real-world accuracy. The README says this.

## Status
- Blocks A-C done. Block D: safety caps, README and docs done.
- Live eval complete (`eval/results.md`, 2026-12-31,
  `nvidia/nemotron-3.5-super-vl:free`): v1 20/20, v2 20/20, all quality
  metrics 100%, judge 5.00/5 both. Perfect scores = eval did not separate
  prompts; judge is same model, unchecked vs human grades.
- `anthropic` mode is not tested against the real API.

## Next
- Harder eval cases; check judge against human grades. Keep one pinned model
  (a router such as `openrouter/free` can switch models and confound v1 vs v2).
- Screenshots for the README. Resume bullets.
