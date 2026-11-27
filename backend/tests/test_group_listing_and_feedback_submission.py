from __future__ import annotations

import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import Action, Business, Feedback, FeedbackGroupMembership, FeedbackProblemAnalysis, SimilarGroup
from app.routers.feedback import add_feedback
from app.schemas.feedback import FeedbackCreate
from app.security import get_current_user
from app.services.analysis_service import _sync_group_members
from app.services.action_service import ensure_individual_feedback_action


class FixedEmbeddings:
    def __init__(self, default=1.0):
        self.default = default

    def encode(self, texts, **_kwargs):
        return np.asarray([[self.default, 0.0] for _ in texts], dtype=float)


class SharedGroupAndFeedbackApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(cls.engine)
        cls.Session = sessionmaker(bind=cls.engine, autoflush=False, autocommit=False)
        cls.current_business = [1]

        def override_db():
            db = cls.Session()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(business_id=cls.current_business[0])
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        app.dependency_overrides.clear()
        Base.metadata.drop_all(cls.engine)
        cls.engine.dispose()

    def setUp(self):
        Base.metadata.drop_all(self.engine)
        Base.metadata.create_all(self.engine)
        self.current_business[0] = 1
        with self.Session() as db:
            db.add_all([Business(id=1, name="Test One"), Business(id=2, name="Test Two")])
            db.flush()
            self.group5 = SimilarGroup(business_id=1, title="Five", representative_text="Issue five", occurrence_count=1)
            self.singleton = SimilarGroup(business_id=1, title="One", representative_text="One issue", occurrence_count=9)
            self.large = SimilarGroup(business_id=1, title="Large", representative_text="Large issue", occurrence_count=1)
            self.empty = SimilarGroup(business_id=1, title="Empty historical", representative_text="No members", occurrence_count=0)
            self.other_business = SimilarGroup(business_id=2, title="Other", representative_text="Other issue", occurrence_count=1)
            db.add_all([self.group5, self.singleton, self.large, self.empty, self.other_business])
            db.flush()
            for index in range(5):
                db.add(self.make_feedback(1, self.group5.id, f"five member {index}"))
            db.add(self.make_feedback(1, self.singleton.id, "one member"))
            for index in range(105):
                db.add(self.make_feedback(1, self.large.id, f"large member {index}"))
            db.add(self.make_feedback(2, self.other_business.id, "other business feedback"))
            db.add(self.make_feedback(1, None, "uncertain record", matching_decision="UNCERTAIN"))
            db.add(self.make_feedback(1, None, "legacy unassigned"))
            db.flush()
            db.add_all([
                FeedbackGroupMembership(
                    feedback_id=feedback.id,
                    similar_group_id=feedback.similar_group_id,
                    business_id=feedback.business_id,
                    problem_index=0,
                    problem_indexes_json=[0],
                )
                for feedback in db.query(Feedback).filter(Feedback.similar_group_id.isnot(None)).all()
            ])
            db.commit()
            self.group5_id = self.group5.id
            self.singleton_id = self.singleton.id
            self.large_id = self.large.id
            self.empty_id = self.empty.id
            self.other_business_id = self.other_business.id

    @staticmethod
    def make_feedback(business_id, group_id, message, matching_decision=None):
        return Feedback(
            business_id=business_id,
            customer_name="Test Customer",
            message=message,
            submitted_at=datetime(2026, 11, 24),
            similar_group_id=group_id,
            matching_decision=matching_decision,
            status="new",
        )

    def test_group_list_returns_only_duplicate_groups_with_actual_counts(self):
        response = self.client.get("/api/analysis/similar-groups?page=1&page_size=100")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        by_id = {item["id"]: item for item in data["items"]}
        self.assertEqual(data["total"], 2)
        self.assertEqual(by_id[self.group5_id]["related_feedback_count"], 5)
        self.assertEqual(by_id[self.large_id]["related_feedback_count"], 105)
        self.assertNotIn(self.singleton_id, by_id)
        self.assertNotIn(self.empty_id, by_id)
        self.assertNotIn(self.other_business_id, by_id)

    def test_group_list_uses_members_not_stored_occurrence_count(self):
        response = self.client.get("/api/analysis/similar-groups?page=1&page_size=100")
        self.assertEqual(response.status_code, 200)
        items = response.json()["items"]
        self.assertEqual({item["id"] for item in items}, {self.group5_id, self.large_id})
        self.assertEqual(next(item for item in items if item["id"] == self.large_id)["related_feedback_count"], 105)

    def test_action_creation_links_an_individual_feedback_record(self):
        with self.Session() as db:
            feedback = self.make_feedback(1, self.group5_id, "An individual feedback Action")
            db.add(feedback)
            db.commit()
            feedback_id = feedback.id
        created = self.client.post("/api/actions/", json={
            "title": "Follow up on recurring issue",
            "feedback_id": feedback_id,
        })
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.json()["feedback_id"], feedback_id)
        self.assertNotIn("similar_group_id", created.json())
        self.assertEqual(created.json()["feedback_count"], 1)

    def test_action_creation_rejects_group_relationships(self):
        response = self.client.post("/api/actions/", json={
            "title": "Group-linked action is no longer supported",
            "similar_group_id": self.group5_id,
        })
        self.assertEqual(response.status_code, 422)

    def test_empty_historical_group_and_action_reference_are_preserved(self):
        with self.Session() as db:
            group = db.query(SimilarGroup).filter(SimilarGroup.id == self.empty_id).one()
            group.occurrence_count = 7
            action = Action(
                business_id=1,
                similar_group_id=group.id,
                title="Historical action",
                status="open",
            )
            db.add(action)
            db.commit()
            action_id = action.id

            _sync_group_members(db, group)
            db.commit()
            db.expire_all()

            preserved_group = db.query(SimilarGroup).filter(SimilarGroup.id == self.empty_id).one()
            preserved_action = db.query(Action).filter(Action.id == action_id).one()
            self.assertEqual(preserved_group.occurrence_count, 0)
            self.assertEqual(preserved_action.similar_group_id, self.empty_id)

    def test_feedback_submission_api_joins_existing_exact_issue(self):
        exact_group = SimilarGroup(business_id=1, title="Exact", representative_text="The checkout keeps failing for me.", occurrence_count=1)
        with self.Session() as db:
            db.add(exact_group)
            db.flush()
            existing = self.make_feedback(1, exact_group.id, "The checkout keeps failing for me.")
            existing.sentiment = "Negative"
            existing.sentiment_score = -0.65
            existing.priority_score = 2.31
            db.add(existing)
            db.flush()
            db.add(FeedbackGroupMembership(
                feedback_id=existing.id,
                similar_group_id=exact_group.id,
                business_id=existing.business_id,
                problem_index=0,
                problem_indexes_json=[0],
            ))
            db.commit()
            group_id = exact_group.id
            existing_id = existing.id
        def isolated_assignment(db, item):
            db.add(FeedbackGroupMembership(
                feedback_id=item.id,
                similar_group_id=group_id,
                business_id=item.business_id,
                problem_index=1,
                problem_indexes_json=[1],
            ))
            return "MATCH", group_id

        with patch("app.services.analysis_service.assign_ai_problem_memberships", side_effect=isolated_assignment):
            response = self.client.post("/api/feedback/", json={
                "customer_name": "API Test",
                "message": "The checkout keeps failing for me.",
                "product_service": "checkout",
                "customer_email": None,
                "submitted_at": "2026-11-24T10:00:00",
            })
        self.assertEqual(response.status_code, 201, response.text)
        created = response.json()
        self.assertEqual(created["similar_group_id"], group_id)
        self.assertNotIn("matching_decision", created)
        with self.Session() as db:
            self.assertEqual(db.query(FeedbackGroupMembership).filter(
                FeedbackGroupMembership.similar_group_id == group_id,
            ).count(), 2)
            processed = db.query(Feedback).filter(Feedback.id == created["id"]).one()
            self.assertEqual(processed.similar_group_id, group_id)
            self.assertIsNotNone(processed.severity_score)
            preserved = db.query(Feedback).filter(Feedback.id == existing_id).one()
            self.assertEqual(preserved.sentiment, "Negative")
            self.assertEqual(preserved.sentiment_score, -0.65)
            self.assertEqual(preserved.priority_score, 2.31)
            self.assertIsNone(preserved.severity_score)
            # Four business-1 fixture groups plus the one just created.
            self.assertEqual(db.query(SimilarGroup).filter(SimilarGroup.business_id == 1).count(), 5)

    def test_feedback_api_ai_pipeline_adds_membership_without_rewriting_history(self):
        from ai.problem_understanding import Extraction, PairJudgment, Problem, MODEL_TAG, PROMPT_VERSION

        with self.Session() as db:
            business = Business(id=3, name="AI isolated business")
            group = SimilarGroup(
                id=300, business_id=3, title="Late delivery", representative_text="Delivery arrived late",
                category="Delivery", occurrence_count=1,
            )
            historical = Feedback(
                id=300, business_id=3, customer_name="Historic", message="The delivery was late.",
                submitted_at=datetime(2026, 11, 24), similar_group_id=300, status="new",
            )
            db.add_all([business, group])
            db.flush()
            db.add(historical)
            db.flush()
            db.add(FeedbackGroupMembership(
                feedback_id=historical.id, similar_group_id=group.id, business_id=3,
                problem_index=0, problem_indexes_json=[0],
            ))
            db.add(FeedbackProblemAnalysis(
                feedback_id=historical.id, business_id=3, model_tag=MODEL_TAG,
                prompt_version=PROMPT_VERSION, analysis_status="identified",
                problems_json=[{"name": "Late Delivery", "description": "Delivery arrived late", "evidence": "delivery was late"}],
            ))
            db.commit()
        self.current_business[0] = 3
        extraction = Extraction("identified", (Problem("Late Delivery", "Order arrived late", "arrived much later"),))
        with (
            patch("ai.problem_understanding._embedding_model", return_value=FixedEmbeddings(default=0.9)),
            patch("app.services.problem_grouping_service.extract_problems", return_value=extraction),
            patch("app.services.problem_grouping_service.judge_problems_batch", return_value=[PairJudgment("SAME", "HIGH", "Same delay")]),
        ):
            response = self.client.post("/api/feedback/", json={
                "customer_name": "Incoming",
                "message": "My order arrived much later than expected.",
                "product_service": "food",
                "submitted_at": "2026-11-25T10:00:00",
            })
        self.assertEqual(response.status_code, 201, response.text)
        created = response.json()
        self.assertEqual(created["similar_group_id"], 300)
        with self.Session() as db:
            memberships = db.query(FeedbackGroupMembership).filter(
                FeedbackGroupMembership.similar_group_id == 300,
            ).all()
            self.assertEqual(len(memberships), 2)
            processed = db.query(Feedback).filter(Feedback.id == created["id"]).one()
            self.assertEqual(processed.similar_group_id, 300)
            self.assertIsNotNone(processed.priority_score)
            self.assertEqual(db.query(Action).filter(
                Action.business_id == 3,
                Action.feedback_id == created["id"],
                Action.is_calendar_event.is_(False),
            ).count(), 1)
            old = db.query(Feedback).filter(Feedback.id == 300).one()
            self.assertEqual(old.message, "The delivery was late.")
            self.assertEqual(old.similar_group_id, 300)
            group_list = self.client.get("/api/analysis/similar-groups?page=1&page_size=100")
            self.assertEqual(group_list.status_code, 200)
            group = next(item for item in group_list.json()["items"] if item["id"] == 300)
            self.assertEqual(group["related_feedback_count"], 2)
        analysis = self.client.get("/api/analysis/dashboard?all_records=true")
        self.assertEqual(analysis.status_code, 200, analysis.text)
        self.assertGreaterEqual(analysis.json()["business_total_feedback"], 2)
        priority = self.client.get("/api/analysis/priority?all_records=true&page_size=100")
        self.assertEqual(priority.status_code, 200, priority.text)
        self.assertIn(created["id"], {item["id"] for item in priority.json()["items"]})

    def test_submission_persists_only_after_ai_analysis_is_complete(self):
        data = FeedbackCreate(
            customer_name="Immediate submission",
            message="The payment was taken but the booking was not confirmed.",
        )
        def analyze_in_submission_transaction(db, item, *, commit=False):
            self.assertFalse(commit)
            item.sentiment = "Negative"
            item.sentiment_score = -0.8
            item.severity_score = 8.5
            item.priority_score = 9.0
            db.flush()
            return item

        with self.Session() as db, patch(
            "app.services.feedback_service.analyze_and_store",
            side_effect=analyze_in_submission_transaction,
        ) as analysis, patch(
            "app.routers.feedback.publish_feedback_update",
        ) as publish_update:
            created = add_feedback(
                data,
                db,
                SimpleNamespace(business_id=1),
            )

            self.assertIsNotNone(created.id)
            self.assertEqual(created.sentiment, "Negative")
            self.assertEqual(created.sentiment_score, -0.8)
            self.assertEqual(created.severity_score, 8.5)
            self.assertEqual(created.priority_score, 9.0)
            analysis.assert_called_once_with(db, created, commit=False)
            individual_actions = db.query(Action).filter(
                Action.feedback_id == created.id,
                Action.business_id == 1,
                Action.is_calendar_event.is_(False),
            ).all()
            self.assertEqual(len(individual_actions), 1)
            self.assertEqual(individual_actions[0].status, "open")
            ensure_individual_feedback_action(db, created)
            self.assertEqual(
                db.query(Action).filter(Action.feedback_id == created.id, Action.business_id == 1).count(),
                1,
            )
            self.assertEqual(publish_update.call_args_list, [
                unittest.mock.call(1, "action_available", created.id),
                unittest.mock.call(1, "analysis_completed", created.id),
            ])

        with self.Session() as db:
            saved = db.query(Feedback).filter(Feedback.id == created.id).one()
            self.assertEqual(saved.priority_score, 9.0)

    def test_submission_rolls_back_when_analysis_fails(self):
        with self.Session() as db:
            before_feedback = db.query(Feedback).filter(Feedback.business_id == 1).count()
            before_actions = db.query(Action).filter(Action.business_id == 1).count()
        with patch(
            "app.services.feedback_service.analyze_and_store",
            side_effect=RuntimeError("local model unavailable"),
        ):
            with self.assertLogs("app.routers.feedback", level="ERROR"):
                response = self.client.post("/api/feedback/", json={
                    "customer_name": "Failed analysis",
                    "message": "This record must not be saved without analysis.",
                })
        self.assertEqual(response.status_code, 500)
        self.assertIn("no processed feedback was saved", response.json()["detail"])
        with self.Session() as db:
            self.assertEqual(db.query(Feedback).filter(Feedback.business_id == 1).count(), before_feedback)
            self.assertEqual(db.query(Action).filter(Action.business_id == 1).count(), before_actions)


if __name__ == "__main__":
    unittest.main()
