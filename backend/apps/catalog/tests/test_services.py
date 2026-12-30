from datetime import date

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.catalog.models import (
    Compatibilite,
    Consommable,
    Investissement,
    TypeConsommable,
    TypeInvestissement,
)
from apps.catalog.selectors import (
    CACHE_KEY_DEPT_ASSETS,
    CACHE_KEY_TYPES_CONS_LIST,
    CACHE_KEY_TYPES_INV_LIST,
)
from apps.catalog.services import (
    add_compatibilite,
    adjust_type_consommable_stock,
    adjust_type_investissement_stock,
    change_consommable_statut,
    change_investissement_statut,
    create_consommable,
    create_investissement,
    create_type_consommable,
    create_type_investissement,
    remove_compatibilite,
    set_type_investissement_compatibilites,
    update_consommable,
    update_investissement,
    update_investissement_compteur,
    update_type_consommable,
    update_type_investissement,
)
from apps.organization.models import Departement


class TypeInvestissementServiceTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_create_and_update_type_investissement(self):
        cache.set(CACHE_KEY_TYPES_INV_LIST, ["stale"])
        with self.captureOnCommitCallbacks(execute=True):
            type_inv = create_type_investissement(
                designation="Imprimante Laser",
                categorie=TypeInvestissement.Categorie.IMPRIMANTE,
                marque="HP",
                reference="HP-404",
                unite_compteur=TypeInvestissement.UniteCompteur.PAGES,
                seuil_alerte=2,
            )
        self.assertIsNone(cache.get(CACHE_KEY_TYPES_INV_LIST))
        self.assertEqual(type_inv.quantite_stock_actuelle, 0)
        self.assertEqual(type_inv.seuil_alerte, 2)

        with self.captureOnCommitCallbacks(execute=True):
            updated = update_type_investissement(
                type_investissement=type_inv,
                designation="Imprimante Laser Pro",
                seuil_alerte=5,
            )
        self.assertEqual(updated.designation, "Imprimante Laser Pro")
        self.assertEqual(updated.seuil_alerte, 5)

    def test_create_type_investissement_negative_seuil_raises(self):
        with self.assertRaises(ValidationError):
            create_type_investissement(
                designation="PC",
                categorie=TypeInvestissement.Categorie.PC,
                marque="Dell",
                reference="DELL-01",
                seuil_alerte=-1,
            )

    def test_update_type_investissement_disallowed_field_raises(self):
        type_inv = create_type_investissement(
            designation="PC",
            categorie=TypeInvestissement.Categorie.PC,
            marque="Dell",
            reference="DELL-02",
        )
        with self.assertRaises(ValidationError):
            update_type_investissement(
                type_investissement=type_inv,
                quantite_stock_actuelle=99,
            )

    def test_adjust_type_investissement_stock(self):
        type_inv = create_type_investissement(
            designation="Switch 24P",
            categorie=TypeInvestissement.Categorie.SWITCH,
            marque="Cisco",
            reference="CSC-24",
        )
        type_inv = adjust_type_investissement_stock(
            type_investissement_id=type_inv.pk, delta=5
        )
        self.assertEqual(type_inv.quantite_stock_actuelle, 5)

        type_inv = adjust_type_investissement_stock(
            type_investissement_id=type_inv.pk, delta=0
        )
        self.assertEqual(type_inv.quantite_stock_actuelle, 5)

        type_inv = adjust_type_investissement_stock(
            type_investissement_id=type_inv.pk, delta=-2
        )
        self.assertEqual(type_inv.quantite_stock_actuelle, 3)

        with self.assertRaises(ValidationError):
            adjust_type_investissement_stock(
                type_investissement_id=type_inv.pk, delta=-4
            )


