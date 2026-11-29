from __future__ import annotations

import unittest
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.models import Action, ActionProgress, Business, BusinessSettings, Feedback, SimilarGroup, User
from app.routers.actions import router as actions_router, view_actions
from app.security import get_current_user
from app.schemas.action import ActionCreate, ActionUpdate, CalendarEventCreate
from app.services.action_service import action_summary, calendar_events, create_action, create_calendar_event, deadline_notifications, ensure_feedback_actions, get_action, get_calendar_event, list_actions, serialize_action_response, update_action
from app.routers.dashboard import calendar_for_date, calendar_for_month, delete_calendar_event


class IndividualFeedbackActionTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine)
        self.session = sessionmaker(bind=self.engine, autoflush=False)()
        self.session.add(Business(id=1, name="Individual Action test"))
        self.session.flush()
        self.feedback = [
            Feedback(
                business_id=1,
                customer_name=f"Customer {index}",
                message=f"The {index} item has a problem",
                category="Bug",
                submitted_at=datetime(2026, 11, 26, index + 1),
                sentiment="Negative",
                priority_score=8.1,
                status="new",
            )
            for index in (1, 2)
        ]
        group = SimilarGroup(
            id=10,
            business_id=1,
            title="Legacy grouped Action",
            representative_text="Legacy group representative",
            occurrence_count=6,
        )
        self.session.add(group)
        self.session.flush()
        self.session.add_all(self.feedback)
        self.session.flush()
        self.legacy_action = Action(
            id=20,
            business_id=1,
            similar_group_id=group.id,
            title="Legacy grouped Action",
            description="Existing group Action details",
            status="resolved",
            assignee_text="Existing assignee",
        )
        self.session.add(self.legacy_action)
        self.session.flush()
        self.legacy_progress = ActionProgress(
            action_id=self.legacy_action.id,
            note="Preserve this group history",
        )
        self.session.add(self.legacy_progress)
        self.session.commit()

    def tearDown(self):
        self.session.close()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def test_list_creates_one_direct_action_per_feedback_and_preserves_legacy_history(self):
        listed = list_actions(self.session, 1, tracked_only=True)
        self.assertEqual(len(listed), 2)
        self.assertEqual({item.feedback_id for item in listed}, {item.id for item in self.feedback})
        self.assertTrue(all(item.similar_group_id is None for item in listed))
        self.assertTrue(all(item.status == "open" for item in listed))
        self.assertEqual(len({item.feedback_id for item in listed}), 2)

        all_actions = self.session.query(Action).filter(Action.business_id == 1).order_by(Action.id).all()
        self.assertEqual(len(all_actions), 3)
        legacy = self.session.query(Action).filter(Action.id == 20).one()
        self.assertIsNone(legacy.feedback_id)
        self.assertEqual(legacy.similar_group_id, 10)
        self.assertEqual(legacy.status, "resolved")
        self.assertEqual(legacy.assignee_text, "Existing assignee")
        self.assertIsNone(get_action(self.session, legacy.id, 1))
        self.assertEqual(
            [row.note for row in self.session.query(ActionProgress).filter(ActionProgress.action_id == 20).all()],
            ["Preserve this group history"],
        )

    def test_ensure_is_idempotent_and_summary_counts_only_individual_actions(self):
        list_actions(self.session, 1, tracked_only=True)
        list_actions(self.session, 1, tracked_only=True)
        summary = action_summary(self.session, 1)
        self.assertEqual(summary, {"total_actions": 2, "pending": 2, "in_progress": 0, "resolved": 0})
        self.assertEqual(
            self.session.query(Action).filter(Action.feedback_id.isnot(None)).count(),
            2,
        )

    def test_existing_individual_actions_skip_the_locking_reconciliation_path(self):
        self.session.add_all([
            Action(business_id=1, feedback_id=item.id, title=f"Action {item.id}", status="open")
            for item in self.feedback
        ])
        self.session.commit()
        statement_count = [0]

        def count_statement(*_args):
            statement_count[0] += 1

        event.listen(self.engine, "before_cursor_execute", count_statement)
        try:
            ensure_feedback_actions(self.session, 1, optimize_tracking=True)
        finally:
            event.remove(self.engine, "before_cursor_execute", count_statement)

        self.assertEqual(statement_count[0], 1)
        self.assertEqual(
            self.session.query(Action).filter(Action.feedback_id.isnot(None)).count(),
            2,
        )

    def test_deadline_notifications_check_setting_and_actions_in_one_query(self):
        due = datetime.combine(date.today() + timedelta(days=1), time(9))
        self.session.add(BusinessSettings(business_id=1, notify_action_deadline=True))
        self.session.add(Action(business_id=1, title="Due action", deadline=due, status="open"))
        self.session.commit()
        statement_count = [0]

        def count_statement(*_args):
            statement_count[0] += 1

        event.listen(self.engine, "before_cursor_execute", count_statement)
        try:
            result = deadline_notifications(self.session, 1)
        finally:
            event.remove(self.engine, "before_cursor_execute", count_statement)

        self.assertEqual(statement_count[0], 1)
        self.assertEqual([item["title"] for item in result], ["Due action"])

        settings = self.session.query(BusinessSettings).filter_by(business_id=1).one()
        settings.notify_action_deadline = False
        self.session.commit()
        self.assertEqual(deadline_notifications(self.session, 1), [])

    def test_calendar_month_retrieval_and_delete_use_calendar_event_ids(self):
        selected_date = date(2026, 11, 26)
        current_user = SimpleNamespace(business_id=1)
        first = create_calendar_event(
            self.session,
            1,
            CalendarEventCreate(title="First event", date=selected_date),
        )
        second = create_calendar_event(
            self.session,
            1,
            CalendarEventCreate(title="Second event", date=selected_date),
        )
        other_date = create_calendar_event(
            self.session,
            1,
            CalendarEventCreate(title="Other date event", date=date(2026, 11, 27)),
        )

        todays_actions = calendar_for_date(selected_date, self.session, current_user)
        month_events = calendar_for_month(2026, 11, self.session, current_user)
        self.assertEqual({item.id for item in todays_actions}, {first.id, second.id})
        self.assertEqual({item.id for item in month_events}, {first.id, second.id, other_date.id})
        self.assertIsNotNone(get_calendar_event(self.session, first.id, 1))
        self.assertIsNone(get_calendar_event(self.session, first.id, 2))

        delete_calendar_event(first.id, self.session, current_user)
        remaining_same_date = calendar_for_date(selected_date, self.session, current_user)
        remaining_month = calendar_for_month(2026, 11, self.session, current_user)
        self.assertEqual([item.id for item in remaining_same_date], [second.id])
        self.assertEqual({item.id for item in remaining_month}, {second.id, other_date.id})
        self.assertIsNotNone(self.session.query(Action).filter(Action.id == self.legacy_action.id).first())

        delete_calendar_event(second.id, self.session, current_user)
        self.assertEqual(calendar_for_date(selected_date, self.session, current_user), [])
        self.assertEqual(
            {item.id for item in calendar_for_month(2026, 11, self.session, current_user)},
            {other_date.id},
        )

    def test_individual_action_priority_uses_the_associated_feedback(self):
        action = list_actions(self.session, 1, tracked_only=True)[0]
        result = serialize_action_response(self.session, action)
        linked_feedback = self.session.query(Feedback).filter(Feedback.id == action.feedback_id).one()
        self.assertEqual(result["feedback_id"], linked_feedback.id)
        self.assertNotIn("similar_group_id", result)
        self.assertEqual(result["feedback_count"], 1)
        self.assertEqual(result["priority_label"], "High")

    def test_action_tracking_list_eager_loads_related_data_without_n_plus_one(self):
        user = User(
            id=30,
            business_id=1,
            username="Assignee",
            email="assignee@example.test",
            password_hash="test-only",
            role="staff",
        )
        self.session.add(user)
        self.session.flush()
        actions = [
            Action(
                id=40 + index,
                business_id=1,
                feedback_id=feedback.id,
                title=f"Action {index}",
                status="in_progress" if index == 0 else "open",
                assigned_to=user.id,
                is_calendar_event=False,
            )
            for index, feedback in enumerate(self.feedback)
        ]
        self.session.add_all(actions)
        self.session.flush()
        self.session.add(ActionProgress(action_id=actions[0].id, note="Progress note"))
        self.session.commit()
        self.session.expire_all()

        statement_count = [0]

        def count_statement(*_args):
            statement_count[0] += 1

        event.listen(self.engine, "before_cursor_execute", count_statement)
        try:
            rows = view_actions(
                status_filter=None,
                search=None,
                tracked_only=True,
                db=self.session,
                current_user=SimpleNamespace(business_id=1),
            )
        finally:
            event.remove(self.engine, "before_cursor_execute", count_statement)

        by_id = {row["id"]: row for row in rows}
        self.assertEqual(set(by_id), {40, 41})
        self.assertEqual(by_id[40]["assignee_name"], "Assignee")
        self.assertEqual([p["note"] for p in by_id[40]["progress_updates"]], ["Progress note"])
        self.assertEqual(by_id[40]["status"], "in_progress")
        self.assertEqual(by_id[40]["priority_label"], "High")
        self.assertEqual(statement_count[0], 3)

    def test_dashboard_action_list_eager_loads_related_data(self):
        rows = [
            Action(
                id=50 + index,
                business_id=1,
                feedback_id=feedback.id,
                title=f"Dashboard action {index}",
                status="open",
                is_calendar_event=False,
            )
            for index, feedback in enumerate(self.feedback)
        ]
        self.session.add_all(rows)
        self.session.commit()
        self.session.expire_all()

        statement_count = [0]

        def count_statement(*_args):
            statement_count[0] += 1

        event.listen(self.engine, "before_cursor_execute", count_statement)
        try:
            result = view_actions(
                status_filter=None,
                search=None,
                tracked_only=False,
                db=self.session,
                current_user=SimpleNamespace(business_id=1),
            )
        finally:
            event.remove(self.engine, "before_cursor_execute", count_statement)

        by_id = {item["id"]: item for item in result}
        self.assertEqual(set(by_id), {50, 51})
        self.assertEqual(by_id[50]["feedback_id"], self.feedback[0].id)
        self.assertEqual(by_id[50]["priority_label"], "High")
        self.assertEqual(statement_count[0], 3)

    def test_dashboard_calendar_joins_scalar_relationships_and_batches_progress(self):
        calendar_action = Action(
            id=60,
            business_id=1,
            feedback_id=self.feedback[0].id,
            title="Calendar action",
            status="open",
            deadline=datetime(2026, 11, 26, 12),
            is_calendar_event=True,
        )
        self.session.add(calendar_action)
        self.session.flush()
        self.session.add(ActionProgress(action_id=calendar_action.id, note="Calendar progress"))
        self.session.commit()
        self.session.expire_all()

        statement_count = [0]

        def count_statement(*_args):
            statement_count[0] += 1

        event.listen(self.engine, "before_cursor_execute", count_statement)
        try:
            rows = calendar_events(
                self.session,
                1,
                datetime(2026, 11, 26),
                datetime(2026, 11, 27),
            )
            self.assertEqual(rows[0].feedback.id, self.feedback[0].id)
            self.assertEqual(rows[0].progress_updates[0].note, "Calendar progress")
        finally:
            event.remove(self.engine, "before_cursor_execute", count_statement)

        self.assertEqual(len(rows), 1)
        self.assertEqual(statement_count[0], 2)

    def test_action_tracking_summary_uses_same_counts_with_optimized_ensure_path(self):
        list_actions(self.session, 1, tracked_only=True)
        rows = list_actions(self.session, 1, tracked_only=True)
        rows[0].status = "in_progress"
        self.session.commit()

        self.assertEqual(
            action_summary(self.session, 1, optimize_tracking=True),
            {"total_actions": 2, "pending": 1, "in_progress": 1, "resolved": 0},
        )

    def test_summary_counts_standalone_statuses_without_counting_calendar_or_legacy_actions(self):
        linked_pending = create_action(
            self.session,
            ActionCreate(title="Linked pending", feedback_id=self.feedback[0].id),
            1,
        )
        linked_completed = create_action(
            self.session,
            ActionCreate(title="Linked completed", feedback_id=self.feedback[1].id),
            1,
        )
        linked_completed.status = "completed"
        standalone = [
            Action(business_id=1, title="Standalone pending", status="pending"),
            Action(business_id=1, title="Standalone in progress", status="in_progress"),
            Action(business_id=1, title="Standalone completed", status="completed"),
        ]
        calendar_action = Action(
            business_id=1,
            title="Calendar event",
            status="in_progress",
            is_calendar_event=True,
        )
        self.session.add_all([*standalone, calendar_action])
        self.session.commit()
        feedback_before = [
            (item.id, item.status, item.sentiment, item.priority_score)
            for item in self.session.query(Feedback).filter_by(business_id=1).order_by(Feedback.id)
        ]

        self.assertEqual(
            action_summary(self.session, 1, include_standalone=True),
            {"total_actions": 5, "pending": 2, "in_progress": 1, "resolved": 2},
        )
        self.assertEqual(linked_pending.status, "open")
        self.assertEqual(
            [
                (item.id, item.status, item.sentiment, item.priority_score)
                for item in self.session.query(Feedback).filter_by(business_id=1).order_by(Feedback.id)
            ],
            feedback_before,
        )

    def test_changing_standalone_status_updates_action_summary(self):
        action = create_action(
            self.session,
            ActionCreate(title="Standalone status transition"),
            1,
        )
        self.assertEqual(
            action_summary(self.session, 1, include_standalone=True),
            {"total_actions": 3, "pending": 3, "in_progress": 0, "resolved": 0},
        )

        updated = update_action(
            self.session,
            action,
            ActionUpdate(status="In Progress"),
            1,
        )
        self.assertIsNone(updated.feedback_id)
        self.assertEqual(
            action_summary(self.session, 1, include_standalone=True),
            {"total_actions": 3, "pending": 2, "in_progress": 1, "resolved": 0},
        )

    def test_create_action_without_feedback_stores_null_feedback_id(self):
        data = ActionCreate(title="Independent action", description="No feedback link")

        created = create_action(self.session, data, 1)
        stored = self.session.query(Action).filter(Action.id == created.id).one()

        self.assertIsNone(stored.feedback_id)
        self.assertEqual(stored.title, "Independent action")
        self.assertEqual(stored.status, "open")

    def test_action_api_creates_lists_opens_and_edits_standalone_action(self):
        api_engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(api_engine)
        ApiSession = sessionmaker(bind=api_engine, autoflush=False)
        setup_session = ApiSession()
        business = Business(name="standalone-action-api-test")
        setup_session.add(business)
        setup_session.flush()
        feedback = Feedback(
            business_id=business.id,
            customer_name="Unchanged feedback",
            message="Keep this feedback untouched.",
            status="new",
        )
        setup_session.add(feedback)
        setup_session.commit()
        business_id = business.id
        feedback_id = feedback.id
        before_feedback = (feedback.customer_name, feedback.message, feedback.status)
        setup_session.close()

        api = FastAPI()
        api.include_router(actions_router)

        def override_db():
            db = ApiSession()
            try:
                yield db
            finally:
                db.close()

        api.dependency_overrides[get_db] = override_db
        api.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            business_id=business_id,
            id=1,
        )
        try:
            with TestClient(api) as client:
                linked = client.post("/api/actions/", json={
                    "title": "Linked action",
                    "description": "Existing linked creation still works.",
                    "feedback_id": feedback_id,
                })
                self.assertEqual(linked.status_code, 201, linked.text)
                self.assertEqual(linked.json()["feedback_id"], feedback_id)
                self.assertEqual(linked.json()["feedback_count"], 1)

                summary_before = client.get("/api/actions/summary").json()
                created = client.post("/api/actions/", json={
                    "title": "Standalone action",
                    "description": "No feedback link is required.",
                    "feedback_id": None,
                })
                self.assertEqual(created.status_code, 201, created.text)
                action_data = created.json()
                self.assertIsNone(action_data["feedback_id"])
                self.assertEqual(action_data["feedback_count"], 0)
                standalone_id = action_data["id"]

                listed = client.get("/api/actions/?tracked_only=true")
                self.assertEqual(listed.status_code, 200, listed.text)
                by_id = {item["id"]: item for item in listed.json()}
                self.assertIn(standalone_id, by_id)
                self.assertIsNone(by_id[standalone_id]["feedback_id"])
                self.assertEqual(by_id[standalone_id]["feedback_count"], 0)

                viewed = client.get(f"/api/actions/{standalone_id}")
                self.assertEqual(viewed.status_code, 200, viewed.text)
                self.assertIsNone(viewed.json()["feedback_id"])

                updated = client.put(f"/api/actions/{standalone_id}", json={
                    "title": "Edited standalone action",
                    "description": "Still independent.",
                    "status": "In Progress",
                })
                self.assertEqual(updated.status_code, 200, updated.text)
                self.assertEqual(updated.json()["title"], "Edited standalone action")
                self.assertIsNone(updated.json()["feedback_id"])
                self.assertEqual(updated.json()["feedback_count"], 0)
                self.assertEqual(updated.json()["status"], "in_progress")

                filtered = client.get(
                    "/api/actions/?tracked_only=true&status=in_progress&search=Edited"
                )
                self.assertEqual(filtered.status_code, 200, filtered.text)
                self.assertEqual([item["id"] for item in filtered.json()], [standalone_id])

                summary_after = client.get("/api/actions/summary").json()
                self.assertEqual(
                    summary_before,
                    {"total_actions": 1, "pending": 1, "in_progress": 0, "resolved": 0},
                )
                self.assertEqual(
                    summary_after,
                    {"total_actions": 2, "pending": 1, "in_progress": 1, "resolved": 0},
                )

            check_session = ApiSession()
            saved_feedback = check_session.query(Feedback).filter_by(id=feedback_id).one()
            self.assertEqual(
                (saved_feedback.customer_name, saved_feedback.message, saved_feedback.status),
                before_feedback,
            )
            self.assertEqual(
                check_session.query(Feedback).filter_by(business_id=business_id).count(),
                1,
            )
            saved_action = check_session.query(Action).filter_by(id=standalone_id).one()
            self.assertIsNone(saved_action.feedback_id)
            check_session.close()
        finally:
            api.dependency_overrides.clear()
            Base.metadata.drop_all(api_engine)
            api_engine.dispose()

    def test_create_action_with_feedback_still_stores_the_feedback_link(self):
        data = ActionCreate(
            title="Feedback-linked action",
            description="Keep direct feedback association",
            feedback_id=self.feedback[0].id,
        )

        created = create_action(self.session, data, 1)
        stored = self.session.query(Action).filter(Action.id == created.id).one()

        self.assertEqual(stored.feedback_id, self.feedback[0].id)

    def test_status_change_updates_one_feedback_action_and_unique_feedback_summary(self):
        actions = list_actions(self.session, 1, tracked_only=True)
        update_action(self.session, actions[0], ActionUpdate(status="In Progress"), 1)
        refreshed = self.session.query(Action).filter(Action.id == actions[1].id).one()

        self.assertEqual(actions[0].status, "in_progress")
        self.assertEqual(refreshed.status, "open")
        self.assertEqual(
            action_summary(self.session, 1),
            {"total_actions": 2, "pending": 1, "in_progress": 1, "resolved": 0},
        )

    def test_action_update_can_remove_an_individual_feedback_link(self):
        action = list_actions(self.session, 1, tracked_only=True)[0]
        updated = update_action(self.session, action, ActionUpdate(feedback_id=None), 1)
        self.assertIsNone(updated.feedback_id)


if __name__ == "__main__":
    unittest.main()
