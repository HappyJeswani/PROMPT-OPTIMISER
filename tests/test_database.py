import os
import unittest
from unittest.mock import patch

from sqlalchemy.engine import URL

from database import build_database_url


class DatabaseConfigurationTests(unittest.TestCase):
    def test_defaults_to_local_sqlite_outside_production(self):
        with patch.dict(os.environ, {"APP_ENV": "development"}, clear=True):
            database_url = build_database_url()

        self.assertIsInstance(database_url, URL)
        self.assertEqual(database_url.get_backend_name(), "sqlite")
        self.assertTrue(database_url.database.endswith("gateway.db"))

    def test_accepts_neon_postgresql_url_with_psycopg_driver(self):
        database_url = build_database_url(
            "postgresql://gateway:secret@db.example/neondb?sslmode=require"
        )

        self.assertEqual(database_url.drivername, "postgresql+psycopg")
        self.assertEqual(database_url.host, "db.example")
        self.assertEqual(database_url.query["sslmode"], "require")

    def test_normalizes_legacy_postgres_scheme(self):
        database_url = build_database_url("postgres://gateway:secret@db.example/neondb")

        self.assertEqual(database_url.drivername, "postgresql+psycopg")

    def test_requires_persistent_database_in_production(self):
        with patch.dict(os.environ, {"APP_ENV": "production"}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "DATABASE_URL"):
                build_database_url()


if __name__ == "__main__":
    unittest.main()
