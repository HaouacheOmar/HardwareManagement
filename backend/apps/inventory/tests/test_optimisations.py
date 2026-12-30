"""Tests de non-régression ciblés des optimisations du module inventory."""

from datetime import date
from unittest.mock import patch

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient

from apps.catalog.models import Consommable, Investissement, TypeConsommable, TypeInvestissement
from apps.core.exceptions import BusinessLogicError, StockInsuffisantError
from apps.inventory import selectors, services
from apps.inventory.models import (
    Approvisionnement,
    AttributionConsommable,
    Dotation,
    LigneAffectation,
    LigneDotation,
)
from apps.inventory.tasks import generer_bon_affectation_pdf, generer_bon_dotation_pdf
from apps.organization.models import Departement, Employe, Role


class InventoryOptimisationTestCase(TestCase):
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
            role=Role.OPERATEUR_IT,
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
            reference=f"OPT-INV-{self._testMethodName}",
            unite_compteur=TypeInvestissement.UniteCompteur.PAGES,
        )
        self.type_cons = TypeConsommable.objects.create(
            designation="Toner HP 59A",
            categorie=TypeConsommable.Categorie.TONER,
            reference=f"OPT-CONS-{self._testMethodName}",
            unite_mesure=TypeConsommable.UniteMesure.UNITE,
            unite_usage=TypeConsommable.UniteUsage.PAGES,
            est_tracable_unitairement=True,
        )
        self.type_cons_2 = TypeConsommable.objects.create(
            designation="Toner Canon 057",
            categorie=TypeConsommable.Categorie.TONER,
            reference=f"OPT-CONS2-{self._testMethodName}",
            unite_mesure=TypeConsommable.UniteMesure.UNITE,
            unite_usage=TypeConsommable.UniteUsage.PAGES,
            est_tracable_unitairement=True,
        )
        self.type_cons_non_tracable = TypeConsommable.objects.create(
            designation="Ramette A4",
            categorie=TypeConsommable.Categorie.PAPIER,
            reference=f"OPT-PAPIER-{self._testMethodName}",
            unite_mesure=TypeConsommable.UniteMesure.RAMETTE,
            est_tracable_unitairement=False,
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _approvisionner_investissements(self, quantite: int, prefix: str = "OPT"):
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

    def _approvisionner_consommables(
        self,
        type_consommable: TypeConsommable,
        quantite: int,
        prefix: str = "LOT",
    ):
        consommables = [
            {"code_barre_lot": f"{prefix}-{index}"} for index in range(quantite)
        ]
        return services.enregistrer_approvisionnement(
            operateur_it=self.gestionnaire,
            type_consommable=type_consommable,
            type_mouvement=Approvisionnement.TypeMouvement.STOCKAGE_INITIAL,
            quantite_ajoutee=quantite,
            consommables=consommables,
        )

    def _creer_affectation(self, prefix: str = "OPT-AFF", quantite: int = 2):
        self._approvisionner_investissements(quantite, prefix=prefix)
        investissements = list(
            Investissement.objects.filter(code_inventaire__startswith=prefix).order_by(
                "pk"
            )
        )
        affectation = services.creer_affectation(
            operateur_it=self.gestionnaire,
            dept_source=self.it,
            dept_destinataire=self.rh,
            employe_transmetteur="Karim Bensalem",
            investissements=investissements,
        )
        return affectation, investissements

    def _creer_dotation(self, prefix: str = "OPT-DOT", quantite: int = 2):
        self._approvisionner_consommables(self.type_cons, quantite, prefix=prefix)
        unites = list(
            Consommable.objects.filter(code_barre_lot__startswith=prefix).order_by("pk")
        )
        dotation = services.creer_dotation(
            operateur_it=self.gestionnaire,
            dept_source=self.it,
            dept_destinataire=self.rh,
            employe_transmetteur="Karim Bensalem",
            lignes=[
                {
                    "type_consommable": self.type_cons,
                    "quantite_dotee": quantite,
                    "consommables": unites,
                }
            ],
        )
        return dotation, unites

    # ------------------------------------------------------------------
    # Requêtes constantes (sélecteurs, tâches PDF, existence)
    # ------------------------------------------------------------------

    def test_selecteur_affectation_requetes_constantes(self):
        affectation, _ = self._creer_affectation(prefix="OPT-Q-AFF", quantite=4)

        with CaptureQueriesContext(connection) as queries:
            resultat = selectors.get_affectation_by_id(
                affectation_id=affectation.pk,
                user=self.gestionnaire,
            )
            lignes = list(resultat.lignes.all())

        self.assertEqual(len(queries), 2)
        self.assertEqual(len(lignes), 4)

    def test_selecteur_dotation_requetes_constantes(self):
        dotation, _ = self._creer_dotation(prefix="OPT-Q-DOT", quantite=4)

        with CaptureQueriesContext(connection) as queries:
            resultat = selectors.get_dotation_by_id(
                dotation_id=dotation.pk,
                user=self.gestionnaire,
            )
            lignes = list(resultat.lignes.all())
            attributions = list(resultat.attributions.all())

        self.assertEqual(len(queries), 3)
        self.assertEqual(len(lignes), 1)
        self.assertEqual(len(attributions), 4)

    def test_selecteurs_existence_une_seule_requete(self):
        affectation, _ = self._creer_affectation(prefix="OPT-EX-AFF", quantite=1)
        dotation, _ = self._creer_dotation(prefix="OPT-EX-DOT", quantite=1)

        with CaptureQueriesContext(connection) as queries:
            self.assertTrue(
                selectors.affectation_exists_for_user(
                    affectation_id=affectation.pk,
                    user=self.gestionnaire,
                )
            )
        self.assertEqual(len(queries), 1)

        with CaptureQueriesContext(connection) as queries:
            self.assertTrue(
                selectors.dotation_exists_for_user(
                    dotation_id=dotation.pk,
                    user=self.gestionnaire,
                )
            )
        self.assertEqual(len(queries), 1)

        self.assertFalse(
            selectors.affectation_exists_for_user(
                affectation_id=affectation.pk,
                user=self.employe_fin,
            )
        )
        self.assertFalse(
            selectors.dotation_exists_for_user(
                dotation_id=dotation.pk,
                user=self.employe_fin,
            )
        )

    def test_tache_pdf_affectation_requetes_constantes(self):
        affectation, _ = self._creer_affectation(prefix="OPT-PDF-AFF", quantite=3)

        with (
            patch(
                "apps.inventory.tasks._render_document",
                return_value="bon.pdf",
            ),
            CaptureQueriesContext(connection) as queries,
        ):
            resultat = generer_bon_affectation_pdf(affectation.pk)

        self.assertEqual(resultat, "bon.pdf")
        self.assertEqual(len(queries), 2)

    def test_tache_pdf_dotation_requetes_constantes(self):
        dotation, _ = self._creer_dotation(prefix="OPT-PDF-DOT", quantite=3)

        with (
            patch(
                "apps.inventory.tasks._render_document",
                return_value="bon.pdf",
            ),
            CaptureQueriesContext(connection) as queries,
        ):
            resultat = generer_bon_dotation_pdf(dotation.pk)

        self.assertEqual(resultat, "bon.pdf")
        self.assertEqual(len(queries), 3)

    # ------------------------------------------------------------------
    # Verrouillage déterministe, chunking et écritures groupées
    # ------------------------------------------------------------------

    def test_par_lots_respecte_la_limite_sql_server(self):
        lots = list(services._par_lots(list(range(1201))))

        self.assertEqual([len(lot) for lot in lots], [500, 500, 201])
        self.assertEqual(lots[0][0], 0)
        self.assertEqual(lots[-1][-1], 1200)

    def test_lock_by_ids_retourne_les_instances_triees_par_pk(self):
        self._approvisionner_investissements(3, prefix="OPT-LOCK")
        investissements = list(
            Investissement.objects.filter(code_inventaire__startswith="OPT-LOCK").order_by(
                "pk"
            )
        )
        identifiants = [inv.pk for inv in reversed(investissements)]

        with CaptureQueriesContext(connection) as queries:
            verrouilles = services.AffectationService._lock_by_ids(
                Investissement,
                identifiants,
            )

        self.assertEqual(len(queries), 1)
        self.assertEqual(
            [instance.pk for instance in verrouilles],
            sorted(identifiants),
        )

    # ------------------------------------------------------------------
    # Dotations multi-lignes et validations avant écriture
    # ------------------------------------------------------------------

    def test_dotation_multi_lignes_verrouille_et_applique_toutes_les_lignes(self):
        self._approvisionner_consommables(self.type_cons, 2, prefix="OPT-ML-A")
        self._approvisionner_consommables(self.type_cons_2, 2, prefix="OPT-ML-B")
        unites_a = list(
            Consommable.objects.filter(code_barre_lot__startswith="OPT-ML-A").order_by(
                "pk"
            )
        )
        unites_b = list(
            Consommable.objects.filter(code_barre_lot__startswith="OPT-ML-B").order_by(
                "pk"
            )
        )

        dotation = services.creer_dotation(
            operateur_it=self.gestionnaire,
            dept_source=self.it,
            dept_destinataire=self.rh,
            employe_transmetteur="Karim Bensalem",
            lignes=[
                {
                    "type_consommable": self.type_cons_2,
                    "quantite_dotee": 2,
                    "consommables": unites_b,
                },
                {
                    "type_consommable": self.type_cons,
                    "quantite_dotee": 2,
                    "consommables": unites_a,
                },
            ],
        )

        self.assertEqual(
            set(dotation.lignes.values_list("type_consommable_id", flat=True)),
            {self.type_cons.pk, self.type_cons_2.pk},
        )
        self.assertEqual(dotation.attributions.count(), 4)
        for unite in [*unites_a, *unites_b]:
            unite.refresh_from_db()
            self.assertEqual(unite.statut, Consommable.Statut.DOTE)
        self.type_cons.refresh_from_db()
        self.type_cons_2.refresh_from_db()
        self.assertEqual(self.type_cons.quantite_stock_actuelle, 0)
        self.assertEqual(self.type_cons_2.quantite_stock_actuelle, 0)

    def test_dotation_invalide_en_seconde_ligne_annule_tout(self):
        self._approvisionner_consommables(self.type_cons, 2, prefix="OPT-RB-A")
        self._approvisionner_consommables(self.type_cons_2, 1, prefix="OPT-RB-B")
        unites_a = list(
            Consommable.objects.filter(code_barre_lot__startswith="OPT-RB-A").order_by(
                "pk"
            )
        )
        unites_b = list(
            Consommable.objects.filter(code_barre_lot__startswith="OPT-RB-B").order_by(
                "pk"
            )
        )

        with self.assertRaises(StockInsuffisantError):
            services.creer_dotation(
                operateur_it=self.gestionnaire,
                dept_source=self.it,
                dept_destinataire=self.rh,
                employe_transmetteur="Karim Bensalem",
                lignes=[
                    {
                        "type_consommable": self.type_cons,
                        "quantite_dotee": 2,
                        "consommables": unites_a,
                    },
                    {
                        "type_consommable": self.type_cons_2,
                        "quantite_dotee": 2,
                        "consommables": unites_b,
                    },
                ],
            )

        self.assertEqual(Dotation.objects.count(), 0)
        self.assertEqual(LigneDotation.objects.count(), 0)
        self.assertEqual(AttributionConsommable.objects.count(), 0)
        for unite in [*unites_a, *unites_b]:
            unite.refresh_from_db()
            self.assertEqual(unite.statut, Consommable.Statut.EN_STOCK)
        self.type_cons.refresh_from_db()
        self.type_cons_2.refresh_from_db()
        self.assertEqual(self.type_cons.quantite_stock_actuelle, 2)
        self.assertEqual(self.type_cons_2.quantite_stock_actuelle, 1)

    def test_dotation_quantite_invalide_ne_cree_pas_d_entete(self):
        with self.assertRaises(BusinessLogicError) as ctx:
            services.creer_dotation(
                operateur_it=self.gestionnaire,
                dept_source=self.it,
                dept_destinataire=self.rh,
                employe_transmetteur="Karim Bensalem",
                lignes=[
                    {
                        "type_consommable": self.type_cons_non_tracable,
                        "quantite_dotee": 0,
                    }
                ],
            )

        self.assertEqual(ctx.exception.code, "quantite_invalide")
        self.assertEqual(Dotation.objects.count(), 0)
        self.assertEqual(LigneDotation.objects.count(), 0)

    def test_affectation_multi_types_met_a_jour_statuts_et_stocks(self):
        self._approvisionner_investissements(2, prefix="OPT-AFF-MT")
        investissements = list(
            Investissement.objects.filter(
                code_inventaire__startswith="OPT-AFF-MT"
            ).order_by("pk")
        )
        affectation = services.creer_affectation(
            operateur_it=self.gestionnaire,
            dept_source=self.it,
            dept_destinataire=self.rh,
            employe_transmetteur="Karim Bensalem",
            investissements=list(reversed(investissements)),
        )

        self.assertEqual(LigneAffectation.objects.filter(affectation=affectation).count(), 2)
        for investissement in investissements:
            investissement.refresh_from_db()
            self.assertEqual(investissement.statut, Investissement.Statut.AFFECTE)
            self.assertEqual(investissement.departement_actuel, self.rh)
        self.type_inv.refresh_from_db()
        self.assertEqual(self.type_inv.quantite_stock_actuelle, 0)
        self.assertEqual(
            list(
                affectation.lignes.order_by("pk").values_list(
                    "investissement_id", flat=True
                )
            ),
            [inv.pk for inv in investissements],
        )

    # ------------------------------------------------------------------
    # Invalidation du cache après commit
    # ------------------------------------------------------------------

    def test_invalidation_cache_apres_commit_approvisionnement(self):
        with patch.object(services.MouvementCacheService, "invalider") as invalider:
            with self.captureOnCommitCallbacks(execute=True):
                services.enregistrer_approvisionnement(
                    operateur_it=self.gestionnaire,
                    type_consommable=self.type_cons_non_tracable,
                    type_mouvement=Approvisionnement.TypeMouvement.STOCKAGE_INITIAL,
                    quantite_ajoutee=3,
                )
            invalider.assert_called_once_with()

    def test_invalidation_cache_apres_commit_affectation(self):
        self._approvisionner_investissements(1, prefix="OPT-CACHE-AFF")
        investissement = Investissement.objects.get(code_inventaire="OPT-CACHE-AFF-0")

        with patch.object(services.MouvementCacheService, "invalider") as invalider:
            with self.captureOnCommitCallbacks(execute=True):
                services.creer_affectation(
                    operateur_it=self.gestionnaire,
                    dept_source=self.it,
                    dept_destinataire=self.rh,
                    employe_transmetteur="Karim Bensalem",
                    investissements=[investissement],
                )
            invalider.assert_called_once_with(
                departement_ids=(self.it.pk, self.rh.pk)
            )

    def test_invalidation_cache_non_executee_sur_rollback(self):
        with (
            patch.object(services.MouvementCacheService, "invalider") as invalider,
            self.captureOnCommitCallbacks(execute=True),
            self.assertRaises(BusinessLogicError),
        ):
            services.creer_dotation(
                operateur_it=self.gestionnaire,
                dept_source=self.it,
                dept_destinataire=self.rh,
                employe_transmetteur="Karim Bensalem",
                lignes=[
                    {
                        "type_consommable": self.type_cons_non_tracable,
                        "quantite_dotee": 0,
                    }
                ],
            )
        invalider.assert_not_called()

    # ------------------------------------------------------------------
    # Réponses POST sans N+1 à la sérialisation
    # ------------------------------------------------------------------

    def test_post_affectation_budget_requetes(self):
        self._approvisionner_investissements(3, prefix="OPT-POST-AFF")
        investissements = list(
            Investissement.objects.filter(
                code_inventaire__startswith="OPT-POST-AFF"
            ).order_by("pk")
        )
        client = APIClient()
        client.force_authenticate(user=self.gestionnaire)

        with (
            patch("apps.inventory.services.change_investissement_statut"),
            CaptureQueriesContext(connection) as queries,
        ):
            response = client.post(
                reverse("inventory:affectation-list-create"),
                {
                    "dept_source_id": self.it.pk,
                    "dept_destinataire_id": self.rh.pk,
                    "employe_transmetteur": "Karim Bensalem",
                    "investissement_ids": [inv.pk for inv in investissements],
                },
                format="json",
            )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(len(response.data["lignes"]), 3)
        # 2 départements + 3 investissements (validation DRF) + verrou +
        # en-tête + bulk lignes + save/release + 2 requêtes de sérialisation.
        # Dont une lecture des privilèges de l'opérateur IT, ajustables en base.
        self.assertEqual(len(queries), 13)

    def test_post_dotation_budget_requetes(self):
        self._approvisionner_consommables(self.type_cons, 4, prefix="OPT-POST-DOT")
        unites = list(
            Consommable.objects.filter(
                code_barre_lot__startswith="OPT-POST-DOT"
            ).order_by("pk")
        )
        client = APIClient()
        client.force_authenticate(user=self.gestionnaire)

        with (
            patch("apps.inventory.services.change_consommable_statut"),
            CaptureQueriesContext(connection) as queries,
        ):
            response = client.post(
                reverse("inventory:dotation-list-create"),
                {
                    "dept_source_id": self.it.pk,
                    "dept_destinataire_id": self.rh.pk,
                    "employe_transmetteur": "Karim Bensalem",
                    "lignes": [
                        {
                            "type_consommable_id": self.type_cons.pk,
                            "quantite_dotee": 4,
                            "consommable_ids": [unite.pk for unite in unites],
                        }
                    ],
                },
                format="json",
            )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(len(response.data["lignes"]), 1)
        self.assertEqual(len(response.data["attributions"]), 4)
        # Validation DRF + verrous type/unités + en-tête + bulk lignes et
        # attributions + save/release + 3 requêtes de sérialisation.
        # Dont une lecture des privilèges de l'opérateur IT, ajustables en base.
        self.assertEqual(len(queries), 18)
