import secrets
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Affiliate, Click, Conversion, Offer
from app.schemas import ConversionOut, PostbackOut
from app.targeting import click_source, client_country, parse_agent, targeting_error

router = APIRouter(tags=["tracking"])


def _utc_day_start() -> datetime:
    """Naive UTC midnight — matches SQLite DateTime storage for MVP."""
    return datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)


def _append_clickid(destination: str, click_id: str) -> str:
    parts = urlparse(destination)
    q = dict(parse_qsl(parts.query, keep_blank_values=True))
    q["clickid"] = click_id
    return urlunparse(parts._replace(query=urlencode(q)))


@router.get("/c")
def track_click(
    request: Request,
    o: int = Query(..., description="offer id"),
    a: int = Query(..., description="affiliate id"),
    db: Session = Depends(get_db),
):
    offer = db.get(Offer, o)
    aff = db.get(Affiliate, a)
    if not offer or offer.status != "active":
        raise HTTPException(404, "Offer not found or inactive")
    if not aff or aff.status != "active":
        raise HTTPException(404, "Affiliate not found or inactive")
    if offer.advertiser and offer.advertiser.status != "active":
        raise HTTPException(404, "Advertiser inactive")

    day_start = _utc_day_start()
    if offer.daily_cap is not None:
        today_count = (
            db.scalar(
                select(func.count(Conversion.id)).where(
                    Conversion.offer_id == offer.id,
                    Conversion.created_at >= day_start,
                    Conversion.status != "rejected",
                )
            )
            or 0
        )
        if today_count >= offer.daily_cap:
            return _blocked(offer, "Offer daily conversion cap reached")

    if offer.daily_click_cap is not None:
        click_count = (
            db.scalar(
                select(func.count(Click.id)).where(
                    Click.offer_id == offer.id,
                    Click.created_at >= day_start,
                )
            )
            or 0
        )
        if click_count >= offer.daily_click_cap:
            return _blocked(offer, "Offer daily click cap reached")

    ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    headers = {key.lower(): value for key, value in request.headers.items()}
    country = client_country(headers, ip)
    device, os_name = parse_agent(user_agent)
    source = click_source({key: value for key, value in request.query_params.items()})
    blocked = targeting_error(
        geo=offer.geo,
        devices=offer.devices,
        os_allow=offer.os_allow,
        sources=offer.sources,
        country=country,
        device=device,
        os_name=os_name,
        source=source,
    )
    if blocked:
        return _blocked(offer, blocked)

    click_id = secrets.token_hex(16)
    row = Click(
        click_id=click_id,
        offer_id=offer.id,
        affiliate_id=aff.id,
        ip=ip,
        user_agent=user_agent,
        country=country,
        device=device,
        os=os_name,
        source=source,
    )
    db.add(row)
    db.flush()

    # CPC bills on the valid click itself: create an approved conversion so
    # stats, balances, invoices, and payouts reuse the existing money path.
    if (offer.pricing_model or "cpa").lower() == "cpc":
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        db.add(
            Conversion(
                click_id=click_id,
                offer_id=offer.id,
                affiliate_id=aff.id,
                revenue=offer.revenue,
                payout=offer.payout,
                status="approved",
                payout_status="unpaid",
                invoice_status="unbilled",
                reviewed_at=now,
            )
        )

    db.commit()

    dest = _append_clickid(offer.destination_url, click_id)
    return RedirectResponse(url=dest, status_code=302)


def _blocked(offer: Offer, reason: str):
    if offer.trafficback_url:
        return RedirectResponse(url=offer.trafficback_url, status_code=302)
    raise HTTPException(403, reason)


@router.get("/postback", response_model=PostbackOut)
@router.get("/postback/")
def postback(
    clickid: str = Query(..., min_length=8),
    db: Session = Depends(get_db),
):
    click = db.scalar(select(Click).where(Click.click_id == clickid))
    if not click:
        raise HTTPException(404, "Unknown clickid")

    existing = db.scalar(select(Conversion).where(Conversion.click_id == clickid))
    if existing:
        return PostbackOut(
            ok=True,
            message="Already converted",
            conversion=ConversionOut.model_validate(existing),
        )

    offer = db.get(Offer, click.offer_id)
    if not offer:
        raise HTTPException(404, "Offer missing for click")

    is_cpc = (offer.pricing_model or "cpa").lower() == "cpc"
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    conv = Conversion(
        click_id=click.click_id,
        offer_id=click.offer_id,
        affiliate_id=click.affiliate_id,
        revenue=offer.revenue,
        payout=offer.payout,
        status="approved" if is_cpc else "pending",
        payout_status="unpaid",
        invoice_status="unbilled",
        reviewed_at=now if is_cpc else None,
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return PostbackOut(
        ok=True,
        message="CPC click already billable; conversion confirmed" if is_cpc else "Conversion recorded",
        conversion=ConversionOut.model_validate(conv),
    )


@router.get("/demo/landing", response_class=HTMLResponse)
def demo_landing(clickid: str | None = Query(None)):
    """Local advertiser landing for E2E: shows clickid + ready postback link."""
    cid = clickid or ""
    pb = f"/postback?clickid={cid}" if cid else "/postback?clickid="
    safe = cid or "(missing — open via tracking link)"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>Millionsight demo landing</title>
  <style>
    body {{ font-family: system-ui, sans-serif; max-width: 40rem; margin: 3rem auto; padding: 0 1rem; }}
    code {{ background: #f4f4f4; padding: 0.15rem 0.4rem; border-radius: 4px; word-break: break-all; }}
    a.btn {{ display: inline-block; margin-top: 1rem; padding: 0.6rem 1rem; background: #111; color: #fff; text-decoration: none; border-radius: 6px; }}
  </style>
</head>
<body>
  <h1>Demo landing</h1>
  <p>Tracked visit received. Use this <code>clickid</code> to fire a postback.</p>
  <p><strong>clickid</strong><br/><code id="cid">{safe}</code></p>
  {"<p><a class='btn' href='" + pb + "'>Fire postback</a></p>" if cid else "<p>No clickid in URL — open an offer tracking link first.</p>"}
</body>
</html>"""
