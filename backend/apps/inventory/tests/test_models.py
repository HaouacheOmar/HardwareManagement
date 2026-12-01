"""Tests des modèles de mouvements de stock."""

from datetime import date

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.catalog.models import Consommable, Investissement, TypeConsommable, TypeInvestissement
from apps.core.exceptions import BusinessLogicError
from apps.inventory.models import (
    Affectation,
    Approvisionnement,
    AttributionConsommable,
    Dotation,
    LigneAffectation,
    LigneDotation,
)
from apps.organization.models import Departement, Employe, Role


class InventoryModelTestCase(TestCase):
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
        cls.transmetteur = Employe.objects.create_user(
            email="transmetteur@example.com",
            password="Password123!",
            nom="Trans",
            prenom="Met",
            departement=cls.rh,
            role=Role.EMPLOYE,
        )
        cls.type_inv = TypeInvestissement.objects.create(
            designation="Imprimante HP M404",
            categorie=TypeInvestissement.Categorie.IMPRIMANTE,
            marque="HP",
            reference="HP-M404",
            unite_compteur=TypeInvestissement.UniteCompteur.PAGES,
        )
        cls.type_cons = TypeConsommable.objects.create(
            designation="Toner HP 59A",
            categorie=TypeConsommable.Categorie.TONER,
            reference="HP-59A",
            unite_mesure=TypeConsommable.UniteMesure.UNITE,
            unite_usage=TypeConsommable.UniteUsage.PAGES,
            rendement_theorique=3000,
            est_tracable_unitairement=True,
        )

    def test_db_table_names(self):
        self.assertEqual(Approvisionnement._meta.db_table, "inv_approvisionnement")
        self.assertEqual(Affectation._meta.db_table, "inv_affectation")
        self.assertEqual(LigneAffectation._meta.db_table, "inv_ligne_affectation")
        self.assertEqual(Dotation._meta.db_table, "inv_dotation")
        self.assertEqual(LigneDotation._meta.db_table, "inv_ligne_dotation")
        self.assertEqual(
            AttributionConsommable._meta.db_table, "inv_attribution_consommable"
        )

    def test_approvisionnement_str_and_defaults(self):
        appro = Approvisionnement.objects.create(
            employe_operateur=self.gestionnaire,
            type_investissement=self.type_inv,
            type_mouvement=Approvisionnement.TypeMouvement.STOCKAGE_INITIAL,
            quantite_ajoutee=2,
        )

        self.assertIn("Stockage initial", str(appro))
        self.assertIn("+2", str(appro))
        self.assertIsNotNone(appro.date_mouvement)

    def test_affectation_str(self):
        affectation = Affectation.objects.create(
            dept_source=self.it,
            dept_destinataire=self.rh,
            employe_operateur=self.gestionnaire,
            employe_transmetteur=self.transmetteur,
        )

        self.assertIn(f"AFF-{affectation.pk}", str(affectation))
        self.assertIn("Informatique", str(affectation))

    def test_dotation_str(self):
        dotation = Dotation.objects.create(
            dept_source=self.it,
            dept_destinataire=self.rh,
            employe_operateur=self.gestionnaire,
            employe_transmetteur=self.transmetteur,
        )

        self.assertIn(f"DOT-{dotation.pk}", str(dotation))
        self.assertIn("Ressources Humaines", str(dotation))

    def test_ligne_affectation_is_unique(self):
        affectation = Affectation.objects.create(
            dept_source=self.it,
            dept_destinataire=self.rh,
            employe_operateur=self.gestionnaire,
            employe_transmetteur=self.transmetteur,
        )
        investissement = Investissement.objects.create(
            type_investissement=self.type_inv,
            code_inventaire="INV-UNIQUE",
            date_acquisition=date(2026, 1, 1),
        )
        LigneAffectation.objects.create(
            affectation=affectation, investissement=investissement
        )

        with self.assertRaises(IntegrityError), transaction.atomic():
            LigneAffectation.objects.create(
                affectation=affectation, investissement=investissement
            )

    def test_ligne_dotation_quantite_positive_enforced(self):
        dotation = Dotation.objects.create(
            dept_source=self.it,
            dept_destinataire=self.rh,
            employe_operateur=self.gestionnaire,
            employe_transmetteur=self.transmetteur,
        )

        with self.assertRaises(IntegrityError), transaction.atomic():
            LigneDotation.objects.create(
                dotation=dotation,
                type_consommable=self.type_cons,
                quantite_dotee=0,
            )

    def test_approvisionnement_cible_unique_enforced(self):
        appro = Approvisionnement(
            employe_operateur=self.gestionnaire,
            type_investissement=self.type_inv,
            type_consommable=self.type_cons,
            type_mouvement=Approvisionnement.TypeMouvement.RESTOCKAGE,
            quantite_ajoutee=1,
        )

        with self.assertRaises(ValidationError):
            appro.full_clean()

    def test_approvisionnement_quantite_positive_enforced_par_la_base(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Approvisionnement.objects.create(
                employe_operateur=self.gestionnaire,
                type_investissement=self.type_inv,
                type_mouvement=Approvisionnement.TypeMouvement.RESTOCKAGE,
                quantite_ajoutee=0,
            )

    def test_suppression_physique_des_entetes_interdite(self):
        appro = Approvisionnement.objects.create(
            employe_operateur=self.gestionnaire,
            type_investissement=self.type_inv,
            type_mouvement=Approvisionnement.TypeMouvement.STOCKAGE_INITIAL,
            quantite_ajoutee=1,
        )
        affectation = Affectation.objects.create(
            dept_source=self.it,
            dept_destinataire=self.rh,
            employe_operateur=self.gestionnaire,
            employe_transmetteur=self.transmetteur,
        )
        dotation = Dotation.objects.create(
            dept_source=self.it,
            dept_destinataire=self.rh,
            employe_operateur=self.gestionnaire,
            employe_transmetteur=self.transmetteur,
        )

        for enregistrement in (appro, affectation, dotation):
            with self.assertRaises(BusinessLogicError):
                enregistrement.delete()

    def test_consommable_unique_code_barre(self):
        unit = Consommable.objects.create(
            type_consommable=self.type_cons,
            code_barre_lot="LOT-001",
        )
        self.assertEqual(str(unit), "Toner HP 59A – LOT-001")
