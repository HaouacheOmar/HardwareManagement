"""Tests d'intégration REST de l'organisation et de l'authentification."""

import time
from unittest.mock import patch

from django.conf import settings
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework.throttling import ScopedRateThrottle

from apps.organization import services
from apps.organization.models import Employe, Role

STRONG_PASSWORD = "Str0ng-Passw0rd!2026"


class OrganizationAPITestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.it = services.creer_departement(
            nom_departement="Informatique",
            code_departement="IT",
            est_service_it=True,
        )
        self.rh = services.creer_departement(
            nom_departement="Ressources Humaines",
            code_departement="RH",
        )
        self.admin = services.creer_employe(
            email="admin@example.com",
            password=STRONG_PASSWORD,
            nom="Admin",
            prenom="It",
            departement=self.it,
            role=Role.ADMIN_IT,
        )
        self.employe = services.creer_employe(
            email="employe@example.com",
            password=STRONG_PASSWORD,
            nom="Employe",
            prenom="Rh",
            departement=self.rh,
            role=Role.EMPLOYE,
        )

    def login(self, email="admin@example.com", password=STRONG_PASSWORD):
        return self.client.post(
            "/api/v1/auth/login/",
            {"email": email, "password": password},
            format="json",
        )


class AuthenticationAPITests(OrganizationAPITestCase):
    def test_login_sets_httponly_cookies(self):
        response = self.login()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["email"], "admin@example.com")
        self.assertIn(settings.JWT_AUTH_COOKIE, response.cookies)
        self.assertTrue(response.cookies[settings.JWT_AUTH_COOKIE]["httponly"])
        self.assertIn(settings.JWT_REFRESH_COOKIE, response.cookies)

    def test_login_rejects_bad_password(self):
        response = self.login(password="WrongPassword!123")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.data["code"], "invalid_credentials")

    def test_login_rejects_inactive_account(self):
        services.desactiver_employe(self.employe, acteur=self.admin)

        response = self.login(email="employe@example.com")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.data["code"], "account_disabled")

    def test_me_requires_authentication(self):
        response = self.client.get("/api/v1/auth/me/")

        self.assertEqual(response.status_code, 401)

    def test_me_returns_current_profile(self):
        self.login()

        response = self.client.get("/api/v1/auth/me/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["role"], Role.ADMIN_IT)

    def test_refresh_rotates_tokens(self):
        self.login()

        response = self.client.post("/api/v1/auth/refresh/")

        self.assertEqual(response.status_code, 200)
        self.assertIn(settings.JWT_AUTH_COOKIE, response.cookies)

    def test_logout_clears_cookies(self):
        self.login()

        response = self.client.post("/api/v1/auth/logout/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.cookies[settings.JWT_AUTH_COOKIE]["max-age"], 0)

    def test_logout_sans_jeton_expire_reste_possible(self):
        """La déconnexion doit aboutir même sans session active côté API."""
        self.client.cookies.clear()

        response = self.client.post("/api/v1/auth/logout/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.cookies[settings.JWT_AUTH_COOKIE]["max-age"], 0)

    def test_change_password_then_old_password_fails(self):
        self.login()

        response = self.client.post(
            "/api/v1/auth/change-password/",
            {
                "ancien_mot_de_passe": STRONG_PASSWORD,
                "nouveau_mot_de_passe": "An0ther-Strong!Pass",
                "confirmation": "An0ther-Strong!Pass",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.login(password=STRONG_PASSWORD).status_code, 401)
        self.assertEqual(self.login(password="An0ther-Strong!Pass").status_code, 200)

    def test_echecs_repetes_verrouillent_temporairement_le_compte(self):
        for _ in range(settings.LOGIN_MAX_FAILED_ATTEMPTS - 1):
            response = self.login(password="WrongPassword!123")
            self.assertEqual(response.status_code, 401)

        response = self.login(password="WrongPassword!123")

        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.data["code"], "trop_de_tentatives")
        self.assertIn("Retry-After", response)

        # Même avec le bon mot de passe, le compte reste verrouillé.
        response = self.login()
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.data["code"], "trop_de_tentatives")

    def test_succes_reinitialise_le_compteur_d_echecs(self):
        for _ in range(settings.LOGIN_MAX_FAILED_ATTEMPTS - 1):
            self.assertEqual(
                self.login(password="WrongPassword!123").status_code,
                401,
            )

        self.assertEqual(self.login().status_code, 200)

        response = self.login(password="WrongPassword!123")
        self.assertEqual(response.status_code, 401)

    def test_verrouillage_expire_apres_le_delai(self):
        for _ in range(settings.LOGIN_MAX_FAILED_ATTEMPTS):
            response = self.login(password="WrongPassword!123")
        self.assertEqual(response.status_code, 429)

        with patch(
            "apps.core.bruteforce._now",
            return_value=time.time() + settings.LOGIN_LOCKOUT_SECONDS + 1,
        ):
            self.assertEqual(self.login().status_code, 200)

    def test_login_throttle_par_ip(self):
        with patch.dict(ScopedRateThrottle.THROTTLE_RATES, {"login": "3/min"}):
            for index in range(3):
                response = self.login(
                    email=f"inconnu{index}@example.com",
                    password="WrongPassword!123",
                )
                self.assertEqual(response.status_code, 401)

            response = self.login(
                email="inconnu4@example.com",
                password="WrongPassword!123",
            )

        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.data["code"], "trop_de_requetes")
        self.assertIn("Retry-After", response)

    def test_refresh_throttle_par_ip(self):
        with patch.dict(
            ScopedRateThrottle.THROTTLE_RATES,
            {"token_refresh": "2/min"},
        ):
            self.assertEqual(
                self.client.post("/api/v1/auth/refresh/").status_code,
                401,
            )
            self.assertEqual(
                self.client.post("/api/v1/auth/refresh/").status_code,
                401,
            )
            response = self.client.post("/api/v1/auth/refresh/")

        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.data["code"], "trop_de_requetes")
        self.assertIn("Retry-After", response)

    def test_change_password_throttle(self):
        self.login()

        with patch.dict(
            ScopedRateThrottle.THROTTLE_RATES,
            {"change_password": "2/min"},
        ):
            for _ in range(2):
                response = self.client.post(
                    "/api/v1/auth/change-password/",
                    {},
                    format="json",
                )
                self.assertEqual(response.status_code, 400)
            response = self.client.post(
                "/api/v1/auth/change-password/",
                {},
                format="json",
            )

        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.data["code"], "trop_de_requetes")
        self.assertIn("Retry-After", response)