class CompatibiliteServiceTests(TestCase):
    def setUp(self):
        self.type_inv = create_type_investissement(
            designation="Imprimante",
            categorie=TypeInvestissement.Categorie.IMPRIMANTE,
            marque="HP",
            reference="HP-100",
        )
        self.cons_a = create_type_consommable(
            designation="Toner A",
            categorie=TypeConsommable.Categorie.TONER,
            reference="TON-A",
            unite_mesure=TypeConsommable.UniteMesure.UNITE,
        )
        self.cons_b = create_type_consommable(
            designation="Toner B",
            categorie=TypeConsommable.Categorie.TONER,
            reference="TON-B",
            unite_mesure=TypeConsommable.UniteMesure.UNITE,
        )

    def test_add_remove_and_set_compatibilites(self):
        c1 = add_compatibilite(
            type_investissement=self.type_inv,
            type_consommable=self.cons_a,
        )
        # Idempotent
        c1_again = add_compatibilite(
            type_investissement=self.type_inv,
            type_consommable=self.cons_a,
        )
        self.assertEqual(c1.pk, c1_again.pk)
        self.assertEqual(Compatibilite.objects.count(), 1)

        # Replace with cons_b only
        result = set_type_investissement_compatibilites(
            type_investissement=self.type_inv,
            type_consommables=[self.cons_b],
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].type_consommable_id, self.cons_b.pk)

        remove_compatibilite(
            type_investissement=self.type_inv,
            type_consommable=self.cons_b,
        )
        self.assertEqual(Compatibilite.objects.count(), 0)


class TypeConsommableServiceTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_create_and_update_type_consommable(self):
        cache.set(CACHE_KEY_TYPES_CONS_LIST, ["stale"])
        with self.captureOnCommitCallbacks(execute=True):
            type_cons = create_type_consommable(
                designation="Toner 59A",
                categorie=TypeConsommable.Categorie.TONER,
                reference="CF259A",
                unite_mesure=TypeConsommable.UniteMesure.UNITE,
                unite_usage=TypeConsommable.UniteUsage.PAGES,
                rendement_theorique=3000,
                seuil_alerte=3,
            )
        self.assertIsNone(cache.get(CACHE_KEY_TYPES_CONS_LIST))
        self.assertEqual(type_cons.rendement_theorique, 3000)

        updated = update_type_consommable(
            type_consommable=type_cons,
            rendement_theorique=3500,
            seuil_alerte=4,
        )
        self.assertEqual(updated.rendement_theorique, 3500)
        self.assertEqual(updated.seuil_alerte, 4)

    def test_invalid_rendement_or_seuil_raises(self):
        with self.assertRaises(ValidationError):
            create_type_consommable(
                designation="Toner",
                categorie=TypeConsommable.Categorie.TONER,
                reference="TON-ERR-1",
                unite_mesure=TypeConsommable.UniteMesure.UNITE,
                rendement_theorique=0,
            )
        type_cons = create_type_consommable(
            designation="Toner",
            categorie=TypeConsommable.Categorie.TONER,
            reference="TON-OK-1",
            unite_mesure=TypeConsommable.UniteMesure.UNITE,
        )
        with self.assertRaises(ValidationError):
            update_type_consommable(
                type_consommable=type_cons,
                rendement_theorique=-10,
            )

    def test_adjust_type_consommable_stock(self):
        type_cons = create_type_consommable(
            designation="Papier A4",
            categorie=TypeConsommable.Categorie.PAPIER,
            reference="PAP-A4",
            unite_mesure=TypeConsommable.UniteMesure.RAMETTE,
            est_tracable_unitairement=False,
        )
        type_cons = adjust_type_consommable_stock(
            type_consommable_id=type_cons.pk, delta=10
        )
        self.assertEqual(type_cons.quantite_stock_actuelle, 10)

        with self.assertRaises(ValidationError):
            adjust_type_consommable_stock(
                type_consommable_id=type_cons.pk, delta=-11
            )


