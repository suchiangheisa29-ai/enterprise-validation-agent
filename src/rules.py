"""The six business rules. Plain Python: no LLM is involved in pass or fail.

Every check_* function takes the whole table and returns a list of findings,
each either a Violation or a NotChecked.
"""
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import pandas as pd

from src.schemas import NotChecked, Violation

RULE_VERSION = "1.0"
REQUIRED_COLUMNS = ["po_id", "vendor", "gstin", "qty", "unit_price", "total",
                    "order_date", "delivery_date", "approved_by"]
PLACEHOLDERS = {"", "-", "na", "n/a", "nan", "none", "null"}
GSTIN_PATTERN = re.compile(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]", re.ASCII)
# Slash and dash dates are read day first.
DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%b %d, %Y"]
TOLERANCE = Decimal("0.01")
APPROVAL_LIMIT = Decimal("500000")


# --- reading and cleaning ---------------------------------------------------

def load_csv(source):
    """Read every cell as text, so 'N/A' and blanks arrive unchanged."""
    return pd.read_csv(source, dtype=str, keep_default_na=False, encoding="utf-8-sig")


def prepare(table):
    """Check the columns and make sure each row has a record_id."""
    missing = [c for c in REQUIRED_COLUMNS if c not in table.columns]
    if missing:
        raise ValueError(f"Missing columns: {', '.join(missing)}")
    table = table.fillna("").astype(str)
    if "record_id" not in table.columns:
        table.insert(0, "record_id", [f"ROW-{n:03d}" for n in range(1, len(table) + 1)])
    ids = table["record_id"].str.strip()
    if (ids == "").any() or ids.duplicated().any():
        raise ValueError("record_id values must be present and unique")
    return table


def is_missing(value):
    return value.strip().lower() in PLACEHOLDERS


def parse_amount(value):
    """Return a Decimal, or None if the text is not a number."""
    text = re.sub(r"₹|rs\.?|inr|,|\s", "", value.strip().lower())
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def parse_date(value):
    """Return a date, or None if no known format fits."""
    text = " ".join(value.split())
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    return None


# --- building findings ------------------------------------------------------

def violation(row, rule_id, severity, field, evidence, expected, actual):
    return Violation(record_id=row["record_id"], rule_id=rule_id, severity=severity,
                     field=field, evidence=evidence, expected=expected, actual=actual)


def not_checked(row, rule_id, fields):
    """Say which of the needed fields stopped the rule from running."""
    return NotChecked(record_id=row["record_id"], rule_id=rule_id,
                      field=", ".join(fields), reason="missing or unreadable value")


def read_values(row, parsers):
    """Parse several fields. Return (values, names of fields that failed)."""
    values = {name: parse(row[name]) for name, parse in parsers.items()}
    return values, [name for name, value in values.items() if value is None]


def records(table):
    return table.to_dict("records")


# --- the six rules ----------------------------------------------------------

def check_duplicate_po(table):
    """R1: the same PO ID appeared in an earlier record. The first one is fine."""
    findings, first_seen = [], {}
    # Order by record_id, so sorting the table does not move the blame.
    ordered = sorted(records(table), key=lambda r: (len(r["record_id"]), r["record_id"]))
    for row in ordered:
        if is_missing(row["po_id"]):
            findings.append(not_checked(row, "R1", ["po_id"]))
            continue
        key = row["po_id"].strip().upper()
        if key in first_seen:
            findings.append(violation(
                row, "R1", "high", "po_id", f"po_id='{row['po_id']}'",
                "a PO ID not used before", f"{key} already used by {first_seen[key]}"))
        else:
            first_seen[key] = row["record_id"]
    return findings


def check_missing_vendor(table):
    """R2: the vendor is blank or a placeholder."""
    return [violation(row, "R2", "high", "vendor", f"vendor='{row['vendor']}'",
                      "a vendor name", "missing")
            for row in records(table) if is_missing(row["vendor"])]


def check_gstin_format(table):
    """R3: the GSTIN is missing or has the wrong shape. No checksum or lookup."""
    findings = []
    for row in records(table):
        gstin = row["gstin"].strip().upper()
        if not GSTIN_PATTERN.fullmatch(gstin):
            findings.append(violation(
                row, "R3", "medium", "gstin", f"gstin='{row['gstin']}'",
                "15 characters, e.g. 27ABCDE1234F1Z5",
                "missing" if is_missing(gstin) else gstin))
    return findings


def check_amount_mismatch(table):
    """R4: qty * unit_price differs from total by more than 0.01."""
    findings = []
    for row in records(table):
        parsers = dict.fromkeys(["qty", "unit_price", "total"], parse_amount)
        values, failed = read_values(row, parsers)
        if failed:
            findings.append(not_checked(row, "R4", failed))
            continue
        expected = values["qty"] * values["unit_price"]
        if abs(expected - values["total"]) > TOLERANCE:
            evidence = (f"qty='{row['qty']}', unit_price='{row['unit_price']}', "
                        f"total='{row['total']}'")
            findings.append(violation(row, "R4", "high", "total", evidence,
                                      f"{expected:.2f}", f"{values['total']:.2f}"))
    return findings


def check_delivery_date(table):
    """R5: delivery is before the order. Same day is fine."""
    findings = []
    for row in records(table):
        values, failed = read_values(row, dict.fromkeys(["order_date", "delivery_date"], parse_date))
        if failed:
            findings.append(not_checked(row, "R5", failed))
            continue
        ordered, delivered = values["order_date"], values["delivery_date"]
        if delivered < ordered:
            evidence = f"order_date='{row['order_date']}', delivery_date='{row['delivery_date']}'"
            findings.append(violation(row, "R5", "medium", "delivery_date", evidence,
                                      f"on or after {ordered.isoformat()}",
                                      delivered.isoformat()))
    return findings


def check_approval(table):
    """R6: total above 500000 with no approver."""
    findings = []
    for row in records(table):
        total = parse_amount(row["total"])
        if total is None:
            findings.append(not_checked(row, "R6", ["total"]))
        elif total > APPROVAL_LIMIT and is_missing(row["approved_by"]):
            evidence = f"total='{row['total']}', approved_by='{row['approved_by']}'"
            findings.append(violation(row, "R6", "critical", "approved_by", evidence,
                                      f"an approver for orders above {APPROVAL_LIMIT}",
                                      f"no approver on {total:.2f}"))
    return findings


RULES = [check_duplicate_po, check_missing_vendor, check_gstin_format,
         check_amount_mismatch, check_delivery_date, check_approval]


def run_all_rules(table):
    """Run every rule. Return (violations, not_checked), ordered by record then rule."""
    table = prepare(table)
    findings = [f for rule in RULES for f in rule(table)]
    findings.sort(key=lambda f: (len(f.record_id), f.record_id, f.rule_id))
    return ([f for f in findings if isinstance(f, Violation)],
            [f for f in findings if isinstance(f, NotChecked)])
