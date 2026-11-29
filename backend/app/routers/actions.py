from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.schemas.action import ActionCreate, ActionProgressCreate, ActionProgressResponse, ActionTrackingResponse, ActionUpdate
from app.security import get_current_user
from app.services import action_service

router = APIRouter(prefix="/api/actions", tags=["actions"])


@router.post("/", response_model=ActionTrackingResponse, status_code=status.HTTP_201_CREATED)
def create_action(
    data: ActionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        item = action_service.create_action(db, data, current_user.business_id)
        return action_service.serialize_action_response(db, item)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/", response_model=list[ActionTrackingResponse])
def view_actions(
    status_filter: str | None = Query(default=None, alias="status"),
    search: str | None = None,
    tracked_only: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    items = action_service.list_actions(db, current_user.business_id, tracked_only=tracked_only)
    if status_filter:
        items = [item for item in items if item.status == status_filter]
    if search:
        needle = search.strip().lower()
        items = [item for item in items if needle in item.title.lower() or needle in (item.description or "").lower()]
    return action_service.serialize_action_tracking_responses(db, items)


@router.get("/search")
def search_actions(
    status_filter: str | None = Query(default=None, alias="status"),
    search: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    items = action_service.list_actions(db, current_user.business_id)
    if status_filter:
        items = [item for item in items if item.status == status_filter]
    if search:
        needle = search.strip().lower()
        items = [item for item in items if needle in item.title.lower() or needle in (item.description or "").lower()]
    total = len(items)
    start = (page - 1) * page_size
    return {
        "items": action_service.serialize_action_tracking_responses(db, items[start:start + page_size]),
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/summary")
def action_summary(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return action_service.action_summary(
        db,
        current_user.business_id,
        optimize_tracking=True,
        include_standalone=True,
    )


@router.get("/deadline-notifications")
def deadline_notifications(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return action_service.deadline_notifications(db, current_user.business_id)


@router.get("/{action_id}", response_model=ActionTrackingResponse)
def view_action(
    action_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = action_service.get_action(db, action_id, current_user.business_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Action not found")
    return action_service.serialize_action_response(db, item)


@router.put("/{action_id}", response_model=ActionTrackingResponse)
def update_action(
    action_id: int,
    data: ActionUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = action_service.get_action(db, action_id, current_user.business_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Action not found")
    try:
        updated = action_service.update_action(db, item, data, current_user.business_id)
        return action_service.serialize_action_response(db, updated)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.put("/{action_id}/complete", response_model=ActionTrackingResponse)
def mark_action_completed(
    action_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = action_service.get_action(db, action_id, current_user.business_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Action not found")
    completed = action_service.complete_action(db, item)
    return action_service.serialize_action_response(db, completed)


@router.post("/{action_id}/progress", response_model=ActionProgressResponse, status_code=status.HTTP_201_CREATED)
def add_action_progress(
    action_id: int,
    data: ActionProgressCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = action_service.get_action(db, action_id, current_user.business_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Action not found")
    return action_service.add_progress(db, item, current_user.id, data)
