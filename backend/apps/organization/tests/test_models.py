"""Tests du modèle Employe (compte, rôles et gestionnaire)."""

from django.test import TestCase

from apps.organization.models import Departement, Employe, Role

STRONG_PASSWORD = "Str0ng-Passw0rd!2026"


class EmployeModelTests(TestCase):
    def setUp(self):
        self.it = Departement.objects.create(
            nom_departement="Informatique",
            code_departement="IT",
            est_service_it=True,
        )
        self.rh = Departement.objects.create(
            nom_departement="Ressources Humaines",
            code_departement="RH",
        )

    def test_create_user_hashes_password_and_defaults_role(self):
        employe = Employe.objects.create_user(
            email="User@Example.com",
            password=STRONG_PASSWORD,
            nom="Nom",
            prenom="Prenom",
            departement=self.rh,
        )

        self.assertEqual(employe.email, "user@example.com")
        self.assertEqual(employe.role, Role.EMPLOYE)
        self.assertTrue(employe.est_actif)
        self.assertTrue(employe.check_password(STRONG_PASSWORD))
        self.assertNotEqual(employe.password, STRONG_PASSWORD)

    def test_create_superuser_sets_admin_flags(self):
        admin = Employe.objects.create_superuser(
            email="admin@example.com",
            password=STRONG_PASSWORD,
            nom="Admin",
            prenom="It",
            departement=self.it,
        )

        self.assertEqual(admin.role, Role.ADMIN_IT)
        self.assertTrue(admin.is_staff)
        self.assertTrue(admin.is_superuser)

    def test_create_superuser_requires_department(self):
        with self.assertRaises(ValueError):
            Employe.objects.create_superuser(
                email="admin@example.com",
                password=STRONG_PASSWORD,
                nom="Admin",
                prenom="It",
            )

    def test_create_superuser_requires_it_department(self):
        with self.assertRaisesMessage(ValueError, "service informatique"):
            Employe.objects.create_superuser(
                email="admin@example.com",
                password=STRONG_PASSWORD,
                nom="Admin",
                prenom="It",
                departement=self.rh,
            )

    def test_is_active_alias_follows_est_actif(self):
        employe = Employe.objects.create_user(
            email="user@example.com",
            password=STRONG_PASSWORD,
            nom="Nom",
            prenom="Prenom",
            departement=self.rh,
            est_actif=False,
        )

        self.assertFalse(employe.is_active)
        self.assertEqual(employe.nom_complet, "Prenom Nom")

    def test_department_str_contains_code_and_name(self):
        self.assertEqual(str(self.it), "IT — Informatique")
