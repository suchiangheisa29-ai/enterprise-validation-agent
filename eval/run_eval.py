"""Score the rules engine against ground truth: precision, recall and F1.

Run from the project folder: python -m eval.run_eval
"""
from src.rules import load_csv, run_all_rules

RULE_IDS = ["R1", "R2", "R3", "R4", "R5", "R6"]


def load_expected(path="data/ground_truth.csv"):
    """Return the set of (record_id, rule_id) pairs that should be found."""
    truth = load_csv(path)
    return {(record, rule)
            for record, rules in zip(truth["record_id"], truth["expected_violations"])
            for rule in rules.split(";") if rule}


def score(expected, found):
    """Count hits and misses. Return None for a ratio that cannot be worked out."""
    hits = len(expected & found)
    false_pos, false_neg = len(found - expected), len(expected - found)
    precision = hits / len(found) if found else None
    recall = hits / len(expected) if expected else None
    total = 2 * hits + false_pos + false_neg
    return {"tp": hits, "fp": false_pos, "fn": false_neg, "precision": precision,
            "recall": recall, "f1": 2 * hits / total if total else None}


def evaluate_rules(data_path="data/purchase_orders.csv", truth_path="data/ground_truth.csv"):
    """Score each rule, plus all rules together."""
    violations, _ = run_all_rules(load_csv(data_path))
    found = {(v.record_id, v.rule_id) for v in violations}
    expected = load_expected(truth_path)
    results = {rule: score({p for p in expected if p[1] == rule},
                           {p for p in found if p[1] == rule}) for rule in RULE_IDS}
    results["ALL"] = score(expected, found)
    return results


def format_table(results):
    lines = ["| Rule | TP | FP | FN | Precision | Recall | F1 |",
             "|---|---|---|---|---|---|---|"]
    for rule, r in results.items():
        ratios = ["n/a" if r[k] is None else f"{r[k]:.3f}"
                  for k in ("precision", "recall", "f1")]
        lines.append(f"| {rule} | {r['tp']} | {r['fp']} | {r['fn']} | " + " | ".join(ratios) + " |")
    return "\n".join(lines)


if __name__ == "__main__":
    print(format_table(evaluate_rules()))
