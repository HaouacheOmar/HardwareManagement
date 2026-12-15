"""Tests unitaires du socle technique (sans accès base de données)."""

import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from django.http import HttpResponse
from django.test import SimpleTestCase, override_settings
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory
from rest_framework_simplejwt.exceptions import InvalidToken
from rest_framework_simplejwt.settings import api_settings as jwt_settings
from rest_framework_simplejwt.utils import get_md5_hash_password

from apps.core.authentication import CookieJWTAuthentication, enforce_csrf
from apps.core.cookies import clear_auth_cookies, set_auth_cookies
from apps.core.error_logging import log_failed_operation
from apps.core.exceptions import (
    ServiceITRequisError,
    StockInsuffisantError,
    TransitionStatutInvalideError,
    custom_exception_handler,
)
from apps.core.pagination import StandardResultsSetPagination


@override_settings(
    JWT_AUTH_COOKIE="parc_access_token",
    JWT_REFRESH_COOKIE="parc_refresh_token",
    JWT_REFRESH_COOKIE_PATH="/api/v1/auth/",
    AUTH_COOKIE_SECURE=False,
)
class AuthCookieTests(SimpleTestCase):
    def test_access_cookie_is_httponly_and_root_scoped(self):
        response = HttpResponse()
        set_auth_cookies(response, access_token="access", refresh_token="refresh")

        cookie = response.cookies["parc_access_token"]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["path"], "/")

    def test_refresh_cookie_is_restricted_to_auth_path(self):
        response = HttpResponse()
        set_auth_cookies(response, access_token="access", refresh_token="refresh")

        cookie = response.cookies["parc_refresh_token"]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["path"], "/api/v1/auth/")

    def test_clear_auth_cookies_expires_both_cookies(self):
        response = HttpResponse()
        clear_auth_cookies(response)

        self.assertEqual(response.cookies["parc_access_token"]["max-age"], 0)
        self.assertEqual(response.cookies["parc_refresh_token"]["max-age"], 0)


class CookieJWTAuthenticationTests(SimpleTestCase):
    def _authentication_with_user(self, user):
        authentication = CookieJWTAuthentication()
        authentication.user_model = MagicMock()
        authentication.user_model.DoesNotExist = type("DoesNotExist", (Exception,), {})
        authentication.user_model.objects.get.return_value = user
        return authentication

    def test_active_user_is_returned(self):
        password_hash = "pbkdf2_sha256$600000$salt$hash"
        user = MagicMock(est_actif=True, password=password_hash)
        authentication = self._authentication_with_user(user)

        resolved = authentication.get_user(
            {
                "user_id": 1,
                jwt_settings.REVOKE_TOKEN_CLAIM: get_md5_hash_password(password_hash),
            }
        )

        self.assertIs(resolved, user)

    def test_inactive_user_is_rejected(self):
        user = MagicMock(est_actif=False)
        authentication = self._authentication_with_user(user)

        with self.assertRaises(AuthenticationFailed) as ctx:
            authentication.get_user({"user_id": 1})

        self.assertEqual(ctx.exception.detail.code, "account_disabled")

    def test_token_without_user_id_is_rejected(self):
        authentication = self._authentication_with_user(MagicMock())

        with self.assertRaises(InvalidToken):
            authentication.get_user({})

    def test_mutating_request_without_csrf_is_rejected(self):
        factory = APIRequestFactory(enforce_csrf_checks=True)
        request = Request(factory.post("/api/v1/inventory/dotations/"))

        with self.assertRaises(PermissionDenied):
            enforce_csrf(request)


class PaginationTests(SimpleTestCase):
    def test_envelope_contains_expected_keys(self):
        paginator = StandardResultsSetPagination()
        request = Request(APIRequestFactory().get("/?page=1"))

        page = paginator.paginate_queryset(list(range(25)), request)
        response = paginator.get_paginated_response(page)

        self.assertEqual(response.data["count"], 25)
        self.assertEqual(response.data["page"], 1)
        self.assertEqual(response.data["page_size"], 20)
        self.assertEqual(len(response.data["results"]), 20)

    def test_page_size_query_param_is_capped(self):
        paginator = StandardResultsSetPagination()
        request = Request(APIRequestFactory().get("/?page_size=500"))

        page = paginator.paginate_queryset(list(range(150)), request)

        self.assertEqual(len(page), 100)


class BusinessErrorHandlerTests(SimpleTestCase):
    def _handle(self, exc):
        return custom_exception_handler(exc, {"request": None})

    def test_stock_insuffisant_maps_to_409(self):
        response = self._handle(StockInsuffisantError("Stock épuisé."))

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data, {"detail": "Stock épuisé.", "code": "stock_insuffisant"})

    def test_transition_invalide_maps_to_409(self):
        response = self._handle(TransitionStatutInvalideError())

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "transition_statut_invalide")

    def test_service_it_requis_maps_to_403(self):
        response = self._handle(ServiceITRequisError())

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.data["code"], "service_it_requis")

    def test_custom_code_overrides_default(self):
        response = self._handle(StockInsuffisantError("0 restant", code="stock_zero"))

        self.assertEqual(response.data["code"], "stock_zero")


class ErrorLoggingTests(SimpleTestCase):
    def _request(self, *, method="POST", url_name="type-cons-list-create"):
        factory = APIRequestFactory()
        request = Request(
            factory.post(
                "/api/v1/catalog/types-consommable/",
                {"designation": "Toner", "password": "Secret123!"},
                format="json",
            )
        )
        request.resolver_match = SimpleNamespace(url_name=url_name)
        return request

    def test_fichier_nomme_operation_code_et_date(self):
        with tempfile.TemporaryDirectory() as directory:
            with override_settings(ERROR_LOG_DIR=Path(directory)):
                path = log_failed_operation(
                    StockInsuffisantError("Stock épuisé."),
                    request=self._request(),
                    status_code=409,
                    response_data={"detail": "Stock épuisé.", "code": "stock_insuffisant"},
                )

            self.assertIsNotNone(path)
            assert path is not None
            self.assertEqual(path.parent, Path(directory))
            self.assertRegex(
                path.name,
                r"^AJOUTE_TYPE_CONSOMABLE_409_\d{2}-\d{2}-\d{4}\.txt$",
            )
            content = path.read_text(encoding="utf-8")
            self.assertIn("AJOUTE_TYPE_CONSOMABLE", content)
            self.assertIn("Stock épuisé.", content)
            self.assertIn("stock_insuffisant", content)
            # Les données sensibles ne doivent jamais apparaître en clair.
            self.assertNotIn("Secret123!", content)
            self.assertIn("***", content)

    def test_echecs_meme_jour_completes_dans_le_meme_fichier(self):
        with tempfile.TemporaryDirectory() as directory:
            with override_settings(ERROR_LOG_DIR=Path(directory)):
                first = log_failed_operation(
                    StockInsuffisantError("Premier échec."),
                    request=self._request(),
                    status_code=409,
                    response_data={"detail": "Premier échec."},
                )
                second = log_failed_operation(
                    StockInsuffisantError("Second échec."),
                    request=self._request(),
                    status_code=409,
                    response_data={"detail": "Second échec."},
                )

            self.assertEqual(first, second)
            content = first.read_text(encoding="utf-8")
            self.assertIn("Premier échec.", content)
            self.assertIn("Second échec.", content)
