from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ResponseContext(BaseModel):
    feedback_id: int
    customer_name: str
    submitted_at: datetime | None
    customer_email: str | None
    sentiment: str | None
    category: str | None
    product_service: str | None
    priority_score: float | None
    similar_complaint_count: int
    message: str


class ResponseGenerateRequest(BaseModel):
    tone: str = Field(default="professional", pattern="^(empathetic|professional|friendly|simple)$")


class ResponseDraftUpdate(BaseModel):
    content: str = Field(min_length=1)
    tone: str = Field(default="professional", pattern="^(empathetic|professional|friendly|simple)$")


class ResponseDraftResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    feedback_id: int
    tone: str
    content: str
    status: str
    created_at: datetime
    updated_at: datetime
