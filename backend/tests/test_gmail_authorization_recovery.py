from __future__ import annotations

import base64
import hashlib
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.models import Business, Feedback, GmailAuthorization, GmailOAuthState, ResponseDraft, User
from app.routers.responses import router as responses_router
from app.security import get_current_user
from app.services import gmail_service


class GmailAuthorizationRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        self.db = self.Session()
        self.db.add(Business(id=1, name="Gmail authorization test"))
        self.db.flush()
        self.user = User(
            id=1,
            business_id=1,
            username="Test User",
            email="test@example.com",
            password_hash="unused-test-hash",
        )
        self.feedback = Feedback(
            id=1,
            business_id=1,
            customer_name="Test Customer",
            customer_email="customer@example.com",
            message="A test feedback message",
        )
        self.draft = ResponseDraft(
            id=1,
            business_id=1,
            feedback_id=1,
            created_by=1,
            tone="professional",
            content="A test response",
            status="approved",
        )
        self.old_ciphertext = "invalid-old-key-ciphertext"
        self.authorization = GmailAuthorization(
            id=1,
            business_id=1,
            authorized_by=1,
            encrypted_refresh_token=self.old_ciphertext,
        )
        self.db.add_all([self.user, self.feedback, self.draft, self.authorization])
        self.db.commit()
        self.encryption_key = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def _patch_oauth_config(self):
        return (
            patch.object(gmail_service, "GOOGLE_CLIENT_ID", "test-client-id"),
            patch.object(gmail_service, "GOOGLE_CLIENT_SECRET", "test-client-secret"),
            patch.object(gmail_service, "GOOGLE_REDIRECT_URI", "https://example.test/callback"),
            patch.object(gmail_service, "GOOGLE_TOKEN_ENCRYPTION_KEY", self.encryption_key),
        )

    def _create_test_client(self):
        api = FastAPI()
        api.include_router(responses_router)

        def override_db():
            db = self.Session()
            try:
                yield db
            finally:
                db.close()

        api.dependency_overrides[get_db] = override_db
        api.dependency_overrides[get_current_user] = lambda: self.user
        return TestClient(api), api

    def _add_oauth_state(self, raw_state: str):
        self.db.add(GmailOAuthState(
            state_hash=hashlib.sha256(raw_state.encode("ascii")).hexdigest(),
            business_id=1,
            user_id=1,
            feedback_id=1,
            response_draft_id=1,
            expires_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=10),
        ))
        self.db.commit()

    def test_api_returns_reauthorization_signal_and_preserves_old_record(self):
        client, api = self._create_test_client()
        try:
            with self._patch_oauth_config()[0], self._patch_oauth_config()[1], \
                    self._patch_oauth_config()[2], self._patch_oauth_config()[3], \
                    client:
                response = client.post("/api/feedback/1/responses/1/approve", json={})
            self.assertEqual(response.status_code, 409, response.text)
            self.assertEqual(response.json()["detail"], "GMAIL_AUTHORIZATION_REQUIRED")
            self.db.expire_all()
            stored = self.db.query(GmailAuthorization).filter_by(business_id=1).one()
            self.assertEqual(stored.encrypted_refresh_token, self.old_ciphertext)
        finally:
            api.dependency_overrides.clear()

    def test_failed_oauth_exchange_does_not_replace_old_authorization(self):
        self._add_oauth_state("failed-oauth-state")
        patches = self._patch_oauth_config()
        with patches[0], patches[1], patches[2], patches[3], \
                patch.object(gmail_service, "_google_json_request", side_effect=gmail_service.GmailServiceError("OAuth exchange failed")):
            with self.assertRaises(gmail_service.GmailServiceError):
                gmail_service.complete_authorization(self.db, "failed-oauth-state", "test-code")

        self.db.expire_all()
        stored = self.db.query(GmailAuthorization).filter_by(business_id=1).one()
        self.assertEqual(stored.encrypted_refresh_token, self.old_ciphertext)

    def test_successful_oauth_exchange_replaces_old_authorization(self):
        self._add_oauth_state("successful-oauth-state")
        patches = self._patch_oauth_config()
        with patches[0], patches[1], patches[2], patches[3], \
                patch.object(gmail_service, "_google_json_request", return_value={
                    "scope": gmail_service.SEND_SCOPE,
                    "refresh_token": "new-refresh-token",
                }):
            state = gmail_service.complete_authorization(self.db, "successful-oauth-state", "test-code")

        self.assertEqual(state["business_id"], 1)
        self.db.expire_all()
        stored = self.db.query(GmailAuthorization).filter_by(business_id=1).one()
        self.assertNotEqual(stored.encrypted_refresh_token, self.old_ciphertext)
        with patches[3]:
            self.assertEqual(gmail_service._decrypt_refresh_token(stored.encrypted_refresh_token), "new-refresh-token")


if __name__ == "__main__":
    unittest.main()
