import csv
import io
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.auth import require_publisher
from app.config import settings
from app.db import get_db
from app.models import Click, Conversion, Offer, Payout, User
from app.schemas import AffiliateDashboardOut, AffiliateOfferDash, ClickOut, ConversionOut, PayoutOut

router = APIRouter(prefix="/api/publisher", tags=["publisher"])


def _cr(clicks: int, conversions: int) -> float:
    return round((conversions / clicks * 100.0) if clicks else 0.0, 2)


def _tracking_url(offer_id: int, affiliate_id: int) -> str:
    base = settings.public_base_url.rstrip("/")
    return f"{base}/c?o={offer_id}&a={affiliate_id}"


def _parse_bound(value: str | None, end: bool = False) -> datetime | None:
    if not value:
        return None
    try:
        if len(value) == 10:
            day = datetime.fromisoformat(value)
            if end:
                return day.replace(hour=23, minute=59, second=59)
            return day
        return datetime.fromisoformat(value)
    except ValueError:
        raise HTTPException(400, "Use dates as YYYY-MM-DD")


def _in_range(column, start: datetime | None, end: datetime | None):
    clauses = []
    if start is not None:
        clauses.append(column >= start)
    if end is not None:
        clauses.append(column <= end)
    return clauses


def _page_limit(limit: int | None, default: int = 200) -> int:
    value = default if limit is None else limit
    return max(1, min(value, 1000))


def _csv_file(filename: str, headers: list[str], rows: list[list]) -> Response:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    writer.writerows(rows)
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/dashboard", response_model=AffiliateDashboardOut)
def publisher_dashboard(user: User = Depends(require_publisher), db: Session = Depends(get_db)):
    affiliate_id = user.affiliate_id or 0
    offers = db.scalars(select(Offer).order_by(Offer.id.desc())).all()
    rows: list[AffiliateOfferDash] = []
    total_clicks = 0
    total_conversions = 0
    total_payout = 0.0
    for offer in offers:
        if offer.status != "active":
            clicked = db.scalar(
                select(func.count(Click.id)).where(Click.offer_id == offer.id, Click.affiliate_id == affiliate_id)
            ) or 0
            if not clicked:
                continue
        clicks = (
            db.scalar(
                select(func.count(Click.id)).where(Click.offer_id == offer.id, Click.affiliate_id == affiliate_id)
            )
            or 0
        )
        convs = db.scalars(
            select(Conversion).where(
                Conversion.offer_id == offer.id,
                Conversion.affiliate_id == affiliate_id,
                Conversion.status == "approved",
            )
        ).all()
        payout = float(sum(c.payout for c in convs))
        total_clicks += clicks
        total_conversions += len(convs)
        total_payout += payout
        rows.append(
            AffiliateOfferDash(
                offer_id=offer.id,
                offer_name=offer.name,
                clicks=clicks,
                conversions=len(convs),
                cr_percent=_cr(clicks, len(convs)),
                payout=payout,
                tracking_url=_tracking_url(offer.id, affiliate_id),
                status=offer.status,
            )
        )
    return AffiliateDashboardOut(
        affiliate_id=affiliate_id,
        clicks=total_clicks,
        conversions=total_conversions,
        cr_percent=_cr(total_clicks, total_conversions),
        payout=total_payout,
        offers=rows,
    )


def _publisher_click_query(
    user: User,
    date_from: str | None,
    date_to: str | None,
    offer_id: int | None,
    country: str | None,
    device: str | None,
    q: str | None,
):
    start = _parse_bound(date_from)
    end = _parse_bound(date_to, end=True)
    clauses = [Click.affiliate_id == (user.affiliate_id or 0), *_in_range(Click.created_at, start, end)]
    if offer_id:
        clauses.append(Click.offer_id == offer_id)
    if country:
        clauses.append(func.lower(Click.country) == country.strip().lower())
    if device:
        clauses.append(func.lower(Click.device) == device.strip().lower())
    needle = (q or "").strip().lower()
    if needle:
        like = f"%{needle}%"
        clauses.append(
            or_(
                func.lower(Click.click_id).like(like),
                func.lower(func.coalesce(Click.aff_click_id, "")).like(like),
                func.lower(func.coalesce(Click.aff_sub1, "")).like(like),
                func.lower(func.coalesce(Click.source, "")).like(like),
            )
        )
    return clauses


