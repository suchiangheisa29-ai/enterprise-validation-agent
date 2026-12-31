"""Eval harness: rule accuracy, explanation checks for prompt v1 and v2, LLM judge.

Run from the project folder:
    python -m eval.run_eval               live if LLM_PROVIDER has a key, else mock
    python -m eval.run_eval --mock        no API calls
    python -m eval.run_eval --cache-only  rebuild the report from saved replies
"""
import argparse
import hashlib
import json
import re
from collections import Counter
from datetime import date
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from src import agent, db
from src.rules import RULE_VERSION, load_csv, run_all_rules
from src.schemas import Explanation, JudgeScore, Violation

EVAL_DIR = Path(__file__).resolve().parent
ROOT = EVAL_DIR.parent
RESULTS_PATH = EVAL_DIR / "results.md"
CACHE_PATH = EVAL_DIR / "cache.json"
CASES_PATH = EVAL_DIR / "test_cases.json"
RUBRIC_PATH = EVAL_DIR / "judge_rubric.md"
VERSIONS = ["v1", "v2"]
BUDGET = 44  # 20 + 20 cases + 4 judge calls
EVAL_DELAY = 10.0  # seconds between live calls, to stay under free-tier rate limits
JUDGE_BATCH = 10
REGRESSION_POINTS = 2.0
CRITERIA = ["accuracy", "clarity", "actionability"]

# --- rules vs ground truth ---------------------------------------------------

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


# --- live calls, cache and budget ----------------------------------------------

class Session:
    """Every reply comes through here: from the cache, or from one new request."""

    def __init__(self, client, provider, model, cache_path, cache_only=False):
        self.client, self.provider, self.model = client, provider, model
        self.path, self.cache_only = Path(cache_path), cache_only
        self.cache = (json.loads(self.path.read_text(encoding="utf-8"))
                      if self.path.exists() else {})
        self.used, self.failures_in_a_row, self.errors, self.stopped = 0, 0, [], None

    def save(self):
        self.path.write_text(json.dumps(self.cache, indent=2), encoding="utf-8")

    def get(self, key, system, user):
        """Return {"text", "latency_ms", "model"}, or None if there is no reply to score."""
        # The fingerprint stops a changed prompt or model from reusing an old reply.
        parts = json.dumps([self.provider, self.model, system, user])
        fingerprint = hashlib.sha256(parts.encode("utf-8")).hexdigest()
        saved = self.cache.get(key)
        if saved and saved["fingerprint"] == fingerprint:
            return saved
        if self.cache_only or self.stopped or self.used >= BUDGET:
            return None
        self.used += 1
        try:
            text = self.client.complete(system, user)
        except agent.ProviderError as error:
            self.errors.append(str(error))
            self.failures_in_a_row += 1
            if error.fatal or self.failures_in_a_row >= agent.MAX_API_ERRORS:
                self.stopped = str(error)
            return None
        self.failures_in_a_row = 0
        self.cache[key] = {"fingerprint": fingerprint, "text": text,
                           "latency_ms": self.client.last_latency_ms,
                           "model": self.client.last_model or "not reported"}
        self.save()
        return self.cache[key]

    def record_run(self):
        """Remember when the cached replies were collected and what they cost."""
        if self.used:
            total = self.cache.get("_run", {}).get("requests", 0) + self.used
            self.cache["_run"] = {"date": date.today().isoformat(), "requests": total}
            self.save()


# --- scoring explanations ----------------------------------------------------

def get_replies(session, cases, version):
    """One reply per case. Mock mode uses the template. No retries: budget."""
    replies = []
    prompt = agent.load_prompt(version)
    for case in cases:
        violation = Violation(**case["violation"])
        if session is None:
            reply = {"text": agent.template_explanation(violation).model_dump_json(),
                     "latency_ms": 0.0}
        else:
            reply = session.get(f"{version}:{case['case_id']}", prompt,
                                agent.user_message(violation))
        if reply:
            replies.append({"case": case, "violation": violation, "text": reply["text"],
                            "latency_ms": reply["latency_ms"],
                            "model": reply.get("model", "not reported")})
    return replies


