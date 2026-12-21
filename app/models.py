from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(40), default="operator")
    status: Mapped[str] = mapped_column(String(40), default="pending")
    affiliate_id: Mapped[int | None] = mapped_column(ForeignKey("affiliates.id"), nullable=True)
    failed_login_count: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    sessions: Mapped[list["AuthSession"]] = relationship(back_populates="user")


class PasswordReset(Base):
    __tablename__ = "password_resets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    user: Mapped[User] = relationship(back_populates="sessions")


class Advertiser(Base):
    __tablename__ = "advertisers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    contact_email: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(40), default="active")
    postback_secret: Mapped[str | None] = mapped_column(String(80), nullable=True)
    postback_ip_allow: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    offers: Mapped[list["Offer"]] = relationship(back_populates="advertiser")


class Affiliate(Base):
    __tablename__ = "affiliates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    company: Mapped[str | None] = mapped_column(String(200), nullable=True)
    email: Mapped[str] = mapped_column(String(200), unique=True)
    status: Mapped[str] = mapped_column(String(40), default="active")
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Offer(Base):
    __tablename__ = "offers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(300))
    advertiser_id: Mapped[int] = mapped_column(ForeignKey("advertisers.id"))
    destination_url: Mapped[str] = mapped_column(Text)
    pricing_model: Mapped[str] = mapped_column(String(16), default="cpa")
    revenue: Mapped[float] = mapped_column(Float, default=100.0)
    payout: Mapped[float] = mapped_column(Float, default=80.0)
    currency: Mapped[str] = mapped_column(String(8), default="INR")
    geo: Mapped[str | None] = mapped_column(String(80), nullable=True)
    devices: Mapped[str | None] = mapped_column(String(120), nullable=True)
    os_allow: Mapped[str | None] = mapped_column(String(160), nullable=True)
    sources: Mapped[str | None] = mapped_column(String(240), nullable=True)
    trafficback_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    daily_cap: Mapped[int | None] = mapped_column(Integer, nullable=True)
    daily_click_cap: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(40), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    advertiser: Mapped[Advertiser] = relationship(back_populates="offers")
    clicks: Mapped[list["Click"]] = relationship(back_populates="offer")


class Click(Base):
    __tablename__ = "clicks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    click_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    offer_id: Mapped[int] = mapped_column(ForeignKey("offers.id"))
    affiliate_id: Mapped[int] = mapped_column(ForeignKey("affiliates.id"))
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(Text, nullable=True)
    country: Mapped[str | None] = mapped_column(String(8), nullable=True)
    device: Mapped[str | None] = mapped_column(String(40), nullable=True)
    os: Mapped[str | None] = mapped_column(String(40), nullable=True)
    source: Mapped[str | None] = mapped_column(String(80), nullable=True)
    aff_click_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    aff_sub1: Mapped[str | None] = mapped_column(String(120), nullable=True)
    aff_sub2: Mapped[str | None] = mapped_column(String(120), nullable=True)
    aff_sub3: Mapped[str | None] = mapped_column(String(120), nullable=True)
    aff_sub4: Mapped[str | None] = mapped_column(String(120), nullable=True)
    aff_sub5: Mapped[str | None] = mapped_column(String(120), nullable=True)
    referrer: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    offer: Mapped[Offer] = relationship(back_populates="clicks")
    conversion: Mapped["Conversion | None"] = relationship(back_populates="click", uselist=False)


