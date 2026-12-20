from __future__ import annotations

import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.copilot import answer
from app.ai.llm import llm_enabled
from app.ai.reconcile import SAMPLE_CSV, run_reconciliation
from app.ai.scan import ensure_scan
from app.ai.tools import utcnow
from app.auth import require_admin
from app.config import settings
from app.db import get_db
from app.models import (
    Advertiser,
    AiMessage,
    AiScanState,
    CampaignInsight,
    FraudAlert,
    ReconciliationRun,
    User,
)
from app.schemas import (
    AiStatusOut,
    CopilotHistoryOut,
    CopilotIn,
    CopilotOut,
    FraudAlertOut,
    InsightOut,
    ReconciliationOut,
    ScanOut,
)

router = APIRouter(prefix="/api/ai", tags=["intelligence"])


def _facts(raw: str) -> dict:
    try:
        parsed = json.loads(raw or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def insight_out(row: CampaignInsight) -> InsightOut:
    return InsightOut(
        id=row.id,
        offer_id=row.offer_id,
        severity=row.severity,
        title=row.title,
        explanation=row.explanation,
        facts=_facts(row.facts_json),
        created_at=row.created_at,
    )


def fraud_out(row: FraudAlert) -> FraudAlertOut:
    return FraudAlertOut(
        id=row.id,
        affiliate_id=row.affiliate_id,
        offer_id=row.offer_id,
        score=row.score,
        risk=row.risk,
        explanation=row.explanation,
        facts=_facts(row.facts_json),
        created_at=row.created_at,
    )


def reconcile_out(row: ReconciliationRun) -> ReconciliationOut:
    return ReconciliationOut(
        id=row.id,
        advertiser_id=row.advertiser_id,
        report_id=row.report_id,
        recorded=row.recorded,
        advertiser_approved=row.advertiser_approved,
        missing_count=row.missing_count,
        rejected_count=row.rejected_count,
        mismatch_count=row.mismatch_count,
        duplicate_count=row.duplicate_count,
        extra_count=row.extra_count,
        disputed_revenue=row.disputed_revenue,
        summary=row.summary,
        draft_email=row.draft_email,
        facts=_facts(row.facts_json),
        created_at=row.created_at,
    )


@router.get("/status", response_model=AiStatusOut)
def ai_status(_: User = Depends(require_admin)):
    configured = llm_enabled()
    return AiStatusOut(
        llm_configured=configured,
        model=settings.llm_model,
        narrator="hosted-llm" if configured else "deterministic-fallback",
    )


@router.post("/scan", response_model=ScanOut)
def run_scan(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    ensure_scan(db, force=True)
    state = db.get(AiScanState, 1)
    insights = db.scalars(select(CampaignInsight)).all()
    alerts = db.scalars(select(FraudAlert)).all()
    return ScanOut(
        insights=len(insights),
        fraud_alerts=len(alerts),
        scanned_at=state.last_scan_at if state else utcnow(),
    )


@router.get("/insights", response_model=list[InsightOut])
def list_insights(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    ensure_scan(db)
    rows = db.scalars(select(CampaignInsight).order_by(CampaignInsight.id.desc())).all()
    return [insight_out(row) for row in rows]


@router.get("/fraud", response_model=list[FraudAlertOut])
def list_fraud(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    ensure_scan(db)
    rows = db.scalars(select(FraudAlert).order_by(FraudAlert.score.desc(), FraudAlert.id.desc())).all()
    return [fraud_out(row) for row in rows]


@router.post("/copilot", response_model=CopilotOut)
def copilot(body: CopilotIn, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    question = body.question.strip()
    if not question:
        raise HTTPException(400, "Question is required")
    if len(question) > 1000:
        raise HTTPException(400, "Question is too long")
    ensure_scan(db)
    text, facts = answer(db, question)
    db.add(AiMessage(user_id=user.id, question=question, answer=text, facts_json=json.dumps(facts, default=str)))
    db.commit()
    return CopilotOut(answer=text, facts=facts, tools=list(facts))


@router.get("/copilot/history", response_model=list[CopilotHistoryOut])
def copilot_history(user: User = Depends(require_admin), db: Session = Depends(get_db)):
    return db.scalars(
        select(AiMessage).where(AiMessage.user_id == user.id).order_by(AiMessage.id.desc()).limit(20)
    ).all()


@router.get("/reconcile/sample.csv")
def sample_csv(_: User = Depends(require_admin)):
    return PlainTextResponse(SAMPLE_CSV, media_type="text/csv")


@router.post("/reconcile/upload", response_model=ReconciliationOut)
async def upload_report(
    advertiser_id: int = Form(...),
    file: UploadFile = File(...),
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if db.get(Advertiser, advertiser_id) is None:
        raise HTTPException(404, "Advertiser not found")
    content = await file.read()
    try:
        run = run_reconciliation(db, advertiser_id, file.filename or "report.csv", content)
        db.commit()
        db.refresh(run)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(400, str(exc)) from exc
    return reconcile_out(run)


@router.get("/reconcile", response_model=list[ReconciliationOut])
def list_reconcile(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(ReconciliationRun).order_by(ReconciliationRun.id.desc()).limit(20)).all()
    return [reconcile_out(row) for row in rows]


@router.get("/reconcile/{run_id}", response_model=ReconciliationOut)
def get_reconcile(run_id: int, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    row = db.get(ReconciliationRun, run_id)
    if row is None:
        raise HTTPException(404, "Reconciliation run not found")
    return reconcile_out(row)
