import unittest
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Business, BusinessSettings, Feedback, User
from app.routers.settings import update_business_profile, update_settings
from app.schemas.settings import BusinessProfileUpdate, SettingsUpdate
from app.security import hash_password
from app.services.analysis_service import refresh_business_feedback_priorities
from app.services.user_service import authenticate_user


class SettingsFunctionalityTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine)
        self.session = sessionmaker(bind=self.engine, autoflush=False)()
        self.business = Business(name="Settings test business", email="old@example.com")
        self.session.add(self.business)
        self.session.flush()
        self.user = User(
            business_id=self.business.id,
            username="Settings user",
            email="old@example.com",
            password_hash=hash_password("test-password"),
            role="staff",
        )
        self.other_business = Business(name="Other settings business")
        self.session.add(self.other_business)
        self.session.flush()
        self.other_user = User(
            business_id=self.other_business.id,
            username="Other user",
            email="Used@Example.com",
            password_hash=hash_password("test-password"),
            role="staff",
        )
        self.settings = BusinessSettings(
            business_id=self.business.id,
            feedback_sources=["Email", "Files"],
            feedback_categories=["Bug", "Feature", "UX", "Pricing", "Support", "Performance", "Other"],
        )
        self.session.add_all([self.user, self.other_user, self.settings])
        self.session.commit()

    def tearDown(self):
        self.session.close()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def test_profile_email_updates_business_contact_and_login_email(self):
        payload = BusinessProfileUpdate(
            username="Updated user",
            name="Updated business",
            business_type="Startup",
            email="  NEW@Example.com  ",
        )
        result = update_business_profile(payload, self.session, self.user)

        self.assertEqual(result["business_email"], "new@example.com")
        self.assertEqual(self.user.email, "new@example.com")
        self.assertEqual(self.business.email, "new@example.com")
        self.assertIsNotNone(authenticate_user(self.session, "NEW@example.com", "test-password"))
        self.assertIsNone(authenticate_user(self.session, "old@example.com", "test-password"))
        self.assertEqual(self.business.name, "Updated business")

    def test_duplicate_login_email_is_rejected_without_changing_profile(self):
        payload = BusinessProfileUpdate(
            username="Updated user",
            name="Updated business",
            email="USED@example.com",
        )

        with self.assertRaises(HTTPException) as error:
            update_business_profile(payload, self.session, self.user)

        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(self.user.email, "old@example.com")
        self.assertEqual(self.business.name, "Settings test business")

    def test_non_email_profile_edits_preserve_divergent_login_email(self):
        self.user.email = "login@example.com"
        self.business.email = "contact@example.com"
        self.session.commit()

        payload = BusinessProfileUpdate(
            username="Updated user",
            name="Updated business",
            email="CONTACT@example.com",
        )
        update_business_profile(payload, self.session, self.user)

        self.assertEqual(self.user.email, "login@example.com")
        self.assertEqual(self.business.email, "contact@example.com")
        self.assertEqual(self.business.name, "Updated business")

    def test_email_change_syncs_business_contact_and_login_from_divergent_state(self):
        self.user.email = "login@example.com"
        self.business.email = "contact@example.com"
        self.session.commit()

        payload = BusinessProfileUpdate(
            username="Settings user",
            name="Settings test business",
            email="new@example.com",
        )
        update_business_profile(payload, self.session, self.user)

        self.assertEqual(self.user.email, "new@example.com")
        self.assertEqual(self.business.email, "new@example.com")

    def test_invalid_email_is_rejected_by_profile_schema(self):
        with self.assertRaises(ValidationError):
            BusinessProfileUpdate(
                username="Updated user",
                name="Updated business",
                email="not-an-email",
            )

    def test_only_changed_priority_preferences_trigger_recalculation(self):
        with patch("app.routers.settings.refresh_business_feedback_priorities") as refresh:
            update_settings(
                SettingsUpdate(feedback_sources=["Email"]),
                self.session,
                self.user,
            )
            update_settings(
                SettingsUpdate(notify_action_deadline=True),
                self.session,
                self.user,
            )
            refresh.assert_not_called()

            update_settings(
                SettingsUpdate(priority_recency=False),
                self.session,
                self.user,
            )
            refresh.assert_called_once_with(self.session, self.business.id, recalculate_severity=False)

            update_settings(
                SettingsUpdate(priority_customer_impact=False),
                self.session,
                self.user,
            )
            self.assertEqual(refresh.call_count, 2)
            self.assertEqual(refresh.call_args.kwargs, {"recalculate_severity": True})

    def test_customer_impact_preference_recalculates_existing_severity(self):
        feedback = Feedback(
            business_id=self.business.id,
            customer_name="Customer",
            customer_email="customer@example.com",
            message="The app is broken and frustrating.",
            sentiment="Negative",
            sentiment_score=-0.65,
            category="Bug",
            severity_score=5.4,
            priority_score=5.4,
            status="new",
        )
        self.session.add(feedback)
        self.session.commit()

        self.settings.priority_customer_impact = False
        self.session.commit()
        refresh_business_feedback_priorities(
            self.session,
            self.business.id,
            recalculate_severity=True,
        )

        self.assertEqual(feedback.severity_score, 5.0)
        self.assertLess(feedback.priority_score, 5.4)


if __name__ == "__main__":
    unittest.main()