def valid_schema(text):
    try:
        return Explanation.model_validate_json(text)
    except ValidationError:
        return None


def normalise(text):
    """So that '₹12,021.00' and '12021' count as the same value."""
    return re.sub(r"\.00\b", "", text.lower().replace(",", "").replace("₹", ""))


def percent(part, whole):
    return 100 * part / whole if whole else None


def score_replies(replies):
    """Automated metrics. An invalid reply counts as a miss on every check."""
    n, mentions = len(replies), sum(len(r["case"]["must_mention"]) for r in replies)
    valid = record = rule = hits = fixes = fallbacks = 0
    for r in replies:
        fallbacks += agent.parse_reply(r["text"], r["violation"]) is None
        result = valid_schema(r["text"])
        if not result:
            continue
        valid += 1
        record += result.record_id == r["case"]["record_id"]
        rule += result.rule_id == r["case"]["rule_id"]
        said = normalise(f"{result.explanation} {result.suggested_fix}")
        hits += sum(normalise(word) in said for word in r["case"]["must_mention"])
        fixes += bool(result.suggested_fix.strip())
    return {"cases": n, "schema_valid": percent(valid, n), "record_id": percent(record, n),
            "rule_id": percent(rule, n), "must_mention": percent(hits, mentions),
            "fix_present": percent(fixes, n), "fallbacks": fallbacks if n else None,
            "latency_ms": sum(r["latency_ms"] for r in replies) / n if n else None}


METRICS = [("schema_valid", "Schema validity %"), ("record_id", "Correct record_id %"),
           ("rule_id", "Correct rule_id %"), ("must_mention", "must_mention hit %"),
           ("fix_present", "Fix non-empty %")]


def compare(one, two):
    """Rows of (label, v1, v2, flag). Flag when v2 is worse by more than 2 points."""
    rows = []
    for key, label in METRICS:
        worse = one[key] is not None and two[key] is not None and \
            one[key] - two[key] > REGRESSION_POINTS + 1e-9
        rows.append((label, one[key], two[key], "REGRESSION" if worse else ""))
    rates = [percent(s["fallbacks"], s["cases"]) for s in (one, two)]
    worse = None not in rates and rates[1] - rates[0] > REGRESSION_POINTS + 1e-9
    rows.append(("Fallback count", one["fallbacks"], two["fallbacks"],
                 "REGRESSION" if worse else ""))
    rows.append(("Average latency ms", one["latency_ms"], two["latency_ms"], "not flagged"))
    return rows


# --- LLM judge ---------------------------------------------------------------

def parse_scores(text, case_ids):
    """Strict JSON list covering exactly these cases, or None."""
    try:
        scores = TypeAdapter(list[JudgeScore]).validate_json(text)
    except ValidationError:
        return None
    return scores if [s.case_id for s in scores] == case_ids else None


def judge(session, replies, version):
    """Grade the valid explanations of one prompt version, ten per call."""
    items = []
    for r in replies:
        result = agent.parse_reply(r["text"], r["violation"])
        if result:
            items.append({"case_id": r["case"]["case_id"], "violation": r["case"]["violation"],
                          "explanation": result.explanation,
                          "suggested_fix": result.suggested_fix})
    if not items:
        return {"status": "not run: no valid explanations to judge"}
    rubric, scores, models = RUBRIC_PATH.read_text(encoding="utf-8"), [], []
    for start in range(0, len(items), JUDGE_BATCH):
        batch = items[start:start + JUDGE_BATCH]
        reply = session.get(f"judge:{version}:{start // JUDGE_BATCH + 1}", rubric,
                            json.dumps(batch, ensure_ascii=False))
        if not reply:
            return {"status": "not run: no judge reply (stopped, error or not cached)"}
        parsed = parse_scores(reply["text"], [item["case_id"] for item in batch])
        if not parsed:
            return {"status": "failed: judge output was not the required JSON"}
        scores += parsed
        models.append(reply.get("model", "not reported"))
    means = {c: sum(getattr(s, c) for s in scores) / len(scores) for c in CRITERIA}
    return {"status": "ok", "count": len(scores), "models": models, **means,
            "average": sum(means.values()) / len(means)}


