from __future__ import annotations

import json
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.ai.narrate import inr, narrate
from app.ai.tools import utcnow
from app.models import Affiliate, CampaignInsight, Click, Conversion, Offer


def _window_metrics(db: Session, offer_id: int, start, end) -> dict:
    clicks = db.scalars(
        select(Click).where(Click.offer_id == offer_id, Click.created_at >= start, Click.created_at < end)
    ).all()
    convs = db.scalars(
        select(Conversion).where(
            Conversion.offer_id == offer_id, Conversion.created_at >= start, Conversion.created_at < end
        )
    ).all()
    approved = [c for c in convs if c.status == "approved"]
    rejected = [c for c in convs if c.status == "rejected"]
    reviewed = approved + rejected
    revenue = float(sum(c.revenue for c in approved))
    payout = float(sum(c.payout for c in approved))
    click_count = len(clicks)
    return {
        "clicks": click_count,
        "conversions": len(convs),
        "approved": len(approved),
        "rejected": len(rejected),
        "cr_percent": round((len(approved) / click_count * 100.0) if click_count else 0.0, 2),
        "approval_rate": round((len(approved) / len(reviewed) * 100.0) if reviewed else 0.0, 2),
        "revenue": revenue,
        "payout": payout,
        "margin": revenue - payout,
    }


def _publisher_mix(db: Session, offer_id: int, start, end) -> list[dict]:
    affiliates = {a.id: a for a in db.scalars(select(Affiliate)).all()}
    clicks = db.scalars(
        select(Click).where(Click.offer_id == offer_id, Click.created_at >= start, Click.created_at < end)
    ).all()
    total = len(clicks) or 1
    rows = []
    for aff_id, aff in affiliates.items():
        aff_clicks = [c for c in clicks if c.affiliate_id == aff_id]
        if not aff_clicks:
            continue
        approved = db.scalars(
            select(Conversion).where(
                Conversion.offer_id == offer_id,
                Conversion.affiliate_id == aff_id,
                Conversion.status == "approved",
                Conversion.created_at >= start,
                Conversion.created_at < end,
            )
        ).all()
        rows.append(
            {
                "affiliate_id": aff_id,
                "affiliate_name": aff.name,
                "clicks": len(aff_clicks),
                "click_share": round(len(aff_clicks) / total * 100.0, 1),
                "conversions": len(approved),
                "cr_percent": round(len(approved) / len(aff_clicks) * 100.0, 2),
            }
        )
    rows.sort(key=lambda row: row["clicks"], reverse=True)
    return rows


def _pct_change(old: float, new: float) -> float | None:
    if old == 0:
        return None if new == 0 else 100.0
    return round((new - old) / abs(old) * 100.0, 1)


def _windows(now):
    week_latest = now - timedelta(days=7)
    week_previous = now - timedelta(days=14)
    return [
        ("7 days", week_previous, week_latest, now + timedelta(seconds=1), 5),
        ("2 days", now - timedelta(days=4), now - timedelta(days=2), now + timedelta(seconds=1), 2),
    ]


def scan_insights(db: Session) -> list[CampaignInsight]:
    db.execute(delete(CampaignInsight))
    now = utcnow()
    created: list[CampaignInsight] = []
    for offer in db.scalars(select(Offer)).all():
        chosen = None
        for label, previous_start, latest_start, latest_end, min_clicks in _windows(now):
            previous = _window_metrics(db, offer.id, previous_start, latest_start)
            latest = _window_metrics(db, offer.id, latest_start, latest_end)
            if previous["clicks"] + latest["clicks"] == 0:
                continue
            chosen = (label, previous_start, latest_start, latest_end, min_clicks, previous, latest)
            if previous["clicks"] >= min_clicks or label == "2 days":
                break
        if not chosen:
            continue
        label, previous_start, latest_start, latest_end, min_clicks, previous, latest = chosen
        signals = []
        margin_change = _pct_change(previous["margin"], latest["margin"])
        cr_change = _pct_change(previous["cr_percent"], latest["cr_percent"])
        click_change = _pct_change(previous["clicks"], latest["clicks"])
        conv_change = _pct_change(previous["approved"], latest["approved"])
        if previous["margin"] > 0 and margin_change is not None and margin_change <= -25:
            signals.append(f"Gross profit changed by {margin_change}%")
        if previous["clicks"] >= min_clicks and latest["clicks"] >= min_clicks and cr_change is not None and cr_change <= -20:
            signals.append(f"Conversion rate changed by {cr_change}%")
        if (
            click_change is not None
            and conv_change is not None
            and click_change >= 15
            and conv_change <= -15
        ):
            signals.append("Clicks rose while approved conversions fell")
        reviewed = latest["approved"] + latest["rejected"]
        if previous["approval_rate"] and reviewed >= 2:
            if latest["approval_rate"] <= previous["approval_rate"] - 15:
                signals.append("Approval rate dropped")
        elif latest["rejected"] >= 1 and reviewed >= 2:
            signals.append("Latest window includes rejected conversions")
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        today_conv = len(
            db.scalars(
                select(Conversion).where(
                    Conversion.offer_id == offer.id,
                    Conversion.created_at >= today_start,
                    Conversion.status != "rejected",
                )
            ).all()
        )
        if offer.daily_cap and today_conv >= offer.daily_cap * 0.8:
            signals.append("Campaign is approaching its daily cap")
        if not signals:
            continue
        prev_mix = _publisher_mix(db, offer.id, previous_start, latest_start)
        latest_mix = _publisher_mix(db, offer.id, latest_start, latest_end)
        facts = {
            "offer_id": offer.id,
            "offer_name": offer.name,
            "window": label,
            "previous_label": f"Previous {label}",
            "latest_label": f"Latest {label}",
            "previous_7_days": previous,
            "latest_7_days": latest,
            "signals": signals,
            "previous_publishers": prev_mix,
            "latest_publishers": latest_mix,
            "recommendation": "Compare publisher conversion and approval rates between the two periods.",
        }
        severity = "alert" if any("profit" in s.lower() or "fell" in s.lower() for s in signals) else "watch"
        title = f"{offer.name}: {signals[0]}"
        fallback = (
            f"{offer.name}: latest {label} {latest['clicks']} clicks, {latest['approved']} approved conversions, "
            f"CR {latest['cr_percent']}%, margin {inr(latest['margin'])}. "
            f"Previous {label} {previous['clicks']} clicks, {previous['approved']} approved, "
            f"CR {previous['cr_percent']}%, margin {inr(previous['margin'])}. "
            f"Observed signals: {'; '.join(signals)}. "
            "Possible contributing factors include conversion-rate change, publisher mix, and approval rate. "
            f"{facts['recommendation']}"
        )
        explanation = narrate(
            "Explain this campaign insight. Distinguish observed changes from unverified explanations.",
            facts,
            fallback,
        )
        row = CampaignInsight(
            offer_id=offer.id,
            severity=severity,
            title=title,
            explanation=explanation,
            facts_json=json.dumps(facts),
        )
        db.add(row)
        created.append(row)
    db.flush()
    return created
