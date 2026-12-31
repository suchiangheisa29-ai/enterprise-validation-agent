"""Make messy purchase orders and the matching ground truth.

Labels are written when each defect is injected. This file never imports the rules.
"""
import csv
import random
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

SEED = 42
TOTAL_ROWS = 150
DATA_DIR = Path(__file__).parent
COLUMNS = ["record_id", "po_id", "vendor", "gstin", "item", "qty", "unit_price",
           "total", "order_date", "delivery_date", "approved_by"]

VENDORS = ["Shree Ganesh Traders", "Brahmaputra Supplies", "Deccan Industrial Co",
           "Nilgiri Office Mart", "Sahyadri Components", "Konkan Logistics",
           "Aravalli Steel Works", "Loktak Electricals"]
ITEMS = ["Steel rods", "A4 paper", "LED panels", "Copper wire", "Office chairs",
         "Laptops", "Safety helmets", "Packing boxes"]
APPROVERS = ["A. Sharma", "R. Devi", "K. Iyer", "M. Khan"]

# Single-defect rows per rule, plus rows that carry two defects (61 labels in all).
SINGLES = {"R1": 9, "R2": 7, "R3": 7, "R4": 7, "R5": 7, "R6": 8}
DOUBLES = [("R1", "R3"), ("R2", "R4"), ("R3", "R5"), ("R4", "R6"),
           ("R1", "R5"), ("R2", "R6"), ("R3", "R4"), ("R2", "R5")]


def make_gstin(rng):
    """Build a GSTIN with a valid format."""
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    return (f"{rng.randint(1, 37):02d}" + "".join(rng.choices(letters, k=5))
            + f"{rng.randint(0, 9999):04d}" + rng.choice(letters) + "1Z"
            + rng.choice(letters + "0123456789"))


def make_clean_row(rng, number, gstins):
    """Build one row that breaks no rule. Values stay typed until the end."""
    vendor = rng.choice(VENDORS)
    qty = rng.randint(1, 200)
    price = Decimal(rng.randint(5000, 200000)) / 100  # max total is 400000
    ordered = date(2026, 1, 1) + timedelta(days=rng.randint(0, 320))
    return {
        "record_id": f"ROW-{number:03d}", "po_id": f"PO-{1000 + number}",
        "vendor": vendor, "gstin": gstins[vendor], "item": rng.choice(ITEMS),
        "qty": qty, "unit_price": price, "total": qty * price,
        "order_date": ordered, "delivery_date": ordered + timedelta(days=rng.randint(1, 30)),
        "approved_by": rng.choice(APPROVERS + [""]),
    }


def make_large(rng, row):
    """Push a row above the approval limit."""
    row["qty"] = rng.randint(300, 900)
    row["unit_price"] = Decimal(rng.randint(200000, 300000)) / 100
    row["total"] = row["qty"] * row["unit_price"]


def inject(rng, rows, index, rules):
    """Break a row so that it violates exactly the given rules."""
    row = rows[index]
    if "R6" in rules:  # first, because it changes the amounts
        make_large(rng, row)
        row["approved_by"] = ""
    if "R4" in rules:
        row["total"] += Decimal(rng.choice(["100.00", "-50.00", "0.50", "1000.00"]))
    if "R1" in rules:
        row["po_id"] = rows[rng.randrange(index)]["po_id"]
    if "R2" in rules:
        row["vendor"] = rng.choice(["", "   ", "N/A", "-", "null"])
    if "R3" in rules:
        good = row["gstin"]
        row["gstin"] = rng.choice(["", good[:-1], good + "7", "AB" + good[2:],
                                   good[:13] + "X" + good[14]])
    if "R5" in rules:
        row["delivery_date"] = row["order_date"] - timedelta(days=rng.randint(1, 20))


def add_near_misses(rows, clean, rng):
    """Turn some clean rows into edge cases that must NOT be flagged."""
    picked = rng.sample(clean, 12 + 5)
    for i in picked[:3]:  # exactly the limit, no approval
        rows[i].update(qty=1000, unit_price=Decimal("500.00"),
                       total=Decimal("500000.00"), approved_by="")
    for i in picked[3:6]:  # same-day delivery
        rows[i]["delivery_date"] = rows[i]["order_date"]
    for i in picked[6:9]:  # lowercase but valid GSTIN
        rows[i]["gstin"] = rows[i]["gstin"].lower()
    for i in picked[9:12]:  # rounding difference inside tolerance
        rows[i]["total"] += Decimal("0.01")
    return picked[12:]  # rows that will get a value blanked


def add_noise(rng, row):
    """Format values the messy way. This never changes what a value means."""
    if row["vendor"].strip() in VENDORS:
        style = rng.choice([str, str, str.lower, str.upper,
                            lambda v: f"  {v} ", lambda v: v.replace(" ", "  ")])
        row["vendor"] = style(row["vendor"])
    for key in ("po_id", "item", "gstin"):
        if row[key] and rng.random() < 0.15:
            row[key] = f" {row[key]}  "
    for key in ("unit_price", "total"):
        row[key] = rng.choice(["{:.2f}", "{:.2f}", "{:,.2f}", "₹{:,.2f}"]).format(row[key])
    for key in ("order_date", "delivery_date"):
        if row[key]:
            fmt = rng.choice(["%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%b %d, %Y"])
            row[key] = row[key].strftime(fmt)


def build_dataset(seed=SEED):
    """Return (rows, truth). Same seed gives the same data."""
    rng = random.Random(seed)
    gstins = {v: make_gstin(rng) for v in VENDORS}
    rows = [make_clean_row(rng, n, gstins) for n in range(1, TOTAL_ROWS + 1)]
    for row in rows:  # large clean orders that are properly approved
        if rng.random() < 0.05:
            make_large(rng, row)
            row["approved_by"] = rng.choice(APPROVERS)

    defects = [(rule,) for rule, count in SINGLES.items() for _ in range(count)] + DOUBLES
    bad = sorted(rng.sample(range(1, TOTAL_ROWS), len(defects)))  # row 0 can't be a duplicate
    rng.shuffle(defects)
    labels = {i: sorted(rules) for i, rules in zip(bad, defects)}
    for i, rules in labels.items():  # ascending order, so copied PO IDs are final
        inject(rng, rows, i, rules)

    clean = [i for i in range(TOTAL_ROWS) if i not in labels]
    unchecked = {}
    for i, column in zip(add_near_misses(rows, clean, rng),
                         ["delivery_date"] * 3 + ["qty"] * 2):
        rows[i][column] = ""
        unchecked[i] = "R5" if column == "delivery_date" else "R4"

    for row in rows:
        add_noise(rng, row)
    truth = [{"record_id": row["record_id"],
              "expected_violations": ";".join(labels.get(i, [])),
              "expected_not_checked": unchecked.get(i, "")}
             for i, row in enumerate(rows)]
    return rows, truth


def write_csv(path, columns, rows):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    rows, truth = build_dataset()
    write_csv(DATA_DIR / "purchase_orders.csv", COLUMNS, rows)
    write_csv(DATA_DIR / "ground_truth.csv",
              ["record_id", "expected_violations", "expected_not_checked"], truth)
    bad = sum(1 for t in truth if t["expected_violations"])
    print(f"rows={len(rows)} bad={bad} ({bad / len(rows):.1%})")


if __name__ == "__main__":
    main()
