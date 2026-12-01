"""Tests métier des mouvements de stock (approvisionnements, affectations, dotations)."""

from datetime import date

from django.test import TestCase

from apps.catalog.models import Consommable, Investissement, TypeConsommable, TypeInvestissement
from apps.core.exceptions import (
    BusinessLogicError,
    ServiceITRequisError,
    StockInsuffisantError,
    TransitionStatutInvalideError,
)
from apps.inventory import selectors, services
from apps.inventory.models import Approvisionnement
from apps.inventory.tasks import alerter_stock_critique
from apps.organization.models import Departement, Employe, Role


class InventoryServiceTestCase(TestCase):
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
        cls.fin = Departement.objects.create(
            nom_departement="Finance",
            code_departement="FIN",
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
        cls.employe_fin = Employe.objects.create_user(
            email="employe.fin@example.com",
            password="Password123!",
            nom="Employe",
            prenom="Finance",
            departement=cls.fin,
            role=Role.EMPLOYE,
        )

    def setUp(self):
        self.type_inv = TypeInvestissement.objects.create(
            designation="Imprimante HP M404",
            categorie=TypeInvestissement.Categorie.IMPRIMANTE,
            marque="HP",
            reference=f"HP-M404-{self._testMethodName}",
            unite_compteur=TypeInvestissement.UniteCompteur.PAGES,
            seuil_alerte=1,
        )
        self.type_cons = TypeConsommable.objects.create(
            designation="Toner HP 59A",
            categorie=TypeConsommable.Categorie.TONER,
            reference=f"HP-59A-{self._testMethodName}",
            unite_mesure=TypeConsommable.UniteMesure.UNITE,
            unite_usage=TypeConsommable.UniteUsage.PAGES,
            rendement_theorique=3000,
            est_tracable_unitairement=True,
            seuil_alerte=1,
        )
        self.type_cons_non_tracable = TypeConsommable.objects.create(
            designation="Ramette A4",
            categorie=TypeConsommable.Categorie.PAPIER,
            reference=f"PAPIER-A4-{self._testMethodName}",
            unite_mesure=TypeConsommable.UniteMesure.RAMETTE,
            est_tracable_unitairement=False,
            seuil_alerte=1,
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _approvisionner_investissements(self, quantite: int, prefix: str = "INV"):
        equipements = [
            {
                "code_inventaire": f"{prefix}-{index}",
                "numero_serie": f"SN-{prefix}-{index}",
                "date_acquisition": date(2026, 1, 1),
            }
            for index in range(quantite)
        ]
        return services.enregistrer_approvisionnement(
            operateur_it=self.gestionnaire,
            type_investissement=self.type_inv,
            type_mouvement=Approvisionnement.TypeMouvement.STOCKAGE_INITIAL,
            quantite_ajoutee=quantite,
            equipements=equipements,
        )

    def _approvisionner_consommables(self, quantite: int, prefix: str = "LOT"):
        consommables = [
            {"code_barre_lot": f"{prefix}-{index}"} for index in range(quantite)
        ]
        return services.enregistrer_approvisionnement(
            operateur_it=self.gestionnaire,
            type_consommable=self.type_cons,
            type_mouvement=Approvisionnement.TypeMouvement.STOCKAGE_INITIAL,
            quantite_ajoutee=quantite,
            consommables=consommables,
        )

    def _creer_affectation(self, quantite: int = 1, prefix: str = "AFF"):
        self._approvisionner_investissements(quantite, prefix=prefix)
        investissements = list(
            Investissement.objects.filter(code_inventaire__startswith=prefix)
        )
        return services.creer_affectation(
            operateur_it=self.gestionnaire,
            dept_source=self.it,
            dept_destinataire=self.rh,
            employe_transmetteur=self.transmetteur,
            investissements=investissements,
        )

    # ------------------------------------------------------------------
    # Approvisionnements
    # ------------------------------------------------------------------

    def test_approvisionnement_investissement_cree_les_unites(self):
        appro = self._approvisionner_investissements(3)

        self.assertEqual(Investissement.objects.filter(type_investissement=self.type_inv).count(), 3)
        self.type_inv.refresh_from_db()
        self.assertEqual(self.type_inv.quantite_stock_actuelle, 3)
        self.assertEqual(appro.quantite_ajoutee, 3)
        self.assertEqual(appro.type_investissement, self.type_inv)
        self.assertEqual(appro.employe_operateur, self.gestionnaire)

    def test_approvisionnement_consommable_tracable_cree_les_unites(self):
        self._approvisionner_consommables(4)

        unites = Consommable.objects.filter(type_consommable=self.type_cons)
        self.assertEqual(unites.count(), 4)
        self.assertTrue(all(unite.statut == Consommable.Statut.EN_STOCK for unite in unites))
        self.type_cons.refresh_from_db()
        self.assertEqual(self.type_cons.quantite_stock_actuelle, 4)

    def test_approvisionnement_consommable_non_tracable_incremente_le_stock(self):
        appro = services.enregistrer_approvisionnement(
            operateur_it=self.gestionnaire,
            type_consommable=self.type_cons_non_tracable,
            type_mouvement=Approvisionnement.TypeMouvement.RESTOCKAGE,
            quantite_ajoutee=12,
        )

        self.type_cons_non_tracable.refresh_from_db()
        self.assertEqual(self.type_cons_non_tracable.quantite_stock_actuelle, 12)
        self.assertEqual(Consommable.objects.count(), 0)
        self.assertEqual(appro.type_consommable, self.type_cons_non_tracable)

    def test_approvisionnement_exige_une_cible_unique(self):
        with self.assertRaises(BusinessLogicError):
            services.enregistrer_approvisionnement(
                operateur_it=self.gestionnaire,
                type_investissement=self.type_inv,
                type_consommable=self.type_cons,
                type_mouvement=Approvisionnement.TypeMouvement.STOCKAGE_INITIAL,
                quantite_ajoutee=1,
            )

        with self.assertRaises(BusinessLogicError):
            services.enregistrer_approvisionnement(
                operateur_it=self.gestionnaire,
                type_mouvement=Approvisionnement.TypeMouvement.STOCKAGE_INITIAL,
                quantite_ajoutee=1,
            )

    def test_approvisionnement_refuse_une_quantite_incoherente(self):
        with self.assertRaises(BusinessLogicError):
            services.enregistrer_approvisionnement(
                operateur_it=self.gestionnaire,
                type_investissement=self.type_inv,
                type_mouvement=Approvisionnement.TypeMouvement.STOCKAGE_INITIAL,
                quantite_ajoutee=2,
                equipements=[{"code_inventaire": "SEUL-1"}],
            )

    def test_approvisionnement_refuse_un_operateur_hors_it(self):
        with self.assertRaises(ServiceITRequisError):
            services.enregistrer_approvisionnement(
                operateur_it=self.employe_fin,
                type_consommable=self.type_cons_non_tracable,
                type_mouvement=Approvisionnement.TypeMouvement.STOCKAGE_INITIAL,
                quantite_ajoutee=1,
            )

    def test_approvisionnement_refuse_un_type_de_mouvement_inconnu(self):
        with self.assertRaises(BusinessLogicError):
            services.enregistrer_approvisionnement(
                operateur_it=self.gestionnaire,
                type_consommable=self.type_cons_non_tracable,
                type_mouvement="INVENTAIRE",
                quantite_ajoutee=1,
            )

    # ------------------------------------------------------------------
    # Affectations
    # ------------------------------------------------------------------

    def test_affectation_transfere_les_investissements(self):
        affectation = self._creer_affectation(2, prefix="AFF-OK")

        self.assertEqual(affectation.lignes.count(), 2)
        self.assertEqual(affectation.employe_operateur, self.gestionnaire)
        self.assertEqual(affectation.dept_destinataire, self.rh)

        for investissement in Investissement.objects.filter(code_inventaire__startswith="AFF-OK"):
            self.assertEqual(investissement.statut, Investissement.Statut.AFFECTE)
            self.assertEqual(investissement.departement_actuel, self.rh)

        self.type_inv.refresh_from_db()
        self.assertEqual(self.type_inv.quantite_stock_actuelle, 0)

    def test_affectation_exige_un_departement_source_it(self):
        self._approvisionner_investissements(1, prefix="AFF-NON-IT")
        investissement = Investissement.objects.get(code_inventaire="AFF-NON-IT-0")

        with self.assertRaises(ServiceITRequisError):
            services.creer_affectation(
                operateur_it=self.gestionnaire,
                dept_source=self.rh,
                dept_destinataire=self.fin,
                employe_transmetteur=self.transmetteur,
                investissements=[investissement],
            )

    def test_affectation_refuse_un_materiel_deja_affecte(self):
        self._creer_affectation(1, prefix="AFF-DEJA")
        investissement = Investissement.objects.get(code_inventaire="AFF-DEJA-0")

        with self.assertRaises(TransitionStatutInvalideError):
            services.creer_affectation(
                operateur_it=self.gestionnaire,
                dept_source=self.it,
                dept_destinataire=self.fin,
                employe_transmetteur=self.transmetteur,
                investissements=[investissement],
            )

    def test_affectation_refuse_les_doublons(self):
        self._approvisionner_investissements(1, prefix="AFF-DOUBLE")
        investissement = Investissement.objects.get(code_inventaire="AFF-DOUBLE-0")

        with self.assertRaises(BusinessLogicError):
            services.creer_affectation(
                operateur_it=self.gestionnaire,
                dept_source=self.it,
                dept_destinataire=self.rh,
                employe_transmetteur=self.transmetteur,
                investissements=[investissement, investissement],
            )

    def test_affectation_refuse_un_destinataire_identique_a_la_source(self):
        self._approvisionner_investissements(1, prefix="AFF-SRC")
        investissement = Investissement.objects.get(code_inventaire="AFF-SRC-0")

        with self.assertRaises(BusinessLogicError):
            services.creer_affectation(
                operateur_it=self.gestionnaire,
                dept_source=self.it,
                dept_destinataire=self.it,
                employe_transmetteur=self.transmetteur,
                investissements=[investissement],
            )

    # ------------------------------------------------------------------
    # Dotations
    # ------------------------------------------------------------------

    def test_dotation_tracable_marque_les_unites_dotees(self):
        self._approvisionner_consommables(2, prefix="DOT")
        unites = list(Consommable.objects.filter(code_barre_lot__startswith="DOT"))

        dotation = services.creer_dotation(
            operateur_it=self.gestionnaire,
            dept_source=self.it,
            dept_destinataire=self.rh,
            employe_transmetteur=self.transmetteur,
            lignes=[
                {
                    "type_consommable": self.type_cons,
                    "quantite_dotee": 2,
                    "consommables": unites,
                }
            ],
        )

        self.assertEqual(dotation.lignes.count(), 1)
        self.assertEqual(dotation.attributions.count(), 2)
        for unite in unites:
            unite.refresh_from_db()
            self.assertEqual(unite.statut, Consommable.Statut.DOTE)

        self.type_cons.refresh_from_db()
        self.assertEqual(self.type_cons.quantite_stock_actuelle, 0)

    def test_dotation_refuse_un_stock_insuffisant(self):
        self._approvisionner_consommables(1, prefix="DOT-FAIBLE")
        unite = Consommable.objects.get(code_barre_lot="DOT-FAIBLE-0")

        with self.assertRaises(StockInsuffisantError):
            services.creer_dotation(
                operateur_it=self.gestionnaire,
                dept_source=self.it,
                dept_destinataire=self.rh,
                employe_transmetteur=self.transmetteur,
                lignes=[
                    {
                        "type_consommable": self.type_cons,
                        "quantite_dotee": 2,
                        "consommables": [unite],
                    }
                ],
            )

    def test_dotation_non_tracable_decremente_le_stock_sans_unite(self):
        services.enregistrer_approvisionnement(
            operateur_it=self.gestionnaire,
            type_consommable=self.type_cons_non_tracable,
            type_mouvement=Approvisionnement.TypeMouvement.STOCKAGE_INITIAL,
            quantite_ajoutee=10,
        )

        dotation = services.creer_dotation(
            operateur_it=self.gestionnaire,
            dept_source=self.it,
            dept_destinataire=self.rh,
            employe_transmetteur=self.transmetteur,
            lignes=[
                {
                    "type_consommable": self.type_cons_non_tracable,
                    "quantite_dotee": 4,
                }
            ],
        )

        self.type_cons_non_tracable.refresh_from_db()
        self.assertEqual(self.type_cons_non_tracable.quantite_stock_actuelle, 6)
        self.assertEqual(dotation.lignes.count(), 1)
        self.assertEqual(dotation.attributions.count(), 0)

    def test_dotation_refuse_une_unite_d_un_autre_type(self):
        self._approvisionner_consommables(1, prefix="DOT-TYPE")
        unite = Consommable.objects.get(code_barre_lot="DOT-TYPE-0")

        autre_type = TypeConsommable.objects.create(
            designation="Toner autre",
            categorie=TypeConsommable.Categorie.TONER,
            reference="AUTRE-TONER",
            unite_mesure=TypeConsommable.UniteMesure.UNITE,
            unite_usage=TypeConsommable.UniteUsage.PAGES,
            est_tracable_unitairement=True,
        )

        with self.assertRaises(BusinessLogicError):
            services.creer_dotation(
                operateur_it=self.gestionnaire,
                dept_source=self.it,
                dept_destinataire=self.rh,
                employe_transmetteur=self.transmetteur,
                lignes=[
                    {
                        "type_consommable": autre_type,
                        "quantite_dotee": 1,
                        "consommables": [unite],
                    }
                ],
            )

    def test_dotation_exige_un_departement_source_it(self):
        with self.assertRaises(ServiceITRequisError):
            services.creer_dotation(
                operateur_it=self.gestionnaire,
                dept_source=self.rh,
                dept_destinataire=self.fin,
                employe_transmetteur=self.transmetteur,
                lignes=[
                    {
                        "type_consommable": self.type_cons_non_tracable,
                        "quantite_dotee": 1,
                    }
                ],
            )

    def test_dotation_refuse_une_unite_deja_dotee(self):
        self._approvisionner_consommables(1, prefix="DOT-REJOU")
        unite = Consommable.objects.get(code_barre_lot="DOT-REJOU-0")
        services.creer_dotation(
            operateur_it=self.gestionnaire,
            dept_source=self.it,
            dept_destinataire=self.rh,
            employe_transmetteur=self.transmetteur,
            lignes=[
                {
                    "type_consommable": self.type_cons,
                    "quantite_dotee": 1,
                    "consommables": [unite],
                }
            ],
        )

        with self.assertRaises((StockInsuffisantError, TransitionStatutInvalideError)):
            services.creer_dotation(
                operateur_it=self.gestionnaire,
                dept_source=self.it,
                dept_destinataire=self.fin,
                employe_transmetteur=self.transmetteur,
                lignes=[
                    {
                        "type_consommable": self.type_cons,
                        "quantite_dotee": 1,
                        "consommables": [unite],
                    }
                ],
            )

    # ------------------------------------------------------------------
    # Selectors et tâches
    # ------------------------------------------------------------------

    def test_selecteurs_appliquent_le_cloisonnement_par_departement(self):
        affectation_rh = self._creer_affectation(1, prefix="VIS-RH")

        self._approvisionner_investissements(1, prefix="VIS-FIN")
        investissement_fin = Investissement.objects.get(code_inventaire="VIS-FIN-0")
        affectation_fin = services.creer_affectation(
            operateur_it=self.gestionnaire,
            dept_source=self.it,
            dept_destinataire=self.fin,
            employe_transmetteur=self.transmetteur,
            investissements=[investissement_fin],
        )

        gestionnaire = self.gestionnaire
        transmetteur = self.transmetteur
        employe_fin = self.employe_fin

        self.assertEqual(
            set(selectors.get_affectations_for_user(user=gestionnaire)),
            {affectation_rh, affectation_fin},
        )
        self.assertEqual(
            list(selectors.get_affectations_for_user(user=transmetteur)),
            [affectation_rh],
        )
        self.assertEqual(
            list(selectors.get_affectations_for_user(user=employe_fin)),
            [affectation_fin],
        )

    def test_seul_le_service_it_voit_les_approvisionnements(self):
        appro = self._approvisionner_investissements(1, prefix="VIS-APPRO")

        self.assertEqual(
            list(selectors.get_approvisionnements_for_user(user=self.gestionnaire)),
            [appro],
        )
        self.assertEqual(
            selectors.get_approvisionnements_for_user(user=self.transmetteur).count(),
            0,
        )

    def test_alerter_stock_critique_retourne_les_fiches_sous_seuil(self):
        self._approvisionner_consommables(1, prefix="ALERTE")
        self.type_cons.seuil_alerte = 5
        self.type_cons.save(update_fields=["seuil_alerte"])

        alertes = alerter_stock_critique()

        self.assertTrue(
            any(
                alerte["categorie"] == "CONSOMMABLE"
                and alerte["id"] == self.type_cons.pk
                for alerte in alertes
            )
        )
