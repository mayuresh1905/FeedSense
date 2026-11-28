from __future__ import annotations

import unittest
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Action, ActionProgress, Business, BusinessSettings, Feedback, SimilarGroup, User
from app.schemas.action import ActionCreate, ActionUpdate
from app.services.action_service import action_summary, calendar_events, create_action, deadline_notifications, ensure_feedback_actions, get_action, list_actions, serialize_action_response, update_action
from app.routers.actions import view_actions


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

    def test_create_action_without_feedback_stores_null_feedback_id(self):
        data = ActionCreate(title="Independent action", description="No feedback link")

        created = create_action(self.session, data, 1)
        stored = self.session.query(Action).filter(Action.id == created.id).one()

        self.assertIsNone(stored.feedback_id)
        self.assertEqual(stored.title, "Independent action")
        self.assertEqual(stored.status, "open")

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

    def test_action_update_cannot_remove_the_individual_feedback_link(self):
        action = list_actions(self.session, 1, tracked_only=True)[0]
        with self.assertRaisesRegex(ValueError, "must remain linked"):
            update_action(self.session, action, ActionUpdate(feedback_id=None), 1)


if __name__ == "__main__":
    unittest.main()