class InvestissementServiceTests(TestCase):
    def setUp(self):
        cache.clear()
        self.dept_rh = Departement.objects.create(
            nom_departement="Ressources Humaines",
            code_departement="RH",
            est_service_it=False,
        )
        self.dept_fin = Departement.objects.create(
            nom_departement="Finance",
            code_departement="FIN",
            est_service_it=False,
        )
        self.type_inv = create_type_investissement(
            designation="HP LaserJet",
            categorie=TypeInvestissement.Categorie.IMPRIMANTE,
            marque="HP",
            reference="HP-LJ-SRV",
            unite_compteur=TypeInvestissement.UniteCompteur.PAGES,
        )

    def test_create_investissement_in_stock_increments_stock_and_normalizes_serial(self):
        inv = create_investissement(
            type_investissement=self.type_inv,
            code_inventaire="INV-100",
            date_acquisition=date(2026, 2, 1),
            numero_serie="   ",
            compteur_actuel=0,
        )
        self.type_inv.refresh_from_db()
        self.assertEqual(inv.statut, Investissement.Statut.EN_STOCK)
        self.assertIsNone(inv.numero_serie)
        self.assertEqual(self.type_inv.quantite_stock_actuelle, 1)

    def test_create_investissement_with_departement_starts_affecte_without_stock_increment(self):
        cache.set(CACHE_KEY_DEPT_ASSETS.format(departement_id=self.dept_rh.pk), ["stale"])
        with self.captureOnCommitCallbacks(execute=True):
            inv = create_investissement(
                type_investissement=self.type_inv,
                code_inventaire="INV-101",
                date_acquisition=date(2026, 2, 1),
                departement_actuel=self.dept_rh,
            )
        self.type_inv.refresh_from_db()
        self.assertEqual(inv.statut, Investissement.Statut.AFFECTE)
        self.assertEqual(inv.departement_actuel, self.dept_rh)
        self.assertEqual(self.type_inv.quantite_stock_actuelle, 0)
        self.assertIsNone(
            cache.get(CACHE_KEY_DEPT_ASSETS.format(departement_id=self.dept_rh.pk))
        )

    def test_update_investissement_and_disallowed_field(self):
        inv = create_investissement(
            type_investissement=self.type_inv,
            code_inventaire="INV-102",
            date_acquisition=date(2026, 2, 1),
            numero_serie="SN-01",
        )
        updated = update_investissement(
            investissement=inv,
            numero_serie="  ",
            code_inventaire="INV-102-B",
        )
        self.assertIsNone(updated.numero_serie)
        self.assertEqual(updated.code_inventaire, "INV-102-B")

        with self.assertRaises(ValidationError):
            update_investissement(
                investissement=inv,
                statut=Investissement.Statut.REFORME,
            )

    def test_change_investissement_statut_lifecycle_and_stock_sync(self):
        inv = create_investissement(
            type_investissement=self.type_inv,
            code_inventaire="INV-200",
            date_acquisition=date(2026, 2, 1),
        )
        self.type_inv.refresh_from_db()
        self.assertEqual(self.type_inv.quantite_stock_actuelle, 1)

        # Cannot move EN_STOCK -> AFFECTE without departement
        with self.assertRaises(ValidationError):
            change_investissement_statut(
                investissement=inv,
                new_statut=Investissement.Statut.AFFECTE,
            )

        # EN_STOCK -> AFFECTE decrements stock
        inv = change_investissement_statut(
            investissement=inv,
            new_statut=Investissement.Statut.AFFECTE,
            departement_actuel=self.dept_rh,
        )
        self.type_inv.refresh_from_db()
        self.assertEqual(inv.statut, Investissement.Statut.AFFECTE)
        self.assertEqual(inv.departement_actuel, self.dept_rh)
        self.assertEqual(self.type_inv.quantite_stock_actuelle, 0)

        # Same status rejected
        with self.assertRaises(ValidationError):
            change_investissement_statut(
                investissement=inv,
                new_statut=Investissement.Statut.AFFECTE,
                departement_actuel=self.dept_fin,
            )

        # AFFECTE -> EN_STOCK clears departement and increments stock
        inv = change_investissement_statut(
            investissement=inv,
            new_statut=Investissement.Statut.EN_STOCK,
        )
        self.type_inv.refresh_from_db()
        self.assertEqual(inv.statut, Investissement.Statut.EN_STOCK)
        self.assertIsNone(inv.departement_actuel)
        self.assertEqual(self.type_inv.quantite_stock_actuelle, 1)

        # EN_STOCK -> REFORME decrements stock and is terminal
        inv = change_investissement_statut(
            investissement=inv,
            new_statut=Investissement.Statut.REFORME,
        )
        self.type_inv.refresh_from_db()
        self.assertEqual(self.type_inv.quantite_stock_actuelle, 0)

        with self.assertRaises(ValidationError):
            change_investissement_statut(
                investissement=inv,
                new_statut=Investissement.Statut.EN_STOCK,
            )

    def test_update_investissement_compteur_monotonic(self):
        inv = create_investissement(
            type_investissement=self.type_inv,
            code_inventaire="INV-300",
            date_acquisition=date(2026, 2, 1),
            compteur_actuel=100,
        )
        inv = update_investissement_compteur(
            investissement_id=inv.pk,
            nouveau_compteur=150,
        )
        self.assertEqual(inv.compteur_actuel, 150)

        with self.assertRaises(ValidationError):
            update_investissement_compteur(
                investissement_id=inv.pk,
                nouveau_compteur=120,
            )

        with self.assertRaises(ValidationError):
            update_investissement_compteur(
                investissement_id=inv.pk,
                nouveau_compteur=-1,
            )


