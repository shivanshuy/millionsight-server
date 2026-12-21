import csv
import io
import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import require_admin, require_admin_role
from app.config import settings
from app.credentials import (
    hash_password,
    hash_session_token,
    normalize_email,
    utcnow,
    validate_email,
    validate_new_password,
)
from app.db import get_db
from app.models import (
    Advertiser,
    Affiliate,
    AuthSession,
    Click,
    Conversion,
    Invoice,
    Offer,
    PasswordReset,
    Payout,
    PostbackLog,
    User,
)
from app.schemas import (
    AdvertiserDashboardOut,
    AdvertiserIn,
    AdvertiserOfferDash,
    AdvertiserOut,
    AffiliateDashboardOut,
    AffiliateIn,
    AffiliateOfferDash,
    AffiliateOut,
    BalanceOut,
    ClickOut,
    ClickPageOut,
    ConversionOut,
    ConversionPageOut,
    ConversionReviewIn,
    InvoiceOut,
    PostbackLogOut,
    PostbackLogPageOut,
    OfferIn,
    OfferOut,
    PayoutOut,
    SettlementCreateIn,
    StatsRow,
    SummaryOut,
    TrackingLinkOut,
    ResetLinkOut,
    RoleChangeIn,
    UserOut,
)

router = APIRouter(prefix="/api", tags=["admin"])


@router.get("/health")
def health() -> dict:
    return {"ok": True, "product": "Millionsight"}


# --- Advertisers ---


@router.get("/advertisers", response_model=list[AdvertiserOut])
def list_advertisers(_: str = Depends(require_admin), db: Session = Depends(get_db)):
    return db.scalars(select(Advertiser).order_by(Advertiser.id.desc())).all()


@router.post("/advertisers", response_model=AdvertiserOut)
def create_advertiser(body: AdvertiserIn, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    payload = body.model_dump()
    secret = (payload.get("postback_secret") or "").strip()
    payload["postback_secret"] = secret or secrets.token_urlsafe(18)
    allow = (payload.get("postback_ip_allow") or "").strip()
    payload["postback_ip_allow"] = allow or None
    row = Advertiser(**payload)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Advertiser name already exists")
    db.refresh(row)
    return row


def _utc_day_start() -> datetime:
    return datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)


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


def _ensure_publisher_login(db: Session, affiliate: Affiliate, password: str) -> None:
    email = normalize_email(affiliate.email)
    policy = validate_new_password(password, username=email.split("@", 1)[0], email=email)
    if policy:
        raise HTTPException(400, policy)
    user = db.get(User, affiliate.user_id) if affiliate.user_id else None
    if user is None:
        existing = db.scalar(select(User).where(User.email == email))
        if existing:
            raise HTTPException(409, "A login already exists for this email")
        username = email.split("@", 1)[0][:40] or f"pub{affiliate.id}"
        if db.scalar(select(User.id).where(User.username == username)):
            username = f"{username}{affiliate.id}"
        user = User(
            username=username,
            email=email,
            name=affiliate.name,
            password_hash=hash_password(password),
            role="publisher",
            status="active",
            affiliate_id=affiliate.id,
        )
        db.add(user)
        db.flush()
        affiliate.user_id = user.id
        return
    user.password_hash = hash_password(password)
    user.email = email
    user.name = affiliate.name
    user.affiliate_id = affiliate.id
    user.role = "publisher"
    user.status = "active"


def _cr(clicks: int, conversions: int) -> float:
    return round((conversions / clicks * 100.0) if clicks else 0.0, 2)


def _tracking_url(offer_id: int, affiliate_id: int) -> str:
    base = settings.public_base_url.rstrip("/")
    return f"{base}/c?o={offer_id}&a={affiliate_id}"


