from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Advertiser, Affiliate, Click, Conversion, Invoice, Offer


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def day_start(value: datetime | None = None) -> datetime:
    stamp = value or utcnow()
    return stamp.replace(hour=0, minute=0, second=0, microsecond=0)


def parse_range(date_from: str | None, date_to: str | None) -> tuple[datetime | None, datetime | None]:
    start = datetime.fromisoformat(date_from) if date_from else None
    end = None
    if date_to:
        end = datetime.fromisoformat(date_to)
        if len(date_to) == 10:
            end = end.replace(hour=23, minute=59, second=59)
    return start, end


def _in_range(column, start: datetime | None, end: datetime | None):
    clauses = []
    if start is not None:
        clauses.append(column >= start)
    if end is not None:
        clauses.append(column <= end)
    return clauses


def _filtered(stmt, column, start: datetime | None, end: datetime | None):
    clauses = _in_range(column, start, end)
    return stmt.where(*clauses) if clauses else stmt


def network_summary(db: Session, date_from: str | None = None, date_to: str | None = None) -> dict:
    start, end = parse_range(date_from, date_to)
    clicks = db.scalar(_filtered(select(func.count(Click.id)), Click.created_at, start, end)) or 0
    approved = db.scalars(
        _filtered(select(Conversion).where(Conversion.status == "approved"), Conversion.created_at, start, end)
    ).all()
    pending = (
        db.scalar(
            _filtered(
                select(func.count(Conversion.id)).where(Conversion.status == "pending"),
                Conversion.created_at,
                start,
                end,
            )
        )
        or 0
    )
    revenue = float(sum(c.revenue for c in approved))
    payout = float(sum(c.payout for c in approved))
    return {
        "clicks": clicks,
        "conversions": len(approved),
        "pending_conversions": pending,
        "revenue": revenue,
        "payout": payout,
        "margin": revenue - payout,
        "date_from": date_from,
        "date_to": date_to,
    }


def today_summary(db: Session) -> dict:
    today = day_start().date().isoformat()
    return network_summary(db, today, today)


def yesterday_summary(db: Session) -> dict:
    day = (day_start() - timedelta(days=1)).date().isoformat()
    return network_summary(db, day, day)


def _offer_rows(db: Session) -> list[dict]:
    offers = db.scalars(select(Offer)).all()
    rows = []
    for offer in offers:
        clicks = db.scalar(select(func.count(Click.id)).where(Click.offer_id == offer.id)) or 0
        approved = db.scalars(
            select(Conversion).where(Conversion.offer_id == offer.id, Conversion.status == "approved")
        ).all()
        revenue = float(sum(c.revenue for c in approved))
        payout = float(sum(c.payout for c in approved))
        rows.append(
            {
                "offer_id": offer.id,
                "offer_name": offer.name,
                "status": offer.status,
                "clicks": clicks,
                "conversions": len(approved),
                "cr_percent": round((len(approved) / clicks * 100.0) if clicks else 0.0, 2),
                "revenue": revenue,
                "payout": payout,
                "margin": revenue - payout,
                "daily_cap": offer.daily_cap,
            }
        )
    return rows


def campaign_profit(db: Session) -> dict:
    rows = sorted(_offer_rows(db), key=lambda row: row["margin"], reverse=True)
    return {"campaigns": rows, "top": rows[0] if rows else None}


def losing_campaigns(db: Session) -> dict:
    rows = [row for row in _offer_rows(db) if row["clicks"] and row["margin"] <= 0]
    return {"campaigns": rows}


def focus_campaigns(db: Session) -> dict:
    day = day_start()
    rows = []
    for row in _offer_rows(db):
        if row["status"] != "active" or row["margin"] <= 0:
            continue
        today = (
            db.scalar(
                select(func.count(Conversion.id)).where(
                    Conversion.offer_id == row["offer_id"],
                    Conversion.created_at >= day,
                    Conversion.status != "rejected",
                )
            )
            or 0
        )
        cap = row["daily_cap"]
        if cap and today >= cap:
            continue
        rows.append({**row, "conversions_today": today})
    rows.sort(key=lambda item: item["margin"], reverse=True)
    return {"campaigns": rows[:5]}


def _publisher_rows(db: Session) -> list[dict]:
    affiliates = db.scalars(select(Affiliate)).all()
    rows = []
    for aff in affiliates:
        clicks = db.scalar(select(func.count(Click.id)).where(Click.affiliate_id == aff.id)) or 0
        approved = db.scalars(
            select(Conversion).where(Conversion.affiliate_id == aff.id, Conversion.status == "approved")
        ).all()
        payout = float(sum(c.payout for c in approved))
        revenue = float(sum(c.revenue for c in approved))
        rows.append(
            {
                "affiliate_id": aff.id,
                "affiliate_name": aff.name,
                "clicks": clicks,
                "conversions": len(approved),
                "cr_percent": round((len(approved) / clicks * 100.0) if clicks else 0.0, 2),
                "revenue": revenue,
                "payout": payout,
                "margin": revenue - payout,
            }
        )
    return rows


