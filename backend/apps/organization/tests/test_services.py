"""Tests des règles métier de l'organisation."""

from django.test import TestCase

from apps.core.exceptions import BusinessLogicError
from apps.organization import services
from apps.organization.models import Employe, Role

STRONG_PASSWORD = "Str0ng-Passw0rd!2026"


class DepartementServiceTests(TestCase):
    def test_creation_normalises_code(self):
        departement = services.creer_departement(
            nom_departement=" Informatique ",
            code_departement="it",
            est_service_it=True,
        )

        self.assertEqual(departement.nom_departement, "Informatique")
        self.assertEqual(departement.code_departement, "IT")
        self.assertTrue(departement.est_service_it)

    def test_duplicate_name_or_code_is_rejected(self):
        services.creer_departement(nom_departement="Informatique", code_departement="IT")

        with self.assertRaises(BusinessLogicError) as ctx:
            services.creer_departement(nom_departement="informatique", code_departement="NEW")

        self.assertEqual(ctx.exception.code, "departement_deja_existe")

    def test_only_one_it_department_is_allowed(self):
        services.creer_departement(
            nom_departement="Informatique",
            code_departement="IT",
            est_service_it=True,
        )

        with self.assertRaises(BusinessLogicError) as ctx:
            services.creer_departement(
                nom_departement="Infrastructure",
                code_departement="INFRA",
                est_service_it=True,
            )

        self.assertEqual(ctx.exception.code, "service_it_deja_defini")

    def test_cannot_remove_it_flag_while_it_accounts_are_active(self):
        departement = services.creer_departement(
            nom_departement="Informatique",
            code_departement="IT",
            est_service_it=True,
        )
        services.creer_employe(
            email="admin@example.com",
            password=STRONG_PASSWORD,
            nom="Admin",
            prenom="It",
            departement=departement,
            role=Role.ADMIN_IT,
        )

        with self.assertRaises(BusinessLogicError) as ctx:
            services.modifier_departement(departement, est_service_it=False)

        self.assertEqual(ctx.exception.code, "departement_it_avec_comptes")


class EmployeServiceTests(TestCase):
    def setUp(self):
        self.it = services.creer_departement(
            nom_departement="Informatique",
            code_departement="IT",
            est_service_it=True,
        )
        self.rh = services.creer_departement(
            nom_departement="Ressources Humaines",
            code_departement="RH",
        )

    def _create_employe(self, email="user@example.com", role=Role.EMPLOYE, departement=None):
        return services.creer_employe(
            email=email,
            password=STRONG_PASSWORD,
            nom="Nom",
            prenom="Prenom",
            departement=departement or self.rh,
            role=role,
        )

    def test_password_is_hashed(self):
        employe = self._create_employe()

        self.assertNotEqual(employe.password, STRONG_PASSWORD)
        self.assertTrue(employe.check_password(STRONG_PASSWORD))

    def test_it_roles_require_it_department(self):
        with self.assertRaises(BusinessLogicError) as ctx:
            self._create_employe(role=Role.GESTIONNAIRE_STOCK, departement=self.rh)

        self.assertEqual(ctx.exception.code, "role_it_hors_service_it")

    def test_duplicate_email_is_rejected_case_insensitively(self):
        self._create_employe(email="User@Example.com")

        with self.assertRaises(BusinessLogicError) as ctx:
            self._create_employe(email="user@example.com")

        self.assertEqual(ctx.exception.code, "email_deja_utilise")

    def test_cannot_deactivate_own_account(self):
        admin = self._create_employe(
            email="admin@example.com",
            role=Role.ADMIN_IT,
            departement=self.it,
        )

        with self.assertRaises(BusinessLogicError) as ctx:
            services.desactiver_employe(admin, acteur=admin)

        self.assertEqual(ctx.exception.code, "auto_desactivation_interdite")

    def test_cannot_deactivate_last_active_admin_it(self):
        admin = self._create_employe(
            email="admin@example.com",
            role=Role.ADMIN_IT,
            departement=self.it,
        )
        gestionnaire = self._create_employe(
            email="stock@example.com",
            role=Role.GESTIONNAIRE_STOCK,
            departement=self.it,
        )

        with self.assertRaises(BusinessLogicError) as ctx:
            services.desactiver_employe(admin, acteur=gestionnaire)

        self.assertEqual(ctx.exception.code, "dernier_admin_it")

    def test_change_password_requires_old_password(self):
        employe = self._create_employe()

        with self.assertRaises(BusinessLogicError) as ctx:
            services.changer_mot_de_passe(
                employe,
                ancien_mot_de_passe="wrong",
                nouveau_mot_de_passe="An0ther-Strong!Pass",
            )

        self.assertEqual(ctx.exception.code, "ancien_mot_de_passe_incorrect")

    def test_change_password_updates_hash(self):
        employe = self._create_employe()

        services.changer_mot_de_passe(
            employe,
            ancien_mot_de_passe=STRONG_PASSWORD,
            nouveau_mot_de_passe="An0ther-Strong!Pass",
        )
        employe.refresh_from_db()

        self.assertTrue(employe.check_password("An0ther-Strong!Pass"))

    def test_inactive_account_is_preserved_not_deleted(self):
        employe = self._create_employe()

        services.desactiver_employe(employe, acteur=self._create_employe(
            email="admin2@example.com",
            role=Role.ADMIN_IT,
            departement=self.it,
        ))

        self.assertTrue(Employe.objects.filter(pk=employe.pk, est_actif=False).exists())
