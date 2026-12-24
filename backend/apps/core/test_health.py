"""Tests de la sonde de disponibilité /healthz/."""

from unittest.mock import patch

from django.test import TestCase


class HealthCheckTests(TestCase):
    def test_healthz_returns_ok_when_dependencies_are_available(self):
        for url in ("/healthz", "/healthz/"):
            with self.subTest(url=url):
                response = self.client.get(url)

                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response.json(),
                    {"status": "ok", "checks": {"database": "ok", "cache": "ok"}},
                )

    def test_healthz_returns_503_when_database_is_unavailable(self):
        with patch("apps.core.views._check_database", return_value=False):
            response = self.client.get("/healthz/")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["status"], "error")
        self.assertEqual(response.json()["checks"]["database"], "error")
        self.assertEqual(response.json()["checks"]["cache"], "ok")

    def test_healthz_returns_503_when_cache_is_unavailable(self):
        with patch("apps.core.views._check_cache", return_value=False):
            response = self.client.get("/healthz/")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["status"], "error")
        self.assertEqual(response.json()["checks"]["cache"], "error")
        self.assertEqual(response.json()["checks"]["database"], "ok")

    def test_healthz_rejects_post(self):
        response = self.client.post("/healthz/")

        self.assertEqual(response.status_code, 405)

    def test_healthz_does_not_require_authentication(self):
        response = self.client.get("/healthz/")

        self.assertEqual(response.status_code, 200)
