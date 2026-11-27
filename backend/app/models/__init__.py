from sqlalchemy import BigInteger, Boolean, CHAR, CheckConstraint, Column, Date, DateTime, Float, ForeignKey, ForeignKeyConstraint, Index, Integer, JSON, String, Text, Time, UniqueConstraint
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database import Base


class Business(Base):
    __tablename__ = "businesses"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)
    business_type = Column(String(100), nullable=True)
    email = Column(String(150), nullable=True)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), nullable=False)
    users = relationship("User", back_populates="business")


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    business_id = Column(Integer, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    username = Column(String(100), nullable=False)
    email = Column(String(150), unique=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(50), default="staff", nullable=False)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), nullable=False)
    business = relationship("Business", back_populates="users")

    @property
    def business_name(self):
        return self.business.name if self.business else None


class SimilarGroup(Base):
    __tablename__ = "similar_groups"
    __table_args__ = (UniqueConstraint("id", "business_id", name="uq_similar_groups_id_business_id"),)

    id = Column(Integer, primary_key=True, index=True)
    business_id = Column(Integer, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(200), nullable=False)
    representative_text = Column(Text, nullable=False)
    category = Column(String(50), nullable=True)
    occurrence_count = Column(Integer, default=1, nullable=False)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), nullable=False)
    feedback_items = relationship("Feedback", back_populates="similar_group", foreign_keys="Feedback.similar_group_id")


class Feedback(Base):
    __tablename__ = "feedback"
    __table_args__ = (UniqueConstraint("id", "business_id", name="uq_feedback_id_business_id"),)

    id = Column(Integer, primary_key=True, index=True)
    business_id = Column(Integer, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    customer_name = Column(String(100), nullable=False)
    customer_email = Column(String(150), nullable=True)
    product_service = Column(String(150), nullable=True)
    message = Column(Text, nullable=False)
    submitted_at = Column(DateTime, server_default=func.now(), nullable=False, index=True)
    sentiment = Column(String(20), nullable=True)
    sentiment_score = Column(Float, nullable=True)
    severity_score = Column(Float, nullable=True)
    category = Column(String(50), nullable=True)
    similar_group_id = Column(Integer, ForeignKey("similar_groups.id", ondelete="SET NULL"), nullable=True, index=True)
    matching_decision = Column(String(20), nullable=True)
    priority_score = Column(Float, nullable=True)
    status = Column(String(30), default="new", nullable=False, index=True)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), nullable=False)
    similar_group = relationship("SimilarGroup", back_populates="feedback_items")


class FeedbackProblemAnalysis(Base):
    __tablename__ = "feedback_problem_analyses"
    __table_args__ = (
        ForeignKeyConstraint(
            ["feedback_id", "business_id"], ["feedback.id", "feedback.business_id"],
            name="fk_fpa_feedback_business", ondelete="CASCADE",
        ),
    )

    feedback_id = Column(Integer, primary_key=True)
    business_id = Column(Integer, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    model_tag = Column(String(100), nullable=False)
    prompt_version = Column(String(50), nullable=False)
    analysis_status = Column(String(30), nullable=False)
    problems_json = Column(JSON, nullable=False)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), nullable=False)


class FeedbackGroupMembership(Base):
    __tablename__ = "feedback_group_memberships"
    __table_args__ = (
        UniqueConstraint("feedback_id", "similar_group_id", name="uq_fgm_feedback_group"),
        ForeignKeyConstraint(
            ["feedback_id", "business_id"], ["feedback.id", "feedback.business_id"],
            name="fk_fgm_feedback_business", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["similar_group_id", "business_id"], ["similar_groups.id", "similar_groups.business_id"],
            name="fk_fgm_group_business", ondelete="CASCADE",
        ),
        Index("idx_fgm_feedback_business", "feedback_id", "business_id"),
        Index("idx_fgm_group_business", "similar_group_id", "business_id"),
    )

    membership_id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    feedback_id = Column(Integer, nullable=False)
    similar_group_id = Column(Integer, nullable=False)
    business_id = Column(Integer, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    problem_index = Column(Integer, nullable=False)
    problem_indexes_json = Column(JSON, nullable=False)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)


