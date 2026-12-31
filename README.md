# Enterprise Validation Agent + Eval Harness

Python rules decide whether a purchase order passes; an LLM only explains why it
failed; an eval harness measures both.

## Problem

Purchase-order exports are messy: duplicate PO numbers, blank vendors, malformed
GSTINs, totals that do not add up, impossible dates and large orders with no
approver. A reviewer needs two things: a check that gives the same answer every
time, and a readable note on what to fix. This project keeps those two jobs
apart.

## How to run

Developed on Python 3.13.

```bash
git clone https://github.com/suchiangheisa29-ai/enterprise-validation-agent.git
cd enterprise-validation-agent
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
streamlit run app.py
```

Add your OPENROUTER_API_KEY to .env after copying. Then open the local URL Streamlit prints, usually http://localhost:8501, and click **Use sample data** to try it. The sample CSV is committed; `data\generate_data.py` rebuilds it (seed 42).

On macOS/Linux, activate with `source .venv/bin/activate` and copy with `cp .env.example .env` instead.

Tests need no API key and make no network calls:

```bash
python -m pytest -q
```

## Architecture

```mermaid
flowchart LR
    CSV[Purchase-order CSV] --> Rules[Rules engine<br/>R1-R6, plain Python]
    Rules --> Violations[Violations]
    Rules --> Skipped[Not-checked list]
    Violations --> LLM[LLM explainer<br/>or template]
    LLM --> Schema{Schema validation}
    Schema -- valid --> UI[Streamlit app]
    Schema -- invalid after retry --> Template[Template fallback]
    Template --> UI
    Skipped --> UI
    UI --> Log[(SQLite run log)]

    Truth[Ground truth labels] --> Eval[Eval harness]
    Rules --> Eval
    Cases[20 fixed cases] --> Eval
    Eval --> LLM
    Eval --> Report[eval/results.md]
    Report --> UI
```

## How it works

1. `src/rules.py` reads every cell as text, cleans amounts and dates, and runs
   the six rules. Slash and dash dates are read day first.
2. A rule that cannot run because a value is missing or unreadable (R1, R4, R5,
   R6) goes on a **not-checked** list instead of passing silently. A missing
   GSTIN is an R3 violation.
3. `src/agent.py` sends one violation at a time to the model. The reply must be
   JSON matching a strict Pydantic schema (`src/schemas.py`) and must name the
   same record and rule. If not, it retries once, then uses a template.
4. The model is never asked for a pass/fail decision, and nothing it returns can
   add, remove or change a violation.
5. `app.py` shows the violations, a severity filter, a downloadable audit report
   (guarded against spreadsheet formula injection) and the eval results.
6. Each app run is logged to `data/runs.db` with a hash of the input, not the file.

## The six rules

| Rule | Checks | Severity |
|---|---|---|
| R1 | PO ID already used by an earlier record (later records are flagged) | high |
| R2 | Vendor is blank or a placeholder such as `N/A` | high |
| R3 | GSTIN is missing or has the wrong format (no checksum or registry lookup) | medium |
| R4 | Quantity x unit price differs from total by more than 0.01 | high |
| R5 | Delivery date is before the order date | medium |
| R6 | Recorded total is strictly above 500000 and there is no approver | critical |

## Modes

Set `LLM_PROVIDER` in `.env`. Keys live only in `.env`, which is gitignored.

| Mode | Needs | Explanations come from | Status |
|---|---|---|---|
| `mock` (default) | nothing | templates; nothing leaves your machine | tested |
| `openrouter` | `OPENROUTER_API_KEY`; `OPENROUTER_MODEL` (default `z-ai/glm-5.3:free`) | the chosen OpenRouter model | live eval complete (see below) |
| `anthropic` | `ANTHROPIC_API_KEY`, `CLAUDE_MODEL` (default `claude-sonnet-5-6`) | Claude | not yet tested against the real API |

A provider with no key falls back to mock mode.

