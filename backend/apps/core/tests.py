"""Tests unitaires du socle technique (sans accès base de données)."""

import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.apps import apps
from django.conf import settings
from django.db.models import JSONField
from django.http import HttpResponse
from django.test import SimpleTestCase, override_settings
from django.utils.csp import CSP
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory
from rest_framework_simplejwt.exceptions import InvalidToken
from rest_framework_simplejwt.settings import api_settings as jwt_settings
from rest_framework_simplejwt.utils import get_md5_hash_password

from apps.core.authentication import CookieJWTAuthentication, enforce_csrf
from apps.core.cookies import clear_auth_cookies, set_auth_cookies
from apps.core.date_filters import parse_date_range
from apps.core.error_logging import log_failed_operation
from apps.core.exceptions import (
    BusinessLogicError,
    ServiceITRequisError,
    StockInsuffisantError,
    TransitionStatutInvalideError,
    custom_exception_handler,
)
from apps.core.fields import JSONTextField
from apps.core.pagination import StandardResultsSetPagination
from apps.core.views import ApiDocsView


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


class SecurityHeadersTests(SimpleTestCase):
    def test_cookies_de_session_sont_httponly_et_samesite_lax(self):
        self.assertTrue(settings.SESSION_COOKIE_HTTPONLY)
        self.assertEqual(settings.SESSION_COOKIE_SAMESITE, "Lax")
        self.assertEqual(settings.CSRF_COOKIE_SAMESITE, "Lax")
        # Le front React doit pouvoir lire csrftoken pour le double-submit.
        self.assertFalse(settings.CSRF_COOKIE_HTTPONLY)

    def test_csp_middleware_emet_la_politique_configuree(self):
        expected = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
            "img-src 'self' data:; "
            "font-src 'self' data: https://fonts.gstatic.com; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "object-src 'none'"
        )
        csp_config = {
            "default-src": [CSP.SELF],
            "script-src": [CSP.SELF, CSP.UNSAFE_INLINE, "https://cdn.jsdelivr.net"],
            "style-src": [
                CSP.SELF,
                CSP.UNSAFE_INLINE,
                "https://cdn.jsdelivr.net",
                "https://fonts.googleapis.com",
            ],
            "img-src": [CSP.SELF, "data:"],
            "font-src": [CSP.SELF, "data:", "https://fonts.gstatic.com"],
            "connect-src": [CSP.SELF],
            "frame-ancestors": [CSP.NONE],
            "base-uri": [CSP.SELF],
            "object-src": [CSP.NONE],
        }

        with override_settings(SECURE_CSP=csp_config, API_DOCS_ENABLED=True), patch.object(
            ApiDocsView, "permission_classes", []
        ):
            response = self.client.get("/api/docs/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Content-Security-Policy"], expected)


class CookieJWTAuthenticationTests(SimpleTestCase):
    def _authentication_with_user(self, user):
        authentication = CookieJWTAuthentication()
        authentication.user_model = MagicMock()
        authentication.user_model.DoesNotExist = type("DoesNotExist", (Exception,), {})
        authentication.user_model.objects.select_related.return_value.get.return_value = user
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

    def test_fichier_archive_quand_la_taille_limite_est_atteinte(self):
        with tempfile.TemporaryDirectory() as directory:
            with override_settings(
                ERROR_LOG_DIR=Path(directory),
                ERROR_LOG_MAX_BYTES=100,
            ):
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

            assert first is not None
            backup = first.with_name(f"{first.name}.1")
            self.assertEqual(second, first)
            self.assertTrue(backup.exists())
            self.assertIn("Premier échec.", backup.read_text(encoding="utf-8"))
            self.assertIn("Second échec.", first.read_text(encoding="utf-8"))
            self.assertNotIn("Premier échec.", first.read_text(encoding="utf-8"))

    def test_purge_des_fichiers_plus_anciens_que_la_retention(self):
        import os

        with tempfile.TemporaryDirectory() as directory:
            old_file = Path(directory) / "ANCIENNE_409_01-01-2020.txt"
            old_file.write_text("ancien", encoding="utf-8")
            old_timestamp = 1_600_000_000
            os.utime(old_file, (old_timestamp, old_timestamp))

            with override_settings(
                ERROR_LOG_DIR=Path(directory),
                ERROR_LOG_RETENTION_DAYS=1,
            ):
                path = log_failed_operation(
                    StockInsuffisantError("Échec récent."),
                    request=self._request(),
                    status_code=409,
                    response_data={"detail": "Échec récent."},
                )

            self.assertIsNotNone(path)
            self.assertFalse(old_file.exists())
            assert path is not None
            self.assertTrue(path.exists())


class JSONTextFieldTests(SimpleTestCase):
    def test_no_server_side_json_feature_is_required(self):
        """SQL Server 2012 n'a ni JSONField ni ISJSON."""
        connection = SimpleNamespace(
            data_type_check_constraints={"JSONField": "(ISJSON (%(column)s) = 1)"},
        )
        field = JSONTextField(default=dict)
        field.set_attributes_from_name("donnees")

        self.assertIsNone(field.db_check(connection))
        self.assertEqual(field._check_supported(["default"]), [])

    def test_project_models_only_use_the_compatible_field(self):
        for model in apps.get_models():
            if not model.__module__.startswith("apps."):
                continue
            for field in model._meta.local_fields:
                if isinstance(field, JSONField):
                    self.assertIsInstance(field, JSONTextField, f"{model}.{field.name}")


class DateFiltersTests(SimpleTestCase):
    def test_plage_vide_renvoie_none(self):
        self.assertEqual(parse_date_range({}), (None, None))
        self.assertEqual(parse_date_range({"date_debut": "", "date_fin": ""}), (None, None))

    def test_plage_valide(self):
        debut, fin = parse_date_range(
            {"date_debut": "2026-05-01", "date_fin": "2026-05-31"}
        )
        self.assertEqual(str(debut), "2026-05-01")
        self.assertEqual(str(fin), "2026-05-31")

    def test_format_invalide_leve_date_invalide(self):
        with self.assertRaises(BusinessLogicError) as ctx:
            parse_date_range({"date_debut": "10/05/2026"})
        self.assertEqual(ctx.exception.code, "date_invalide")

    def test_dates_hors_calendrier_levent_date_invalide(self):
        for valeur in ("2026-13-99", "2026-99-99", "2026-02-30", "2026-01-32"):
            with self.subTest(valeur=valeur):
                with self.assertRaises(BusinessLogicError) as ctx:
                    parse_date_range({"date_debut": valeur})
                self.assertEqual(ctx.exception.code, "date_invalide")
                self.assertEqual(ctx.exception.status_code, 400)

    def test_periode_inversee_leve_periode_invalide(self):
        with self.assertRaises(BusinessLogicError) as ctx:
            parse_date_range({"date_debut": "2026-05-31", "date_fin": "2026-05-01"})
        self.assertEqual(ctx.exception.code, "periode_invalide")
