from datetime import date

from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from apps.catalog.models import (
    Compatibilite,
    Consommable,
    Investissement,
    TypeConsommable,
    TypeInvestissement,
)
from apps.organization.models import Departement


class TypeInvestissementModelTests(TestCase):
    def setUp(self):
        self.type_inv = TypeInvestissement.objects.create(
            designation="LaserJet Pro M404dn",
            categorie=TypeInvestissement.Categorie.IMPRIMANTE,
            marque="HP",
            reference="HP-M404DN",
        )

    def test_defaults_and_str(self):
        self.assertEqual(self.type_inv.unite_compteur, TypeInvestissement.UniteCompteur.AUCUN)
        self.assertEqual(self.type_inv.quantite_stock_actuelle, 0)
        self.assertEqual(self.type_inv.seuil_alerte, 0)
        self.assertEqual(str(self.type_inv), "LaserJet Pro M404dn (HP-M404DN)")

    def test_unique_reference_constraint(self):
        with self.assertRaises(IntegrityError):
            TypeInvestissement.objects.create(
                designation="Autre imprimante",
                categorie=TypeInvestissement.Categorie.IMPRIMANTE,
                marque="HP",
                reference="HP-M404DN",
            )

    def test_negative_stock_constraint(self):
        with self.assertRaises(IntegrityError):
            TypeInvestissement.objects.create(
                designation="PC Portable",
                categorie=TypeInvestissement.Categorie.PC,
                marque="Dell",
                reference="DELL-LAT-5440",
                quantite_stock_actuelle=-1,
            )

    def test_negative_seuil_alerte_constraint(self):
        with self.assertRaises(IntegrityError):
            TypeInvestissement.objects.create(
                designation="PC Portable",
                categorie=TypeInvestissement.Categorie.PC,
                marque="Dell",
                reference="DELL-LAT-5441",
                seuil_alerte=-1,
            )


