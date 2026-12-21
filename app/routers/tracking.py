import ipaddress
import json
import secrets
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Advertiser, Affiliate, Click, Conversion, Offer, PostbackLog
from app.schemas import ConversionOut, PostbackOut
from app.targeting import click_source, client_country, parse_agent, targeting_error

router = APIRouter(tags=["tracking"])

PIXEL_GIF = (
    b"GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04"
    b"\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
)
CLICK_COOKIE = "ms_clickid"
COOKIE_MAX_AGE = 60 * 60 * 24 * 30
MACRO_KEYS = (
    "clickid",
    "click_id",
    "event",
    "sale",
    "payout",
    "currency",
    "token",
    "adv_sub1",
    "adv_sub2",
    "adv_sub3",
    "adv_sub4",
    "adv_sub5",
)


def _utc_day_start() -> datetime:
    """Naive UTC midnight — matches SQLite DateTime storage for MVP."""
    return datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)


def _clip(value: str | None, size: int) -> str | None:
    text = (value or "").strip()
    if not text:
        return None
    return text[:size]


def _append_query(destination: str, extra: dict[str, str]) -> str:
    parts = urlparse(destination)
    q = dict(parse_qsl(parts.query, keep_blank_values=True))
    q.update({key: value for key, value in extra.items() if value})
    return urlunparse(parts._replace(query=urlencode(q)))


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _ip_allowed(ip: str | None, allow: str | None) -> bool:
    rules = [part.strip() for part in (allow or "").replace(";", ",").split(",") if part.strip()]
    if not rules:
        return True
    if not ip:
        return False
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for rule in rules:
        try:
            if "/" in rule:
                if addr in ipaddress.ip_network(rule, strict=False):
                    return True
            elif addr == ipaddress.ip_address(rule):
                return True
        except ValueError:
            continue
    return False


def _set_click_cookie(response: RedirectResponse, click_id: str) -> RedirectResponse:
    response.set_cookie(
        CLICK_COOKIE,
        click_id,
        max_age=COOKIE_MAX_AGE,
        httponly=True,
        samesite="lax",
        path="/",
    )
    return response


def _log_postback(
    db: Session,
    *,
    request: Request,
    channel: str,
    click_id: str | None,
    offer_id: int | None,
    advertiser_id: int | None,
    ok: bool,
    message: str,
    payload: dict,
) -> None:
    db.add(
        PostbackLog(
            click_id=click_id,
            offer_id=offer_id,
            advertiser_id=advertiser_id,
            method=request.method,
            channel=channel,
            ip=_client_ip(request),
            ok=1 if ok else 0,
            message=message[:240],
            payload=json.dumps(payload, default=str)[:4000],
        )
    )
    db.commit()


async def _collect_macros(request: Request) -> dict[str, str]:
    data: dict[str, str] = {}
    for key, value in request.query_params.items():
        if value is not None:
            data[key] = value
    if request.method in {"POST", "PUT", "PATCH"}:
        content_type = (request.headers.get("content-type") or "").lower()
        if "application/json" in content_type:
            try:
                body = await request.json()
            except Exception:
                body = None
            if isinstance(body, dict):
                for key, value in body.items():
                    if value is not None and key not in data:
                        data[str(key)] = str(value)
        else:
            try:
                form = await request.form()
            except Exception:
                form = None
            if form is not None:
                for key, value in form.items():
                    if isinstance(value, str) and key not in data:
                        data[key] = value
    return data


def _macro_payload(macros: dict[str, str]) -> dict[str, str]:
    return {key: macros[key] for key in MACRO_KEYS if key in macros}


def _float_or_none(value: str | None) -> float | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _resolve_click_id(request: Request, macros: dict[str, str]) -> str | None:
    click_id = _clip(macros.get("clickid") or macros.get("click_id"), 64)
    if click_id:
        return click_id
    cookie = request.cookies.get(CLICK_COOKIE)
    return _clip(cookie, 64)


def _security_error(advertiser: Advertiser | None, request: Request, token: str | None) -> str | None:
    if advertiser is None:
        return None
    secret = (advertiser.postback_secret or "").strip()
    if secret:
        given = (token or "").strip()
        if not given or len(given) != len(secret) or not secrets.compare_digest(given, secret):
            return "Invalid postback token"
    if not _ip_allowed(_client_ip(request), advertiser.postback_ip_allow):
        return "Postback IP is not allowed"
    return None


