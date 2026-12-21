from datetime import datetime

from pydantic import BaseModel, model_validator


class LoginIn(BaseModel):
    identifier: str | None = None
    username: str | None = None
    password: str

    @model_validator(mode="after")
    def identifier_present(self) -> "LoginIn":
        value = (self.identifier or self.username or "").strip()
        if not value:
            raise ValueError("identifier is required")
        self.identifier = value
        return self


class RegisterIn(BaseModel):
    name: str
    email: str
    password: str


class PasswordChangeIn(BaseModel):
    current_password: str
    new_password: str


class ForgotPasswordIn(BaseModel):
    email: str


class ResetPasswordIn(BaseModel):
    token: str
    new_password: str


class MessageOut(BaseModel):
    ok: bool
    message: str


class ResetLinkOut(BaseModel):
    reset_url: str
    expires_at: datetime


class RoleChangeIn(BaseModel):
    role: str


class UserOut(BaseModel):
    id: int
    username: str
    email: str
    name: str
    role: str
    status: str
    affiliate_id: int | None = None
    last_login_at: datetime | None = None
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class RegisterOut(BaseModel):
    ok: bool
    message: str
    user: UserOut


class AdvertiserIn(BaseModel):
    name: str
    contact_email: str | None = None
    status: str = "active"
    postback_secret: str | None = None
    postback_ip_allow: str | None = None


class AdvertiserOut(AdvertiserIn):
    id: int
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class AffiliateIn(BaseModel):
    name: str
    company: str | None = None
    email: str
    status: str = "active"
    password: str | None = None


class AffiliateOut(BaseModel):
    id: int
    name: str
    company: str | None = None
    email: str
    status: str = "active"
    user_id: int | None = None
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class OfferIn(BaseModel):
    name: str
    advertiser_id: int
    destination_url: str
    pricing_model: str = "cpa"
    revenue: float = 100.0
    payout: float = 80.0
    currency: str = "INR"
    geo: str | None = "IN"
    devices: str | None = None
    os_allow: str | None = None
    sources: str | None = None
    trafficback_url: str | None = None
    daily_cap: int | None = 80
    daily_click_cap: int | None = None
    status: str = "active"

    @model_validator(mode="after")
    def money_ok(self) -> "OfferIn":
        model = (self.pricing_model or "cpa").strip().lower()
        if model not in {"cpa", "cpc"}:
            raise ValueError("pricing_model must be cpa or cpc")
        self.pricing_model = model
        if self.revenue < 0 or self.payout < 0:
            raise ValueError("revenue and payout must be >= 0")
        if self.payout > self.revenue:
            raise ValueError("payout cannot exceed revenue")
        if self.daily_cap is not None and self.daily_cap < 0:
            raise ValueError("daily_cap must be >= 0")
        if self.daily_click_cap is not None and self.daily_click_cap < 0:
            raise ValueError("daily_click_cap must be >= 0")
        if model == "cpc" and self.daily_click_cap is None and self.daily_cap is None:
            raise ValueError("CPC offers need a daily click cap or daily conversion cap")
        return self


class OfferOut(OfferIn):
    id: int
    created_at: datetime | None = None
    advertiser_name: str | None = None

    model_config = {"from_attributes": True}


class TrackingLinkOut(BaseModel):
    offer_id: int
    affiliate_id: int
    tracking_url: str
    tracking_url_template: str
    postback_url_template: str
    pixel_url_template: str
    iframe_url_template: str
    postback_secret: str | None = None


class ClickOut(BaseModel):
    id: int
    click_id: str
    offer_id: int
    affiliate_id: int
    country: str | None = None
    device: str | None = None
    os: str | None = None
    source: str | None = None
    aff_click_id: str | None = None
    aff_sub1: str | None = None
    aff_sub2: str | None = None
    aff_sub3: str | None = None
    aff_sub4: str | None = None
    aff_sub5: str | None = None
    referrer: str | None = None
    ip: str | None = None
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class ConversionOut(BaseModel):
    id: int
    click_id: str
    offer_id: int
    affiliate_id: int
    revenue: float
    payout: float
    status: str
    payout_status: str = "unpaid"
    invoice_status: str = "unbilled"
    event: str | None = None
    sale: float | None = None
    currency: str | None = None
    adv_sub1: str | None = None
    adv_sub2: str | None = None
    adv_sub3: str | None = None
    adv_sub4: str | None = None
    adv_sub5: str | None = None
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class PostbackLogOut(BaseModel):
    id: int
    click_id: str | None = None
    offer_id: int | None = None
    advertiser_id: int | None = None
    method: str
    channel: str
    ip: str | None = None
    ok: int
    message: str
    payload: str | None = None
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class PageOut(BaseModel):
    items: list
    total: int
    limit: int
    offset: int


