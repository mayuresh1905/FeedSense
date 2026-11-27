from __future__ import annotations

import asyncio
from io import BytesIO
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.services.feedback_update_events import publish_feedback_update, subscribe, unsubscribe
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Business, Feedback
from app.services import feedback_service
from app.routers.imports import import_csv
from starlette.datastructures import UploadFile


class FeedbackUpdateEventTests(unittest.TestCase):
    def test_event_is_delivered_only_to_subscribers_for_its_business(self):
        async def run():
            subscriber = subscribe(7101)
            other_business = subscribe(7102)
            try:
                publish_feedback_update(7101, "analysis_completed", 501)
                event = json.loads(await asyncio.wait_for(subscriber.queue.get(), timeout=1))
                self.assertEqual(event, {"type": "analysis_completed", "feedback_id": 501})
                self.assertTrue(other_business.queue.empty())
            finally:
                unsubscribe(subscriber)
                unsubscribe(other_business)

        asyncio.run(run())

    def test_synchronous_feedback_service_returns_only_after_analysis_is_saved(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        Session = sessionmaker(bind=engine, autoflush=False)
        try:
            with Session() as db:
                db.add(Business(id=7103, name="event-test-business"))
                db.flush()
                def complete_analysis(db, item, commit=False):
                    self.assertFalse(commit)
                    item.sentiment = "Negative"
                    item.severity_score = 7.0
                    item.priority_score = 8.0
                    db.flush()
                    return item

                with patch.object(feedback_service, "analyze_and_store", side_effect=complete_analysis):
                    item = feedback_service.create_feedback(
                        db,
                        feedback_service.FeedbackCreate(
                            customer_name="Analysis event test",
                            message="The checkout is failing.",
                        ),
                        7103,
                    )
                    feedback_id = item.id

            with Session() as db:
                saved = db.query(Feedback).filter(Feedback.id == feedback_id).one()
                self.assertEqual(saved.sentiment, "Negative")
                self.assertEqual(saved.severity_score, 7.0)
                self.assertEqual(saved.priority_score, 8.0)

        finally:
            Base.metadata.drop_all(engine)
            engine.dispose()

    def test_synchronous_feedback_creation_also_creates_one_individual_action(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        Session = sessionmaker(bind=engine, autoflush=False)
        try:
            with Session() as db:
                db.add(Business(id=7104, name="sync-test-business"))
                db.commit()

            def apply_existing_analysis(db, item, commit=False):
                item.sentiment = "Neutral"
                item.priority_score = 5.0
                db.flush()
                return item

            with patch.object(feedback_service, "analyze_and_store", side_effect=apply_existing_analysis):
                with Session() as db:
                    item = feedback_service.create_feedback(
                        db,
                        feedback_service.FeedbackCreate(customer_name="CSV Customer", message="Feedback from CSV"),
                        7104,
                    )
                    feedback_id = item.id

            with Session() as db:
                from app.models import Action
                actions = db.query(Action).filter(
                    Action.business_id == 7104,
                    Action.feedback_id == feedback_id,
                    Action.is_calendar_event.is_(False),
                ).all()
                self.assertEqual(len(actions), 1)
                self.assertEqual(actions[0].status, "open")
        finally:
            Base.metadata.drop_all(engine)
            engine.dispose()

    def test_csv_import_emits_one_action_and_analysis_refresh_for_the_batch(self):
        async def run():
            upload = UploadFile(
                filename="feedback.csv",
                file=BytesIO(b"customer_name,message\nA,First issue\nB,Second issue\n"),
            )
            created = iter((SimpleNamespace(id=81), SimpleNamespace(id=82)))
            with (
                patch("app.routers.imports.create_feedback", side_effect=lambda *_args: next(created)),
                patch("app.routers.imports.publish_feedback_update") as publish,
            ):
                result = await import_csv(upload, SimpleNamespace(), SimpleNamespace(business_id=7105))
            self.assertEqual(result["created_count"], 2)
            self.assertEqual(
                publish.call_args_list,
                [
                    unittest.mock.call(7105, "action_available", 82),
                    unittest.mock.call(7105, "analysis_completed", 82),
                ],
            )

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