def _publisher_conversion_query(
    user: User,
    date_from: str | None,
    date_to: str | None,
    offer_id: int | None,
    status: str | None,
    q: str | None,
):
    start = _parse_bound(date_from)
    end = _parse_bound(date_to, end=True)
    clauses = [
        Conversion.affiliate_id == (user.affiliate_id or 0),
        *_in_range(Conversion.created_at, start, end),
    ]
    if offer_id:
        clauses.append(Conversion.offer_id == offer_id)
    if status:
        clauses.append(Conversion.status == status)
    needle = (q or "").strip().lower()
    if needle:
        like = f"%{needle}%"
        clauses.append(
            or_(
                func.lower(Conversion.click_id).like(like),
                func.lower(func.coalesce(Conversion.event, "")).like(like),
            )
        )
    return clauses


@router.get("/clicks", response_model=list[ClickOut])
def publisher_clicks(
    user: User = Depends(require_publisher),
    db: Session = Depends(get_db),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    offer_id: int | None = Query(None),
    country: str | None = Query(None),
    device: str | None = Query(None),
    q: str | None = Query(None),
    limit: int | None = Query(None),
    offset: int | None = Query(None),
):
    clauses = _publisher_click_query(user, date_from, date_to, offer_id, country, device, q)
    return db.scalars(
        select(Click)
        .where(*clauses)
        .order_by(Click.id.desc())
        .offset(max(0, offset or 0))
        .limit(_page_limit(limit))
    ).all()


@router.get("/clicks.csv")
def publisher_clicks_csv(
    user: User = Depends(require_publisher),
    db: Session = Depends(get_db),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    offer_id: int | None = Query(None),
    country: str | None = Query(None),
    device: str | None = Query(None),
    q: str | None = Query(None),
):
    clauses = _publisher_click_query(user, date_from, date_to, offer_id, country, device, q)
    rows = db.scalars(select(Click).where(*clauses).order_by(Click.id.desc()).limit(5000)).all()
    return _csv_file(
        "publisher-clicks.csv",
        [
            "click_id",
            "offer_id",
            "aff_click_id",
            "aff_sub1",
            "aff_sub2",
            "aff_sub3",
            "aff_sub4",
            "aff_sub5",
            "country",
            "device",
            "os",
            "source",
            "created_at",
        ],
        [
            [
                row.click_id,
                row.offer_id,
                row.aff_click_id or "",
                row.aff_sub1 or "",
                row.aff_sub2 or "",
                row.aff_sub3 or "",
                row.aff_sub4 or "",
                row.aff_sub5 or "",
                row.country or "",
                row.device or "",
                row.os or "",
                row.source or "",
                row.created_at.isoformat() if row.created_at else "",
            ]
            for row in rows
        ],
    )


@router.get("/conversions", response_model=list[ConversionOut])
def publisher_conversions(
    user: User = Depends(require_publisher),
    db: Session = Depends(get_db),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    offer_id: int | None = Query(None),
    status: str | None = Query(None),
    q: str | None = Query(None),
    limit: int | None = Query(None),
    offset: int | None = Query(None),
):
    clauses = _publisher_conversion_query(user, date_from, date_to, offer_id, status, q)
    return db.scalars(
        select(Conversion)
        .where(*clauses)
        .order_by(Conversion.id.desc())
        .offset(max(0, offset or 0))
        .limit(_page_limit(limit))
    ).all()


@router.get("/conversions.csv")
def publisher_conversions_csv(
    user: User = Depends(require_publisher),
    db: Session = Depends(get_db),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    offer_id: int | None = Query(None),
    status: str | None = Query(None),
    q: str | None = Query(None),
):
    clauses = _publisher_conversion_query(user, date_from, date_to, offer_id, status, q)
    rows = db.scalars(select(Conversion).where(*clauses).order_by(Conversion.id.desc()).limit(5000)).all()
    return _csv_file(
        "publisher-conversions.csv",
        ["id", "click_id", "offer_id", "payout", "status", "event", "sale", "currency", "created_at"],
        [
            [
                row.id,
                row.click_id,
                row.offer_id,
                row.payout,
                row.status,
                row.event or "",
                row.sale if row.sale is not None else "",
                row.currency or "",
                row.created_at.isoformat() if row.created_at else "",
            ]
            for row in rows
        ],
    )


@router.get("/payouts", response_model=list[PayoutOut])
def publisher_payouts(user: User = Depends(require_publisher), db: Session = Depends(get_db)):
    return db.scalars(
        select(Payout).where(Payout.affiliate_id == user.affiliate_id).order_by(Payout.id.desc())
    ).all()