# --- which model answered ----------------------------------------------------

MIXED_WARNING = ("**More than one model wrote explanations, so v1 vs v2 differences may "
                 "come from the model and not the prompt.**")


def count_models(names):
    """'model-a x12, model-b x8'"""
    return ", ".join(f"{name} x{n}" for name, n in sorted(Counter(names).items()))


def model_section(replies, judged):
    """List the models that really answered, per prompt version and for the judge."""
    lines = ["| Step | Models that answered |", "|---|---|"]
    lines += [f"| {v} explanations | {count_models(r['model'] for r in replies[v]) or 'none'} |"
              for v in VERSIONS]
    names = [m for result in judged.values() for m in result.get("models", [])]
    lines.append(f"| Judge calls | {count_models(names) or 'none'} |")
    if len({r["model"] for v in VERSIONS for r in replies[v]}) > 1:
        lines += ["", MIXED_WARNING]
    return "\n".join(lines)


# --- report ------------------------------------------------------------------

LIMITATIONS = [
    "We wrote both the data and the rules, so rule scores of 1.000 mean the code matches "
    "the spec, not real-world accuracy.",
    "Synthetic data only. Live runs use whatever endpoint is listed above; free endpoints "
    "can change, slow down or be rate limited.",
    "Only 20 cases, one attempt each (no retry, to stay within the request budget), so "
    "one case is worth 5 points.",
    "must_mention is a text match, so a correct paraphrase can be counted as a miss.",
    "The judge is an LLM set by the same settings as the writer, and it has not been "
    "checked against human grades.",
]


def number(value):
    if value is None:
        return "n/a"
    return str(value) if isinstance(value, int) else f"{value:.1f}"


def version_section(scores):
    lines = ["| Metric | v1 | v2 | Flag |", "|---|---|---|---|"]
    lines += [f"| {label} | {number(a)} | {number(b)} | {flag} |"
              for label, a, b, flag in compare(scores["v1"], scores["v2"])]
    return "\n".join(lines)


def judge_section(judged):
    if isinstance(judged, str):
        return judged
    lines = ["| Prompt | Judged | Accuracy | Clarity | Actionability | Average |",
             "|---|---|---|---|---|---|"]
    for version, result in judged.items():
        if result["status"] != "ok":
            lines.append(f"| {version} | {result['status']} | | | | |")
            continue
        marks = " | ".join(f"{result[c]:.2f}" for c in CRITERIA + ["average"])
        lines.append(f"| {version} | {result['count']} | {marks} |")
    if all(r["status"] == "ok" for r in judged.values()):
        worse = judged["v2"]["average"] < judged["v1"]["average"]
        lines.append("\n**REGRESSION: v2 judge average is lower than v1.**" if worse
                     else "\nNo judge regression: v2 average is not lower than v1.")
    else:
        lines.append("\nNo judge comparison: scores are missing for a version.")
    return "\n".join(lines)


def render(info, rules, scores, judged, models):
    flags = [row[0] for row in compare(scores["v1"], scores["v2"]) if row[3] == "REGRESSION"]
    verdict = f"**REGRESSION in: {', '.join(flags)}**" if flags else \
        "No regression on the automated metrics."
    if not scores["v1"]["cases"] or not scores["v2"]["cases"]:
        verdict = "No comparison: a version has no scored cases."
    header = [f"- {label}: {value}" for label, value in info]
    return "\n".join(
        ["# Eval results", "", *header, "", "## Rules vs ground truth", "",
         format_table(rules), "", "## Explanations: prompt v1 vs v2", "",
         version_section(scores), "", verdict, "", "## LLM judge (1-5)", "",
         judge_section(judged), "", *models, "## Limitations", "",
         *[f"- {item}" for item in LIMITATIONS], ""])


