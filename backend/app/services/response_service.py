import re

from sqlalchemy import and_, case, func
from sqlalchemy.orm import Session

from ai.sentiment import is_feature_request
from app.models import Feedback, ResponseDraft


def get_context(db: Session, item: Feedback) -> dict:
    return {
        "feedback_id": item.id,
        "customer_name": item.customer_name,
        "submitted_at": item.submitted_at,
        "customer_email": item.customer_email,
        "sentiment": item.sentiment,
        "category": item.category,
        "product_service": item.product_service,
        "priority_score": item.priority_score,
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
    tone_key = tone if tone in {"empathetic", "professional", "friendly", "simple"} else "professional"

    # Priority Score classifies a stored sentiment as Negative/High,
    # Neutral/Medium, or Positive/Low. Use this selected record's stored
    # sentiment (and therefore its existing priority class), never another row.
    priority = {"Negative": "High", "Neutral": "Medium", "Positive": "Low"}.get(item.sentiment)
    if item.sentiment == "Negative" and priority == "High":
        openings = {
            "empathetic": [f"Hi {name}, I’m sorry to hear about this experience{area}.", f"Hello {name}, I’m sorry you encountered this issue{area}.", f"Hi {name}, I’m sorry this happened{area}."],
            "professional": [f"Hello {name}, we’re sorry to hear about your experience{area}.", f"Dear {name}, please accept our apologies for this experience{area}.", f"Hello {name}, we apologize for the concern you’ve described{area}."],
            "friendly": [f"Hi {name}, we’re sorry this happened{area}.", f"Hello {name}, sorry to hear you ran into this problem{area}.", f"Hi {name}, we’re sorry you had this experience{area}."],
            "simple": [f"Hi {name}, we’re sorry about this experience{area}.", f"Hello {name}, we apologize for the problem{area}.", f"Hi {name}, sorry you experienced this{area}."],
        }
        acknowledgement = "We understand that this concern needs attention."
        next_steps = [
            f"We’ll review your concern about {category} and determine appropriate next steps.",
            f"We’ll look into the issue you described and consider how best to address it.",
            f"Your concern has been noted so it can be reviewed by the appropriate team.",
        ]
    elif item.sentiment == "Positive" and priority == "Low":
        openings = {
            "empathetic": [f"Hi {name}, thank you for sharing your positive experience{area}.", f"Hello {name}, thank you for your kind feedback{area}.", f"Hi {name}, we’re grateful you took the time to share this{area}."],
            "professional": [f"Hello {name}, thank you for your positive feedback{area}.", f"Dear {name}, we appreciate your kind comments{area}.", f"Hello {name}, thank you for sharing what you appreciated{area}."],
            "friendly": [f"Hi {name}, thanks so much for the kind words{area}.", f"Hey {name}, thanks for sharing your great experience{area}.", f"Hi {name}, we really appreciate your support{area}."],
            "simple": [f"Hi {name}, thank you for the positive feedback{area}.", f"Hello {name}, thanks for your kind words{area}.", f"Hi {name}, we appreciate you sharing this{area}."],
        }
        acknowledgement = "We appreciate your support and are glad you shared this with us."
        next_steps = [
            "We hope you’ll continue enjoying the service.",
            "Thank you for continuing to choose our service.",
            "We look forward to serving you again.",
        ]
    else:
        openings = {
            "empathetic": [f"Hi {name}, thank you for sharing your feedback{area}.", f"Hello {name}, we appreciate you describing your experience{area}.", f"Hi {name}, thanks for taking the time to tell us this{area}."],
            "professional": [f"Hello {name}, thank you for sharing your feedback{area}.", f"Dear {name}, we appreciate you taking the time to provide this feedback{area}.", f"Hello {name}, thank you for bringing your comments{area} to our attention."],
            "friendly": [f"Hi {name}, thanks for letting us know{area}.", f"Hey {name}, we appreciate you sharing this with us{area}.", f"Hi {name}, thanks for taking a moment to share your thoughts{area}."],
            "simple": [f"Hi {name}, thank you for your feedback{area}.", f"Hello {name}, thanks for sharing your thoughts{area}.", f"Hi {name}, we appreciate you letting us know{area}."],
        }
        request_clauses = re.split(
            r"[.!?;,]+|\b(?:and|but|although|though|however|yet)\b",
            item.message or "",
            flags=re.IGNORECASE,
        )
        if any(is_feature_request(clause) for clause in request_clauses):
            acknowledgement = "We appreciate your suggestion and have noted your request for consideration."
            next_steps = [
                "Your input helps us understand what would be useful to customers.",
                "We’ll take your suggestion into account as we consider future improvements.",
                "Thank you for letting us know what you’d find helpful.",
            ]
        else:
            acknowledgement = "Thank you for sharing this observation; we appreciate the balanced feedback."
            next_steps = [
                "We’ll take your comments into account.",
                "Your feedback has been noted for our team.",
                "We appreciate you taking the time to share your perspective.",
            ]

    opening = openings[tone_key][variation % len(openings[tone_key])]
    detail = f'You mentioned: “{excerpt}”.' if excerpt else "We appreciate the details you shared."
    closings = {
        "empathetic": ["Thank you for giving us the opportunity to improve.", "We appreciate your patience while we review it.", "Please know that we value you taking the time to share this."],
        "professional": ["Thank you for helping us improve.", "We appreciate your time and input.", "Your feedback is valuable to our team."],
        "friendly": ["Thanks again for helping us make things better.", "We’re grateful you shared this with us.", "We appreciate you being part of our community."],
        "simple": ["Thanks for letting us know.", "We appreciate your feedback.", "Thank you for helping us improve."],
    }
    closing = closings[tone_key][variation % len(closings[tone_key])]
    if item.sentiment == "Positive" and priority == "Low":
        closing = "We’re grateful for your support."
    elif item.sentiment != "Negative" or priority != "High":
        closing = "Thank you for sharing your feedback."
    return "\n\n".join((opening, f"{acknowledgement} {detail}", next_steps[variation % len(next_steps)], closing))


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


def list_drafts_for_feedback(
    db: Session,
    business_id: int,
    feedback_id: int,
) -> list[ResponseDraft] | None:
    """Load a feedback's drafts while preserving the endpoint's 404 distinction."""
    rows = db.query(Feedback.id, ResponseDraft).outerjoin(
        ResponseDraft,
        (ResponseDraft.business_id == Feedback.business_id)
        & (ResponseDraft.feedback_id == Feedback.id),
    ).filter(
        Feedback.id == feedback_id,
        Feedback.business_id == business_id,
    ).order_by(ResponseDraft.created_at.desc()).all()
    if not rows:
        return None
    return [draft for _, draft in rows if draft is not None]


def list_feedback_response_statuses(db: Session, business_id: int) -> list[dict[str, int | str]]:
    sent = func.max(case((ResponseDraft.status == "sent", 1), else_=0))
    rows = db.query(Feedback.id, sent).outerjoin(
        ResponseDraft,
        and_(
            ResponseDraft.business_id == Feedback.business_id,
            ResponseDraft.feedback_id == Feedback.id,
        ),
    ).filter(
        Feedback.business_id == business_id,
    ).group_by(Feedback.id).all()
    return [
        {"feedback_id": feedback_id, "status": "Responded" if has_sent else "Pending"}
        for feedback_id, has_sent in rows
    ]