class DepartementAPITests(OrganizationAPITestCase):
    def test_employee_cannot_create_department(self):
        self.login(email="employe@example.com")

        response = self.client.post(
            "/api/v1/organization/departements/",
            {"nom_departement": "Finance", "code_departement": "FIN"},
            format="json",
        )

        self.assertEqual(response.status_code, 403)

    def test_admin_can_create_department(self):
        self.login()

        response = self.client.post(
            "/api/v1/organization/departements/",
            {"nom_departement": "Finance", "code_departement": "fin"},
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["code_departement"], "FIN")

    def test_list_is_paginated(self):
        self.login()

        response = self.client.get("/api/v1/organization/departements/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 2)
        self.assertEqual(len(response.data["results"]), 2)


class EmployeAPITests(OrganizationAPITestCase):
    def test_admin_can_create_employee(self):
        self.login()

        response = self.client.post(
            "/api/v1/organization/employes/",
            {
                "nom": "Nouveau",
                "prenom": "Compte",
                "email": "nouveau@example.com",
                "role": Role.EMPLOYE,
                "departement": self.rh.pk,
                "password": STRONG_PASSWORD,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["email"], "nouveau@example.com")

    def test_employee_cannot_list_accounts(self):
        self.login(email="employe@example.com")

        response = self.client.get("/api/v1/organization/employes/")

        self.assertEqual(response.status_code, 403)

    def test_list_accounts_excludes_django_superuser(self):
        superuser = Employe.objects.create_superuser(
            email="django.superuser@example.com",
            password=STRONG_PASSWORD,
            nom="Super",
            prenom="Django",
            departement=self.it,
        )
        self.login()

        response = self.client.get("/api/v1/organization/employes/")

        self.assertEqual(response.status_code, 200)
        emails = {item["email"] for item in response.data["results"]}
        self.assertNotIn(superuser.email, emails)
        self.assertIn(self.admin.email, emails)
        self.assertIn(self.employe.email, emails)

    def test_admin_cannot_deactivate_himself(self):
        self.login()

        response = self.client.post(
            f"/api/v1/organization/employes/{self.admin.pk}/toggle-active/",
            {"est_actif": False},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "auto_desactivation_interdite")

    def test_admin_resets_employee_password(self):
        self.login()

        response = self.client.post(
            f"/api/v1/organization/employes/{self.employe.pk}/reset-password/",
            {
                "nouveau_mot_de_passe": "An0ther-Strong!Pass",
                "confirmation": "An0ther-Strong!Pass",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.login(email="employe@example.com", password="An0ther-Strong!Pass").status_code,
            200,
        )

    def test_reset_password_throttle(self):
        self.login()

        with patch.dict(
            ScopedRateThrottle.THROTTLE_RATES,
            {"reset_password": "2/min"},
        ):
            for _ in range(2):
                response = self.client.post(
                    f"/api/v1/organization/employes/{self.employe.pk}/reset-password/",
                    {},
                    format="json",
                )
                self.assertEqual(response.status_code, 400)
            response = self.client.post(
                f"/api/v1/organization/employes/{self.employe.pk}/reset-password/",
                {},
                format="json",
            )

        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.data["code"], "trop_de_requetes")
        self.assertIn("Retry-After", response)

    def test_toggle_active_throttle(self):
        self.login()

        with patch.dict(
            ScopedRateThrottle.THROTTLE_RATES,
            {"toggle_active": "2/min"},
        ):
            for _ in range(2):
                response = self.client.post(
                    f"/api/v1/organization/employes/{self.employe.pk}/toggle-active/",
                    {},
                    format="json",
                )
                self.assertEqual(response.status_code, 400)
            response = self.client.post(
                f"/api/v1/organization/employes/{self.employe.pk}/toggle-active/",
                {},
                format="json",
            )

        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.data["code"], "trop_de_requetes")
        self.assertIn("Retry-After", response)
