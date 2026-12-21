from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.db import Base, engine
from app.migrate import migrate
from app.models import (  # noqa: F401
    AdvertiserReport,
    AdvertiserReportRow,
    AiMessage,
    AiScanState,
    CampaignInsight,
    FraudAlert,
    Invoice,
    PasswordReset,
    Payout,
    PostbackLog,
    ReconciliationRun,
)
from app.routers import admin, auth, intelligence, publisher, tracking
from app.seed import seed_admin

Base.metadata.create_all(bind=engine)
migrate()
seed_admin()

app = FastAPI(
    title="Millionsight",
    description="Bare-minimum affiliate tracking (offers, links, clicks, postbacks, stats).",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(publisher.router)
app.include_router(tracking.router)
app.include_router(intelligence.router)


@app.get("/")
def root():
    return {
        "product": "Millionsight",
        "tagline": "See every click. Sync every conversion.",
        "docs": "/docs",
        "click": "/c?o={offer_id}&a={affiliate_id}",
        "postback": "/postback?clickid={clickid}",
        "pixel": "/pixel?clickid={clickid}",
        "iframe": "/iframe?clickid={clickid}",
        "demo_landing": "/demo/landing",
    }