class Action(Base):
    __tablename__ = "actions"
    __table_args__ = (
        CheckConstraint(
            "priority_override IS NULL OR priority_override IN ('High', 'Medium', 'Low')",
            name="ck_actions_priority_override",
        ),
        CheckConstraint(
            "similar_feedback_count_override IS NULL OR similar_feedback_count_override >= 0",
            name="ck_actions_similar_feedback_count_override_nonnegative",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    business_id = Column(Integer, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    feedback_id = Column(Integer, ForeignKey("feedback.id", ondelete="SET NULL"), nullable=True, index=True)
    similar_group_id = Column(Integer, ForeignKey("similar_groups.id", ondelete="SET NULL"), nullable=True, index=True)
    priority_override = Column(String(10), nullable=True)
    similar_feedback_count_override = Column(Integer, nullable=True)
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    assigned_to = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    assignee_text = Column(String(200), nullable=True)
    status = Column(String(30), default="open", nullable=False, index=True)
    deadline = Column(DateTime, nullable=True, index=True)
    expected_resolution_date = Column(Date, nullable=True)
    scheduled_time = Column(Time, nullable=True)
    is_calendar_event = Column(Boolean, default=False, nullable=False)
    completed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), nullable=False)
    feedback = relationship("Feedback")
    similar_group = relationship("SimilarGroup")
    assignee = relationship("User")
    progress_updates = relationship("ActionProgress", cascade="all, delete-orphan", order_by="ActionProgress.created_at")

    @property
    def category(self):
        if self.feedback is not None:
            return self.feedback.category
        return self.similar_group.category if self.similar_group is not None else None

    @property
    def assignee_name(self):
        return self.assignee_text if self.assignee_text is not None else (self.assignee.username if self.assignee is not None else None)

    @property
    def priority_score(self):
        if self.feedback is not None:
            return self.feedback.priority_score
        if self.similar_group is not None:
            scores = [item.priority_score for item in self.similar_group.feedback_items if item.priority_score is not None]
            return max(scores) if scores else None
        return None

    @property
    def priority_label(self):
        if self.priority_override is not None:
            return self.priority_override
        score = self.priority_score
        if score is None:
            return None
        return "High" if score >= 7 else "Medium" if score >= 4 else "Low"

    @property
    def similar_feedback_count(self):
        if self.similar_group_id is not None:
            return len(self.similar_group.feedback_items) if self.similar_group is not None else 0
        return 1 if self.feedback_id is not None and self.feedback is not None else 0


class ActionProgress(Base):
    __tablename__ = "action_progress"

    id = Column(Integer, primary_key=True, index=True)
    action_id = Column(Integer, ForeignKey("actions.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    note = Column(Text, nullable=False)
    status = Column(String(30), nullable=True)
    expected_resolution_date = Column(Date, nullable=True)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)


class ImpactLog(Base):
    __tablename__ = "impact_logs"

    id = Column(Integer, primary_key=True, index=True)
    business_id = Column(Integer, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    action_id = Column(Integer, ForeignKey("actions.id", ondelete="CASCADE"), nullable=False, index=True)
    metric_name = Column(String(100), nullable=False)
    before_value = Column(Float, nullable=True)
    after_value = Column(Float, nullable=True)
    notes = Column(Text, nullable=True)
    recorded_at = Column(DateTime, server_default=func.now(), nullable=False, index=True)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), nullable=False)
    action = relationship("Action")


class BusinessSettings(Base):
    __tablename__ = "business_settings"

    id = Column(Integer, primary_key=True, index=True)
    business_id = Column(Integer, ForeignKey("businesses.id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    feedback_sources = Column(JSON, nullable=False, default=list)
    feedback_categories = Column(JSON, nullable=False, default=list)
    priority_similar_complaints = Column(Boolean, nullable=False, default=True)
    priority_negative_sentiment = Column(Boolean, nullable=False, default=True)
    priority_recency = Column(Boolean, nullable=False, default=True)
    priority_customer_impact = Column(Boolean, nullable=False, default=True)
    notify_high_priority = Column(Boolean, nullable=False, default=True)
    notify_recurring_issue = Column(Boolean, nullable=False, default=True)
    notify_action_deadline = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), nullable=False)


class ResponseDraft(Base):
    __tablename__ = "response_drafts"

    id = Column(Integer, primary_key=True, index=True)
    business_id = Column(Integer, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    feedback_id = Column(Integer, ForeignKey("feedback.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    tone = Column(String(30), nullable=False, default="professional")
    content = Column(Text, nullable=False)
    status = Column(String(30), nullable=False, default="draft")
    created_at = Column(DateTime, server_default=func.now(), nullable=False)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), nullable=False)


class GmailAuthorization(Base):
    __tablename__ = "gmail_authorizations"

    id = Column(Integer, primary_key=True, index=True)
    business_id = Column(Integer, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    authorized_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    encrypted_refresh_token = Column(Text, nullable=False)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), nullable=False)


class GmailOAuthState(Base):
    __tablename__ = "gmail_oauth_states"

    id = Column(Integer, primary_key=True, index=True)
    state_hash = Column(CHAR(64), nullable=False, unique=True, index=True)
    business_id = Column(Integer, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    feedback_id = Column(Integer, ForeignKey("feedback.id", ondelete="CASCADE"), nullable=False, index=True)
    response_draft_id = Column(Integer, ForeignKey("response_drafts.id", ondelete="CASCADE"), nullable=False, index=True)
    expires_at = Column(DateTime, nullable=False, index=True)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = Column(String(64), nullable=False, unique=True)
    expires_at = Column(DateTime, nullable=False, index=True)
    used_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)