class ConsommableServiceTests(TestCase):
    def setUp(self):
        cache.clear()
        self.type_tracable = create_type_consommable(
            designation="Toner Tracable",
            categorie=TypeConsommable.Categorie.TONER,
            reference="TON-TR-1",
            unite_mesure=TypeConsommable.UniteMesure.UNITE,
            est_tracable_unitairement=True,
        )
        self.type_vrac = create_type_consommable(
            designation="Papier Vrac",
            categorie=TypeConsommable.Categorie.PAPIER,
            reference="PAP-VR-1",
            unite_mesure=TypeConsommable.UniteMesure.RAMETTE,
            est_tracable_unitairement=False,
        )

    def test_create_consommable_requires_tracable_type(self):
        with self.assertRaises(ValidationError):
            create_consommable(type_consommable=self.type_vrac)

    def test_create_and_update_consommable(self):
        cons = create_consommable(
            type_consommable=self.type_tracable,
            code_barre_lot="  CB-001  ",
            usage_declare=0,
        )
        self.type_tracable.refresh_from_db()
        self.assertEqual(cons.code_barre_lot, "CB-001")
        self.assertEqual(cons.statut, Consommable.Statut.EN_STOCK)
        self.assertEqual(self.type_tracable.quantite_stock_actuelle, 1)

        updated = update_consommable(
            consommable=cons,
            code_barre_lot="",
            usage_declare=250,
        )
        self.assertIsNone(updated.code_barre_lot)
        self.assertEqual(updated.usage_declare, 250)

        with self.assertRaises(ValidationError):
            update_consommable(consommable=cons, statut=Consommable.Statut.CONSOMME)

    def test_change_consommable_statut_lifecycle_and_stock_sync(self):
        cons = create_consommable(type_consommable=self.type_tracable)
        self.type_tracable.refresh_from_db()
        self.assertEqual(self.type_tracable.quantite_stock_actuelle, 1)

        # Forbidden direct transition EN_STOCK -> CONSOMME
        with self.assertRaises(ValidationError):
            change_consommable_statut(
                consommable=cons,
                new_statut=Consommable.Statut.CONSOMME,
            )

        # EN_STOCK -> DOTE decrements stock
        cons = change_consommable_statut(
            consommable=cons,
            new_statut=Consommable.Statut.DOTE,
        )
        self.type_tracable.refresh_from_db()
        self.assertEqual(self.type_tracable.quantite_stock_actuelle, 0)

        # DOTE -> EN_STOCK increments stock
        cons = change_consommable_statut(
            consommable=cons,
            new_statut=Consommable.Statut.EN_STOCK,
        )
        self.type_tracable.refresh_from_db()
        self.assertEqual(self.type_tracable.quantite_stock_actuelle, 1)

        # EN_STOCK -> INSTALLE -> CONSOMME (terminal)
        cons = change_consommable_statut(
            consommable=cons,
            new_statut=Consommable.Statut.INSTALLE,
        )
        cons = change_consommable_statut(
            consommable=cons,
            new_statut=Consommable.Statut.CONSOMME,
            usage_declare=2800,
        )
        self.assertEqual(cons.statut, Consommable.Statut.CONSOMME)
        self.assertEqual(cons.usage_declare, 2800)

        with self.assertRaises(ValidationError):
            change_consommable_statut(
                consommable=cons,
                new_statut=Consommable.Statut.RETOURNE,
            )


