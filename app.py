"""Streamlit UI. Run: .venv\\Scripts\\python -m streamlit run app.py"""
import io
from pathlib import Path

import pandas as pd
import streamlit as st

from eval.run_eval import RESULTS_PATH, evaluate_rules, format_table
from src import agent, db
from src.rules import RULE_VERSION, load_csv, run_all_rules

ROOT = Path(__file__).resolve().parent
SAMPLE = ROOT / "data" / "purchase_orders.csv"
SEVERITIES = ["critical", "high", "medium"]
MAX_LIVE = 10  # violations per run sent to a live provider; the rest use templates


def validate(data, on_progress=None):
    """Rules first, then explanations, then log the run. `data` is the CSV bytes."""
    table = load_csv(io.BytesIO(data))
    violations, skipped = run_all_rules(table)
    explanations, meta = agent.explain_violations(
        violations, on_progress=on_progress, max_live=MAX_LIVE)
    db.log_run({
        "input_hash": db.hash_input(data), "row_count": len(table),
        "violation_count": len(violations), "not_checked_count": len(skipped),
        "rule_version": RULE_VERSION, "prompt_version": meta["prompt_version"],
        "mode": meta["provider"], "model": meta["model"], "latency_ms": meta["latency_ms"],
    })
    return {"rows": len(table), "violations": violations, "skipped": skipped,
            "explanations": explanations, "meta": meta}


def violation_table(result):
    """One row per violation, with its explanation."""
    rows = []
    for v, e, source in zip(result["violations"], result["explanations"],
                            result["meta"]["sources"]):
        rows.append({**v.model_dump(), "explanation": e.explanation,
                     "suggested_fix": e.suggested_fix, "source": source,
                     "confidence": e.confidence if source == "llm" else None})
    return pd.DataFrame(rows)


def safe_cell(value):
    """Stop spreadsheet programs from running uploaded text as a formula."""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def audit_report(result):
    """CSV of every violation, then every check that could not run."""
    checked = violation_table(result).assign(status="violation")
    skipped = pd.DataFrame([s.model_dump() for s in result["skipped"]]).assign(status="not_checked")
    report = pd.concat([checked, skipped], ignore_index=True)
    return report.map(safe_cell).to_csv(index=False).encode("utf-8-sig")


def run_and_store(data):
    """Validate and keep the result, or show why the file cannot be used."""
    st.session_state.pop("result", None)
    bar = st.progress(0.0, text="Validating...")
    try:
        st.session_state["result"] = validate(
            data, lambda done, total: bar.progress(done / total, f"Explaining {done}/{total}"))
    except ValueError as error:  # missing columns, empty file, bad encoding
        st.error(f"Cannot validate this file. {error}")
    bar.empty()


def show_results(result):
    meta, violations = result["meta"], result["violations"]
    cards = st.columns(4)
    cards[0].metric("Rows checked", result["rows"])
    cards[1].metric("Violations", len(violations))
    cards[2].metric("Not checked", len(result["skipped"]))
    cards[3].metric("Critical", sum(v.severity == "critical" for v in violations))
    st.caption(f"{mode_label(meta['provider'], meta['model'])} | prompt: "
               f"{meta['prompt_version']} | {meta['latency_ms']:.0f} ms")
    if meta["capped"]:
        st.warning(f"Live explanations are limited to {MAX_LIVE} per run. {meta['capped']} of "
                   f"{len(violations)} violations use template text.")
    if meta["fallbacks"]:
        first_error = meta["errors"][0] if meta["errors"] else "invalid replies"
        st.warning(f"{meta['fallbacks']} explanations fell back to templates. {first_error}")

    st.download_button("Download audit report (CSV)", audit_report(result),
                       "audit_report.csv", "text/csv")
    if violations:
        chosen = st.multiselect("Severity", SEVERITIES, default=SEVERITIES)
        table = violation_table(result)
        table = table[table["severity"].isin(chosen)]
        st.dataframe(table, hide_index=True)
        st.subheader("Explanations")
        for row in table.to_dict("records"):
            with st.expander(f"{row['record_id']} | {row['rule_id']} | {row['severity']}"):
                st.text(f"{row['explanation']}\n\nSuggested fix: {row['suggested_fix']}\n"
                        f"Evidence: {row['evidence']}\nSource: {row['source']}")
    else:
        st.success("No violations found.")
    if result["skipped"]:
        st.subheader("Not checked")
        st.dataframe(pd.DataFrame([s.model_dump() for s in result["skipped"]]), hide_index=True)


def mode_label(provider, model):
    return "Mode: mock" if provider == "mock" else f"Mode: {provider} / {model}"


def validate_tab():
    provider, model, _ = agent.get_settings()
    if provider == "mock":
        st.info("Mode: mock. Explanations come from templates; nothing leaves this machine.")
    else:
        st.info(f"{mode_label(provider, model)}. Violation details are sent to this "
                "provider for at most "
                f"{MAX_LIVE} violations per run. The rest use templates.")
    upload = st.file_uploader("Upload a purchase-order CSV", type="csv")
    if upload is not None and st.button("Validate upload"):
        run_and_store(upload.getvalue())
    if st.button("Use sample data"):
        run_and_store(SAMPLE.read_bytes())
    if "result" in st.session_state:
        show_results(st.session_state["result"])


def evals_tab():
    if RESULTS_PATH.exists():
        st.markdown(RESULTS_PATH.read_text(encoding="utf-8"))
        return
    st.info("No eval results yet. Run: python -m eval.run_eval")
    st.write("Current rule scores on the sample data, computed now:")
    st.markdown(format_table(evaluate_rules(SAMPLE, ROOT / "data" / "ground_truth.csv")))


st.set_page_config(page_title="Enterprise Validation Agent", layout="wide")
st.title("Enterprise Validation Agent")
first, second = st.tabs(["Validate", "Evals"])
with first:
    validate_tab()
with second:
    evals_tab()
