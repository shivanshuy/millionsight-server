from datetime import timedelta

from sqlalchemy.orm import Session

from app.ai.fraud import scan_fraud
from app.ai.insights import scan_insights
from app.ai.tools import utcnow
from app.models import AiScanState


def ensure_scan(db: Session, force: bool = False) -> None:
    state = db.get(AiScanState, 1)
    if state is None:
        state = AiScanState(id=1, last_scan_at=None)
        db.add(state)
        db.flush()
    stale = state.last_scan_at is None or state.last_scan_at < utcnow() - timedelta(minutes=10)
    if force or stale:
        scan_insights(db)
        scan_fraud(db)
        state.last_scan_at = utcnow()
        db.commit()
