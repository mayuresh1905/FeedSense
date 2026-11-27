from datetime import datetime

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator


_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _validate_customer_email(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if len(value) > 150 or not _EMAIL_PATTERN.fullmatch(value):
        raise ValueError("Enter a valid customer email address")
    return value


class FeedbackCreate(BaseModel):
    customer_name: str = Field(min_length=1, max_length=100)
    customer_email: str | None = Field(default=None, max_length=150)
    product_service: str | None = Field(default=None, max_length=150)
    message: str = Field(min_length=1)
    submitted_at: datetime | None = None
    business_id: int | None = None

    @field_validator("customer_email")
    @classmethod
    def validate_email(cls, value: str | None) -> str | None:
        return _validate_customer_email(value)


class FeedbackUpdate(BaseModel):
    customer_name: str | None = Field(default=None, min_length=1, max_length=100)
    customer_email: str | None = Field(default=None, max_length=150)
    product_service: str | None = Field(default=None, max_length=150)
    message: str | None = Field(default=None, min_length=1)
    submitted_at: datetime | None = None
    status: str | None = Field(default=None, max_length=30)
    priority_score: float | None = None

    @field_validator("customer_email")
    @classmethod
    def validate_email(cls, value: str | None) -> str | None:
        return _validate_customer_email(value)


class FeedbackResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    customer_name: str
    customer_email: str | None
    product_service: str | None
    message: str
    submitted_at: datetime | None
    sentiment: str | None
    sentiment_score: float | None
    severity_score: float | None = None
    category: str | None
    similar_group_id: int | None
    priority_score: float | None
    status: str
    created_at: datetime
    updated_at: datetime


class FeedbackImportRow(BaseModel):
    customer_name: str = Field(min_length=1, max_length=100)
    message: str = Field(min_length=1)
    customer_email: str | None = Field(default=None, max_length=150)
    product_service: str | None = Field(default=None, max_length=150)
    submitted_at: datetime | None = None

    @field_validator("customer_email")
    @classmethod
    def validate_email(cls, value: str | None) -> str | None:
        return _validate_customer_email(value)


class FeedbackSearchResponse(BaseModel):
    items: list[FeedbackResponse]
    total: int
    page: int
    page_size: int


class FeedbackBulkDeleteRequest(BaseModel):
    feedback_ids: list[int] = Field(min_length=1)
