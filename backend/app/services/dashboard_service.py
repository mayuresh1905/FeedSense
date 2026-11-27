from sqlalchemy.orm import Session

from app.models import Feedback
from app.schemas.dashboard import DashboardSummary
from app.services import action_service
from app.services.analytics_service import priority_dashboard


def get_dashboard_summary(db: Session, business_id: int) -> DashboardSummary:
    total_feedback_count = db.query(Feedback).filter(Feedback.business_id == business_id).count()
    high_priority_issues_count = priority_dashboard(
        db, business_id, None, None, all_records=True,
    )["high_priority_count"]
    tracked_action_counts = action_service.action_summary(db, business_id)
    resolved_issues_count = tracked_action_counts["resolved"]
    return DashboardSummary(
        new_feedback_count=total_feedback_count,
        high_priority_issues_count=high_priority_issues_count,
        resolved_issues_count=resolved_issues_count,
    )