class Conversion(Base):
    __tablename__ = "conversions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    click_id: Mapped[str] = mapped_column(String(64), ForeignKey("clicks.click_id"), unique=True)
    offer_id: Mapped[int] = mapped_column(ForeignKey("offers.id"))
    affiliate_id: Mapped[int] = mapped_column(ForeignKey("affiliates.id"))
    revenue: Mapped[float] = mapped_column(Float)
    payout: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(40), default="pending")
    payout_status: Mapped[str] = mapped_column(String(40), default="unpaid")
    invoice_status: Mapped[str] = mapped_column(String(40), default="unbilled")
    payout_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    invoice_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    event: Mapped[str | None] = mapped_column(String(80), nullable=True)
    sale: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    adv_sub1: Mapped[str | None] = mapped_column(String(120), nullable=True)
    adv_sub2: Mapped[str | None] = mapped_column(String(120), nullable=True)
    adv_sub3: Mapped[str | None] = mapped_column(String(120), nullable=True)
    adv_sub4: Mapped[str | None] = mapped_column(String(120), nullable=True)
    adv_sub5: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    click: Mapped[Click] = relationship(back_populates="conversion")


class Payout(Base):
    __tablename__ = "payouts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    affiliate_id: Mapped[int] = mapped_column(ForeignKey("affiliates.id"), index=True)
    amount: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(40), default="paid")
    note: Mapped[str | None] = mapped_column(String(240), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Invoice(Base):
    __tablename__ = "invoices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    advertiser_id: Mapped[int] = mapped_column(ForeignKey("advertisers.id"), index=True)
    amount: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(40), default="issued")
    note: Mapped[str | None] = mapped_column(String(240), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class AdvertiserReport(Base):
    __tablename__ = "advertiser_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    advertiser_id: Mapped[int] = mapped_column(ForeignKey("advertisers.id"), index=True)
    filename: Mapped[str] = mapped_column(String(240))
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class AdvertiserReportRow(Base):
    __tablename__ = "advertiser_report_rows"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("advertiser_reports.id"), index=True)
    click_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    transaction_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(40), default="approved")
    reason: Mapped[str | None] = mapped_column(String(240), nullable=True)


class ReconciliationRun(Base):
    __tablename__ = "reconciliation_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    advertiser_id: Mapped[int] = mapped_column(ForeignKey("advertisers.id"), index=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("advertiser_reports.id"), index=True)
    recorded: Mapped[int] = mapped_column(Integer, default=0)
    advertiser_approved: Mapped[int] = mapped_column(Integer, default=0)
    missing_count: Mapped[int] = mapped_column(Integer, default=0)
    rejected_count: Mapped[int] = mapped_column(Integer, default=0)
    mismatch_count: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_count: Mapped[int] = mapped_column(Integer, default=0)
    extra_count: Mapped[int] = mapped_column(Integer, default=0)
    disputed_revenue: Mapped[float] = mapped_column(Float, default=0.0)
    summary: Mapped[str] = mapped_column(Text, default="")
    draft_email: Mapped[str] = mapped_column(Text, default="")
    facts_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class CampaignInsight(Base):
    __tablename__ = "campaign_insights"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    offer_id: Mapped[int] = mapped_column(ForeignKey("offers.id"), index=True)
    severity: Mapped[str] = mapped_column(String(20), default="watch")
    title: Mapped[str] = mapped_column(String(240))
    explanation: Mapped[str] = mapped_column(Text, default="")
    facts_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class FraudAlert(Base):
    __tablename__ = "fraud_alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    affiliate_id: Mapped[int] = mapped_column(ForeignKey("affiliates.id"), index=True)
    offer_id: Mapped[int | None] = mapped_column(ForeignKey("offers.id"), nullable=True)
    score: Mapped[int] = mapped_column(Integer, default=0)
    risk: Mapped[str] = mapped_column(String(20), default="low")
    explanation: Mapped[str] = mapped_column(Text, default="")
    facts_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class AiMessage(Base):
    __tablename__ = "ai_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)
    facts_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class PostbackLog(Base):
    __tablename__ = "postback_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    click_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    offer_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    advertiser_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    method: Mapped[str] = mapped_column(String(16), default="GET")
    channel: Mapped[str] = mapped_column(String(20), default="s2s")
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ok: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str] = mapped_column(String(240), default="")
    payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class AiScanState(Base):
    __tablename__ = "ai_scan_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    last_scan_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)