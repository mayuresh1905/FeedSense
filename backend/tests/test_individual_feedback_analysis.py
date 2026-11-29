from __future__ import annotations

import unittest
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Action, Business, BusinessSettings, Feedback, ResponseDraft
from app.routers.feedback import response_statuses, view_feedback
from app.routers.responses import list_responses
from app.schemas.feedback import FeedbackCreate, FeedbackUpdate
from app.schemas.response import ResponseContext
from app.services.feedback_service import create_feedback, update_feedback
from app.services.response_service import (
    create_draft,
    get_context,
    list_drafts_for_feedback,
    list_feedback_response_statuses,
    suggest_response,
)


class IndividualFeedbackAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine)
        self.session = sessionmaker(bind=self.engine, autoflush=False)()
        self.business = Business(name="individual-feedback-test")
        self.session.add(self.business)
        self.session.commit()

    def tearDown(self):
        self.session.close()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def test_submission_analyzes_individual_feedback_without_group_assignment(self):
        feedback = create_feedback(
            self.session,
            FeedbackCreate(
                customer_name="Customer",
                message="The payment was deducted from my bank account, but the booking was never confirmed.",
            ),
            self.business.id,
        )

        stored = self.session.query(Feedback).filter_by(id=feedback.id).one()
        action = self.session.query(Action).filter_by(feedback_id=feedback.id).one()
        self.assertEqual(stored.sentiment, "Negative")
        self.assertIsNotNone(stored.category)
        self.assertIsNotNone(stored.severity_score)
        self.assertIsNotNone(stored.priority_score)
        self.assertIsNone(stored.similar_group_id)
        self.assertIsNone(stored.matching_decision)
        self.assertEqual(action.feedback_id, stored.id)

    def test_submission_and_edit_store_neutral_request_classification(self):
        feedback = create_feedback(
            self.session,
            FeedbackCreate(
                customer_name="Customer",
                message="The service was neither particularly good nor bad. The overall experience was average, and everything was acceptable.",
            ),
            self.business.id,
        )
        self.assertEqual(feedback.sentiment, "Neutral")
        self.assertEqual(feedback.priority_score, 5.0)

        updated = update_feedback(
            self.session,
            feedback,
            FeedbackUpdate(message="The application works fine, but please add a dark mode option."),
        )
        self.assertEqual(updated.sentiment, "Neutral")
        self.assertEqual(updated.sentiment_score, 0.0)
        self.assertEqual(updated.priority_score, 5.0)

    def test_feedback_categories_limit_automatic_classification(self):
        settings = BusinessSettings(
            business_id=self.business.id,
            feedback_sources=["Email", "Files"],
            feedback_categories=["Feature"],
        )
        self.session.add(settings)
        self.session.commit()

        feedback = create_feedback(
            self.session,
            FeedbackCreate(customer_name="Customer", message="Please add a dark mode option."),
            self.business.id,
        )
        self.assertEqual(feedback.category, "Feature")

        settings.feedback_categories = ["Bug"]
        self.session.commit()
        updated = update_feedback(
            self.session,
            feedback,
            FeedbackUpdate(message="The application keeps crashing."),
        )
        self.assertEqual(updated.category, "Bug")

        settings.feedback_categories = []
        self.session.commit()
        updated = update_feedback(
            self.session,
            feedback,
            FeedbackUpdate(message="The service was ordinary."),
        )
        self.assertIsNone(updated.category)

    def test_response_context_contains_feedback_only_context(self):
        feedback = Feedback(
            business_id=self.business.id,
            customer_name="Customer",
            message="The sign-in page keeps timing out.",
            status="new",
        )
        self.session.add(feedback)
        self.session.flush()

        context = ResponseContext.model_validate(get_context(self.session, feedback))
        self.assertEqual(context.feedback_id, feedback.id)
        self.assertEqual(context.message, feedback.message)
        self.assertFalse(hasattr(context, "similar_complaint_count"))
        self.assertIn(feedback.message, suggest_response(feedback, "professional"))

    def test_response_draft_list_uses_one_query_and_preserves_missing_feedback_404_signal(self):
        feedback = Feedback(
            business_id=self.business.id,
            customer_name="Draft list customer",
            message="The service was helpful.",
            status="new",
        )
        self.session.add(feedback)
        self.session.flush()
        feedback_id = feedback.id
        business_id = self.business.id
        empty_feedback = Feedback(
            business_id=business_id,
            customer_name="No drafts customer",
            message="No response has been drafted.",
            status="new",
        )
        self.session.add(empty_feedback)
        self.session.flush()
        empty_feedback_id = empty_feedback.id
        drafts = [
            ResponseDraft(
                business_id=business_id,
                feedback_id=feedback_id,
                tone="professional",
                content=f"Draft {index}",
                status="draft",
            )
            for index in range(2)
        ]
        self.session.add_all(drafts)
        self.session.commit()
        statement_count = [0]

        def count_statement(*_args):
            statement_count[0] += 1

        event.listen(self.engine, "before_cursor_execute", count_statement)
        try:
            result = list_drafts_for_feedback(self.session, business_id, feedback_id)
        finally:
            event.remove(self.engine, "before_cursor_execute", count_statement)

        self.assertEqual(statement_count[0], 1)
        self.assertEqual({draft.id for draft in result}, {draft.id for draft in drafts})
        self.assertEqual(list_drafts_for_feedback(self.session, business_id, empty_feedback_id), [])
        self.assertIsNone(list_drafts_for_feedback(self.session, business_id, 999999))
        api_drafts = list_responses(feedback_id, self.session, SimpleNamespace(business_id=business_id))
        self.assertEqual({draft.id for draft in api_drafts}, {draft.id for draft in drafts})
        with self.assertRaises(HTTPException) as error:
            list_responses(999999, self.session, SimpleNamespace(business_id=business_id))
        self.assertEqual(error.exception.status_code, 404)

    def test_feedback_response_status_is_responded_when_any_business_draft_was_sent(self):
        responded = Feedback(
            business_id=self.business.id,
            customer_name="Responded customer",
            message="A sent response exists.",
            status="new",
        )
        pending = Feedback(
            business_id=self.business.id,
            customer_name="Pending customer",
            message="Only unsent responses exist.",
            status="new",
        )
        other_business = Business(name="other-response-status-test")
        self.session.add_all([responded, pending, other_business])
        self.session.flush()
        other_feedback = Feedback(
            business_id=other_business.id,
            customer_name="Other business customer",
            message="This feedback belongs to another business.",
            status="new",
        )
        self.session.add(other_feedback)
        self.session.flush()
        self.session.add_all([
            ResponseDraft(
                business_id=self.business.id,
                feedback_id=responded.id,
                tone="professional",
                content="Unsent first draft",
                status="draft",
            ),
            ResponseDraft(
                business_id=self.business.id,
                feedback_id=responded.id,
                tone="professional",
                content="Successfully sent draft",
                status="sent",
            ),
            ResponseDraft(
                business_id=self.business.id,
                feedback_id=pending.id,
                tone="professional",
                content="Approved but not sent",
                status="approved",
            ),
            ResponseDraft(
                business_id=other_business.id,
                feedback_id=other_feedback.id,
                tone="professional",
                content="Another business response",
                status="sent",
            ),
        ])
        self.session.commit()

        expected = {responded.id: "Responded", pending.id: "Pending"}
        self.assertEqual(
            {row["feedback_id"]: row["status"] for row in list_feedback_response_statuses(
                self.session, self.business.id,
            )},
            expected,
        )
        api_result = response_statuses(
            db=self.session,
            current_user=SimpleNamespace(business_id=self.business.id),
        )
        self.assertEqual(
            {row["feedback_id"]: row["status"] for row in api_result},
            expected,
        )

    def test_generated_response_follows_selected_feedback_sentiment_and_priority(self):
        cases = [
            (
                "Customer Negative",
                "The application frequently crashes and loses data.",
                "Negative",
                8.2,
                ("sorry", "crashes", "review your concern"),
                ("thank you for the positive feedback",),
            ),
            (
                "Customer Neutral",
                "The application works fine, but please add a dark mode option.",
                "Neutral",
                5.0,
                ("suggestion", "dark mode option"),
                ("sorry", "apolog", "problem", "review your concern"),
            ),
            (
                "Customer Positive",
                "The application is excellent and works smoothly.",
                "Positive",
                1.2,
                ("thank you", "excellent", "continue enjoying"),
                ("sorry", "apolog", "problem", "review your concern"),
            ),
        ]
        feedback_items = []
        for customer_name, message, sentiment, priority_score, _, _ in cases:
            item = Feedback(
                business_id=self.business.id,
                customer_name=customer_name,
                message=message,
                sentiment=sentiment,
                priority_score=priority_score,
                status="new",
            )
            self.session.add(item)
            feedback_items.append(item)
        self.session.flush()

        for item, case in zip(feedback_items, cases):
            _, message, sentiment, priority_score, required, forbidden = case
            draft = create_draft(self.session, self.business.id, None, item, "professional")
            self.assertEqual(draft.feedback_id, item.id)
            self.assertEqual(item.sentiment, sentiment)
            self.assertEqual(item.priority_score, priority_score)
            content = draft.content.lower()
            for phrase in required:
                self.assertIn(phrase, content)
            for phrase in forbidden:
                self.assertNotIn(phrase, content)
            self.assertIn(message.lower(), content)

    def test_feedback_list_endpoint_returns_all_rows_and_new_rows(self):
        for index in range(24):
            self.session.add(Feedback(
                business_id=self.business.id,
                customer_name="Same Customer" if index < 2 else f"Customer {index}",
                message=f"Feedback record {index}",
                status="new",
            ))
        self.session.flush()
        user = SimpleNamespace(business_id=self.business.id)

        first_result = view_feedback(
            search=None,
            customer_email=None,
            product_service=None,
            category=None,
            status_filter=None,
            start_date=None,
            end_date=None,
            db=self.session,
            current_user=user,
        )
        self.assertEqual(len(first_result), 24)
        same_customer = [item for item in first_result if item.customer_name == "Same Customer"]
        self.assertEqual(len(same_customer), 2)
        self.assertNotEqual(same_customer[0].id, same_customer[1].id)

        newest = Feedback(
            business_id=self.business.id,
            customer_name="Recently Added Customer",
            message="Recently added feedback record",
            status="new",
        )
        self.session.add(newest)
        self.session.flush()
        refreshed_result = view_feedback(
            search=None,
            customer_email=None,
            product_service=None,
            category=None,
            status_filter=None,
            start_date=None,
            end_date=None,
            db=self.session,
            current_user=user,
        )
        self.assertEqual(len(refreshed_result), 25)
        self.assertIn(newest.id, {item.id for item in refreshed_result})


if __name__ == "__main__":
    unittest.main()
