from sqlalchemy.orm import Session

from app.models import Feedback
from app.schemas.dashboard import DashboardSummary
from app.services import action_service
from app.services.analytics_service import priority_classification_for_feedback


def get_dashboard_summary(db: Session, business_id: int) -> DashboardSummary:
    feedback_rows = db.query(
        Feedback.message,
        Feedback.priority_score,
    ).filter(
        Feedback.business_id == business_id,
    ).all()
    total_feedback_count = len(feedback_rows)
    high_priority_issues_count = sum(
        priority_classification_for_feedback(message or "")["sentiment"] == "Negative"
        for message, priority_score in feedback_rows
        if priority_score is not None
    )
    tracked_action_counts = action_service.action_summary(db, business_id, optimize_tracking=True)
    resolved_issues_count = tracked_action_counts["resolved"]
    return DashboardSummary(
        new_feedback_count=total_feedback_count,
        high_priority_issues_count=high_priority_issues_count,
        resolved_issues_count=resolved_issues_count,
    )
