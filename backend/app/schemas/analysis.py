from datetime import date

from pydantic import BaseModel


class CountValue(BaseModel):
    label: str
    count: int


class TrendPoint(BaseModel):
    date: date
    positive: int
    neutral: int
    negative: int


class AnalysisDashboard(BaseModel):
    start_date: date
    end_date: date
    total_feedback: int
    business_total_feedback: int
    negative_feedback: int
    high_priority_issues: int
    low_priority_issues: int
    open_actions: int
    by_sentiment: list[CountValue]
    by_category: list[CountValue]
    sentiment_trend: list[TrendPoint]
    top_recurring_issues: list[dict]
    top_priority_issues: list[dict]
    key_insights: list[str]
