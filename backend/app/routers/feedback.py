from datetime import date
import csv
import logging
from io import StringIO

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.orm import Session

from app.database import SessionLocal, get_db
from app.models import Feedback, User
from app.schemas.feedback import (
    FeedbackBulkDeleteRequest,
    FeedbackCreate,
    FeedbackResponse,
    FeedbackSearchResponse,
    FeedbackUpdate,
)
from app.security import get_current_user
from app.services import feedback_service, response_service
from app.services.feedback_update_events import feedback_update_stream, publish_feedback_update

router = APIRouter(prefix="/api/feedback", tags=["feedback"])
logger = logging.getLogger(__name__)


@router.post("/", response_model=FeedbackResponse, status_code=status.HTTP_201_CREATED)
def add_feedback(
    data: FeedbackCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        item = feedback_service.create_feedback(db, data, current_user.business_id)
    except ValueError as exc:
        if str(exc) == "Business not found":
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        logger.exception("Feedback processing failed for business %s", current_user.business_id)
        raise HTTPException(
            status_code=500,
            detail="Feedback processing failed; no processed feedback was saved.",
        ) from exc
    except Exception as exc:
        logger.exception("Feedback processing failed for business %s", current_user.business_id)
        raise HTTPException(
            status_code=500,
            detail="Feedback processing failed; no processed feedback was saved.",
        ) from exc

    publish_feedback_update(current_user.business_id, "action_available", item.id)
    publish_feedback_update(current_user.business_id, "analysis_completed", item.id)
    return item


@router.get("/events")
def feedback_update_events(request: Request):
    authorization = request.headers.get("Authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    db = SessionLocal()
    try:
        business_id = get_current_user(token, db).business_id
    finally:
        db.close()

    return StreamingResponse(
        feedback_update_stream(request, business_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/", response_model=list[FeedbackResponse])
def view_feedback(
    search: str | None = None,
    customer_email: str | None = None,
    product_service: str | None = None,
    category: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    start_date: date | None = None,
    end_date: date | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    items, _ = feedback_service.list_feedback(
        db, current_user.business_id, search, customer_email, product_service, category,
        status_filter, start_date, end_date, 1, None,
    )
    return items


@router.get("/search", response_model=FeedbackSearchResponse)
def search_feedback(
    search: str | None = None,
    customer_email: str | None = None,
    product_service: str | None = None,
    category: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    start_date: date | None = None,
    end_date: date | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    items, total = feedback_service.list_feedback(
        db, current_user.business_id, search, customer_email, product_service, category,
        status_filter, start_date, end_date, page, page_size,
        newest_created_first=True,
    )
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.get("/customer-emails", response_model=list[str])
def customer_emails(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return feedback_service.list_customer_emails(db, current_user.business_id)


@router.get("/response-statuses")
def response_statuses(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return response_service.list_feedback_response_statuses(db, current_user.business_id)


@router.get("/export")
def export_feedback(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    items, _ = feedback_service.list_feedback(
        db, current_user.business_id, page=1, page_size=None,
    )
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([
        "Customer Name", "Customer Email", "Feedback", "Product/Service",
        "Date", "Sentiment", "Category", "Priority",
    ])
    for item in items:
        writer.writerow([
            item.customer_name,
            item.customer_email or "",
            item.message,
            item.product_service or "",
            item.submitted_at.isoformat() if item.submitted_at else "",
            item.sentiment or "",
            item.category or "",
            item.priority_score if item.priority_score is not None else "",
        ])
    return Response(
        content=output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="feedsense-feedback.csv"'},
    )


@router.post("/bulk-delete")
def delete_feedback_batch(
    data: FeedbackBulkDeleteRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    feedback_ids = list(dict.fromkeys(data.feedback_ids))
    items = db.query(Feedback).filter(
        Feedback.business_id == current_user.business_id,
        Feedback.id.in_(feedback_ids),
    ).all()
    if len(items) != len(feedback_ids):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feedback not found")
    feedback_service.delete_feedbacks(db, items)
    return {"deleted_count": len(feedback_ids), "deleted_ids": feedback_ids}


@router.get("/{feedback_id}", response_model=FeedbackResponse)
def view_feedback_item(
    feedback_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = feedback_service.get_feedback(db, feedback_id, current_user.business_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feedback not found")
    return item


@router.put("/{feedback_id}", response_model=FeedbackResponse)
def update_feedback(
    feedback_id: int,
    data: FeedbackUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = feedback_service.get_feedback(db, feedback_id, current_user.business_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feedback not found")
    return feedback_service.update_feedback(db, item, data)


@router.delete("/{feedback_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_feedback(
    feedback_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = feedback_service.get_feedback(db, feedback_id, current_user.business_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feedback not found")
    feedback_service.delete_feedback(db, item)
    return None
