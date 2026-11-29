from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class BusinessProfileUpdate(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=150)
    business_type: str | None = Field(default=None, max_length=100)
    email: str = Field(
        min_length=3,
        max_length=150,
        pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$",
    )

    @field_validator("email", mode="before")
    @classmethod
    def trim_email(cls, value):
        return value.strip() if isinstance(value, str) else value


class SettingsUpdate(BaseModel):
    feedback_sources: list[str] | None = None
    feedback_categories: list[str] | None = None
    priority_negative_sentiment: bool | None = None
    priority_recency: bool | None = None
    priority_customer_impact: bool | None = None
    notify_high_priority: bool | None = None
    notify_recurring_issue: bool | None = None
    notify_action_deadline: bool | None = None


class SettingsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    username: str
    business_name: str
    business_type: str | None
    business_email: str | None
    feedback_sources: list[str]
    feedback_categories: list[str]
    priority_negative_sentiment: bool
    priority_recency: bool
    priority_customer_impact: bool
    notify_high_priority: bool
    notify_recurring_issue: bool
    notify_action_deadline: bool
    updated_at: datetime | None = None