def _record_conversion(
    db: Session,
    request: Request,
    macros: dict[str, str],
    *,
    channel: str,
) -> tuple[PostbackOut | None, int, str]:
    click_id = _resolve_click_id(request, macros)
    payload = _macro_payload(macros)
    if click_id:
        payload["clickid"] = click_id
    if not click_id:
        _log_postback(
            db,
            request=request,
            channel=channel,
            click_id=None,
            offer_id=None,
            advertiser_id=None,
            ok=False,
            message="Missing clickid",
            payload=payload,
        )
        return None, 400, "Missing clickid"

    click = db.scalar(select(Click).where(Click.click_id == click_id))
    if not click:
        _log_postback(
            db,
            request=request,
            channel=channel,
            click_id=click_id,
            offer_id=None,
            advertiser_id=None,
            ok=False,
            message="Unknown clickid",
            payload=payload,
        )
        return None, 404, "Unknown clickid"

    offer = db.get(Offer, click.offer_id)
    advertiser = db.get(Advertiser, offer.advertiser_id) if offer else None
    blocked = _security_error(advertiser, request, macros.get("token"))
    if blocked:
        _log_postback(
            db,
            request=request,
            channel=channel,
            click_id=click_id,
            offer_id=click.offer_id,
            advertiser_id=offer.advertiser_id if offer else None,
            ok=False,
            message=blocked,
            payload=payload,
        )
        return None, 403, blocked

    if not offer:
        _log_postback(
            db,
            request=request,
            channel=channel,
            click_id=click_id,
            offer_id=click.offer_id,
            advertiser_id=None,
            ok=False,
            message="Offer missing for click",
            payload=payload,
        )
        return None, 404, "Offer missing for click"

    existing = db.scalar(select(Conversion).where(Conversion.click_id == click_id))
    if existing:
        _log_postback(
            db,
            request=request,
            channel=channel,
            click_id=click_id,
            offer_id=click.offer_id,
            advertiser_id=offer.advertiser_id,
            ok=True,
            message="Already converted",
            payload=payload,
        )
        return (
            PostbackOut(
                ok=True,
                message="Already converted",
                conversion=ConversionOut.model_validate(existing),
            ),
            200,
            "Already converted",
        )

    is_cpc = (offer.pricing_model or "cpa").lower() == "cpc"
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    revenue = offer.revenue
    payout = offer.payout
    override_payout = _float_or_none(macros.get("payout"))
    if override_payout is not None and 0 <= override_payout <= revenue:
        payout = override_payout
    conv = Conversion(
        click_id=click.click_id,
        offer_id=click.offer_id,
        affiliate_id=click.affiliate_id,
        revenue=revenue,
        payout=payout,
        status="approved" if is_cpc else "pending",
        payout_status="unpaid",
        invoice_status="unbilled",
        reviewed_at=now if is_cpc else None,
        event=_clip(macros.get("event"), 80),
        sale=_float_or_none(macros.get("sale")),
        currency=_clip(macros.get("currency"), 8) or offer.currency,
        adv_sub1=_clip(macros.get("adv_sub1"), 120),
        adv_sub2=_clip(macros.get("adv_sub2"), 120),
        adv_sub3=_clip(macros.get("adv_sub3"), 120),
        adv_sub4=_clip(macros.get("adv_sub4"), 120),
        adv_sub5=_clip(macros.get("adv_sub5"), 120),
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    message = "CPC click already billable; conversion confirmed" if is_cpc else "Conversion recorded"
    _log_postback(
        db,
        request=request,
        channel=channel,
        click_id=click_id,
        offer_id=click.offer_id,
        advertiser_id=offer.advertiser_id,
        ok=True,
        message=message,
        payload=payload,
    )
    return (
        PostbackOut(ok=True, message=message, conversion=ConversionOut.model_validate(conv)),
        200,
        message,
    )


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

    ip = _client_ip(request)
    user_agent = request.headers.get("user-agent")
    headers = {key.lower(): value for key, value in request.headers.items()}
    country = client_country(headers, ip)
    device, os_name = parse_agent(user_agent)
    query = {key: value for key, value in request.query_params.items()}
    source = click_source(query)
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
    aff_click_id = _clip(query.get("aff_click_id") or query.get("tid"), 120)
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
        aff_click_id=aff_click_id,
        aff_sub1=_clip(query.get("aff_sub1") or query.get("sub1"), 120),
        aff_sub2=_clip(query.get("aff_sub2") or query.get("sub2"), 120),
        aff_sub3=_clip(query.get("aff_sub3") or query.get("sub3"), 120),
        aff_sub4=_clip(query.get("aff_sub4") or query.get("sub4"), 120),
        aff_sub5=_clip(query.get("aff_sub5") or query.get("sub5"), 120),
        referrer=_clip(request.headers.get("referer"), 2000),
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
                currency=offer.currency,
            )
        )

    db.commit()

    dest = _append_query(
        offer.destination_url,
        {"clickid": click_id, "aff_click_id": aff_click_id or ""},
    )
    return _set_click_cookie(RedirectResponse(url=dest, status_code=302), click_id)


