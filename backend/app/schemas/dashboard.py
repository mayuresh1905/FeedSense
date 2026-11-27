from pydantic import BaseModel


class DashboardSummary(BaseModel):
    new_feedback_count: int
    high_priority_issues_count: int
    resolved_issues_count: int