class TypeConsommableModelTests(TestCase):
    def setUp(self):
        self.type_cons = TypeConsommable.objects.create(
            designation="Toner 59A Noir",
            categorie=TypeConsommable.Categorie.TONER,
            reference="CF259A",
            unite_mesure=TypeConsommable.UniteMesure.UNITE,
        )

    def test_defaults_and_str(self):
        self.assertEqual(self.type_cons.unite_usage, TypeConsommable.UniteUsage.AUCUN)
        self.assertIsNone(self.type_cons.rendement_theorique)
        self.assertTrue(self.type_cons.est_tracable_unitairement)
        self.assertEqual(self.type_cons.quantite_stock_actuelle, 0)
        self.assertEqual(self.type_cons.seuil_alerte, 0)
        self.assertEqual(str(self.type_cons), "Toner 59A Noir (CF259A)")

    def test_unique_reference_constraint(self):
        with self.assertRaises(IntegrityError):
            TypeConsommable.objects.create(
                designation="Toner Duplicate",
                categorie=TypeConsommable.Categorie.TONER,
                reference="CF259A",
                unite_mesure=TypeConsommable.UniteMesure.UNITE,
            )

    def test_negative_stock_and_seuil_constraints(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            TypeConsommable.objects.create(
                designation="Papier A4",
                categorie=TypeConsommable.Categorie.PAPIER,
                reference="PAP-A4-80",
                unite_mesure=TypeConsommable.UniteMesure.RAMETTE,
                quantite_stock_actuelle=-1,
            )
        with self.assertRaises(IntegrityError), transaction.atomic():
            TypeConsommable.objects.create(
                designation="Papier A4",
                categorie=TypeConsommable.Categorie.PAPIER,
                reference="PAP-A4-81",
                unite_mesure=TypeConsommable.UniteMesure.RAMETTE,
                seuil_alerte=-1,
            )

    def test_rendement_theorique_must_be_positive_when_set(self):
        with self.assertRaises(IntegrityError):
            TypeConsommable.objects.create(
                designation="Toner 59X",
                categorie=TypeConsommable.Categorie.TONER,
                reference="CF259X",
                unite_mesure=TypeConsommable.UniteMesure.UNITE,
                rendement_theorique=0,
            )


class CompatibiliteModelTests(TestCase):
    def setUp(self):
        self.type_inv = TypeInvestissement.objects.create(
            designation="LaserJet Pro",
            categorie=TypeInvestissement.Categorie.IMPRIMANTE,
            marque="HP",
            reference="HP-LJ-01",
        )
        self.type_cons = TypeConsommable.objects.create(
            designation="Toner Noir",
            categorie=TypeConsommable.Categorie.TONER,
            reference="TON-01",
            unite_mesure=TypeConsommable.UniteMesure.UNITE,
        )

    def test_create_compatibilite_and_m2m_relation(self):
        compat = Compatibilite.objects.create(
            type_investissement=self.type_inv,
            type_consommable=self.type_cons,
        )
        self.assertIn(self.type_cons, self.type_inv.consommables_compatibles.all())
        self.assertIn(self.type_inv, self.type_cons.investissements_compatibles.all())
        self.assertEqual(str(compat), f"{self.type_inv} ↔ {self.type_cons}")

    def test_unique_pair_constraint(self):
        Compatibilite.objects.create(
            type_investissement=self.type_inv,
            type_consommable=self.type_cons,
        )
        with self.assertRaises(IntegrityError):
            Compatibilite.objects.create(
                type_investissement=self.type_inv,
                type_consommable=self.type_cons,
            )

    def test_cascade_delete_on_type_investissement(self):
        Compatibilite.objects.create(
            type_investissement=self.type_inv,
            type_consommable=self.type_cons,
        )
        self.type_inv.delete()
        self.assertEqual(Compatibilite.objects.count(), 0)


class InvestissementModelTests(TestCase):
    def setUp(self):
        self.dept = Departement.objects.create(
            nom_departement="Finance",
            code_departement="FIN",
            est_service_it=False,
        )
        self.type_inv = TypeInvestissement.objects.create(
            designation="ThinkPad T14",
            categorie=TypeInvestissement.Categorie.PC,
            marque="Lenovo",
            reference="LEN-T14",
        )

    def test_defaults_and_str(self):
        inv = Investissement.objects.create(
            type_investissement=self.type_inv,
            code_inventaire="INV-0001",
            date_acquisition=date(2026, 1, 15),
        )
        self.assertEqual(inv.statut, Investissement.Statut.EN_STOCK)
        self.assertIsNone(inv.departement_actuel)
        self.assertIsNone(inv.numero_serie)
        self.assertIsNone(inv.compteur_actuel)
        self.assertEqual(str(inv), "INV-0001 – ThinkPad T14")

    def test_unique_code_inventaire(self):
        Investissement.objects.create(
            type_investissement=self.type_inv,
            code_inventaire="INV-0001",
            date_acquisition=date(2026, 1, 15),
        )
        with self.assertRaises(IntegrityError):
            Investissement.objects.create(
                type_investissement=self.type_inv,
                code_inventaire="INV-0001",
                date_acquisition=date(2026, 1, 16),
            )

    def test_conditional_unique_numero_serie(self):
        Investissement.objects.create(
            type_investissement=self.type_inv,
            code_inventaire="INV-0001",
            numero_serie=None,
            date_acquisition=date(2026, 1, 15),
        )
        # Multiple NULL numero_serie values must be allowed
        Investissement.objects.create(
            type_investissement=self.type_inv,
            code_inventaire="INV-0002",
            numero_serie=None,
            date_acquisition=date(2026, 1, 15),
        )
        Investissement.objects.create(
            type_investissement=self.type_inv,
            code_inventaire="INV-0003",
            numero_serie="SN-12345",
            date_acquisition=date(2026, 1, 15),
        )
        with self.assertRaises(IntegrityError):
            Investissement.objects.create(
                type_investissement=self.type_inv,
                code_inventaire="INV-0004",
                numero_serie="SN-12345",
                date_acquisition=date(2026, 1, 15),
            )

    def test_negative_compteur_constraint(self):
        with self.assertRaises(IntegrityError):
            Investissement.objects.create(
                type_investissement=self.type_inv,
                code_inventaire="INV-0005",
                date_acquisition=date(2026, 1, 15),
                compteur_actuel=-5,
            )

    def test_protect_on_delete_relations(self):
        Investissement.objects.create(
            type_investissement=self.type_inv,
            departement_actuel=self.dept,
            code_inventaire="INV-0006",
            date_acquisition=date(2026, 1, 15),
            statut=Investissement.Statut.AFFECTE,
        )
        with self.assertRaises(ProtectedError):
            self.type_inv.delete()
        with self.assertRaises(ProtectedError):
            self.dept.delete()


class ConsommableModelTests(TestCase):
    def setUp(self):
        self.type_cons = TypeConsommable.objects.create(
            designation="Toner Cyan",
            categorie=TypeConsommable.Categorie.TONER,
            reference="TON-C-01",
            unite_mesure=TypeConsommable.UniteMesure.UNITE,
        )

    def test_defaults_and_str(self):
        cons_no_code = Consommable.objects.create(type_consommable=self.type_cons)
        self.assertEqual(cons_no_code.statut, Consommable.Statut.EN_STOCK)
        self.assertIsNone(cons_no_code.code_barre_lot)
        self.assertIsNone(cons_no_code.usage_declare)
        self.assertEqual(str(cons_no_code), f"Toner Cyan – {cons_no_code.pk}")

        cons_with_code = Consommable.objects.create(
            type_consommable=self.type_cons,
            code_barre_lot="LOT-2026-01",
        )
        self.assertEqual(str(cons_with_code), "Toner Cyan – LOT-2026-01")

    def test_conditional_unique_code_barre_lot(self):
        Consommable.objects.create(type_consommable=self.type_cons, code_barre_lot=None)
        Consommable.objects.create(type_consommable=self.type_cons, code_barre_lot=None)
        Consommable.objects.create(
            type_consommable=self.type_cons,
            code_barre_lot="BAR-001",
        )
        with self.assertRaises(IntegrityError):
            Consommable.objects.create(
                type_consommable=self.type_cons,
                code_barre_lot="BAR-001",
            )

    def test_negative_usage_declare_constraint(self):
        with self.assertRaises(IntegrityError):
            Consommable.objects.create(
                type_consommable=self.type_cons,
                usage_declare=-1,
            )

    def test_protect_on_delete_type_consommable(self):
        Consommable.objects.create(type_consommable=self.type_cons)
        with self.assertRaises(ProtectedError):
            self.type_cons.delete()