def _blocked(offer: Offer, reason: str):
    if offer.trafficback_url:
        return RedirectResponse(url=offer.trafficback_url, status_code=302)
    raise HTTPException(403, reason)


async def _postback_json(request: Request, db: Session, channel: str = "s2s"):
    macros = await _collect_macros(request)
    result, status, message = _record_conversion(db, request, macros, channel=channel)
    if result is None:
        raise HTTPException(status, message)
    return result


@router.api_route("/postback", methods=["GET", "POST"], response_model=PostbackOut)
@router.api_route("/postback/", methods=["GET", "POST"], response_model=PostbackOut)
async def postback(request: Request, db: Session = Depends(get_db)):
    return await _postback_json(request, db, "s2s")


@router.api_route("/pixel", methods=["GET", "POST"])
@router.api_route("/pixel/", methods=["GET", "POST"])
async def pixel(request: Request, db: Session = Depends(get_db)):
    macros = await _collect_macros(request)
    result, status, message = _record_conversion(db, request, macros, channel="pixel")
    if result is None:
        raise HTTPException(status, message)
    return Response(content=PIXEL_GIF, media_type="image/gif", headers={"Cache-Control": "no-store"})


@router.api_route("/iframe", methods=["GET", "POST"], response_class=HTMLResponse)
@router.api_route("/iframe/", methods=["GET", "POST"], response_class=HTMLResponse)
async def iframe_pixel(request: Request, db: Session = Depends(get_db)):
    macros = await _collect_macros(request)
    result, status, message = _record_conversion(db, request, macros, channel="iframe")
    if result is None:
        raise HTTPException(status, message)
    return HTMLResponse("<!DOCTYPE html><html><body></body></html>", headers={"Cache-Control": "no-store"})


@router.get("/demo/landing", response_class=HTMLResponse)
def demo_landing(
    clickid: str | None = Query(None),
    db: Session = Depends(get_db),
):
    """Local advertiser landing for E2E: shows clickid + ready postback link."""
    cid = clickid or ""
    token = ""
    if cid:
        click = db.scalar(select(Click).where(Click.click_id == cid))
        if click:
            offer = db.get(Offer, click.offer_id)
            advertiser = db.get(Advertiser, offer.advertiser_id) if offer else None
            if advertiser and advertiser.postback_secret:
                token = advertiser.postback_secret
    pb = f"/postback?clickid={cid}" if cid else "/postback?clickid="
    if token:
        pb += f"&token={token}"
    pixel = f"/pixel?clickid={cid}" + (f"&token={token}" if token else "") if cid else "/pixel?clickid="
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
    a.btn {{ display: inline-block; margin-top: 1rem; margin-right: 0.5rem; padding: 0.6rem 1rem; background: #111; color: #fff; text-decoration: none; border-radius: 6px; }}
  </style>
</head>
<body>
  <h1>Demo landing</h1>
  <p>Tracked visit received. Use this <code>clickid</code> to fire a postback or pixel.</p>
  <p><strong>clickid</strong><br/><code id="cid">{safe}</code></p>
  {"<p><a class='btn' href='" + pb + "'>Fire postback</a><a class='btn' href='" + pixel + "'>Fire pixel</a></p>" if cid else "<p>No clickid in URL — open an offer tracking link first.</p>"}
</body>
</html>"""