class StockCoherenceTests(TestCase):
    """RG-02 : le stock global suit les unités physiques."""

    def _type_inv(self, reference):
        return create_type_investissement(
            designation=reference,
            categorie=TypeInvestissement.Categorie.PC,
            marque="HP",
            reference=reference,
        )

    def _assert_stocks(self, *attendus):
        for type_inv, stock in attendus:
            type_inv.refresh_from_db()
            self.assertEqual(type_inv.quantite_stock_actuelle, stock)

    def test_type_change_moves_stock_only_when_in_stock(self):
        ancien, nouveau = self._type_inv("HP-A"), self._type_inv("HP-B")
        rh = Departement.objects.create(nom_departement="RH", code_departement="RH")
        en_stock = create_investissement(
            type_investissement=ancien, date_acquisition=date(2026, 1, 1)
        )
        affecte = create_investissement(
            type_investissement=ancien,
            date_acquisition=date(2026, 1, 1),
            departement_actuel=rh,
        )
        self._assert_stocks((ancien, 1), (nouveau, 0))

        update_investissement(investissement=affecte, type_investissement=nouveau)
        self._assert_stocks((ancien, 1), (nouveau, 0))

        update_investissement(investissement=en_stock, type_investissement=nouveau)
        self._assert_stocks((ancien, 0), (nouveau, 1))

        update_investissement(investissement=en_stock, type_investissement=nouveau)
        self._assert_stocks((ancien, 0), (nouveau, 1))

    def test_traceability_is_frozen_once_stock_or_units_exist(self):
        def creer(reference, tracable):
            return create_type_consommable(
                designation=reference,
                categorie=TypeConsommable.Categorie.TONER,
                reference=reference,
                unite_mesure=TypeConsommable.UniteMesure.UNITE,
                est_tracable_unitairement=tracable,
            )

        tracable, vrac = creer("T1", True), creer("V1", False)
        create_consommable(type_consommable=tracable)
        adjust_type_consommable_stock(type_consommable_id=vrac.pk, delta=5)

        for type_cons in (tracable, vrac):
            with self.assertRaises(ValidationError):
                update_type_consommable(
                    type_consommable=type_cons,
                    est_tracable_unitairement=not type_cons.est_tracable_unitairement,
                )
        # Renvoyer la même valeur (PUT complet) reste permis, comme un type vide.
        update_type_consommable(
            type_consommable=tracable, est_tracable_unitairement=True, designation="T1b"
        )
        vide = update_type_consommable(
            type_consommable=creer("T2", True), est_tracable_unitairement=False
        )
        self.assertFalse(vide.est_tracable_unitairement)