# --- run ---------------------------------------------------------------------

def run(mock=False, cache_only=False, client=None):
    """Run the whole eval. Return (report text, requests used now)."""
    provider, model, key = agent.get_settings()
    if mock:
        provider, model = "mock", agent.MOCK_MODEL
    session = None
    if provider != "mock":
        if client is None and not cache_only:
            client = agent.make_client()
        if client:
            client.delay = EVAL_DELAY  # only the OpenRouter client waits
        session = Session(client, provider, model, CACHE_PATH, cache_only)
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    replies = {v: get_replies(session, cases, v) for v in VERSIONS}

    # Compare the two prompts on the same cases, even if a run stopped early.
    common = set.intersection(*[{r["case"]["case_id"] for r in replies[v]} for v in VERSIONS])
    scores = {v: score_replies([r for r in replies[v] if r["case"]["case_id"] in common])
              for v in VERSIONS}
    if session:
        judged = {v: judge(session, replies[v], v) for v in VERSIONS}
        session.record_run()
    else:
        judged = "Skipped: mock mode has no LLM, and template text is not judged."

    used = session.used if session else 0
    models = ["## Models used", "", model_section(replies, judged), ""] if session else []
    info = [("Date", date.today().isoformat()), ("Provider", provider), ("Model", model),
            ("Mode", "live" if session else "mock (template output, not an LLM)"),
            ("Requests used in this run", f"{used} of {BUDGET}")]
    if session and "_run" in session.cache:
        saved = session.cache["_run"]
        info.append(("Saved replies", f"collected up to {saved['date']}, "
                                      f"{saved['requests']} requests in total"))
    info.append(("Cases scored", f"v1 {len(replies['v1'])}/{len(cases)}, "
                                 f"v2 {len(replies['v2'])}/{len(cases)}, "
                                 f"compared on {len(common)}"))
    if session and session.errors:
        # Only the status code goes in the report; full text stays on the console.
        codes = sorted({e.split(":")[0] for e in session.errors})
        info.append(("API errors", f"{len(session.errors)} ({', '.join(codes)})"
                                   + (", run stopped early" if session.stopped else "")))
        print("\n".join(session.errors))

    for version in VERSIONS:
        answered = sorted({r.get("model", model) for r in replies[version]})
        db.log_run({
            "input_hash": db.hash_input(CASES_PATH.read_bytes()), "row_count": len(cases),
            "violation_count": len(replies[version]), "not_checked_count": 0,
            "rule_version": RULE_VERSION, "prompt_version": version, "mode": provider,
            "model": ", ".join(answered) or model,
            "latency_ms": sum(r["latency_ms"] for r in replies[version])})
    rules = evaluate_rules(ROOT / "data" / "purchase_orders.csv",
                           ROOT / "data" / "ground_truth.csv")
    return render(info, rules, scores, judged, models), used


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--mock", action="store_true", help="no API calls")
    parser.add_argument("--cache-only", action="store_true", help="use saved replies only")
    args = parser.parse_args(argv)
    report, used = run(args.mock, args.cache_only)
    path = RESULTS_PATH
    # A mock run must not overwrite real results.
    if "- Mode: live" not in report and path.exists() and \
            "- Mode: live" in path.read_text(encoding="utf-8"):
        path = path.with_name("results_mock.md")
    path.write_text(report, encoding="utf-8")
    print(report.split("## Limitations")[0])
    print(f"Requests used in this run: {used} of {BUDGET}. Report: {path.name}")


if __name__ == "__main__":
    main()
