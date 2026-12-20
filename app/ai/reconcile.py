from __future__ import annotations

import csv
import io
import json
from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.narrate import inr, narrate
from app.models import Advertiser, AdvertiserReport, AdvertiserReportRow, Conversion, Offer, ReconciliationRun

MAX_BYTES = 1_000_000
MAX_ROWS = 5000


def parse_report(content: bytes) -> list[dict]:
    if len(content) > MAX_BYTES:
        raise ValueError("CSV must be 1 MB or smaller")
    text = content.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("CSV needs a header row")
    fields = {name.strip().lower(): name for name in reader.fieldnames if name}
    click_key = fields.get("clickid") or fields.get("click_id")
    if not click_key:
        raise ValueError("CSV must include clickid or click_id")
    status_key = fields.get("status")
    txn_key = fields.get("transaction_id") or fields.get("txn_id")
    reason_key = fields.get("reason")
    rows = []
    for raw in reader:
        click_id = (raw.get(click_key) or "").strip()
        if not click_id:
            continue
        rows.append(
            {
                "click_id": click_id,
                "transaction_id": (raw.get(txn_key) or "").strip() or None if txn_key else None,
                "status": ((raw.get(status_key) or "approved").strip().lower() if status_key else "approved"),
                "reason": (raw.get(reason_key) or "").strip() or None if reason_key else None,
            }
        )
        if len(rows) > MAX_ROWS:
            raise ValueError("CSV has more than 5000 rows")
    return rows


def run_reconciliation(db: Session, advertiser_id: int, filename: str, content: bytes) -> ReconciliationRun:
    advertiser = db.get(Advertiser, advertiser_id)
    if not advertiser:
        raise ValueError("Advertiser not found")
    parsed = parse_report(content)
    report = AdvertiserReport(advertiser_id=advertiser_id, filename=filename, row_count=len(parsed))
    db.add(report)
    db.flush()
    for item in parsed:
        db.add(AdvertiserReportRow(report_id=report.id, **item))
    db.flush()

    offer_ids = [o.id for o in db.scalars(select(Offer).where(Offer.advertiser_id == advertiser_id)).all()]
    conversions = (
        db.scalars(select(Conversion).where(Conversion.offer_id.in_(offer_ids))).all() if offer_ids else []
    )
    by_click = {c.click_id: c for c in conversions}
    report_by_click = {}
    for item in parsed:
        report_by_click.setdefault(item["click_id"], item)
    txn_counts = Counter(item["transaction_id"] for item in parsed if item["transaction_id"])
    duplicates = [txn for txn, count in txn_counts.items() if count > 1]

    missing, rejected, mismatch, extra = [], [], [], []
    for conv in conversions:
        item = report_by_click.get(conv.click_id)
        if not item:
            missing.append(conv)
            continue
        if item["status"] in {"rejected", "reject", "declined"} and conv.status != "rejected":
            rejected.append({"conversion": conv, "reason": item.get("reason")})
        elif item["status"] != conv.status and not (
            item["status"] in {"approved", "approve"} and conv.status == "approved"
        ):
            mismatch.append({"conversion": conv, "report_status": item["status"], "ms_status": conv.status})
    for item in parsed:
        if item["click_id"] not in by_click:
            extra.append(item)

    disputed = float(
        sum(c.revenue for c in missing)
        + sum(item["conversion"].revenue for item in rejected)
        + sum(item["conversion"].revenue for item in mismatch)
    )
    facts = {
        "advertiser_id": advertiser.id,
        "advertiser_name": advertiser.name,
        "recorded": len(conversions),
        "advertiser_rows": len(parsed),
        "advertiser_approved": len([r for r in parsed if r["status"] in {"approved", "approve"}]),
        "missing": [{"click_id": c.click_id, "revenue": c.revenue, "status": c.status} for c in missing],
        "rejected": [
            {"click_id": item["conversion"].click_id, "revenue": item["conversion"].revenue, "reason": item["reason"]}
            for item in rejected
        ],
        "mismatch": [
            {
                "click_id": item["conversion"].click_id,
                "ms_status": item["ms_status"],
                "report_status": item["report_status"],
                "revenue": item["conversion"].revenue,
            }
            for item in mismatch
        ],
        "duplicates": duplicates,
        "extra": extra,
        "disputed_revenue": disputed,
    }
    fallback = (
        f"{advertiser.name}: Millionsight recorded {len(conversions)} conversions. "
        f"Advertiser report approved {facts['advertiser_approved']} rows. "
        f"{len(missing)} missing, {len(rejected)} rejected by advertiser, {len(mismatch)} status mismatches, "
        f"{len(duplicates)} duplicate transaction ids. Disputed revenue {inr(disputed)}. "
        "Investigate missing conversions and status mismatches first."
    )
    summary = narrate(
        "Explain this reconciliation result. Matching and money were computed by the application.",
        facts,
        fallback,
    )
    draft = (
        f"Subject: Conversion Reconciliation Required\n\n"
        f"Hi,\n\n"
        f"Our tracking records show {len(conversions)} conversions for {advertiser.name}, "
        f"while your latest reconciliation report lists {facts['advertiser_approved']} approved conversions.\n\n"
        f"We identified {len(missing)} transactions missing from your report and {len(mismatch)} with mismatched approval statuses. "
        f"Potential disputed revenue is {inr(disputed)}.\n\n"
        f"Could you please review the attached transaction details?\n"
    )
    run = ReconciliationRun(
        advertiser_id=advertiser_id,
        report_id=report.id,
        recorded=len(conversions),
        advertiser_approved=facts["advertiser_approved"],
        missing_count=len(missing),
        rejected_count=len(rejected),
        mismatch_count=len(mismatch),
        duplicate_count=len(duplicates),
        extra_count=len(extra),
        disputed_revenue=disputed,
        summary=summary,
        draft_email=draft,
        facts_json=json.dumps(facts),
    )
    db.add(run)
    db.flush()
    return run


SAMPLE_CSV = """clickid,transaction_id,status,reason
replace-with-real-clickid,txn-1001,approved,
missing-clickid-example,txn-1002,approved,
replace-with-real-clickid,txn-1001,approved,duplicate example
"""
