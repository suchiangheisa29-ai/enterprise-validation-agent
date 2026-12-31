import csv

import pandas as pd
import pytest
from pydantic import ValidationError

from data import generate_data
from src import rules
from src.schemas import NotChecked, Violation

GOOD = {"record_id": "ROW-001", "po_id": "PO-1", "vendor": "Acme", "gstin": "27ABCDE1234F1Z5",
        "item": "Paper", "qty": "2", "unit_price": "10.50", "total": "21.00",
        "order_date": "2026-04-01", "delivery_date": "2026-04-05", "approved_by": ""}


def table(*changes):
    """A table of good rows, each with the given changes applied."""
    return pd.DataFrame([{**GOOD, "record_id": f"ROW-{n:03d}", "po_id": f"PO-{n}", **c}
                         for n, c in enumerate(changes, start=1)])


def one(check, **change):
    return check(table(change))


@pytest.mark.parametrize("check", rules.RULES)
def test_good_row_has_no_findings(check):
    assert check(table({})) == []


def test_duplicate_flags_later_row_only():
    found = rules.check_duplicate_po(table({"po_id": "PO-9"}, {"po_id": " po-9 "}))
    assert [f.record_id for f in found] == ["ROW-002"]


def test_duplicate_blame_survives_sorting():
    shuffled = table({"po_id": "PO-9"}, {"po_id": "PO-9"}).iloc[::-1]
    assert rules.check_duplicate_po(shuffled)[0].record_id == "ROW-002"


def test_blank_po_id_is_not_checked():
    assert isinstance(one(rules.check_duplicate_po, po_id="")[0], NotChecked)


@pytest.mark.parametrize("vendor", ["", "   ", "N/A", "-", "null"])
def test_missing_vendor(vendor):
    assert one(rules.check_missing_vendor, vendor=vendor)[0].rule_id == "R2"


@pytest.mark.parametrize("gstin", ["", "27ABCDE1234F1Z", "27ABCDE1234F1Z55",
                                   "ABABCDE1234F1Z5", "27ABCDE1234F1X5"])
def test_bad_gstin(gstin):
    assert one(rules.check_gstin_format, gstin=gstin)[0].rule_id == "R3"


def test_lowercase_gstin_with_spaces_is_valid():
    assert one(rules.check_gstin_format, gstin=" 27abcde1234f1z5 ") == []


@pytest.mark.parametrize("total,flagged", [("21.01", False), ("21.02", True),
                                           ("₹21.00", False), ("121.00", True)])
def test_amount_tolerance(total, flagged):
    assert bool(one(rules.check_amount_mismatch, total=total)) is flagged


@pytest.mark.parametrize("qty", ["", "two", "NaN", "Infinity"])
def test_unreadable_amount_is_not_checked(qty):
    found = one(rules.check_amount_mismatch, qty=qty)[0]
    assert isinstance(found, NotChecked) and found.field == "qty"


@pytest.mark.parametrize("delivery,flagged", [("2026-04-01", False), ("2026-03-31", True)])
def test_delivery_date(delivery, flagged):
    assert bool(one(rules.check_delivery_date, delivery_date=delivery)) is flagged


def test_slash_dates_are_day_first():
    assert rules.parse_date("03/04/2026").isoformat() == "2026-04-03"


@pytest.mark.parametrize("value", ["", "31/02/2026", "soon"])
def test_unreadable_date_is_not_checked(value):
    assert isinstance(one(rules.check_delivery_date, delivery_date=value)[0], NotChecked)


@pytest.mark.parametrize("total,approver,flagged", [
    ("500000.00", "", False), ("500000.01", "", True),
    ("₹6,00,000.00", "N/A", True), ("600000", "K. Iyer", False)])
def test_approval_limit(total, approver, flagged):
    assert bool(one(rules.check_approval, total=total, approved_by=approver)) is flagged


def test_record_id_is_added_when_absent():
    found, _ = rules.run_all_rules(table({"vendor": ""}).drop(columns="record_id"))
    assert found[0].record_id == "ROW-001"


def test_missing_column_is_rejected():
    with pytest.raises(ValueError, match="gstin"):
        rules.run_all_rules(table({}).drop(columns="gstin"))


def test_schema_is_strict():
    with pytest.raises(ValidationError):
        Violation(record_id=1, rule_id="R9", severity="low", field="", evidence="",
                  expected="", actual="")


# --- the generated dataset --------------------------------------------------

DATA = generate_data.DATA_DIR


def read_truth():
    with open(DATA / "ground_truth.csv", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_dataset_size_and_bad_share():
    truth = read_truth()
    assert len(truth) == 150
    assert sum(bool(t["expected_violations"]) for t in truth) == 53


def test_committed_csv_matches_the_generator():
    rows, _ = generate_data.build_dataset()
    saved = rules.load_csv(DATA / "purchase_orders.csv")
    assert saved.to_dict("records") == [{k: str(v) for k, v in r.items()} for r in rows]


def test_rules_match_ground_truth_even_when_sorted():
    data = rules.load_csv(DATA / "purchase_orders.csv").sort_values("vendor")
    violations, skipped = rules.run_all_rules(data)
    truth = read_truth()
    expected = {(t["record_id"], r) for t in truth
                for r in t["expected_violations"].split(";") if r}
    expected_skips = {(t["record_id"], t["expected_not_checked"]) for t in truth
                      if t["expected_not_checked"]}
    assert {(v.record_id, v.rule_id) for v in violations} == expected
    assert {(s.record_id, s.rule_id) for s in skipped} == expected_skips
