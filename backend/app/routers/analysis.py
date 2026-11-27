from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.schemas.analysis import AnalysisDashboard
from app.security import get_current_user
from app.services import analytics_service

router = APIRouter(prefix="/api/analysis", tags=["analysis"])


@router.get("/dashboard", response_model=AnalysisDashboard)
def get_analysis_dashboard(
    start_date: date | None = None,
    end_date: date | None = None,
    all_records: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return analytics_service.analysis_dashboard(
            db, current_user.business_id, start_date, end_date, all_records,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/similar-groups")
def get_similar_groups(
    search: str | None = None,
    category: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    items, total = analytics_service.list_similar_groups(
        db, current_user.business_id, search, category, page, page_size,
    )
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.get("/priority")
def get_priority_dashboard(
    start_date: date | None = None,
    end_date: date | None = None,
    all_records: bool = False,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return analytics_service.priority_dashboard(
            db, current_user.business_id, start_date, end_date, page, page_size, all_records,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