In either live mode the app explains at most **10 violations per run**; the rest
use templates and a warning shows how many. An invalid reply is retried once, so
10 violations can mean up to 20 requests. OpenRouter calls are spaced 3 seconds
apart in the app and 10 seconds apart in the eval.

## Evaluation

```powershell
.venv\Scripts\python -m eval.run_eval --mock
```

```powershell
.venv\Scripts\python -m eval.run_eval --cache-only
```

The first makes no API calls. The second rebuilds the report from saved replies
(`eval/cache.json`, which is local and not committed). Without `--mock` or
`--cache-only`, the command makes real API calls if a provider and key are set.

### Rules vs ground truth

The sample data has 150 rows, 53 of them bad (35.3%), with 61 violations. The
rules found **61 of 61** with no false positives or false negatives
(precision, recall and F1 all 1.000).

**Read this with care.** I wrote both the data generator and the rules from the
same spec. The score shows that the code matches the spec. It says nothing about
accuracy on real purchase orders. The generator never imports the rules, and
labels are written when each defect is injected, but that does not remove the
shared-spec problem.

### Explanations: live eval complete

The harness compares two prompts (v1, v2) on 20 fixed cases, then has an LLM
judge grade the replies.

Result (`eval/results.md`, 2026-12-31, `nvidia/nemotron-3.5-super-vl:free`
through OpenRouter, one pinned model for both prompts and the judge, 44
requests, no HTTP errors):

- v1: 20/20 scored. v2: 20/20 scored.
- Schema validity, correct record ID, correct rule ID, must_mention and
  non-empty fix: 100% for both prompts. Fallbacks: 0.
- LLM judge average: 5.00/5 for both prompts.
- Average latency: v1 5594 ms, v2 6543 ms.

**Read this with care.** Perfect scores mean the eval did not separate the two
prompts, not that they are equally good on harder input. The cases are clean,
structured violations whose values can be copied from the input, and the judge
is the same model that wrote the explanations, unchecked against human grades.
Earlier free models (`liquid/lfm-3-1.7b:free`, `z-ai/glm-5.3:free`) stopped on
HTTP 429 from their shared upstream pools.

## Screenshots

![Validate tab after running the sample data: 150 rows, 61 violations, 5 not checked, 10 critical](docs/screenshot-dashboard.png)

*Validate tab on the sample data, in mock mode.*

![Violations table with severity filter, showing rule, evidence and expected and actual values](docs/screenshot-violations.png)

*Violations table with the severity filter, showing evidence for each finding.*

![Expanded explanation for ROW-002 R1, with suggested fix and source](docs/screenshot-explanation.png)

*An expanded explanation, with its suggested fix and source (template in mock mode).*

## Limitations

- Synthetic data only; the 1.000 rule scores are spec conformance, as above.
- GSTIN is a format check only.
- Only the listed date formats are read, and ambiguous dates are taken as day first.
- Live explanations are capped at 10 per run, with no way to request the rest.
- There is no automatic backoff on rate limits: a 429 stops further calls.
- In live modes, violation details (including values from your file) are sent to
  the provider. Do not upload sensitive data to a provider you have not vetted.
- The eval has 20 cases with one attempt each, so one case is worth 5 points.
  `must_mention` is a text match, and the LLM judge has not been checked against
  human grades.

## Future work

- Harder eval cases that separate v1 from v2, and a judge checked against human grades.
- Test `anthropic` mode against the real API.
- Test the rules on data labelled by someone who did not write them.
- Check the GSTIN checksum.
- Explain further violations on demand, with backoff on rate limits.

## What I learned

- Keeping the decision in code makes the system testable: the model can be wrong,
  slow or unavailable and the pass/fail result does not change.
- A perfect score is a prompt to ask where the labels came from.
- Free LLM endpoints are a real constraint. Caching each reply meant a rate limit
  did not throw away the work already done.
- A router that picks a model per call would confound a prompt comparison, so
  the harness records which model answered each request.
