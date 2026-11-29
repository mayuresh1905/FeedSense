from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Business, Feedback
from app.routers.feedback import customer_emails, search_feedback


class FeedbackRecentOrderAndEmailTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine)
        self.session = sessionmaker(bind=self.engine, autoflush=False)()
        self.business = Business(name="feedback-list-test")
        self.other_business = Business(name="other-feedback-list-test")
        self.session.add_all([self.business, self.other_business])
        self.session.flush()

    def tearDown(self):
        self.session.close()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def add_feedback(
        self,
        *,
        business_id: int | None = None,
        feedback_id: int,
        created_at: datetime,
        submitted_at: datetime,
        email: str | None = None,
    ) -> None:
        self.session.add(Feedback(
            id=feedback_id,
            business_id=business_id or self.business.id,
            customer_name=f"Customer {feedback_id}",
            customer_email=email,
            message=f"Feedback {feedback_id}",
            status="new",
            created_at=created_at,
            submitted_at=submitted_at,
        ))

    def test_recent_feedback_uses_creation_time_and_keeps_pagination(self):
        base = datetime(2026, 1, 1)
        for feedback_id in range(1, 8):
            self.add_feedback(
                feedback_id=feedback_id,
                created_at=base + timedelta(days=feedback_id // 2),
                submitted_at=base + timedelta(days=8 - feedback_id),
            )
        self.session.commit()
        user = SimpleNamespace(business_id=self.business.id)

        page_one = search_feedback(
            page=1, page_size=5, status_filter=None, db=self.session, current_user=user,
        )
        page_two = search_feedback(
            page=2, page_size=5, status_filter=None, db=self.session, current_user=user,
        )

        self.assertEqual([item.id for item in page_one["items"]], [7, 6, 5, 4, 3])
        self.assertEqual([item.id for item in page_two["items"]], [2, 1])
        self.assertEqual(page_one["total"], 7)
        self.assertEqual(page_two["page"], 2)

    def test_customer_emails_include_all_distinct_nonempty_business_emails(self):
        base = datetime(2026, 1, 1)
        emails = [
            "first@example.com",
            "second@example.com",
            "third@example.com",
            "fourth@example.com",
            "fifth@example.com",
            "sixth@example.com",
            "first@example.com",
            "",
            "   ",
            None,
        ]
        for feedback_id, email in enumerate(emails, start=1):
            self.add_feedback(
                feedback_id=feedback_id,
                created_at=base + timedelta(minutes=feedback_id),
                submitted_at=base,
                email=email,
            )
        self.add_feedback(
            business_id=self.other_business.id,
            feedback_id=100,
            created_at=base,
            submitted_at=base,
            email="other-business@example.com",
        )
        self.session.commit()

        result = customer_emails(
            db=self.session,
            current_user=SimpleNamespace(business_id=self.business.id),
        )

        self.assertEqual(result, [
            "fifth@example.com",
            "first@example.com",
            "fourth@example.com",
            "second@example.com",
            "sixth@example.com",
            "third@example.com",
        ])
        self.assertNotIn("other-business@example.com", result)


if __name__ == "__main__":
    unittest.main()
