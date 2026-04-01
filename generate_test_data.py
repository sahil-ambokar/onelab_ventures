"""
Onelab AI Readiness Assessment — Test Data Generator
=====================================================
Generates two CSV files:
  1. platform_transactions.csv  — transactions recorded instantly by the payments platform
  2. bank_settlements.csv       — batched settlements as reported by the bank (1–2 day lag)

Assumptions (stated explicitly as required by the assessment):
  - Currency: USD, all amounts positive unless it's a refund
  - Settlement lag: 1 business day for most transactions, 2 days for a few
  - Batch ID: the bank groups settlements by processing date (not transaction date)
  - Rounding: platform stores raw float; bank rounds to 2 decimal places per transaction
    before summing — this creates a tiny discrepancy when many small amounts are batched
  - Duplicate: the platform accidentally double-recorded one transaction (same txn_id prefix, different suffix)
  - Refund: one refund appears on the platform side with no matching original transaction in the dataset
  - Month boundary: one transaction recorded on 31 Jan settles on 1 Feb (next month)
"""

import csv
import random
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

random.seed(42)  # reproducible output

# ── helpers ──────────────────────────────────────────────────────────────────

def business_days_later(d: date, n: int) -> date:
    """Return d + n business days (skips Sat/Sun)."""
    current = d
    added = 0
    while added < n:
        current += timedelta(days=1)
        if current.weekday() < 5:  # Mon–Fri
            added += 1
    return current

def fmt(amount: float) -> str:
    return f"{amount:.4f}"   # platform stores 4 decimal places