class ClickPageOut(BaseModel):
    items: list[ClickOut]
    total: int
    limit: int
    offset: int


class ConversionPageOut(BaseModel):
    items: list[ConversionOut]
    total: int
    limit: int
    offset: int


class PostbackLogPageOut(BaseModel):
    items: list[PostbackLogOut]
    total: int
    limit: int
    offset: int


class ConversionReviewIn(BaseModel):
    status: str


class SettlementCreateIn(BaseModel):
    party_id: int
    note: str | None = None


class PayoutOut(BaseModel):
    id: int
    affiliate_id: int
    amount: float
    status: str
    note: str | None = None
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class InvoiceOut(BaseModel):
    id: int
    advertiser_id: int
    amount: float
    status: str
    note: str | None = None
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class BalanceOut(BaseModel):
    affiliate_unpaid: float
    advertiser_unbilled: float
    publisher_paid: float
    advertiser_billed: float


class StatsRow(BaseModel):
    offer_id: int
    offer_name: str
    affiliate_id: int
    affiliate_name: str
    clicks: int
    conversions: int
    cr_percent: float
    revenue: float
    payout: float
    cost: float
    margin: float


class SummaryOut(BaseModel):
    advertisers: int
    affiliates: int
    offers: int
    live_offers: int
    live_affiliates: int
    clicks: int
    conversions: int
    pending_conversions: int = 0
    revenue: float
    payout: float
    cost: float
    margin: float


class PostbackOut(BaseModel):
    ok: bool
    message: str
    conversion: ConversionOut | None = None


class AffiliateOfferDash(BaseModel):
    offer_id: int
    offer_name: str
    clicks: int
    conversions: int
    cr_percent: float
    payout: float
    tracking_url: str
    status: str


class AffiliateDashboardOut(BaseModel):
    affiliate_id: int
    clicks: int
    conversions: int
    cr_percent: float
    payout: float
    offers: list[AffiliateOfferDash]


class AdvertiserOfferDash(BaseModel):
    offer_id: int
    offer_name: str
    clicks: int
    conversions: int
    cr_percent: float
    revenue: float
    daily_cap: int | None
    conversions_today: int
    cap_used_percent: float | None
    status: str


class AdvertiserDashboardOut(BaseModel):
    advertiser_id: int
    clicks: int
    conversions: int
    cr_percent: float
    revenue: float
    offers: list[AdvertiserOfferDash]


class AiStatusOut(BaseModel):
    llm_configured: bool
    model: str
    narrator: str


class CopilotIn(BaseModel):
    question: str


class CopilotOut(BaseModel):
    answer: str
    facts: dict
    tools: list[str] | None = None


class CopilotHistoryOut(BaseModel):
    id: int
    question: str
    answer: str
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class InsightOut(BaseModel):
    id: int
    offer_id: int
    severity: str
    title: str
    explanation: str
    facts: dict
    created_at: datetime | None = None


class FraudAlertOut(BaseModel):
    id: int
    affiliate_id: int
    offer_id: int | None = None
    score: int
    risk: str
    explanation: str
    facts: dict
    created_at: datetime | None = None


class ReconciliationOut(BaseModel):
    id: int
    advertiser_id: int
    report_id: int
    recorded: int
    advertiser_approved: int
    missing_count: int
    rejected_count: int
    mismatch_count: int
    duplicate_count: int
    extra_count: int
    disputed_revenue: float
    summary: str
    draft_email: str
    facts: dict
    created_at: datetime | None = None


class ScanOut(BaseModel):
    insights: int
    fraud_alerts: int
    scanned_at: datetime | None = None
