from fastapi import APIRouter, Depends
from sqlalchemy import func, select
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


@router.get("/clicks", response_model=list[ClickOut])
def publisher_clicks(user: User = Depends(require_publisher), db: Session = Depends(get_db)):
    return db.scalars(
        select(Click).where(Click.affiliate_id == user.affiliate_id).order_by(Click.id.desc()).limit(200)
    ).all()


@router.get("/conversions", response_model=list[ConversionOut])
def publisher_conversions(user: User = Depends(require_publisher), db: Session = Depends(get_db)):
    return db.scalars(
        select(Conversion)
        .where(Conversion.affiliate_id == user.affiliate_id)
        .order_by(Conversion.id.desc())
        .limit(200)
    ).all()


@router.get("/payouts", response_model=list[PayoutOut])
def publisher_payouts(user: User = Depends(require_publisher), db: Session = Depends(get_db)):
    return db.scalars(
        select(Payout).where(Payout.affiliate_id == user.affiliate_id).order_by(Payout.id.desc())
    ).all()