def bank_round(amount: float) -> str:
    return str(Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

# ── generate clean base transactions (January 2024) ──────────────────────────

START = date(2024, 1, 2)   # first business day of January
END   = date(2024, 1, 31)  # last day of January

MERCHANTS = ["MerchantA", "MerchantB", "MerchantC", "MerchantD"]
METHODS   = ["card", "wallet", "bank_transfer"]

platform_rows = []
txn_counter   = 1000

current = START
while current <= END:
    if current.weekday() < 5:                        # only weekdays
        n = random.randint(4, 8)                     # 4–8 txns per day
        for _ in range(n):
            txn_id   = f"TXN-{txn_counter}"
            amount   = round(random.uniform(10.00, 999.99), 4)
            merchant = random.choice(MERCHANTS)
            method   = random.choice(METHODS)
            platform_rows.append({
                "txn_id":       txn_id,
                "recorded_at":  str(current),
                "merchant":     merchant,
                "method":       method,
                "amount":       fmt(amount),
                "status":       "captured",
                "note":         "",
            })
            txn_counter += 1
    current += timedelta(days=1)

# ── plant GAP 1: next-month settlement ───────────────────────────────────────
# Pick the last transaction on Jan 31 and mark it for settlement on Feb 1.
# It will be missing from the January bank file.
gap1_txn = platform_rows[-1].copy()
gap1_txn["note"] = "GAP1:next_month_settlement"
platform_rows[-1] = gap1_txn      # keep in platform file as Jan 31
gap1_settle_date  = date(2024, 2, 1)   # lands in February bank batch

# ── plant GAP 2: rounding difference ─────────────────────────────────────────
# Pick 5 transactions with 3–4 decimal place amounts.
# Platform sums them exactly; bank rounds each before summing → tiny delta.
gap2_indices = random.sample(range(10, 40), 5)
for i in gap2_indices:
    platform_rows[i]["amount"] = fmt(round(random.uniform(100.001, 500.009), 4))
    platform_rows[i]["note"]   = "GAP2:rounding_candidate"

# ── plant GAP 3: duplicate entry on platform ─────────────────────────────────
# Clone one mid-month transaction with a slightly different ID suffix.
gap3_source = platform_rows[30].copy()
gap3_dup    = gap3_source.copy()
gap3_dup["txn_id"] = gap3_source["txn_id"] + "-DUP"
gap3_dup["note"]   = "GAP3:duplicate_entry"
platform_rows.insert(31, gap3_dup)   # inserted right after the original

# ── plant GAP 4: refund with no matching original ─────────────────────────────
gap4_refund = {
    "txn_id":      "TXN-REFUND-9999",
    "recorded_at": "2024-01-20",
    "merchant":    "MerchantB",
    "method":      "card",
    "amount":      fmt(-149.9900),   # negative = refund
    "status":      "refunded",
    "note":        "GAP4:refund_no_original",
}
platform_rows.append(gap4_refund)

# ── write platform_transactions.csv ──────────────────────────────────────────
PLATFORM_FILE = "platform_transactions.csv"
FIELDNAMES_P  = ["txn_id", "recorded_at", "merchant", "method", "amount", "status", "note"]

with open(PLATFORM_FILE, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=FIELDNAMES_P)
    w.writeheader()
    w.writerows(platform_rows)

print(f"✓ Written {len(platform_rows)} rows → {PLATFORM_FILE}")

# ── build bank settlement rows ────────────────────────────────────────────────
# Rules:
#   • Normal txns settle 1 business day later (some 2 days)
#   • Refunds appear as negative settlements
#   • GAP1 txn settles in February → excluded from January bank file
#   • GAP3 duplicate → bank only receives & settles the original, NOT the dup
#   • GAP4 refund → bank has NO matching settlement (orphan on platform side)
#   • GAP2 amounts are rounded per transaction before appearing in bank file

bank_rows = []
settle_counter = 5000

excluded_ids = {gap3_dup["txn_id"], gap4_refund["txn_id"], gap1_txn["txn_id"]}

for row in platform_rows:
    if row["txn_id"] in excluded_ids:
        continue   # these gaps are intentionally absent from the bank file

    txn_date   = date.fromisoformat(row["recorded_at"])
    lag        = random.choices([1, 2], weights=[80, 20])[0]
    settle_dt  = business_days_later(txn_date, lag)

    # Only include January settlements in the bank file
    if settle_dt.month != 1:
        continue

    raw_amount = float(row["amount"])
    # GAP2: bank rounds each amount to 2dp before settlement
    settled_amt = bank_round(abs(raw_amount)) if raw_amount >= 0 else f"-{bank_round(abs(raw_amount))}"

    bank_rows.append({
        "settlement_id":    f"SET-{settle_counter}",
        "source_txn_id":    row["txn_id"],
        "settlement_date":  str(settle_dt),
        "merchant":         row["merchant"],
        "settled_amount":   settled_amt,
        "batch_id":         f"BATCH-{settle_dt.strftime('%Y%m%d')}",
        "note":             "",
    })
    settle_counter += 1

# ── write bank_settlements.csv ────────────────────────────────────────────────
BANK_FILE      = "bank_settlements.csv"
FIELDNAMES_B   = ["settlement_id", "source_txn_id", "settlement_date",
                  "merchant", "settled_amount", "batch_id", "note"]

with open(BANK_FILE, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=FIELDNAMES_B)
    w.writeheader()
    w.writerows(bank_rows)

print(f"✓ Written {len(bank_rows)} rows → {BANK_FILE}")

# ── summary ───────────────────────────────────────────────────────────────────
print("\n── Planted Gaps Summary ──────────────────────────────────────────")
print(f"  GAP 1 │ Next-month settlement : {gap1_txn['txn_id']} (Jan 31 → Feb 1)")
print(f"  GAP 2 │ Rounding differences  : {len(gap2_indices)} transactions with 4dp amounts")
print(f"  GAP 3 │ Duplicate on platform : {gap3_dup['txn_id']} (clone of {gap3_source['txn_id']})")
print(f"  GAP 4 │ Refund, no original   : {gap4_refund['txn_id']} (amount: {gap4_refund['amount']})")
print("─────────────────────────────────────────────────────────────────")
