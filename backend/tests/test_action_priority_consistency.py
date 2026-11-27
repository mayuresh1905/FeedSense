from __future__ import annotations

import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Action, Business, Feedback, SimilarGroup
from app.services.action_service import action_summary, serialize_action_response
from app.services.analytics_service import priority_dashboard
from app.routers.actions import view_actions


class ActionPriorityConsistencyTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine)
        self.session = sessionmaker(bind=self.engine, autoflush=False)()
        self.session.add(Business(id=1, name="Priority test business"))
        self.session.flush()

    def tearDown(self):
        self.session.close()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    @staticmethod
    def sentiment_for(message: str) -> dict[str, str]:
        return {"label": message.split(" ", 1)[0]}

    def test_feedback_action_uses_the_priority_score_page_classification(self):
        feedback = Feedback(
            business_id=1,
            customer_name="Customer",
            message="Negative checkout failure",
            submitted_at=datetime(2026, 11, 26, 10),
            priority_score=2.4,
            status="new",
        )
        self.session.add(feedback)
        self.session.flush()
        action = Action(
            business_id=1,
            feedback_id=feedback.id,
            title="Investigate checkout",
            status="open",
        )
        self.session.add(action)
        self.session.flush()

        with patch(
            "app.services.analytics_service.analyze_sentiment",
            side_effect=self.sentiment_for,
        ):
            priority_page = priority_dashboard(
                self.session, 1, datetime(2026, 11, 26).date(), datetime(2026, 11, 26).date()
            )
            action_result = serialize_action_response(self.session, action)

        self.assertEqual(priority_page["items"][0]["priority"], "high")
        self.assertEqual(action_result["priority_label"], "High")
        self.assertEqual(action_result["priority_score"], priority_page["items"][0]["score"])

    def test_group_action_is_preserved_but_not_returned_as_an_individual_action(self):
        group = SimilarGroup(
            id=5,
            business_id=1,
            title="Checkout problems",
            representative_text="Positive checkout experience",
            occurrence_count=2,
        )
        self.session.add(group)
        self.session.flush()
        feedback_rows = [
            Feedback(
                business_id=1,
                customer_name="Customer",
                message="Positive checkout works well",
                submitted_at=datetime(2026, 11, 26, 10),
                priority_score=9.1,
                similar_group_id=group.id,
                status="new",
            ),
            Feedback(
                business_id=1,
                customer_name="Customer",
                message="Negative checkout failure",
                submitted_at=datetime(2026, 11, 25, 10),
                priority_score=8.5,
                similar_group_id=group.id,
                status="new",
            ),
        ]
        self.session.add_all(feedback_rows)
        self.session.flush()
        action = Action(
            business_id=1,
            similar_group_id=group.id,
            title="Review checkout feedback",
            status="open",
        )
        self.session.add(action)
        self.session.flush()

        with patch(
            "app.services.analytics_service.analyze_sentiment",
            side_effect=self.sentiment_for,
        ):
            priority_page = priority_dashboard(
                self.session, 1, datetime(2026, 11, 26).date(), datetime(2026, 11, 26).date()
            )
            actions = view_actions(
                status_filter=None,
                search=None,
                tracked_only=True,
                db=self.session,
                current_user=SimpleNamespace(business_id=1),
            )

        self.assertEqual(priority_page["items"][0]["priority"], "low")
        self.assertEqual(len(actions), 2)
        self.assertNotIn(action.id, {item["id"] for item in actions})
        self.assertTrue(all(item["feedback_id"] is not None for item in actions))
        self.assertTrue(all("similar_group_id" not in item for item in actions))
        self.assertEqual(
            action_summary(self.session, 1),
            {"total_actions": 2, "pending": 2, "in_progress": 0, "resolved": 0},
        )
        self.assertEqual(self.session.query(Action).filter(Action.id == action.id).one().similar_group_id, group.id)

    def test_actions_endpoint_returns_all_31_tracked_actions_once(self):
        feedback_rows = [
            Feedback(
                id=2000 + index,
                business_id=1,
                customer_name=f"Customer {index}",
                message=f"Feedback {index}",
                submitted_at=datetime(2026, 11, 26, 10),
                priority_score=5.0,
                status="new",
            )
            for index in range(31)
        ]
        self.session.add_all(feedback_rows)
        self.session.flush()
        actions = [
            Action(
                id=1000 + index,
                business_id=1,
                feedback_id=feedback_rows[index].id,
                title=f"Action {index}",
                status="open",
                is_calendar_event=False,
            )
            for index in range(31)
        ]
        self.session.add_all(actions)
        self.session.flush()

        result = view_actions(
            status_filter=None,
            search=None,
            tracked_only=True,
            db=self.session,
            current_user=SimpleNamespace(business_id=1),
        )

        ids = [item["id"] for item in result]
        self.assertEqual(len(ids), 31)
        self.assertEqual(len(set(ids)), 31)
        self.assertEqual(set(ids), {1000 + index for index in range(31)})


if __name__ == "__main__":
    unittest.main()
