# Eval results

- Date: 2026-12-31
- Provider: openrouter
- Model: liquid/lfm-3-1.7b:free
- Mode: live
- Requests used in this run: 6 of 44
- Saved replies: collected up to 2026-12-31, 9 requests in total
- Cases scored: v1 5/20, v2 0/20, compared on 0
- API errors: 1 (HTTP 429), run stopped early

## Rules vs ground truth

| Rule | TP | FP | FN | Precision | Recall | F1 |
|---|---|---|---|---|---|---|
| R1 | 11 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| R2 | 10 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| R3 | 10 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| R4 | 10 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| R5 | 10 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| R6 | 10 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| ALL | 61 | 0 | 0 | 1.000 | 1.000 | 1.000 |

## Explanations: prompt v1 vs v2

| Metric | v1 | v2 | Flag |
|---|---|---|---|
| Schema validity % | n/a | n/a |  |
| Correct record_id % | n/a | n/a |  |
| Correct rule_id % | n/a | n/a |  |
| must_mention hit % | n/a | n/a |  |
| Fix non-empty % | n/a | n/a |  |
| Fallback count | n/a | n/a |  |
| Average latency ms | n/a | n/a | not flagged |

No comparison: a version has no scored cases.

## LLM judge (1-5)

| Prompt | Judged | Accuracy | Clarity | Actionability | Average |
|---|---|---|---|---|---|
| v1 | not run: no judge reply (stopped, error or not cached) | | | | |
| v2 | not run: no valid explanations to judge | | | | |

No judge comparison: scores are missing for a version.

## Models used

| Step | Models that answered |
|---|---|
| v1 explanations | liquid/lfm-3-1.7b:free x5 |
| v2 explanations | none |
| Judge calls | none |

## Limitations

- We wrote both the data and the rules, so rule scores of 1.000 mean the code matches the spec, not real-world accuracy.
- Synthetic data only. Live runs use whatever endpoint is listed above; free endpoints can change, slow down or be rate limited.
- Only 20 cases, one attempt each (no retry, to stay within the request budget), so one case is worth 5 points.
- must_mention is a text match, so a correct paraphrase can be counted as a miss.
- The judge is an LLM set by the same settings as the writer, and it has not been checked against human grades.
