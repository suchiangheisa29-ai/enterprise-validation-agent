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

## Done: Block A
- `data/generate_data.py`: seed 42, 150 rows, 53 bad (35.3%), 61 violations.
  Labels are written at injection time; it never imports the rules.
- `src/schemas.py`: strict `Violation` and `NotChecked` models.
- `src/rules.py`: R1-R6, one `check_*` function each; `run_all_rules(df)`
  returns `(violations, not_checked)`; `RULE_VERSION = "1.0"`.
- `tests/test_rules.py`: 44 tests.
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


## Done: Block B
- `src/agent.py`: `explain_violations()` returns `(explanations, metadata)`.
  Effort low, one call per violation. Invalid reply:
  retry once, then template. See Block C for providers.
  Stops calling after a fatal API error or 3 errors in a row.
- Template explanations have confidence 0.0; UI and report show it blank.
- `src/db.py`: one row per run in `data/runs.db`; latency_ms covers explanations.
- `app.py`: Validate tab and Evals tab. Report cells are guarded against
  spreadsheet formula injection.
- 65 tests passing (rules, agent, Streamlit AppTest). Live mode is NOT yet
  tested against the real API.
- No structured outputs on purpose, so Block C can compare v1 and v2 validity.
  No server-side refusal fallback; a refusal uses the template.

## Done: Block C
- `LLM_PROVIDER` = mock (default) | openrouter | anthropic; no key means mock.
  OpenRouter uses stdlib urllib, `z-ai/glm-5.3:free`, 3 s between calls.
- `eval/run_eval.py`: rules P/R/F1, 20 cases x v1 and v2, judge in 4 batches,
  at most 44 requests, one attempt per case. Replies cached in `eval/cache.json`
  (gitignored). HTTP 429 stops the run; a rerun resumes from the cache.
- `--mock` never overwrites live results (writes `results_mock.md`).
- 88 tests; `tests/conftest.py` blocks `.env` and real API calls.
- Live eval NOT complete: on 2026-12-31 the first request got HTTP 429
  (upstream limit on the free model). No explanation or judge scores exist yet.

## Open issue
- In openrouter mode the app makes one call per violation (61 on the sample),
  more than the 50/day free limit. Use mock mode in the app until capped.

## Next
- Get one complete live eval, then commit results.
- Block D: README, resume bullets, interview script.
