import unittest

from app.config import build_database_connect_args, build_database_url
from app.database import engine


class DatabaseConfigurationTests(unittest.TestCase):
    def test_database_url_encodes_credentials_and_masks_password(self):
        url = build_database_url(
            host="db.example.test",
            port="4000",
            username="user@example",
            password="secret:/? value",
            database="feedsense",
        )

        self.assertEqual(url.drivername, "mysql+pymysql")
        self.assertEqual(url.host, "db.example.test")
        self.assertEqual(url.port, 4000)
        self.assertEqual(url.username, "user@example")
        self.assertEqual(url.password, "secret:/? value")
        self.assertEqual(url.database, "feedsense")
        self.assertNotIn("secret:/? value", str(url))
        self.assertNotIn("secret:/? value", url.render_as_string(hide_password=True))

    def test_tls_disabled_preserves_default_driver_connection_options(self):
        self.assertEqual(build_database_connect_args(False, None), {})

    def test_tls_enables_certificate_and_hostname_verification(self):
        self.assertEqual(
            build_database_connect_args(True, None),
            {"ssl_verify_cert": True, "ssl_verify_identity": True},
        )

    def test_tls_can_use_an_optional_ca_certificate(self):
        self.assertEqual(
            build_database_connect_args(True, "C:/certs/tidb-ca.pem"),
            {
                "ssl_verify_cert": True,
                "ssl_verify_identity": True,
                "ssl_ca": "C:/certs/tidb-ca.pem",
            },
        )

    def test_engine_pool_checks_and_recycles_connections(self):
        self.assertTrue(engine.pool._pre_ping)
        self.assertEqual(engine.pool._recycle, 300)


if __name__ == "__main__":
    unittest.main()
