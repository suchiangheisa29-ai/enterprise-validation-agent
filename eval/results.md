# Eval results

- Date: 2026-12-31
- Provider: openrouter
- Model: nvidia/nemotron-3.5-super-vl:free
- Mode: live
- Requests used in this run: 44 of 44
- Saved replies: collected up to 2026-12-31, 44 requests in total
- Cases scored: v1 20/20, v2 20/20, compared on 20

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
| Schema validity % | 100.0 | 100.0 |  |
| Correct record_id % | 100.0 | 100.0 |  |
| Correct rule_id % | 100.0 | 100.0 |  |
| must_mention hit % | 100.0 | 100.0 |  |
| Fix non-empty % | 100.0 | 100.0 |  |
| Fallback count | 0 | 0 |  |
| Average latency ms | 5594.1 | 6542.9 | not flagged |

No regression on the automated metrics.

## LLM judge (1-5)

| Prompt | Judged | Accuracy | Clarity | Actionability | Average |
|---|---|---|---|---|---|
| v1 | 20 | 5.00 | 5.00 | 5.00 | 5.00 |
| v2 | 20 | 5.00 | 5.00 | 5.00 | 5.00 |

No judge regression: v2 average is not lower than v1.

## Models used

| Step | Models that answered |
|---|---|
| v1 explanations | nvidia/nemotron-3.5-super-vl:free x20 |
| v2 explanations | nvidia/nemotron-3.5-super-vl:free x20 |
| Judge calls | nvidia/nemotron-3.5-super-vl:free x4 |

## Limitations

- We wrote both the data and the rules, so rule scores of 1.000 mean the code matches the spec, not real-world accuracy.
- Synthetic data only. Live runs use whatever endpoint is listed above; free endpoints can change, slow down or be rate limited.
- Only 20 cases, one attempt each (no retry, to stay within the request budget), so one case is worth 5 points.
- must_mention is a text match, so a correct paraphrase can be counted as a miss.
- The judge is an LLM set by the same settings as the writer, and it has not been checked against human grades.
