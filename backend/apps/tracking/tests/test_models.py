"""Tests des modèles du suivi d'exploitation."""

from datetime import date

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from apps.catalog.models import Consommable, Investissement, TypeConsommable, TypeInvestissement
from apps.core.exceptions import BusinessLogicError
from apps.organization.models import Departement, Employe, Role
from apps.tracking.models import InstallationConsommable, ReleveCompteur, RetourConsommable


class TrackingModelTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.it = Departement.objects.create(
            nom_departement="Informatique",
            code_departement="IT",
            est_service_it=True,
        )
        cls.rh = Departement.objects.create(
            nom_departement="Ressources Humaines",
            code_departement="RH",
        )
        cls.gestionnaire = Employe.objects.create_user(
            email="gestionnaire@example.com",
            password="Password123!",
            nom="Gestion",
            prenom="Stock",
            departement=cls.it,
            role=Role.GESTIONNAIRE_STOCK,
        )
        cls.employe_rh = Employe.objects.create_user(
            email="employe.rh@example.com",
            password="Password123!",
            nom="Employe",
            prenom="Rh",
            departement=cls.rh,
            role=Role.EMPLOYE,
        )
        cls.type_inv = TypeInvestissement.objects.create(
            designation="Imprimante HP M404",
            categorie=TypeInvestissement.Categorie.IMPRIMANTE,
            marque="HP",
            reference="MODEL-HP-M404",
            unite_compteur=TypeInvestissement.UniteCompteur.PAGES,
        )
        cls.type_cons = TypeConsommable.objects.create(
            designation="Toner HP 59A",
            categorie=TypeConsommable.Categorie.TONER,
            reference="MODEL-HP-59A",
            unite_mesure=TypeConsommable.UniteMesure.UNITE,
            unite_usage=TypeConsommable.UniteUsage.PAGES,
            rendement_theorique=3000,
            est_tracable_unitairement=True,
        )

    def setUp(self):
        self.investissement = Investissement.objects.create(
            type_investissement=self.type_inv,
            departement_actuel=self.rh,
            code_inventaire="MODEL-INV-001",
            numero_serie="MODEL-SN-001",
            date_acquisition=date(2026, 1, 1),
            statut=Investissement.Statut.AFFECTE,
            compteur_actuel=12000,
        )
        self.consommable = Consommable.objects.create(
            type_consommable=self.type_cons,
            code_barre_lot="MODEL-LOT-001",
            statut=Consommable.Statut.INSTALLE,
        )

    def _creer_installation(self, **kwargs):
        defaults = {
            "consommable": self.consommable,
            "investissement": self.investissement,
            "compteur_inv_debut": 12400,
        }
        defaults.update(kwargs)
        return InstallationConsommable.objects.create(**defaults)

    def _creer_retour(self, **kwargs):
        defaults = {
            "type_consommable": self.type_cons,
            "consommable": self.consommable,
            "departement_retour": self.rh,
            "quantite_retournee": 1,
            "motif_retour": "Arrêt prématuré",
            "usage_declare_dept": 400,
        }
        defaults.update(kwargs)
        return RetourConsommable.objects.create(**defaults)

    def test_db_table_names(self):
        self.assertEqual(
            InstallationConsommable._meta.db_table, "trk_installation_consommable"
        )
        self.assertEqual(ReleveCompteur._meta.db_table, "trk_releve_compteur")
        self.assertEqual(RetourConsommable._meta.db_table, "trk_retour_consommable")

    def test_installation_proprietes_et_str(self):
        installation = self._creer_installation()

        self.assertTrue(installation.est_active)
        self.assertIn("INST-", str(installation))
        self.assertIn("MODEL-INV-001", str(installation))

    def test_installation_cloturee_non_active(self):
        installation = self._creer_installation(
            date_retrait=timezone.now(), compteur_inv_fin=12500
        )

        self.assertFalse(installation.est_active)

    def test_releve_consommation_et_str(self):
        releve = ReleveCompteur.objects.create(
            investissement=self.investissement,
            date_debut_periode=date(2026, 1, 1),
            date_fin_periode=date(2026, 1, 31),
            compteur_debut=12000,
            compteur_fin=12500,
        )

        self.assertEqual(releve.consommation, 500)
        self.assertIn("REL-", str(releve))

    def test_retour_est_traite_et_str(self):
        retour = self._creer_retour()

        self.assertFalse(retour.est_traite)
        self.assertIn("RET-", str(retour))

        retour.verdict_diagnostic = RetourConsommable.VerdictDiagnostic.ANOMALIE_DEPT
        self.assertTrue(retour.est_traite)

    def test_suppression_physique_interdite(self):
        installation = self._creer_installation()
        releve = ReleveCompteur.objects.create(
            investissement=self.investissement,
            date_debut_periode=date(2026, 1, 1),
            date_fin_periode=date(2026, 1, 31),
            compteur_debut=12000,
            compteur_fin=12500,
        )
        retour = self._creer_retour()

        for enregistrement in (installation, releve, retour):
            with self.assertRaises(BusinessLogicError):
                enregistrement.delete()

    def test_installation_compteur_fin_inferieur_refuse(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self._creer_installation(
                date_retrait=timezone.now(),
                compteur_inv_fin=12300,
            )

    def test_releve_dates_incoherentes_refuse(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            ReleveCompteur.objects.create(
                investissement=self.investissement,
                date_debut_periode=date(2026, 1, 31),
                date_fin_periode=date(2026, 1, 1),
                compteur_debut=12000,
                compteur_fin=12500,
            )

    def test_releve_compteurs_incoherents_refuse(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            ReleveCompteur.objects.create(
                investissement=self.investissement,
                date_debut_periode=date(2026, 1, 1),
                date_fin_periode=date(2026, 1, 31),
                compteur_debut=12500,
                compteur_fin=12000,
            )

    def test_retour_quantite_positive_obligatoire(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self._creer_retour(quantite_retournee=0)

    def test_retour_verdict_limite_aux_choix(self):
        retour = self._creer_retour(verdict_diagnostic="VERDICT_INCONNU")

        with self.assertRaises(ValidationError):
            retour.full_clean()

    def test_retour_unique_par_consommable(self):
        self._creer_retour()

        with self.assertRaises(IntegrityError), transaction.atomic():
            self._creer_retour()
