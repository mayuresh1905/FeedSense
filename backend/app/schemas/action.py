from datetime import date, datetime, time as time_type
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ActionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    description: str | None = None
    feedback_id: int | None = None
    assigned_to: int | None = None
    assignee_text: str | None = Field(default=None, max_length=200)
    priority_override: Literal["High", "Medium", "Low"] | None = None
    deadline: datetime | None = None
    expected_resolution_date: date | None = None
    scheduled_time: time_type | None = None
    is_calendar_event: bool = False


class ActionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    feedback_id: int | None = None
    assigned_to: int | None = None
    assignee_text: str | None = Field(default=None, max_length=200)
    status: str | None = Field(default=None, max_length=30)
    priority_override: Literal["High", "Medium", "Low"] | None = None
    deadline: datetime | None = None
    expected_resolution_date: date | None = None
    scheduled_time: time_type | None = None


class ActionProgressResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    action_id: int
    user_id: int | None
    note: str
    status: str | None
    expected_resolution_date: date | None
    created_at: datetime


class ActionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    feedback_id: int | None
    similar_group_id: int | None
    title: str
    description: str | None
    assigned_to: int | None
    status: str
    deadline: datetime | None
    expected_resolution_date: date | None
    scheduled_time: time_type | None
    is_calendar_event: bool
    category: str | None = None
    priority_score: float | None = None
    priority_label: str | None = None
    similar_feedback_count: int = 0
    assignee_name: str | None = None
    progress_updates: list[ActionProgressResponse] = Field(default_factory=list)
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ActionTrackingResponse(BaseModel):
    """Response shape for individual-feedback Actions; excludes group fields."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    feedback_id: int
    title: str
    description: str | None
    assigned_to: int | None
    status: str
    deadline: datetime | None
    expected_resolution_date: date | None
    scheduled_time: time_type | None
    is_calendar_event: bool
    category: str | None = None
    priority_score: float | None = None
    priority_label: str | None = None
    feedback_count: int = 1
    assignee_name: str | None = None
    progress_updates: list[ActionProgressResponse] = Field(default_factory=list)
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ActionProgressCreate(BaseModel):
    note: str = Field(min_length=1)
    status: str | None = Field(default=None, max_length=30)
    expected_resolution_date: date | None = None


class CalendarEventCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    date: date
    time: time_type | None = None
    description: str | None = None