@router.get("/advertisers/{advertiser_id}", response_model=AdvertiserOut)
def get_advertiser(advertiser_id: int, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    row = db.get(Advertiser, advertiser_id)
    if not row:
        raise HTTPException(404, "Advertiser not found")
    return row


@router.get("/advertisers/{advertiser_id}/dashboard", response_model=AdvertiserDashboardOut)
def advertiser_dashboard(
    advertiser_id: int, _: str = Depends(require_admin), db: Session = Depends(get_db)
):
    advertiser = db.get(Advertiser, advertiser_id)
    if not advertiser:
        raise HTTPException(404, "Advertiser not found")
    offers = db.scalars(
        select(Offer).where(Offer.advertiser_id == advertiser_id).order_by(Offer.id.desc())
    ).all()
    day_start = _utc_day_start()
    rows: list[AdvertiserOfferDash] = []
    total_clicks = 0
    total_conversions = 0
    total_revenue = 0.0
    for offer in offers:
        clicks = db.scalar(select(func.count(Click.id)).where(Click.offer_id == offer.id)) or 0
        convs = db.scalars(
            select(Conversion).where(Conversion.offer_id == offer.id, Conversion.status == "approved")
        ).all()
        today = (
            db.scalar(
                select(func.count(Conversion.id)).where(
                    Conversion.offer_id == offer.id,
                    Conversion.created_at >= day_start,
                    Conversion.status != "rejected",
                )
            )
            or 0
        )
        revenue = float(sum(c.revenue for c in convs))
        cap_used = None
        if offer.daily_cap:
            cap_used = round(today / offer.daily_cap * 100.0, 1)
        total_clicks += clicks
        total_conversions += len(convs)
        total_revenue += revenue
        rows.append(
            AdvertiserOfferDash(
                offer_id=offer.id,
                offer_name=offer.name,
                clicks=clicks,
                conversions=len(convs),
                cr_percent=_cr(clicks, len(convs)),
                revenue=revenue,
                daily_cap=offer.daily_cap,
                conversions_today=today,
                cap_used_percent=cap_used,
                status=offer.status,
            )
        )
    return AdvertiserDashboardOut(
        advertiser_id=advertiser_id,
        clicks=total_clicks,
        conversions=total_conversions,
        cr_percent=_cr(total_clicks, total_conversions),
        revenue=total_revenue,
        offers=rows,
    )


@router.put("/advertisers/{advertiser_id}", response_model=AdvertiserOut)
def update_advertiser(
    advertiser_id: int,
    body: AdvertiserIn,
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
):
    row = db.get(Advertiser, advertiser_id)
    if not row:
        raise HTTPException(404, "Advertiser not found")
    payload = body.model_dump()
    if payload.get("postback_secret") is None:
        payload.pop("postback_secret", None)
    else:
        payload["postback_secret"] = (payload["postback_secret"] or "").strip() or None
    if "postback_ip_allow" in payload:
        payload["postback_ip_allow"] = (payload.get("postback_ip_allow") or "").strip() or None
    for key, value in payload.items():
        setattr(row, key, value)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Advertiser name already exists")
    db.refresh(row)
    return row


# --- Affiliates ---


@router.get("/affiliates", response_model=list[AffiliateOut])
def list_affiliates(_: str = Depends(require_admin), db: Session = Depends(get_db)):
    return db.scalars(select(Affiliate).order_by(Affiliate.id.desc())).all()


@router.post("/affiliates", response_model=AffiliateOut)
def create_affiliate(body: AffiliateIn, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    payload = body.model_dump()
    password = (payload.pop("password", None) or "").strip()
    if not validate_email(payload["email"]):
        raise HTTPException(400, "Enter a valid email")
    if not password:
        raise HTTPException(400, "Set a publisher password so this affiliate can log in")
    payload["email"] = normalize_email(payload["email"])
    row = Affiliate(**payload)
    db.add(row)
    try:
        db.flush()
        _ensure_publisher_login(db, row, password)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Affiliate email already exists")
    except HTTPException:
        db.rollback()
        raise
    db.refresh(row)
    return row


@router.get("/affiliates/{affiliate_id}", response_model=AffiliateOut)
def get_affiliate(affiliate_id: int, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    row = db.get(Affiliate, affiliate_id)
    if not row:
        raise HTTPException(404, "Affiliate not found")
    return row


@router.get("/affiliates/{affiliate_id}/dashboard", response_model=AffiliateDashboardOut)
def affiliate_dashboard(
    affiliate_id: int, _: str = Depends(require_admin), db: Session = Depends(get_db)
):
    affiliate = db.get(Affiliate, affiliate_id)
    if not affiliate:
        raise HTTPException(404, "Affiliate not found")
    offers = {o.id: o for o in db.scalars(select(Offer)).all()}
    click_offer_ids = set(
        db.scalars(select(Click.offer_id).where(Click.affiliate_id == affiliate_id).distinct()).all()
    )
    conv_offer_ids = set(
        db.scalars(
            select(Conversion.offer_id).where(Conversion.affiliate_id == affiliate_id).distinct()
        ).all()
    )
    running_ids = sorted(click_offer_ids | conv_offer_ids, reverse=True)
    rows: list[AffiliateOfferDash] = []
    total_clicks = 0
    total_conversions = 0
    total_payout = 0.0
    for offer_id in running_ids:
        offer = offers.get(offer_id)
        if not offer:
            continue
        clicks = (
            db.scalar(
                select(func.count(Click.id)).where(
                    Click.offer_id == offer_id, Click.affiliate_id == affiliate_id
                )
            )
            or 0
        )
        convs = db.scalars(
            select(Conversion).where(
                Conversion.offer_id == offer_id,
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


@router.put("/affiliates/{affiliate_id}", response_model=AffiliateOut)
def update_affiliate(
    affiliate_id: int,
    body: AffiliateIn,
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
):
    row = db.get(Affiliate, affiliate_id)
    if not row:
        raise HTTPException(404, "Affiliate not found")
    payload = body.model_dump()
    password = (payload.pop("password", None) or "").strip()
    if not validate_email(payload["email"]):
        raise HTTPException(400, "Enter a valid email")
    payload["email"] = normalize_email(payload["email"])
    for key, value in payload.items():
        setattr(row, key, value)
    try:
        if password:
            _ensure_publisher_login(db, row, password)
        elif row.user_id:
            user = db.get(User, row.user_id)
            if user:
                user.email = row.email
                user.name = row.name
                user.status = "active" if row.status == "active" else "disabled"
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Affiliate email already exists")
    except HTTPException:
        db.rollback()
        raise
    db.refresh(row)
    return row


# --- Offers ---


@router.get("/offers", response_model=list[OfferOut])
def list_offers(_: str = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(Offer).order_by(Offer.id.desc())).all()
    out: list[OfferOut] = []
    for o in rows:
        item = OfferOut.model_validate(o)
        item.advertiser_name = o.advertiser.name if o.advertiser else None
        out.append(item)
    return out


@router.post("/offers", response_model=OfferOut)
def create_offer(body: OfferIn, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    adv = db.get(Advertiser, body.advertiser_id)
    if not adv:
        raise HTTPException(404, "Advertiser not found")
    row = Offer(**body.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    return _offer_out(row, adv.name)


def _offer_out(row: Offer, advertiser_name: str | None = None) -> OfferOut:
    item = OfferOut.model_validate(row)
    item.advertiser_name = advertiser_name or (row.advertiser.name if row.advertiser else None)
    return item


@router.get("/offers/{offer_id}", response_model=OfferOut)
def get_offer(offer_id: int, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    row = db.get(Offer, offer_id)
    if not row:
        raise HTTPException(404, "Offer not found")
    return _offer_out(row)


@router.put("/offers/{offer_id}", response_model=OfferOut)
def update_offer(
    offer_id: int,
    body: OfferIn,
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
):
    row = db.get(Offer, offer_id)
    if not row:
        raise HTTPException(404, "Offer not found")
    adv = db.get(Advertiser, body.advertiser_id)
    if not adv:
        raise HTTPException(404, "Advertiser not found")
    for key, value in body.model_dump().items():
        setattr(row, key, value)
    db.commit()
    db.refresh(row)
    return _offer_out(row, adv.name)


@router.get("/offers/{offer_id}/tracking-link", response_model=TrackingLinkOut)
def tracking_link(
    offer_id: int,
    affiliate_id: int,
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
):
    offer = db.get(Offer, offer_id)
    aff = db.get(Affiliate, affiliate_id)
    if not offer or not aff:
        raise HTTPException(404, "Offer or affiliate not found")
    if offer.status != "active":
        raise HTTPException(400, "Offer is not active")
    if aff.status != "active":
        raise HTTPException(400, "Affiliate is not active")
    if offer.advertiser and offer.advertiser.status != "active":
        raise HTTPException(400, "Advertiser is not active")
    base = settings.public_base_url.rstrip("/")
    secret = (offer.advertiser.postback_secret or "").strip() if offer.advertiser else ""
    token_q = "&token={token}" if secret else ""
    tracking_url = f"{base}/c?o={offer_id}&a={affiliate_id}"
    macros = (
        "clickid={clickid}&event={event}&sale={sale}&payout={payout}"
        "&currency={currency}&adv_sub1={adv_sub1}&adv_sub2={adv_sub2}"
        "&adv_sub3={adv_sub3}&adv_sub4={adv_sub4}&adv_sub5={adv_sub5}"
        f"{token_q}"
    )
    return TrackingLinkOut(
        offer_id=offer_id,
        affiliate_id=affiliate_id,
        tracking_url=tracking_url,
        tracking_url_template=(
            f"{tracking_url}&aff_click_id={{aff_click_id}}&aff_sub1={{aff_sub1}}"
            "&aff_sub2={aff_sub2}&aff_sub3={aff_sub3}&aff_sub4={aff_sub4}"
            "&aff_sub5={aff_sub5}&source={source}"
        ),
        postback_url_template=f"{base}/postback?{macros}",
        pixel_url_template=f"{base}/pixel?{macros}",
        iframe_url_template=f"{base}/iframe?{macros}",
        postback_secret=secret or None,
    )


def _in_range(column, start: datetime | None, end: datetime | None):
    clauses = []
    if start is not None:
        clauses.append(column >= start)
    if end is not None:
        clauses.append(column <= end)
    return clauses


@router.get("/stats/summary", response_model=SummaryOut)
def summary(
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
):
    start = _parse_bound(date_from)
    end = _parse_bound(date_to, end=True)
    click_q = select(func.count(Click.id)).where(*_in_range(Click.created_at, start, end))
    approved = (
        select(Conversion).where(Conversion.status == "approved", *_in_range(Conversion.created_at, start, end))
    )
    conversions = db.scalars(approved).all()
    revenue_f = float(sum(c.revenue for c in conversions))
    payout_f = float(sum(c.payout for c in conversions))
    return SummaryOut(
        advertisers=db.scalar(select(func.count(Advertiser.id))) or 0,
        affiliates=db.scalar(select(func.count(Affiliate.id))) or 0,
        offers=db.scalar(select(func.count(Offer.id))) or 0,
        live_offers=db.scalar(select(func.count(Offer.id)).where(Offer.status == "active")) or 0,
        live_affiliates=db.scalar(select(func.count(Affiliate.id)).where(Affiliate.status == "active"))
        or 0,
        clicks=db.scalar(click_q) or 0,
        conversions=len(conversions),
        pending_conversions=db.scalar(
            select(func.count(Conversion.id)).where(
                Conversion.status == "pending", *_in_range(Conversion.created_at, start, end)
            )
        )
        or 0,
        revenue=revenue_f,
        payout=payout_f,
        cost=payout_f,
        margin=revenue_f - payout_f,
    )


@router.get("/stats", response_model=list[StatsRow])
def stats(
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
):
    start = _parse_bound(date_from)
    end = _parse_bound(date_to, end=True)
    offers = db.scalars(select(Offer)).all()
    affiliates = {a.id: a for a in db.scalars(select(Affiliate)).all()}
    rows: list[StatsRow] = []
    for offer in offers:
        for aff_id, aff in affiliates.items():
            clicks = (
                db.scalar(
                    select(func.count(Click.id)).where(
                        Click.offer_id == offer.id,
                        Click.affiliate_id == aff_id,
                        *_in_range(Click.created_at, start, end),
                    )
                )
                or 0
            )
            convs = db.scalars(
                select(Conversion).where(
                    Conversion.offer_id == offer.id,
                    Conversion.affiliate_id == aff_id,
                    Conversion.status == "approved",
                    *_in_range(Conversion.created_at, start, end),
                )
            ).all()
            if clicks == 0 and not convs:
                continue
            revenue = sum(c.revenue for c in convs)
            payout = sum(c.payout for c in convs)
            cr = (len(convs) / clicks * 100.0) if clicks else 0.0
            rows.append(
                StatsRow(
                    offer_id=offer.id,
                    offer_name=offer.name,
                    affiliate_id=aff_id,
                    affiliate_name=aff.name,
                    clicks=clicks,
                    conversions=len(convs),
                    cr_percent=round(cr, 2),
                    revenue=revenue,
                    payout=payout,
                    cost=payout,
                    margin=revenue - payout,
                )
            )
    return rows


def _page_limit(limit: int | None, default: int = 300) -> int:
    value = default if limit is None else limit
    return max(1, min(value, 1000))


def _page_offset(offset: int | None) -> int:
    return max(0, offset or 0)


def _click_filters(
    *,
    start: datetime | None,
    end: datetime | None,
    offer_id: int | None,
    affiliate_id: int | None,
    country: str | None,
    device: str | None,
    q: str | None,
):
    clauses = list(_in_range(Click.created_at, start, end))
    if offer_id:
        clauses.append(Click.offer_id == offer_id)
    if affiliate_id:
        clauses.append(Click.affiliate_id == affiliate_id)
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
                func.lower(func.coalesce(Click.aff_sub2, "")).like(like),
                func.lower(func.coalesce(Click.source, "")).like(like),
                func.lower(func.coalesce(Click.ip, "")).like(like),
            )
        )
    return clauses


def _conversion_filters(
    *,
    start: datetime | None,
    end: datetime | None,
    offer_id: int | None,
    affiliate_id: int | None,
    status: str | None,
    q: str | None,
):
    clauses = list(_in_range(Conversion.created_at, start, end))
    if offer_id:
        clauses.append(Conversion.offer_id == offer_id)
    if affiliate_id:
        clauses.append(Conversion.affiliate_id == affiliate_id)
    if status:
        clauses.append(Conversion.status == status)
    needle = (q or "").strip().lower()
    if needle:
        like = f"%{needle}%"
        clauses.append(
            or_(
                func.lower(Conversion.click_id).like(like),
                func.lower(func.coalesce(Conversion.event, "")).like(like),
                func.lower(func.coalesce(Conversion.adv_sub1, "")).like(like),
            )
        )
    return clauses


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


@router.get("/clicks", response_model=list[ClickOut])
def list_clicks(
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    offer_id: int | None = Query(None),
    affiliate_id: int | None = Query(None),
    country: str | None = Query(None),
    device: str | None = Query(None),
    q: str | None = Query(None),
    limit: int | None = Query(None),
    offset: int | None = Query(None),
):
    start = _parse_bound(date_from)
    end = _parse_bound(date_to, end=True)
    clauses = _click_filters(
        start=start,
        end=end,
        offer_id=offer_id,
        affiliate_id=affiliate_id,
        country=country,
        device=device,
        q=q,
    )
    return db.scalars(
        select(Click)
        .where(*clauses)
        .order_by(Click.id.desc())
        .offset(_page_offset(offset))
        .limit(_page_limit(limit))
    ).all()


@router.get("/clicks/page", response_model=ClickPageOut)
def page_clicks(
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    offer_id: int | None = Query(None),
    affiliate_id: int | None = Query(None),
    country: str | None = Query(None),
    device: str | None = Query(None),
    q: str | None = Query(None),
    limit: int | None = Query(50),
    offset: int | None = Query(0),
):
    start = _parse_bound(date_from)
    end = _parse_bound(date_to, end=True)
    clauses = _click_filters(
        start=start,
        end=end,
        offer_id=offer_id,
        affiliate_id=affiliate_id,
        country=country,
        device=device,
        q=q,
    )
    page_limit = _page_limit(limit, default=50)
    page_offset = _page_offset(offset)
    total = db.scalar(select(func.count(Click.id)).where(*clauses)) or 0
    items = db.scalars(
        select(Click).where(*clauses).order_by(Click.id.desc()).offset(page_offset).limit(page_limit)
    ).all()
    return ClickPageOut(items=items, total=total, limit=page_limit, offset=page_offset)


@router.get("/clicks.csv")
def export_clicks(
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    offer_id: int | None = Query(None),
    affiliate_id: int | None = Query(None),
    country: str | None = Query(None),
    device: str | None = Query(None),
    q: str | None = Query(None),
):
    start = _parse_bound(date_from)
    end = _parse_bound(date_to, end=True)
    clauses = _click_filters(
        start=start,
        end=end,
        offer_id=offer_id,
        affiliate_id=affiliate_id,
        country=country,
        device=device,
        q=q,
    )
    rows = db.scalars(select(Click).where(*clauses).order_by(Click.id.desc()).limit(5000)).all()
    return _csv_file(
        "clicks.csv",
        [
            "id",
            "click_id",
            "offer_id",
            "affiliate_id",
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
            "ip",
            "referrer",
            "created_at",
        ],
        [
            [
                row.id,
                row.click_id,
                row.offer_id,
                row.affiliate_id,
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
                row.ip or "",
                row.referrer or "",
                row.created_at.isoformat() if row.created_at else "",
            ]
            for row in rows
        ],
    )


@router.get("/conversions", response_model=list[ConversionOut])
def list_conversions(
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    status: str | None = Query(None),
    offer_id: int | None = Query(None),
    affiliate_id: int | None = Query(None),
    q: str | None = Query(None),
    limit: int | None = Query(None),
    offset: int | None = Query(None),
):
    start = _parse_bound(date_from)
    end = _parse_bound(date_to, end=True)
    clauses = _conversion_filters(
        start=start,
        end=end,
        offer_id=offer_id,
        affiliate_id=affiliate_id,
        status=status,
        q=q,
    )
    return db.scalars(
        select(Conversion)
        .where(*clauses)
        .order_by(Conversion.id.desc())
        .offset(_page_offset(offset))
        .limit(_page_limit(limit))
    ).all()


@router.get("/conversions/page", response_model=ConversionPageOut)
def page_conversions(
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    status: str | None = Query(None),
    offer_id: int | None = Query(None),
    affiliate_id: int | None = Query(None),
    q: str | None = Query(None),
    limit: int | None = Query(50),
    offset: int | None = Query(0),
):
    start = _parse_bound(date_from)
    end = _parse_bound(date_to, end=True)
    clauses = _conversion_filters(
        start=start,
        end=end,
        offer_id=offer_id,
        affiliate_id=affiliate_id,
        status=status,
        q=q,
    )
    page_limit = _page_limit(limit, default=50)
    page_offset = _page_offset(offset)
    total = db.scalar(select(func.count(Conversion.id)).where(*clauses)) or 0
    items = db.scalars(
        select(Conversion).where(*clauses).order_by(Conversion.id.desc()).offset(page_offset).limit(page_limit)
    ).all()
    return ConversionPageOut(items=items, total=total, limit=page_limit, offset=page_offset)


@router.get("/conversions.csv")
def export_conversions(
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    status: str | None = Query(None),
    offer_id: int | None = Query(None),
    affiliate_id: int | None = Query(None),
    q: str | None = Query(None),
):
    start = _parse_bound(date_from)
    end = _parse_bound(date_to, end=True)
    clauses = _conversion_filters(
        start=start,
        end=end,
        offer_id=offer_id,
        affiliate_id=affiliate_id,
        status=status,
        q=q,
    )
    rows = db.scalars(select(Conversion).where(*clauses).order_by(Conversion.id.desc()).limit(5000)).all()
    return _csv_file(
        "conversions.csv",
        [
            "id",
            "click_id",
            "offer_id",
            "affiliate_id",
            "revenue",
            "payout",
            "status",
            "event",
            "sale",
            "currency",
            "adv_sub1",
            "adv_sub2",
            "adv_sub3",
            "adv_sub4",
            "adv_sub5",
            "created_at",
        ],
        [
            [
                row.id,
                row.click_id,
                row.offer_id,
                row.affiliate_id,
                row.revenue,
                row.payout,
                row.status,
                row.event or "",
                row.sale if row.sale is not None else "",
                row.currency or "",
                row.adv_sub1 or "",
                row.adv_sub2 or "",
                row.adv_sub3 or "",
                row.adv_sub4 or "",
                row.adv_sub5 or "",
                row.created_at.isoformat() if row.created_at else "",
            ]
            for row in rows
        ],
    )


def _postback_filters(
    *,
    start: datetime | None,
    end: datetime | None,
    offer_id: int | None,
    ok: int | None,
    q: str | None,
):
    clauses = list(_in_range(PostbackLog.created_at, start, end))
    if offer_id:
        clauses.append(PostbackLog.offer_id == offer_id)
    if ok is not None:
        clauses.append(PostbackLog.ok == ok)
    needle = (q or "").strip().lower()
    if needle:
        like = f"%{needle}%"
        clauses.append(
            or_(
                func.lower(func.coalesce(PostbackLog.click_id, "")).like(like),
                func.lower(func.coalesce(PostbackLog.message, "")).like(like),
                func.lower(func.coalesce(PostbackLog.ip, "")).like(like),
            )
        )
    return clauses


@router.get("/postbacks", response_model=list[PostbackLogOut])
def list_postbacks(
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    offer_id: int | None = Query(None),
    ok: int | None = Query(None),
    q: str | None = Query(None),
    limit: int | None = Query(None),
    offset: int | None = Query(None),
):
    start = _parse_bound(date_from)
    end = _parse_bound(date_to, end=True)
    clauses = _postback_filters(start=start, end=end, offer_id=offer_id, ok=ok, q=q)
    return db.scalars(
        select(PostbackLog)
        .where(*clauses)
        .order_by(PostbackLog.id.desc())
        .offset(_page_offset(offset))
        .limit(_page_limit(limit))
    ).all()


@router.get("/postbacks/page", response_model=PostbackLogPageOut)
def page_postbacks(
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    offer_id: int | None = Query(None),
    ok: int | None = Query(None),
    q: str | None = Query(None),
    limit: int | None = Query(50),
    offset: int | None = Query(0),
):
    start = _parse_bound(date_from)
    end = _parse_bound(date_to, end=True)
    clauses = _postback_filters(start=start, end=end, offer_id=offer_id, ok=ok, q=q)
    page_limit = _page_limit(limit, default=50)
    page_offset = _page_offset(offset)
    total = db.scalar(select(func.count(PostbackLog.id)).where(*clauses)) or 0
    items = db.scalars(
        select(PostbackLog)
        .where(*clauses)
        .order_by(PostbackLog.id.desc())
        .offset(page_offset)
        .limit(page_limit)
    ).all()
    return PostbackLogPageOut(items=items, total=total, limit=page_limit, offset=page_offset)


@router.get("/postbacks.csv")
def export_postbacks(
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    offer_id: int | None = Query(None),
    ok: int | None = Query(None),
    q: str | None = Query(None),
):
    start = _parse_bound(date_from)
    end = _parse_bound(date_to, end=True)
    clauses = _postback_filters(start=start, end=end, offer_id=offer_id, ok=ok, q=q)
    rows = db.scalars(select(PostbackLog).where(*clauses).order_by(PostbackLog.id.desc()).limit(5000)).all()
    return _csv_file(
        "postbacks.csv",
        ["id", "click_id", "offer_id", "advertiser_id", "method", "channel", "ip", "ok", "message", "created_at"],
        [
            [
                row.id,
                row.click_id or "",
                row.offer_id or "",
                row.advertiser_id or "",
                row.method,
                row.channel,
                row.ip or "",
                row.ok,
                row.message,
                row.created_at.isoformat() if row.created_at else "",
            ]
            for row in rows
        ],
    )


def _review_conversion(db: Session, conversion_id: int, status: str) -> Conversion:
    row = db.get(Conversion, conversion_id)
    if not row:
        raise HTTPException(404, "Conversion not found")
    if row.status != "pending":
        raise HTTPException(400, "Only pending conversions can be reviewed")
    if status not in {"approved", "rejected"}:
        raise HTTPException(400, "Status must be approved or rejected")
    row.status = status
    row.reviewed_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    db.refresh(row)
    return row


@router.post("/conversions/{conversion_id}/approve", response_model=ConversionOut)
def approve_conversion(conversion_id: int, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    return _review_conversion(db, conversion_id, "approved")


@router.post("/conversions/{conversion_id}/reject", response_model=ConversionOut)
def reject_conversion(conversion_id: int, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    return _review_conversion(db, conversion_id, "rejected")


@router.get("/balances", response_model=BalanceOut)
def balances(_: str = Depends(require_admin), db: Session = Depends(get_db)):
    unpaid = db.scalars(
        select(Conversion).where(Conversion.status == "approved", Conversion.payout_status == "unpaid")
    ).all()
    unbilled = db.scalars(
        select(Conversion).where(Conversion.status == "approved", Conversion.invoice_status == "unbilled")
    ).all()
    return BalanceOut(
        affiliate_unpaid=float(sum(c.payout for c in unpaid)),
        advertiser_unbilled=float(sum(c.revenue for c in unbilled)),
        publisher_paid=float(db.scalar(select(func.coalesce(func.sum(Payout.amount), 0.0))) or 0.0),
        advertiser_billed=float(db.scalar(select(func.coalesce(func.sum(Invoice.amount), 0.0))) or 0.0),
    )


@router.get("/payouts", response_model=list[PayoutOut])
def list_payouts(_: str = Depends(require_admin), db: Session = Depends(get_db)):
    return db.scalars(select(Payout).order_by(Payout.id.desc())).all()


@router.post("/payouts", response_model=PayoutOut)
def create_payout(body: SettlementCreateIn, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    affiliate = db.get(Affiliate, body.party_id)
    if not affiliate:
        raise HTTPException(404, "Affiliate not found")
    rows = db.scalars(
        select(Conversion).where(
            Conversion.affiliate_id == affiliate.id,
            Conversion.status == "approved",
            Conversion.payout_status == "unpaid",
        )
    ).all()
    if not rows:
        raise HTTPException(400, "No unpaid approved conversions for this affiliate")
    payout = Payout(
        affiliate_id=affiliate.id,
        amount=float(sum(c.payout for c in rows)),
        status="paid",
        note=body.note,
    )
    db.add(payout)
    db.flush()
    for row in rows:
        row.payout_status = "paid"
        row.payout_id = payout.id
    db.commit()
    db.refresh(payout)
    return payout


@router.get("/invoices", response_model=list[InvoiceOut])
def list_invoices(_: str = Depends(require_admin), db: Session = Depends(get_db)):
    return db.scalars(select(Invoice).order_by(Invoice.id.desc())).all()


@router.post("/invoices", response_model=InvoiceOut)
def create_invoice(body: SettlementCreateIn, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    advertiser = db.get(Advertiser, body.party_id)
    if not advertiser:
        raise HTTPException(404, "Advertiser not found")
    offer_ids = [offer.id for offer in db.scalars(select(Offer).where(Offer.advertiser_id == advertiser.id)).all()]
    if not offer_ids:
        raise HTTPException(400, "No offers for this advertiser")
    rows = db.scalars(
        select(Conversion).where(
            Conversion.offer_id.in_(offer_ids),
            Conversion.status == "approved",
            Conversion.invoice_status == "unbilled",
        )
    ).all()
    if not rows:
        raise HTTPException(400, "No unbilled approved conversions for this advertiser")
    invoice = Invoice(
        advertiser_id=advertiser.id,
        amount=float(sum(c.revenue for c in rows)),
        status="issued",
        note=body.note,
    )
    db.add(invoice)
    db.flush()
    for row in rows:
        row.invoice_status = "billed"
        row.invoice_id = invoice.id
    db.commit()
    db.refresh(invoice)
    return invoice


@router.post("/invoices/{invoice_id}/paid", response_model=InvoiceOut)
def mark_invoice_paid(invoice_id: int, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    invoice = db.get(Invoice, invoice_id)
    if not invoice:
        raise HTTPException(404, "Invoice not found")
    if invoice.status == "paid":
        return invoice
    invoice.status = "paid"
    rows = db.scalars(select(Conversion).where(Conversion.invoice_id == invoice.id)).all()
    for row in rows:
        row.invoice_status = "paid"
    db.commit()
    db.refresh(invoice)
    return invoice


@router.get("/users", response_model=list[UserOut])
def list_users(_: User = Depends(require_admin_role), db: Session = Depends(get_db)):
    return db.scalars(select(User).order_by(User.id.desc())).all()


@router.post("/users/{user_id}/approve", response_model=UserOut)
def approve_user(user_id: int, actor: User = Depends(require_admin_role), db: Session = Depends(get_db)):
    row = db.get(User, user_id)
    if row is None:
        raise HTTPException(404, "User not found")
    if row.id == actor.id:
        raise HTTPException(400, "You cannot change your own access here")
    row.status = "active"
    row.failed_login_count = 0
    row.locked_until = None
    db.commit()
    db.refresh(row)
    return row


@router.post("/users/{user_id}/disable", response_model=UserOut)
def disable_user(user_id: int, actor: User = Depends(require_admin_role), db: Session = Depends(get_db)):
    row = db.get(User, user_id)
    if row is None:
        raise HTTPException(404, "User not found")
    if row.id == actor.id:
        raise HTTPException(400, "You cannot disable your own account")
    if row.role == "admin" and row.status == "active":
        active_admins = db.scalars(select(User).where(User.role == "admin", User.status == "active")).all()
        if len(active_admins) <= 1:
            raise HTTPException(400, "Keep at least one active admin")
    row.status = "disabled"
    now_sessions = db.scalars(
        select(AuthSession).where(AuthSession.user_id == row.id, AuthSession.revoked_at.is_(None))
    ).all()
    stamp = utcnow()
    for session in now_sessions:
        session.revoked_at = stamp
    db.commit()
    db.refresh(row)
    return row


@router.post("/users/{user_id}/role", response_model=UserOut)
def change_role(
    user_id: int,
    body: RoleChangeIn,
    actor: User = Depends(require_admin_role),
    db: Session = Depends(get_db),
):
    role = body.role.strip().lower()
    if role not in {"admin", "operator"}:
        raise HTTPException(400, "Role must be admin or operator")
    row = db.get(User, user_id)
    if row is None:
        raise HTTPException(404, "User not found")
    if row.id == actor.id:
        raise HTTPException(400, "You cannot change your own role")
    if row.role == "admin" and role != "admin" and row.status == "active":
        active_admins = db.scalars(select(User).where(User.role == "admin", User.status == "active")).all()
        if len(active_admins) <= 1:
            raise HTTPException(400, "Keep at least one active admin")
    row.role = role
    db.commit()
    db.refresh(row)
    return row


@router.post("/users/{user_id}/reset-link", response_model=ResetLinkOut)
def issue_user_reset_link(
    user_id: int,
    _: User = Depends(require_admin_role),
    db: Session = Depends(get_db),
):
    from app.routers.auth import issue_reset_token, reset_url

    row = db.get(User, user_id)
    if row is None:
        raise HTTPException(404, "User not found")
    if row.status != "active":
        raise HTTPException(400, "Reset links are only for active accounts")
    token = issue_reset_token(db, row)
    db.commit()
    reset = db.scalar(select(PasswordReset).where(PasswordReset.token_hash == hash_session_token(token)))
    return ResetLinkOut(reset_url=reset_url(token), expires_at=reset.expires_at)