def top_publishers(db: Session) -> dict:
    rows = sorted(_publisher_rows(db), key=lambda row: row["margin"], reverse=True)
    return {"publishers": rows[:8], "top": rows[0] if rows else None}


def weak_publishers(db: Session) -> dict:
    now = utcnow()
    recent_start = now - timedelta(days=7)
    baseline_start = now - timedelta(days=14)
    weak = []
    for aff in db.scalars(select(Affiliate)).all():
        recent_clicks = (
            db.scalar(
                select(func.count(Click.id)).where(Click.affiliate_id == aff.id, Click.created_at >= recent_start)
            )
            or 0
        )
        recent_conv = (
            db.scalar(
                select(func.count(Conversion.id)).where(
                    Conversion.affiliate_id == aff.id,
                    Conversion.status == "approved",
                    Conversion.created_at >= recent_start,
                )
            )
            or 0
        )
        base_clicks = (
            db.scalar(
                select(func.count(Click.id)).where(
                    Click.affiliate_id == aff.id,
                    Click.created_at >= baseline_start,
                    Click.created_at < recent_start,
                )
            )
            or 0
        )
        base_conv = (
            db.scalar(
                select(func.count(Conversion.id)).where(
                    Conversion.affiliate_id == aff.id,
                    Conversion.status == "approved",
                    Conversion.created_at >= baseline_start,
                    Conversion.created_at < recent_start,
                )
            )
            or 0
        )
        recent_cr = (recent_conv / recent_clicks) if recent_clicks else 0.0
        base_cr = (base_conv / base_clicks) if base_clicks else 0.0
        if recent_clicks >= 3 and base_clicks >= 3 and recent_cr < base_cr * 0.7:
            weak.append(
                {
                    "affiliate_id": aff.id,
                    "affiliate_name": aff.name,
                    "recent_clicks": recent_clicks,
                    "recent_conversions": recent_conv,
                    "recent_cr_percent": round(recent_cr * 100.0, 2),
                    "baseline_cr_percent": round(base_cr * 100.0, 2),
                }
            )
        elif recent_clicks >= 5 and recent_conv == 0:
            weak.append(
                {
                    "affiliate_id": aff.id,
                    "affiliate_name": aff.name,
                    "recent_clicks": recent_clicks,
                    "recent_conversions": recent_conv,
                    "recent_cr_percent": 0.0,
                    "baseline_cr_percent": round(base_cr * 100.0, 2),
                }
            )
    return {"publishers": weak}


def unpaid_advertisers(db: Session) -> dict:
    invoices = db.scalars(select(Invoice).where(Invoice.status != "paid")).all()
    advertisers = {row.id: row for row in db.scalars(select(Advertiser)).all()}
    unpaid_invoices = [
        {
            "invoice_id": inv.id,
            "advertiser_id": inv.advertiser_id,
            "advertiser_name": advertisers.get(inv.advertiser_id).name if advertisers.get(inv.advertiser_id) else None,
            "amount": inv.amount,
            "status": inv.status,
        }
        for inv in invoices
    ]
    unbilled = db.scalars(
        select(Conversion).where(Conversion.status == "approved", Conversion.invoice_status == "unbilled")
    ).all()
    offers = {offer.id: offer for offer in db.scalars(select(Offer)).all()}
    by_adv: dict[int, float] = {}
    for conv in unbilled:
        offer = offers.get(conv.offer_id)
        if not offer:
            continue
        by_adv[offer.advertiser_id] = by_adv.get(offer.advertiser_id, 0.0) + conv.revenue
    unbilled_rows = [
        {
            "advertiser_id": adv_id,
            "advertiser_name": advertisers.get(adv_id).name if advertisers.get(adv_id) else None,
            "unbilled_revenue": amount,
        }
        for adv_id, amount in by_adv.items()
    ]
    return {"unpaid_invoices": unpaid_invoices, "unbilled": unbilled_rows}


TOOL_FUNCS = {
    "today_summary": lambda db: today_summary(db),
    "yesterday_summary": lambda db: yesterday_summary(db),
    "network_summary": lambda db: network_summary(db),
    "top_publishers": top_publishers,
    "weak_publishers": weak_publishers,
    "campaign_profit": campaign_profit,
    "losing_campaigns": losing_campaigns,
    "unpaid_advertisers": unpaid_advertisers,
    "focus_campaigns": focus_campaigns,
}
