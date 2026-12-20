from __future__ import annotations

import json
from collections import Counter
from datetime import timedelta
from statistics import median

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.ai.narrate import narrate
from app.ai.tools import day_start
from app.models import Affiliate, Click, Conversion, FraudAlert, Offer


def _risk(score: int) -> str:
    if score >= 50:
        return "high"
    if score >= 25:
        return "watch"
    return "low"


def scan_fraud(db: Session) -> list[FraudAlert]:
    db.execute(delete(FraudAlert))
    today = day_start()
    week_ago = today - timedelta(days=7)
    offers = {o.id: o for o in db.scalars(select(Offer)).all()}
    created: list[FraudAlert] = []
    for aff in db.scalars(select(Affiliate)).all():
        today_clicks = db.scalars(
            select(Click).where(Click.affiliate_id == aff.id, Click.created_at >= today)
        ).all()
        week_clicks = db.scalars(
            select(Click).where(
                Click.affiliate_id == aff.id, Click.created_at >= week_ago, Click.created_at < today
            )
        ).all()
        today_convs = db.scalars(
            select(Conversion).where(Conversion.affiliate_id == aff.id, Conversion.created_at >= today)
        ).all()
        if not today_clicks and not today_convs:
            continue
        score = 0
        reasons = []
        today_cr = (len(today_convs) / len(today_clicks)) if today_clicks else 0
        week_all = db.scalars(
            select(Conversion).where(
                Conversion.affiliate_id == aff.id,
                Conversion.created_at >= week_ago,
                Conversion.created_at < today,
            )
        ).all()
        week_cr = (len(week_all) / len(week_clicks)) if week_clicks else 0
        if today_clicks and len(today_convs) >= 3 and week_cr and today_cr >= week_cr * 2:
            score += 25
            reasons.append(
                f"Conversion rate rose from {round(week_cr * 100, 2)}% to {round(today_cr * 100, 2)}%"
            )
        click_map = {c.click_id: c for c in today_clicks}
        delays = []
        for conv in today_convs:
            click = click_map.get(conv.click_id) or db.scalar(select(Click).where(Click.click_id == conv.click_id))
            if click and click.created_at and conv.created_at:
                delays.append((conv.created_at - click.created_at).total_seconds())
        if len(delays) >= 3 and median(delays) < 5:
            score += 25
            reasons.append(f"Median click-to-conversion time is {round(median(delays), 1)} seconds")
        if today_clicks:
            counts = Counter(c.ip or "unknown" for c in today_clicks)
            ip, n = counts.most_common(1)[0]
            if n >= 8 and n / len(today_clicks) >= 0.4:
                score += 20
                reasons.append(f"{n} of {len(today_clicks)} clicks came from IP {ip}")
        daily_avg = (len(week_clicks) / 7.0) if week_clicks else 0
        if daily_avg and len(today_clicks) >= daily_avg * 3 and len(today_clicks) >= 8:
            score += 15
            reasons.append(f"Today clicks {len(today_clicks)} vs 7-day daily average {round(daily_avg, 1)}")
        today_geo = Counter(c.country or "unknown" for c in today_clicks)
        week_geo = Counter(c.country or "unknown" for c in week_clicks)
        if len(today_clicks) >= 5 and len(week_clicks) >= 5:
            if today_geo.most_common(1)[0][0] != week_geo.most_common(1)[0][0]:
                score += 10
                reasons.append(
                    f"Top country changed from {week_geo.most_common(1)[0][0]} to {today_geo.most_common(1)[0][0]}"
                )
        reviewed = [c for c in today_convs if c.status in {"approved", "rejected"}]
        rejected = [c for c in reviewed if c.status == "rejected"]
        if len(reviewed) >= 3 and len(rejected) / len(reviewed) >= 0.5:
            score += 15
            reasons.append(f"{len(rejected)} of {len(reviewed)} reviewed conversions were rejected")
        if score < 25:
            continue
        offer_id = today_convs[0].offer_id if today_convs else (today_clicks[0].offer_id if today_clicks else None)
        facts = {
            "affiliate_id": aff.id,
            "affiliate_name": aff.name,
            "offer_id": offer_id,
            "offer_name": offers[offer_id].name if offer_id and offer_id in offers else None,
            "score": score,
            "risk": _risk(score),
            "reasons": reasons,
            "today_clicks": len(today_clicks),
            "today_conversions": len(today_convs),
            "recommendation": "Review the traffic and conversion records before approving pending commissions.",
        }
        fallback = (
            f"Unusual traffic detected for {aff.name}. Risk {facts['risk']} with score {score}. "
            + " ".join(reasons)
            + " "
            + facts["recommendation"]
        )
        explanation = narrate(
            "Explain this fraud/traffic alert. Do not claim fraud is proven. Recommend review only.",
            facts,
            fallback,
        )
        row = FraudAlert(
            affiliate_id=aff.id,
            offer_id=offer_id,
            score=score,
            risk=_risk(score),
            explanation=explanation,
            facts_json=json.dumps(facts),
        )
        db.add(row)
        created.append(row)
    db.flush()
    return created
