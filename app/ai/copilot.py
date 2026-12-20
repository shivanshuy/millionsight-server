from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.llm import choose_tools
from app.ai.narrate import inr, narrate
from app.ai.tools import TOOL_FUNCS, today_summary
from app.models import CampaignInsight, FraudAlert, ReconciliationRun

TOOL_NAMES = list(TOOL_FUNCS) + ["latest_insights", "latest_fraud", "latest_reconciliation"]


def route_question(question: str) -> list[str]:
    q = question.lower()
    chosen: list[str] = []
    if any(word in q for word in ("yesterday", "earned yesterday")):
        chosen.append("yesterday_summary")
    if any(word in q for word in ("today", "performing", "performance", "how is")):
        chosen.append("today_summary")
    if any(word in q for word in ("publisher", "affiliate", "poor", "weak")):
        chosen.append("weak_publishers" if any(w in q for w in ("poor", "weak", "badly")) else "top_publishers")
    if any(word in q for word in ("losing", "loss", "unprofitable")):
        chosen.append("losing_campaigns")
    publisher_q = any(word in q for word in ("publisher", "affiliate"))
    if ("campaign" in q or "offer" in q or ("profit" in q and not publisher_q)) and "losing" not in q:
        chosen.append("campaign_profit")
    if any(word in q for word in ("unpaid", "paid", "invoice", "advertiser")):
        chosen.append("unpaid_advertisers")
    if any(word in q for word in ("focus", "should i")):
        chosen.append("focus_campaigns")
    if "insight" in q or "declin" in q:
        chosen.append("latest_insights")
    if "fraud" in q or "suspicious" in q:
        chosen.append("latest_fraud")
    if "reconcil" in q or "advertiser report" in q:
        chosen.append("latest_reconciliation")
    if not chosen:
        chosen = ["today_summary", "campaign_profit", "top_publishers"]
    # unique preserve order
    out = []
    for name in chosen:
        if name not in out:
            out.append(name)
    return out[:3]


def _run_tool(db: Session, name: str) -> dict:
    if name in TOOL_FUNCS:
        return TOOL_FUNCS[name](db)
    if name == "latest_insights":
        rows = db.scalars(select(CampaignInsight).order_by(CampaignInsight.id.desc()).limit(8)).all()
        return {
            "insights": [
                {"title": r.title, "severity": r.severity, "explanation": r.explanation, "facts": json.loads(r.facts_json)}
                for r in rows
            ]
        }
    if name == "latest_fraud":
        rows = db.scalars(select(FraudAlert).order_by(FraudAlert.id.desc()).limit(8)).all()
        return {
            "alerts": [
                {"risk": r.risk, "score": r.score, "explanation": r.explanation, "facts": json.loads(r.facts_json)}
                for r in rows
            ]
        }
    rows = db.scalars(select(ReconciliationRun).order_by(ReconciliationRun.id.desc()).limit(5)).all()
    return {
        "runs": [
            {
                "id": r.id,
                "advertiser_id": r.advertiser_id,
                "disputed_revenue": r.disputed_revenue,
                "missing": r.missing_count,
                "mismatch": r.mismatch_count,
                "summary": r.summary,
            }
            for r in rows
        ]
    }


def _fallback_answer(question: str, facts: dict) -> str:
    today = facts.get("today_summary") or facts.get("network_summary")
    parts = [f"You asked: {question}"]
    if today:
        parts.append(
            f"Clicks {today['clicks']}, approved conversions {today['conversions']}, "
            f"revenue {inr(today['revenue'])}, payout {inr(today['payout'])}, margin {inr(today['margin'])}."
        )
    top_campaign = (facts.get("campaign_profit") or {}).get("top")
    if top_campaign:
        parts.append(f"Most profitable campaign: {top_campaign['offer_name']} with margin {inr(top_campaign['margin'])}.")
    top_pub = (facts.get("top_publishers") or {}).get("top")
    if top_pub:
        parts.append(f"Highest-profit publisher: {top_pub['affiliate_name']} with margin {inr(top_pub['margin'])}.")
    weak = (facts.get("weak_publishers") or {}).get("publishers") or []
    if weak:
        first = weak[0]
        parts.append(
            f"{first['affiliate_name']} generated {first['recent_clicks']} recent clicks and "
            f"{first['recent_conversions']} conversions. Review that publisher's traffic."
        )
    unpaid = facts.get("unpaid_advertisers")
    if unpaid:
        parts.append(
            f"Unpaid invoices: {len(unpaid.get('unpaid_invoices') or [])}. "
            f"Advertisers with unbilled revenue: {len(unpaid.get('unbilled') or [])}."
        )
    losing = (facts.get("losing_campaigns") or {}).get("campaigns") or []
    if losing:
        parts.append("Campaigns with clicks and no positive margin: " + ", ".join(c["offer_name"] for c in losing[:5]))
    return " ".join(parts)


def answer(db: Session, question: str) -> tuple[str, dict]:
    selected = choose_tools(question, TOOL_NAMES) or route_question(question)
    facts = {name: _run_tool(db, name) for name in selected}
    if "today_summary" not in facts and any(word in question.lower() for word in ("today", "performing")):
        facts["today_summary"] = today_summary(db)
    text = narrate(
        f"Answer the operator question using only these tool results: {question}",
        facts,
        _fallback_answer(question, facts),
    )
    return text, facts
