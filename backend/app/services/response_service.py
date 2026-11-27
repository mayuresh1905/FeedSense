from sqlalchemy.orm import Session

from app.models import Feedback, ResponseDraft


def get_context(db: Session, item: Feedback) -> dict:
    group_count = 0
    if item.similar_group_id is not None:
        group_count = item.similar_group.occurrence_count if item.similar_group is not None else 0
    return {
        "feedback_id": item.id,
        "customer_name": item.customer_name,
        "submitted_at": item.submitted_at,
        "customer_email": item.customer_email,
        "sentiment": item.sentiment,
        "category": item.category,
        "product_service": item.product_service,
        "priority_score": item.priority_score,
        "similar_complaint_count": group_count,
        "message": item.message,
    }


def _feedback_excerpt(message: str, limit: int = 180) -> str:
    excerpt = " ".join((message or "").split())
    if len(excerpt) > limit:
        excerpt = excerpt[:limit].rsplit(" ", 1)[0].rstrip(".,;:") + "…"
    return excerpt


def suggest_response(item: Feedback, tone: str, variation: int = 0) -> str:
    """Create a locally generated reply grounded in the selected feedback."""
    name = item.customer_name.strip() or "there"
    excerpt = _feedback_excerpt(item.message)
    product = item.product_service.strip() if item.product_service else None
    area = f" for {product}" if product else ""
    category = item.category.lower() if item.category else "customer feedback"

    openings = {
        "empathetic": [
            f"Hi {name}, I’m sorry this experience has been frustrating{area}.",
            f"Hello {name}, I understand why this experience{area} would be disappointing.",
            f"Hi {name}, thank you for telling us how this affected you{area}.",
        ],
        "professional": [
            f"Hello {name}, thank you for sharing your feedback{area}.",
            f"Hello {name}, we appreciate you bringing this matter{area} to our attention.",
            f"Dear {name}, thank you for taking the time to describe your experience{area}.",
        ],
        "friendly": [
            f"Hi {name}, thanks for letting us know{area}.",
            f"Hey {name}, we appreciate you sharing this with us{area}.",
            f"Hi {name}, thanks for taking a moment to tell us about this{area}.",
        ],
        "simple": [
            f"Hi {name}, thank you for your feedback{area}.",
            f"Hello {name}, thanks for explaining what happened{area}.",
            f"Hi {name}, we received your feedback{area}.",
        ],
    }
    tone_key = tone if tone in openings else "professional"
    opening = openings[tone_key][variation % len(openings[tone_key])]

    if item.sentiment == "Negative":
        acknowledgement = "I’m sorry the experience did not meet your expectations."
    elif item.sentiment == "Positive":
        acknowledgement = "We’re glad to hear this worked well for you."
    else:
        acknowledgement = "Thank you for describing your experience."

    detail = f'You mentioned: “{excerpt}”.' if excerpt else "We appreciate the details you shared."
    next_steps = [
        f"We’ll review this {category} feedback and use it to guide our next steps.",
        f"Your comments have been noted for review by our team handling {category} feedback.",
        f"We’ll take your comments into account as we review improvements{area}.",
    ]
    closings = {
        "empathetic": ["Thank you for giving us the opportunity to improve.", "We appreciate your patience while we review it.", "Please know that we value you taking the time to share this."],
        "professional": ["Thank you for helping us improve.", "We appreciate your time and input.", "Your feedback is valuable to our team."],
        "friendly": ["Thanks again for helping us make things better.", "We’re grateful you shared this with us.", "We appreciate you being part of our community."],
        "simple": ["Thanks for letting us know.", "We appreciate your feedback.", "Thank you for helping us improve."],
    }
    return "\n\n".join((opening, f"{acknowledgement} {detail}", next_steps[variation % len(next_steps)], closings[tone_key][variation % len(closings[tone_key])]))


def create_draft(db: Session, business_id: int, user_id: int, item: Feedback, tone: str) -> ResponseDraft:
    variation = db.query(ResponseDraft.id).filter(
        ResponseDraft.business_id == business_id,
        ResponseDraft.feedback_id == item.id,
    ).count()
    draft = ResponseDraft(
        business_id=business_id,
        feedback_id=item.id,
        created_by=user_id,
        tone=tone,
        content=suggest_response(item, tone, variation),
    )
    db.add(draft)
    db.commit()
    db.refresh(draft)
    return draft


def get_draft(db: Session, business_id: int, draft_id: int) -> ResponseDraft | None:
    return db.query(ResponseDraft).filter(
        ResponseDraft.id == draft_id,
        ResponseDraft.business_id == business_id,
    ).first()


def list_drafts(db: Session, business_id: int, feedback_id: int) -> list[ResponseDraft]:
    return db.query(ResponseDraft).filter(
        ResponseDraft.business_id == business_id,
        ResponseDraft.feedback_id == feedback_id,
    ).order_by(ResponseDraft.created_at.desc()).all()
