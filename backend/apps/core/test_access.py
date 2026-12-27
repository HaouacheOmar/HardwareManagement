"""Tests des restrictions d'accès : documentation OpenAPI et administration."""

from ipaddress import ip_network

from django.conf import settings
from django.test import TestCase, override_settings

from apps.organization.models import Departement, Employe, Role


@override_settings(API_DOCS_ENABLED=True)
class ApiDocsAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.it = Departement.objects.create(
            nom_departement="Service Informatique",
            code_departement="IT",
            est_service_it=True,
        )
        cls.superuser = Employe.objects.create_superuser(
            email="superuser@example.com",
            password="StrongPass@2026!",
            nom="Super",
            prenom="User",
            departement=cls.it,
        )
        cls.admin_it = Employe.objects.create_user(
            email="admin.it@example.com",
            password="StrongPass@2026!",
            nom="Admin",
            prenom="IT",
            departement=cls.it,
            role=Role.ADMIN_IT,
        )

    def test_documentation_refusee_aux_anonymes(self):
        for url in ("/api/docs/", "/api/schema/"):
            response = self.client.get(url)
            self.assertIn(response.status_code, (401, 403))

    def test_documentation_refusee_aux_comptes_metier_non_superuser(self):
        self.client.force_login(self.admin_it)

        for url in ("/api/docs/", "/api/schema/"):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 403)

    def test_documentation_accessible_au_superuser_django(self):
        self.client.force_login(self.superuser)

        self.assertEqual(self.client.get("/api/docs/").status_code, 200)
        self.assertEqual(self.client.get("/api/schema/").status_code, 200)

    @override_settings(API_DOCS_ENABLED=False)
    def test_documentation_desactivee_en_production(self):
        self.client.force_login(self.superuser)

        self.assertEqual(self.client.get("/api/docs/").status_code, 404)
        self.assertEqual(self.client.get("/api/schema/").status_code, 404)


class AdminAccessTests(TestCase):
    def test_admin_accessible_sans_restriction_en_developpement(self):
        response = self.client.get("/admin/login/")

        self.assertEqual(response.status_code, 200)

    @override_settings(ADMIN_ALLOWED_NETWORKS=[])
    def test_admin_fermee_si_aucun_reseau_configure(self):
        self.assertEqual(self.client.get("/admin/login/").status_code, 404)
        self.assertEqual(self.client.get("/admin/").status_code, 404)
        self.assertEqual(self.client.get("/healthz/").status_code, 200)

    @override_settings(ADMIN_ALLOWED_NETWORKS=[ip_network("10.0.0.0/8")])
    def test_admin_autorisee_uniquement_pour_les_reseaux_listes(self):
        autorise = self.client.get("/admin/login/", REMOTE_ADDR="10.1.2.3")
        refuse = self.client.get("/admin/login/", REMOTE_ADDR="192.168.1.20")

        self.assertEqual(autorise.status_code, 200)
        self.assertEqual(refuse.status_code, 404)

    def test_admin_utilise_l_ip_reelle_derriere_un_proxy(self):
        with override_settings(
            ADMIN_ALLOWED_NETWORKS=[ip_network("10.0.0.0/8")],
            REST_FRAMEWORK={**settings.REST_FRAMEWORK, "NUM_PROXIES": 1},
        ):
            autorise = self.client.get(
                "/admin/login/",
                REMOTE_ADDR="127.0.0.1",
                HTTP_X_FORWARDED_FOR="1.2.3.4, 10.1.2.3",
            )
            refuse = self.client.get(
                "/admin/login/",
                REMOTE_ADDR="127.0.0.1",
                HTTP_X_FORWARDED_FOR="10.1.2.3, 192.168.1.50",
            )

        self.assertEqual(autorise.status_code, 200)
        self.assertEqual(refuse.status_code, 404)
