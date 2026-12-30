"""Tests métier du suivi d'exploitation et de l'audit des retours."""

import threading
from datetime import date
from unittest.mock import AsyncMock, patch

from django.test import TestCase, override_settings

from apps.catalog.models import (
    Compatibilite,
    Consommable,
    Investissement,
    TypeConsommable,
    TypeInvestissement,
)
from apps.core.exceptions import (
    BusinessLogicError,
    ServiceITRequisError,
    TransitionStatutInvalideError,
)
from apps.inventory import services as inventory_services
from apps.inventory.models import Approvisionnement
from apps.organization.models import Departement, Employe, Role
from apps.tracking import selectors, services, snmp
from apps.tracking.models import (
    InstallationConsommable,
    LectureSNMP,
    RetourConsommable,
)
from apps.tracking.tasks import lire_compteurs_snmp


class TrackingServiceTestCase(TestCase):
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
        cls.transmetteur = Employe.objects.create_user(
            email="transmetteur@example.com",
            password="Password123!",
            nom="Trans",
            prenom="Met",
            departement=cls.rh,
            role=Role.EMPLOYE,
        )
        cls.employe_rh = Employe.objects.create_user(
            email="employe.rh@example.com",
            password="Password123!",
            nom="Employe",
            prenom="Rh",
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
            reference=f"TRK-INV-{self._testMethodName}",
            unite_compteur=TypeInvestissement.UniteCompteur.PAGES,
        )
        self.type_cons = TypeConsommable.objects.create(
            designation="Toner HP 59A",
            categorie=TypeConsommable.Categorie.TONER,
            reference=f"TRK-CONS-{self._testMethodName}",
            unite_mesure=TypeConsommable.UniteMesure.UNITE,
            unite_usage=TypeConsommable.UniteUsage.PAGES,
            rendement_theorique=3000,
            est_tracable_unitairement=True,
        )
        self.type_papier = TypeConsommable.objects.create(
            designation="Ramette A4",
            categorie=TypeConsommable.Categorie.PAPIER,
            reference=f"TRK-PAPIER-{self._testMethodName}",
            unite_mesure=TypeConsommable.UniteMesure.RAMETTE,
            est_tracable_unitairement=False,
        )
        Compatibilite.objects.create(
            type_investissement=self.type_inv,
            type_consommable=self.type_cons,
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _creer_investissement_affecte(
        self,
        prefix: str,
        *,
        dept: Departement | None = None,
        type_investissement: TypeInvestissement | None = None,
    ) -> Investissement:
        type_investissement = type_investissement or self.type_inv
        inventory_services.enregistrer_approvisionnement(
            operateur_it=self.gestionnaire,
            type_investissement=type_investissement,
            type_mouvement=Approvisionnement.TypeMouvement.STOCKAGE_INITIAL,
            quantite_ajoutee=1,
            equipements=[
                {
                    "code_inventaire": prefix,
                    "numero_serie": f"SN-{prefix}",
                    "date_acquisition": date(2026, 1, 1),
                }
            ],
        )
        investissement = Investissement.objects.get(code_inventaire=prefix)
        inventory_services.creer_affectation(
            operateur_it=self.gestionnaire,
            dept_source=self.it,
            dept_destinataire=dept or self.rh,
            employe_transmetteur="Karim Bensalem",
            investissements=[investissement],
        )
        investissement.refresh_from_db()
        return investissement

    def _doter_papier(self) -> None:
        """Donne 10 ramettes au département RH."""
        inventory_services.enregistrer_approvisionnement(
            operateur_it=self.gestionnaire,
            type_consommable=self.type_papier,
            type_mouvement=Approvisionnement.TypeMouvement.STOCKAGE_INITIAL,
            quantite_ajoutee=10,
        )
        inventory_services.creer_dotation(
            operateur_it=self.gestionnaire,
            dept_source=self.it,
            dept_destinataire=self.rh,
            employe_transmetteur="Karim Bensalem",
            lignes=[{"type_consommable": self.type_papier, "quantite_dotee": 10}],
        )

    def _creer_toner_dote(
        self, prefix: str, *, dept: Departement | None = None
    ) -> Consommable:
        inventory_services.enregistrer_approvisionnement(
            operateur_it=self.gestionnaire,
            type_consommable=self.type_cons,
            type_mouvement=Approvisionnement.TypeMouvement.STOCKAGE_INITIAL,
            quantite_ajoutee=1,
            consommables=[{"code_barre_lot": prefix}],
        )
        consommable = Consommable.objects.get(code_barre_lot=prefix)
        inventory_services.creer_dotation(
            operateur_it=self.gestionnaire,
            dept_source=self.it,
            dept_destinataire=dept or self.rh,
            employe_transmetteur="Karim Bensalem",
            lignes=[
                {
                    "type_consommable": self.type_cons,
                    "quantite_dotee": 1,
                    "consommables": [consommable],
                }
            ],
        )
        consommable.refresh_from_db()
        return consommable

    def _preparer_installation(
        self, prefix: str, *, compteur: int = 12400, dept: Departement | None = None
    ):
        investissement = self._creer_investissement_affecte(
            f"{prefix}-INV", dept=dept
        )
        consommable = self._creer_toner_dote(f"{prefix}-LOT", dept=dept)
        installation = services.installer_consommable(
            operateur_it=self.gestionnaire,
            consommable=consommable,
            investissement=investissement,
            compteur_inv_debut=compteur,
        )
        return investissement, consommable, installation

    # ------------------------------------------------------------------
    # Installations
    # ------------------------------------------------------------------

    def test_installer_consommable(self):
        investissement = self._creer_investissement_affecte("INST-INV")
        consommable = self._creer_toner_dote("INST-LOT")

        installation = services.installer_consommable(
            operateur_it=self.gestionnaire,
            consommable=consommable,
            investissement=investissement,
            compteur_inv_debut=12400,
        )

        self.assertTrue(installation.est_active)
        self.assertEqual(installation.compteur_inv_debut, 12400)
        consommable.refresh_from_db()
        self.assertEqual(consommable.statut, Consommable.Statut.INSTALLE)

    def test_installer_refuse_un_consommable_non_dote(self):
        investissement = self._creer_investissement_affecte("INST-EN-STOCK-INV")
        inventory_services.enregistrer_approvisionnement(
            operateur_it=self.gestionnaire,
            type_consommable=self.type_cons,
            type_mouvement=Approvisionnement.TypeMouvement.STOCKAGE_INITIAL,
            quantite_ajoutee=1,
            consommables=[{"code_barre_lot": "INST-EN-STOCK-LOT"}],
        )
        consommable = Consommable.objects.get(code_barre_lot="INST-EN-STOCK-LOT")

        with self.assertRaises(TransitionStatutInvalideError):
            services.installer_consommable(
                operateur_it=self.gestionnaire,
                consommable=consommable,
                investissement=investissement,
                compteur_inv_debut=100,
            )

    def test_installer_refuse_un_consommable_incompatible(self):
        autre_type_inv = TypeInvestissement.objects.create(
            designation="Imprimante Canon",
            categorie=TypeInvestissement.Categorie.IMPRIMANTE,
            marque="Canon",
            reference="TRK-CANON",
            unite_compteur=TypeInvestissement.UniteCompteur.PAGES,
        )
        investissement = self._creer_investissement_affecte(
            "INST-INCOMPAT-INV", type_investissement=autre_type_inv
        )
        consommable = self._creer_toner_dote("INST-INCOMPAT-LOT")

        with self.assertRaises(BusinessLogicError) as ctx:
            services.installer_consommable(
                operateur_it=self.gestionnaire,
                consommable=consommable,
                investissement=investissement,
                compteur_inv_debut=100,
            )

        self.assertEqual(ctx.exception.code, "consommable_incompatible")

    def test_installer_refuse_un_departement_different(self):
        investissement = self._creer_investissement_affecte(
            "INST-FIN-INV", dept=self.fin
        )
        consommable = self._creer_toner_dote("INST-RH-LOT", dept=self.rh)

        with self.assertRaises(BusinessLogicError) as ctx:
            services.installer_consommable(
                operateur_it=self.gestionnaire,
                consommable=consommable,
                investissement=investissement,
                compteur_inv_debut=100,
            )

        self.assertEqual(ctx.exception.code, "departement_incompatible")

    def test_installer_refuse_un_compteur_inferieur_au_compteur_actuel(self):
        investissement = self._creer_investissement_affecte("INST-CTR-INV")
        investissement.compteur_actuel = 1000
        investissement.save(update_fields=["compteur_actuel"])
        consommable = self._creer_toner_dote("INST-CTR-LOT")

        with self.assertRaises(BusinessLogicError) as ctx:
            services.installer_consommable(
                operateur_it=self.gestionnaire,
                consommable=consommable,
                investissement=investissement,
                compteur_inv_debut=500,
            )

        self.assertEqual(ctx.exception.code, "compteur_incoherent")

    def test_installer_par_un_employe_de_son_departement(self):
        investissement = self._creer_investissement_affecte("INST-RH-EMP-INV")
        consommable = self._creer_toner_dote("INST-RH-EMP-LOT")

        installation = services.installer_consommable(
            operateur_it=self.employe_rh,
            consommable=consommable,
            investissement=investissement,
            compteur_inv_debut=100,
        )

        self.assertTrue(installation.est_active)
        consommable.refresh_from_db()
        self.assertEqual(consommable.statut, Consommable.Statut.INSTALLE)

    def test_installer_refuse_un_employe_d_un_autre_departement(self):
        investissement = self._creer_investissement_affecte(
            "INST-FIN-EMP-INV", dept=self.fin
        )
        consommable = self._creer_toner_dote("INST-FIN-EMP-LOT", dept=self.fin)

        with self.assertRaises(BusinessLogicError) as ctx:
            services.installer_consommable(
                operateur_it=self.employe_rh,
                consommable=consommable,
                investissement=investissement,
                compteur_inv_debut=100,
            )

        self.assertEqual(ctx.exception.code, "departement_incompatible")

    # ------------------------------------------------------------------
    # Retraits
    # ------------------------------------------------------------------

    def test_retirer_consommable(self):
        _, consommable, installation = self._preparer_installation("RETRAIT")

        closed = services.retirer_consommable(
            operateur_it=self.gestionnaire,
            installation=installation,
            compteur_inv_fin=13000,
        )

        self.assertFalse(closed.est_active)
        self.assertEqual(closed.compteur_inv_fin, 13000)
        consommable.refresh_from_db()
        self.assertEqual(consommable.statut, Consommable.Statut.CONSOMME)

    def test_retirer_refuse_une_installation_deja_cloturee(self):
        _, _, installation = self._preparer_installation("RETRAIT-DEUX")
        services.retirer_consommable(
            operateur_it=self.gestionnaire,
            installation=installation,
            compteur_inv_fin=13000,
        )

        with self.assertRaises(BusinessLogicError) as ctx:
            services.retirer_consommable(
                operateur_it=self.gestionnaire,
                installation=installation,
                compteur_inv_fin=14000,
            )

        self.assertEqual(ctx.exception.code, "installation_deja_cloturee")

    def test_retirer_refuse_un_compteur_inferieur(self):
        _, _, installation = self._preparer_installation(
            "RETRAIT-CTR", compteur=12400
        )

        with self.assertRaises(BusinessLogicError):
            services.retirer_consommable(
                operateur_it=self.gestionnaire,
                installation=installation,
                compteur_inv_fin=12000,
            )

    # ------------------------------------------------------------------
    # Relevés de compteurs
    # ------------------------------------------------------------------

    def test_enregistrer_releve_compteur(self):
        investissement = self._creer_investissement_affecte("RELEVE-INV")

        releve = services.enregistrer_releve_compteur(
            operateur_it=self.gestionnaire,
            investissement=investissement,
            date_debut_periode=date(2026, 1, 1),
            date_fin_periode=date(2026, 1, 31),
            compteur_debut=12000,
            compteur_fin=12500,
        )

        self.assertEqual(releve.consommation, 500)
        investissement.refresh_from_db()
        self.assertEqual(investissement.compteur_actuel, 12500)

    def test_releve_refuse_des_dates_incoherentes(self):
        investissement = self._creer_investissement_affecte("RELEVE-DATES")

        with self.assertRaises(BusinessLogicError) as ctx:
            services.enregistrer_releve_compteur(
                operateur_it=self.gestionnaire,
                investissement=investissement,
                date_debut_periode=date(2026, 1, 31),
                date_fin_periode=date(2026, 1, 1),
                compteur_debut=12000,
                compteur_fin=12500,
            )

        self.assertEqual(ctx.exception.code, "periode_invalide")

    def test_releve_refuse_un_compteur_decroissant(self):
        investissement = self._creer_investissement_affecte("RELEVE-DECROISSANT")
        investissement.compteur_actuel = 13000
        investissement.save(update_fields=["compteur_actuel"])

        with self.assertRaises(BusinessLogicError) as ctx:
            services.enregistrer_releve_compteur(
                operateur_it=self.gestionnaire,
                investissement=investissement,
                date_debut_periode=date(2026, 1, 1),
                date_fin_periode=date(2026, 1, 31),
                compteur_debut=12000,
                compteur_fin=13500,
            )

        self.assertEqual(ctx.exception.code, "compteur_incoherent")

    def test_releve_par_un_employe_sur_son_departement(self):
        investissement = self._creer_investissement_affecte("RELEVE-RH-EMP")

        releve = services.enregistrer_releve_compteur(
            operateur_it=self.employe_rh,
            investissement=investissement,
            date_debut_periode=date(2026, 1, 1),
            date_fin_periode=date(2026, 1, 31),
            compteur_debut=12000,
            compteur_fin=12500,
        )

        self.assertEqual(releve.consommation, 500)

    def test_releve_refuse_un_employe_d_un_autre_departement(self):
        investissement = self._creer_investissement_affecte(
            "RELEVE-FIN-EMP", dept=self.fin
        )

        with self.assertRaises(BusinessLogicError) as ctx:
            services.enregistrer_releve_compteur(
                operateur_it=self.employe_rh,
                investissement=investissement,
                date_debut_periode=date(2026, 1, 1),
                date_fin_periode=date(2026, 1, 31),
                compteur_debut=12000,
                compteur_fin=12500,
            )

        self.assertEqual(ctx.exception.code, "departement_incompatible")

    # ------------------------------------------------------------------
    # Retours
    # ------------------------------------------------------------------

    def test_declarer_retour_tracable(self):
        consommable = self._creer_toner_dote("RETOUR-LOT")

        retour = services.declarer_retour_consommable(
            declarant=self.employe_rh,
            type_consommable=self.type_cons,
            consommable=consommable,
            quantite_retournee=1,
            motif_retour="Arrêt prématuré",
            usage_declare_dept=400,
        )

        self.assertEqual(retour.departement_retour, self.rh)
        self.assertIsNone(retour.employe_it)
        self.assertFalse(retour.est_traite)
        self.assertEqual(retour.usage_declare_dept, 400)

    def test_declarer_retour_refuse_un_autre_departement(self):
        consommable = self._creer_toner_dote("RETOUR-AUTRE", dept=self.rh)

        with self.assertRaises(BusinessLogicError) as ctx:
            services.declarer_retour_consommable(
                declarant=self.employe_fin,
                type_consommable=self.type_cons,
                consommable=consommable,
                quantite_retournee=1,
                motif_retour="Retour",
            )

        self.assertEqual(ctx.exception.code, "departement_incompatible")

    def test_declarer_retour_non_tracable(self):
        self._doter_papier()

        retour = services.declarer_retour_consommable(
            declarant=self.employe_rh,
            type_consommable=self.type_papier,
            quantite_retournee=2,
            motif_retour="Excédent de stock",
        )

        self.assertIsNone(retour.consommable)
        self.assertEqual(retour.quantite_retournee, 2)

    def test_declarer_retour_refuse_un_doublon(self):
        consommable = self._creer_toner_dote("RETOUR-DOUBLON")
        services.declarer_retour_consommable(
            declarant=self.employe_rh,
            type_consommable=self.type_cons,
            consommable=consommable,
            quantite_retournee=1,
            motif_retour="Retour",
        )

        with self.assertRaises(BusinessLogicError) as ctx:
            services.declarer_retour_consommable(
                declarant=self.employe_rh,
                type_consommable=self.type_cons,
                consommable=consommable,
                quantite_retournee=1,
                motif_retour="Retour",
            )

        self.assertEqual(ctx.exception.code, "retour_deja_declare")

    # ------------------------------------------------------------------
    # Diagnostics
    # ------------------------------------------------------------------

    def test_diagnostic_scenario_anomalie_departement(self):
        investissement, consommable, installation = self._preparer_installation(
            "DIAG-ANOMALIE", compteur=12400
        )
        retour = services.declarer_retour_consommable(
            declarant=self.employe_rh,
            type_consommable=self.type_cons,
            consommable=consommable,
            quantite_retournee=1,
            motif_retour="Arrêt prématuré",
            usage_declare_dept=400,
        )

        retour = services.valider_diagnostic_retour(
            retour=retour,
            employe_it=self.gestionnaire,
            compteur_inv_fin=15350,
        )

        self.assertEqual(retour.usage_verifie_inv, 2950)
        self.assertEqual(
            retour.verdict_diagnostic,
            RetourConsommable.VerdictDiagnostic.ANOMALIE_DEPT,
        )
        self.assertTrue(retour.est_traite)
        self.assertEqual(retour.employe_it, self.gestionnaire)

        installation.refresh_from_db()
        self.assertEqual(installation.compteur_inv_fin, 15350)
        self.assertFalse(installation.est_active)

        consommable.refresh_from_db()
        self.assertEqual(consommable.statut, Consommable.Statut.RETOURNE)

    def test_diagnostic_verdict_usure_normale(self):
        _, consommable, _ = self._preparer_installation(
            "DIAG-USURE", compteur=0
        )
        retour = services.declarer_retour_consommable(
            declarant=self.employe_rh,
            type_consommable=self.type_cons,
            consommable=consommable,
            quantite_retournee=1,
            motif_retour="Rendement atteint",
            usage_declare_dept=3000,
        )

        retour = services.valider_diagnostic_retour(
            retour=retour,
            employe_it=self.gestionnaire,
            compteur_inv_fin=3000,
        )

        self.assertEqual(retour.usage_verifie_inv, 3000)
        self.assertEqual(
            retour.verdict_diagnostic,
            RetourConsommable.VerdictDiagnostic.USURE_NORMALE,
        )

    def test_diagnostic_sans_usage_declare_compare_au_rendement_theorique(self):
        _, consommable, _ = self._preparer_installation(
            "DIAG-NO-USAGE-DEF", compteur=1000
        )
        retour = services.declarer_retour_consommable(
            declarant=self.employe_rh,
            type_consommable=self.type_cons,
            consommable=consommable,
            quantite_retournee=1,
            motif_retour="Impression pâle",
        )

        retour = services.valider_diagnostic_retour(
            retour=retour,
            employe_it=self.gestionnaire,
            compteur_inv_fin=1400,
        )

        self.assertEqual(retour.usage_verifie_inv, 400)
        self.assertEqual(
            retour.verdict_diagnostic,
            RetourConsommable.VerdictDiagnostic.DEFAUT_CONSOMMABLE,
        )

    def test_diagnostic_utilise_le_compteur_snmp_si_compteur_fin_omis(self):
        investissement, consommable, _ = self._preparer_installation(
            "DIAG-SNMP-AUTO", compteur=1000
        )
        investissement.adresse_ip = "10.10.0.55"
        investissement.snmp_actif = True
        investissement.save(update_fields=["adresse_ip", "snmp_actif"])

        retour = services.declarer_retour_consommable(
            declarant=self.employe_rh,
            type_consommable=self.type_cons,
            consommable=consommable,
            quantite_retournee=1,
            motif_retour="Fin de vie",
        )

        with patch(
            "apps.tracking.snmp.lire_compteur",
            return_value=LectureSNMP(
                investissement=investissement,
                compteur=3800,
                numero_serie_lu=investissement.numero_serie or "",
                statut=LectureSNMP.Statut.SUCCES,
            ),
        ):
            retour = services.valider_diagnostic_retour(
                retour=retour,
                employe_it=self.gestionnaire,
            )

        self.assertEqual(retour.usage_verifie_inv, 2800)
        self.assertEqual(
            retour.verdict_diagnostic,
            RetourConsommable.VerdictDiagnostic.USURE_NORMALE,
        )

    def test_diagnostic_erreur_dotation_remet_en_stock(self):
        consommable = self._creer_toner_dote("DIAG-ERREUR")
        retour = services.declarer_retour_consommable(
            declarant=self.employe_rh,
            type_consommable=self.type_cons,
            consommable=consommable,
            quantite_retournee=1,
            motif_retour="Erreur de dotation",
        )

        retour = services.valider_diagnostic_retour(
            retour=retour,
            employe_it=self.gestionnaire,
            verdict_diagnostic=RetourConsommable.VerdictDiagnostic.ERREUR_DOTATION,
        )

        consommable.refresh_from_db()
        self.assertEqual(consommable.statut, Consommable.Statut.EN_STOCK)
        self.type_cons.refresh_from_db()
        self.assertEqual(self.type_cons.quantite_stock_actuelle, 1)

    def test_diagnostic_non_tracable_erreur_dotation_reintegre_le_stock(self):
        inventory_services.enregistrer_approvisionnement(
            operateur_it=self.gestionnaire,
            type_consommable=self.type_papier,
            type_mouvement=Approvisionnement.TypeMouvement.STOCKAGE_INITIAL,
            quantite_ajoutee=10,
        )
        inventory_services.creer_dotation(
            operateur_it=self.gestionnaire,
            dept_source=self.it,
            dept_destinataire=self.rh,
            employe_transmetteur="Karim Bensalem",
            lignes=[
                {
                    "type_consommable": self.type_papier,
                    "quantite_dotee": 2,
                }
            ],
        )
        retour = services.declarer_retour_consommable(
            declarant=self.employe_rh,
            type_consommable=self.type_papier,
            quantite_retournee=2,
            motif_retour="Erreur de dotation",
        )

        services.valider_diagnostic_retour(
            retour=retour,
            employe_it=self.gestionnaire,
            verdict_diagnostic=RetourConsommable.VerdictDiagnostic.ERREUR_DOTATION,
        )

        self.type_papier.refresh_from_db()
        self.assertEqual(self.type_papier.quantite_stock_actuelle, 10)

    def test_diagnostic_non_tracable_exige_un_verdict(self):
        self._doter_papier()
        retour = services.declarer_retour_consommable(
            declarant=self.employe_rh,
            type_consommable=self.type_papier,
            quantite_retournee=1,
            motif_retour="Retour",
        )

        with self.assertRaises(BusinessLogicError) as ctx:
            services.valider_diagnostic_retour(
                retour=retour,
                employe_it=self.gestionnaire,
            )

        self.assertEqual(ctx.exception.code, "verdict_requis")

    def test_diagnostic_refuse_un_second_traitement(self):
        _, consommable, _ = self._preparer_installation("DIAG-DEUX", compteur=0)
        retour = services.declarer_retour_consommable(
            declarant=self.employe_rh,
            type_consommable=self.type_cons,
            consommable=consommable,
            quantite_retournee=1,
            motif_retour="Retour",
            usage_declare_dept=3000,
        )
        services.valider_diagnostic_retour(
            retour=retour,
            employe_it=self.gestionnaire,
            compteur_inv_fin=3000,
        )

        with self.assertRaises(BusinessLogicError) as ctx:
            services.valider_diagnostic_retour(
                retour=retour,
                employe_it=self.gestionnaire,
                commentaire_it="Deuxième passage",
            )

        self.assertEqual(ctx.exception.code, "retour_deja_traite")

    def test_diagnostic_exige_un_operateur_it(self):
        _, consommable, _ = self._preparer_installation("DIAG-NON-IT")
        retour = services.declarer_retour_consommable(
            declarant=self.employe_rh,
            type_consommable=self.type_cons,
            consommable=consommable,
            quantite_retournee=1,
            motif_retour="Retour",
        )

        with self.assertRaises(ServiceITRequisError):
            services.valider_diagnostic_retour(
                retour=retour,
                employe_it=self.employe_rh,
                compteur_inv_fin=13000,
            )

    # ------------------------------------------------------------------
    # Selectors et tâches
    # ------------------------------------------------------------------

    def test_selecteurs_cloisonnent_par_departement(self):
        inv_rh, toner_rh, _ = self._preparer_installation(
            "VIS-RH", dept=self.rh
        )
        inv_fin, toner_fin, _ = self._preparer_installation(
            "VIS-FIN", dept=self.fin
        )
        retour_rh = services.declarer_retour_consommable(
            declarant=self.employe_rh,
            type_consommable=self.type_cons,
            consommable=toner_rh,
            quantite_retournee=1,
            motif_retour="Retour RH",
        )
        retour_fin = services.declarer_retour_consommable(
            declarant=self.employe_fin,
            type_consommable=self.type_cons,
            consommable=toner_fin,
            quantite_retournee=1,
            motif_retour="Retour FIN",
        )

        self.assertEqual(
            set(selectors.get_installations_for_user(user=self.gestionnaire)),
            set(InstallationConsommable.objects.all()),
        )
        self.assertEqual(
            list(selectors.get_installations_for_user(user=self.employe_rh)),
            list(InstallationConsommable.objects.filter(investissement=inv_rh)),
        )

        self.assertEqual(
            set(selectors.get_retours_for_user(user=self.gestionnaire)),
            {retour_rh, retour_fin},
        )
        self.assertEqual(
            list(selectors.get_retours_for_user(user=self.employe_rh)),
            [retour_rh],
        )
        self.assertEqual(
            list(selectors.get_retours_for_user(user=self.employe_fin)),
            [retour_fin],
        )
        self.assertEqual(
            list(selectors.get_retours_for_user(user=self.gestionnaire, traite=False)),
            list(RetourConsommable.objects.filter(verdict_diagnostic__isnull=True)),
        )
        self.assertFalse(
            selectors.get_retours_for_user(user=self.gestionnaire, traite=True)
            .filter(verdict_diagnostic__isnull=True)
            .exists()
        )

    # ------------------------------------------------------------------
    # Lectures SNMP
    # ------------------------------------------------------------------

    def _equipement_snmp(self, prefix: str) -> Investissement:
        investissement = self._creer_investissement_affecte(prefix)
        investissement.adresse_ip = "10.10.0.50"
        investissement.snmp_actif = True
        investissement.save(update_fields=["adresse_ip", "snmp_actif"])
        return investissement

    @staticmethod
    def _var_bind(oid: str, valeur) -> tuple[str, object]:
        return (oid, valeur)

    def _patch_snmp(self, *, err_indication=None, var_binds=()):
        return patch.multiple(
            "pysnmp.hlapi.v3arch.asyncio",
            UdpTransportTarget=type(
                "FauxTarget",
                (),
                {"create": AsyncMock(return_value=object())},
            ),
            get_cmd=AsyncMock(
                return_value=(err_indication, 0, 0, tuple(var_binds))
            ),
        )

    def test_lire_compteur_sans_supervision_journalise_un_echec(self):
        investissement = self._creer_investissement_affecte("SNMP-INACTIF")

        lecture = snmp.lire_compteur(investissement=investissement)

        self.assertEqual(lecture.statut, LectureSNMP.Statut.ECHEC)
        self.assertIn("supervision SNMP", lecture.message)

    def test_lire_compteur_sans_adresse_ip_journalise_un_echec(self):
        investissement = self._creer_investissement_affecte("SNMP-SANS-IP")
        investissement.snmp_actif = True
        investissement.save(update_fields=["snmp_actif"])

        lecture = snmp.lire_compteur(investissement=investissement)

        self.assertEqual(lecture.statut, LectureSNMP.Statut.ECHEC)
        self.assertIn("adresse IP", lecture.message)

    def test_lire_compteur_refuse_snmp_v3(self):
        investissement = self._equipement_snmp("SNMP-V3")
        investissement.snmp_version = "v3"
        investissement.save(update_fields=["snmp_version"])

        lecture = snmp.lire_compteur(investissement=investissement)

        self.assertEqual(lecture.statut, LectureSNMP.Statut.ECHEC)
        self.assertIn("v2c", lecture.message)

    def test_lire_compteur_succes_avec_serie_coherente(self):
        investissement = self._equipement_snmp("SNMP-SUCCES")
        var_binds = (
            self._var_bind(
                "1.3.6.1.2.1.43.10.2.1.4.1.1", 12500
            ),
            self._var_bind(
                "1.3.6.1.2.1.43.5.1.1.17.1", "sn-snmp-succes"
            ),
        )

        with self._patch_snmp(var_binds=var_binds):
            lecture = snmp.lire_compteur(investissement=investissement)

        self.assertEqual(lecture.statut, LectureSNMP.Statut.SUCCES)
        self.assertEqual(lecture.compteur, 12500)
        self.assertEqual(lecture.numero_serie_lu, "sn-snmp-succes")

    def test_lire_compteur_v1_relit_les_variables_separement(self):
        investissement = self._equipement_snmp("SNMP-V1")
        investissement.snmp_version = "v1"
        investissement.numero_serie = "3UX10085"
        investissement.save(update_fields=["snmp_version", "numero_serie"])

        get_cmd = AsyncMock(
            side_effect=[
                # SNMPv1 : une variable absente fait échouer toute la requête.
                (None, 2, 0, ()),
                (
                    None,
                    0,
                    0,
                    (self._var_bind("1.3.6.1.2.1.43.10.2.1.4.1.1", 36166),),
                ),
                (
                    None,
                    0,
                    0,
                    (
                        self._var_bind(
                            "1.3.6.1.2.1.43.5.1.1.17.1", "3UX10085"
                        ),
                    ),
                ),
            ]
        )

        with patch.multiple(
            "pysnmp.hlapi.v3arch.asyncio",
            UdpTransportTarget=type(
                "FauxTarget",
                (),
                {"create": AsyncMock(return_value=object())},
            ),
            get_cmd=get_cmd,
        ):
            lecture = snmp.lire_compteur(investissement=investissement)

        self.assertEqual(lecture.statut, LectureSNMP.Statut.SUCCES)
        self.assertEqual(lecture.compteur, 36166)
        self.assertEqual(lecture.numero_serie_lu, "3UX10085")
        self.assertEqual(get_cmd.await_count, 3)

    def test_lire_compteur_refuse_une_serie_differente(self):
        investissement = self._equipement_snmp("SNMP-SERIE-KO")
        var_binds = (
            self._var_bind(
                "1.3.6.1.2.1.43.10.2.1.4.1.1", 900
            ),
            self._var_bind(
                "1.3.6.1.2.1.43.5.1.1.17.1", "AUTRE-IMPRIMANTE"
            ),
        )

        with self._patch_snmp(var_binds=var_binds):
            lecture = snmp.lire_compteur(investissement=investissement)

        self.assertEqual(lecture.statut, LectureSNMP.Statut.ECHEC)
        self.assertIn("IP incohérente", lecture.message)
        investissement.refresh_from_db()
        self.assertEqual(investissement.compteur_actuel, None)

    def test_lire_compteur_journalise_un_timeout(self):
        investissement = self._equipement_snmp("SNMP-TIMEOUT")

        with self._patch_snmp(
            err_indication="No SNMP response received before timeout"
        ):
            lecture = snmp.lire_compteur(investissement=investissement)

        self.assertEqual(lecture.statut, LectureSNMP.Statut.ECHEC)
        self.assertIn("délai d'attente", lecture.message)

    def test_derniere_lecture_reussie_ignore_les_echecs(self):
        investissement = self._equipement_snmp("SNMP-DERNIERE")
        LectureSNMP.objects.create(
            investissement=investissement,
            compteur=None,
            statut=LectureSNMP.Statut.ECHEC,
            message="Timeout",
        )
        reussie = LectureSNMP.objects.create(
            investissement=investissement,
            compteur=4321,
            statut=LectureSNMP.Statut.SUCCES,
        )

        derniere = snmp.derniere_lecture_reussie(investissement=investissement)

        self.assertIsNotNone(derniere)
        self.assertEqual(derniere.pk, reussie.pk)

    @override_settings(SNMP_LECTURES_SIMULTANEES=3)
    def test_lecture_planifiee_interroge_plusieurs_equipements_a_la_fois(self):
        equipements = []
        for i in range(3):
            equipement = self._equipement_snmp(f"SNMP-LOT-{i}")
            equipement.adresse_ip = f"10.10.1.{i}"
            equipement.save(update_fields=["adresse_ip"])
            equipements.append(equipement)
        self._creer_investissement_affecte("SNMP-IGNORE")
        # Chaque lecture attend les deux autres : le test échoue si elles se
        # font l'une après l'autre.
        rendez_vous = threading.Barrier(3, timeout=5)

        def interroger(equipement):
            rendez_vous.wait()
            if equipement.pk == equipements[1].pk:
                return snmp.ResultatLecture(
                    statut=LectureSNMP.Statut.ECHEC, message="Muet", duree_ms=1
                )
            return snmp.ResultatLecture(
                statut=LectureSNMP.Statut.SUCCES,
                message="",
                duree_ms=1,
                compteur=equipement.pk,
            )

        with patch("apps.tracking.snmp._interroger", side_effect=interroger):
            bilan = lire_compteurs_snmp()

        self.assertEqual(bilan, {"total": 3, "succes": 2, "echecs": 1})
        # Chaque résultat est bien rangé sur son propre équipement.
        self.assertEqual(
            dict(LectureSNMP.objects.values_list("investissement_id", "compteur")),
            {
                equipements[0].pk: equipements[0].pk,
                equipements[1].pk: None,
                equipements[2].pk: equipements[2].pk,
            },
        )

    def test_tester_connexion_snmp_imprimante_sans_sauvegarder(self):
        investissement = self._creer_investissement_affecte("SNMP-TEST-IMP")
        var_binds = (
            self._var_bind("1.3.6.1.2.1.43.10.2.1.4.1.1", 4200),
            self._var_bind("1.3.6.1.2.1.43.5.1.1.17.1", "SN-SNMP-TEST-IMP"),
        )

        with self._patch_snmp(var_binds=var_binds):
            resultat = services.tester_connexion_snmp(
                operateur=self.gestionnaire,
                investissement=investissement,
                adresse_ip="10.20.30.40",
                snmp_port=161,
                snmp_version="v2c",
                snmp_community="public",
            )

        self.assertEqual(resultat.statut, LectureSNMP.Statut.SUCCES)
        self.assertEqual(resultat.compteur, 4200)
        self.assertEqual(resultat.numero_serie_lu, "SN-SNMP-TEST-IMP")
        investissement.refresh_from_db()
        self.assertIsNone(investissement.adresse_ip)
        self.assertFalse(
            LectureSNMP.objects.filter(investissement=investissement).exists()
        )

    def test_tester_connexion_snmp_equipement_reseau_mib2(self):
        type_switch = TypeInvestissement.objects.create(
            designation="Switch Cisco 24P",
            categorie=TypeInvestissement.Categorie.SWITCH,
            marque="Cisco",
            reference="TRK-SW-24",
            unite_compteur=TypeInvestissement.UniteCompteur.AUCUN,
        )
        investissement = self._creer_investissement_affecte(
            "SNMP-TEST-SW", type_investissement=type_switch
        )
        var_binds = (
            self._var_bind("1.3.6.1.2.1.1.1.0", "Cisco IOS Switch"),
            self._var_bind("1.3.6.1.2.1.1.5.0", "SW-ETAGE-2"),
        )

        with self._patch_snmp(var_binds=var_binds):
            resultat = services.tester_connexion_snmp(
                operateur=self.gestionnaire,
                investissement=investissement,
                adresse_ip="10.20.30.254",
                snmp_port=161,
                snmp_version="v2c",
            )

        self.assertEqual(resultat.statut, LectureSNMP.Statut.SUCCES)
        self.assertEqual(resultat.sys_descr, "Cisco IOS Switch")
        self.assertEqual(resultat.sys_name, "SW-ETAGE-2")

    def test_tester_connexion_snmp_sans_ip_retourne_echec(self):
        investissement = self._creer_investissement_affecte("SNMP-TEST-NOIP")

        resultat = services.tester_connexion_snmp(
            operateur=self.gestionnaire,
            investissement=investissement,
            adresse_ip=None,
        )

        self.assertEqual(resultat.statut, LectureSNMP.Statut.ECHEC)
        self.assertIn("adresse IP", resultat.message)

    def test_tester_connexion_snmp_utilise_communaute_existante_si_vide(self):
        investissement = self._equipement_snmp("SNMP-TEST-COMM")
        investissement.snmp_community = "secret-corp"
        investissement.save(update_fields=["snmp_community"])

        with patch(
            "apps.tracking.snmp._interroger_async",
            new=AsyncMock(
                return_value=snmp.ResultatLecture(
                    statut=LectureSNMP.Statut.SUCCES,
                    compteur=100,
                    numero_serie_lu="SN-SNMP-TEST-COMM",
                    message="",
                    duree_ms=15,
                )
            ),
        ) as mock_interroger:
            resultat = services.tester_connexion_snmp(
                operateur=self.gestionnaire,
                investissement=investissement,
                adresse_ip="10.99.0.10",
                snmp_community="",
            )

        self.assertEqual(resultat.statut, LectureSNMP.Statut.SUCCES)
        self.assertEqual(mock_interroger.call_args.kwargs["community"], "secret-corp")
        self.assertEqual(mock_interroger.call_args.kwargs["adresse_ip"], "10.99.0.10")
