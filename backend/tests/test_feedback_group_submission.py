from __future__ import annotations

import unittest
from datetime import datetime
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Business, Feedback, SimilarGroup
from app.services import analysis_service


class AnalysisServiceHistoricalComparisonTests(unittest.TestCase):
    def test_paid_unconfirmed_booking_is_stored_as_negative_high_priority(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        session = sessionmaker(bind=engine, autoflush=False)()
        try:
            business = Business(id=992, name="payment-analysis-test")
            session.add(business)
            session.flush()
            item = Feedback(
                business_id=business.id,
                customer_name="Payment test",
                message="The payment was deducted from my bank account, but the booking was never confirmed.",
                status="new",
            )
            session.add(item)
            session.flush()
            with patch.object(analysis_service, "assign_ai_problem_memberships", return_value=("UNCERTAIN", None)):
                analysis_service.analyze_and_store(session, item, commit=False)

            self.assertEqual(item.sentiment, "Negative")
            self.assertGreaterEqual(item.severity_score, 7.0)
            self.assertGreaterEqual(item.priority_score, 7.0)
        finally:
            session.close()
            Base.metadata.drop_all(engine)
            engine.dispose()

    def test_submission_delegates_duplicate_assignment_and_keeps_legacy_primary_group(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        session = sessionmaker(bind=engine, autoflush=False)()
        try:
            business = Business(id=991, name="isolated-test-business")
            session.add(business)
            session.flush()
            group = SimilarGroup(
                id=991, business_id=business.id, title="Late delivery",
                representative_text="The delivery was delayed.", category="Delivery", occurrence_count=6,
            )
            session.add(group)
            session.flush()
            for index in range(6):
                message = "The delivery was delayed." if index == 0 else f"Unrecognized historical example {index}."
                if index == 5:
                    message = "The Food Delivery is not done in time."
                session.add(Feedback(
                    business_id=business.id, customer_name=f"test-{index}", message=message,
                    product_service="food", similar_group_id=group.id, submitted_at=datetime(2026, 1, 1),
                    status="new",
                ))
            session.flush()
            incoming = Feedback(
                business_id=business.id, customer_name="incoming", message="My order arrived after the promised delivery date.",
                product_service="food", submitted_at=datetime(2026, 1, 2), status="new",
            )
            session.add(incoming)
            session.flush()
            observed = {}
            def capture_ai_assignment(_db, item):
                observed["incoming_id"] = item.id
                return "MATCH", group.id

            with (
                patch.object(analysis_service, "analyze_sentiment", return_value={"label": "Negative", "score": -0.5}),
                patch.object(analysis_service, "categorize_feedback", return_value="Delivery"),
                patch.object(analysis_service, "calculate_severity_score", return_value=5.0),
                patch.object(analysis_service, "calculate_priority", return_value=50.0),
                patch.object(analysis_service, "assign_ai_problem_memberships", side_effect=capture_ai_assignment),
            ):
                analysis_service.analyze_and_store(session, incoming, commit=False)
            self.assertEqual(observed["incoming_id"], incoming.id)
            self.assertEqual(incoming.similar_group_id, group.id)
            self.assertEqual(session.query(Feedback).filter(Feedback.similar_group_id == group.id).count(), 7)
        finally:
            session.close()
            Base.metadata.drop_all(engine)
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
