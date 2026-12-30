"""Tests de non-régression ciblés des optimisations du module tracking."""

from datetime import date, datetime
from unittest.mock import MagicMock, patch

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.catalog.models import (
    Compatibilite,
    Consommable,
    Investissement,
    TypeConsommable,
    TypeInvestissement,
)
from apps.core.exceptions import BusinessLogicError
from apps.inventory import services as inventory_services
from apps.inventory.models import Approvisionnement
from apps.organization.models import Departement, Employe, Role
from apps.tracking import selectors, services
from apps.tracking.models import (
    InstallationConsommable,
    LectureSNMP,
    ReleveCompteur,
    RetourConsommable,
)
from apps.tracking.tasks import (
    _bornes_mois,
    generer_rapport_mensuel_compteurs,
)


class TrackingOptimisationTestCase(TestCase):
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
        self.client = APIClient()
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
            rendement_theorique=3000,
            est_tracable_unitairement=True,
        )
        self.type_papier = TypeConsommable.objects.create(
            designation="Ramette A4",
            categorie=TypeConsommable.Categorie.PAPIER,
            reference=f"OPT-PAP-{self._testMethodName}",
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

    def _authenticate(self, user=None):
        self.client.force_authenticate(user=user or self.gestionnaire)

    def _creer_investissement_affecte(
        self, prefix: str, *, dept: Departement | None = None
    ) -> Investissement:
        inventory_services.enregistrer_approvisionnement(
            operateur_it=self.gestionnaire,
            type_investissement=self.type_inv,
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
        self,
        prefix: str,
        *,
        compteur: int = 12400,
        dept: Departement | None = None,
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

    def _activer_snmp(self, investissement: Investissement) -> None:
        investissement.adresse_ip = "10.20.30.40"
        investissement.snmp_actif = True
        investissement.save(update_fields=["adresse_ip", "snmp_actif"])

    def _creer_retour_non_tracable(self, quantite: int = 2):
        return services.declarer_retour_consommable(
            declarant=self.employe_rh,
            type_consommable=self.type_papier,
            quantite_retournee=quantite,
            motif_retour="Retour de test",
        )

    # ------------------------------------------------------------------
    # Requêtes constantes des sélecteurs
    # ------------------------------------------------------------------

    def test_selecteurs_installations_et_releves_sans_n_plus_un(self):
        self._preparer_installation("OPT-SEL-INST-A", compteur=100)
        inv_b, _, _ = self._preparer_installation(
            "OPT-SEL-INST-B", compteur=100
        )
        for index, (debut, fin) in enumerate(((0, 50), (50, 120))):
            services.enregistrer_releve_compteur(
                operateur_it=self.gestionnaire,
                investissement=inv_b,
                date_debut_periode=date(2026, 1, 1 + index),
                date_fin_periode=date(2026, 1, 1 + index),
                compteur_debut=debut,
                compteur_fin=fin,
            )

        with CaptureQueriesContext(connection) as installations_queries:
            installations = list(
                selectors.get_installations_for_user(user=self.gestionnaire)
            )
            for installation in installations:
                self.assertIsNotNone(installation.consommable.type_consommable)
                self.assertIsNotNone(
                    installation.investissement.type_investissement
                )

        self.assertEqual(len(installations), 2)
        self.assertEqual(len(installations_queries), 1)
        self.assertNotIn(
            "org_departement", installations_queries[0]["sql"]
        )

        with CaptureQueriesContext(connection) as releves_queries:
            releves = list(
                selectors.get_releves_for_user(user=self.gestionnaire)
            )
            for releve in releves:
                self.assertIsNotNone(
                    releve.investissement.type_investissement
                )

        self.assertEqual(len(releves), 2)
        self.assertEqual(len(releves_queries), 1)
        self.assertNotIn("org_departement", releves_queries[0]["sql"])

    def test_selecteur_retours_utilise_le_prefetch_constante(self):
        _, consommable_a, _ = self._preparer_installation("OPT-SEL-RET-A")
        _, consommable_b, _ = self._preparer_installation("OPT-SEL-RET-B")
        for consommable in (consommable_a, consommable_b):
            services.declarer_retour_consommable(
                declarant=self.employe_rh,
                type_consommable=self.type_cons,
                consommable=consommable,
                quantite_retournee=1,
                motif_retour="Retour",
            )

        with CaptureQueriesContext(connection) as queries:
            retours = list(
                selectors.get_retours_for_user(user=self.gestionnaire)
            )
            for retour in retours:
                self.assertIsNotNone(retour.type_consommable)
                self.assertIsNotNone(retour.consommable.type_consommable)
                self.assertIsNotNone(retour.departement_retour)
                self.assertIsNone(retour.employe_it)
                self.assertEqual(
                    len(retour.consommable.installations_actives_prefetched),
                    1,
                )

        self.assertEqual(len(retours), 2)
        self.assertEqual(len(queries), 2)

    # ------------------------------------------------------------------
    # Bornes de dates sargables
    # ------------------------------------------------------------------

    def test_bornes_journalieres_installation_inclusives_exclusives(self):
        _, _, installation_minuit = self._preparer_installation(
            "OPT-BORNE-INST-MINUIT"
        )
        _, _, installation_veille = self._preparer_installation(
            "OPT-BORNE-INST-VEILLE"
        )
        _, _, installation_lendemain = self._preparer_installation(
            "OPT-BORNE-INST-LENDEMAIN"
        )
        InstallationConsommable.objects.filter(
            pk=installation_veille.pk
        ).update(
            date_installation=timezone.make_aware(
                datetime(2026, 5, 9, 23, 59, 59)
            )
        )
        InstallationConsommable.objects.filter(
            pk=installation_minuit.pk
        ).update(
            date_installation=timezone.make_aware(
                datetime(2026, 5, 10, 0, 0, 0)
            )
        )
        InstallationConsommable.objects.filter(
            pk=installation_lendemain.pk
        ).update(
            date_installation=timezone.make_aware(
                datetime(2026, 5, 11, 0, 0, 0)
            )
        )

        jour = set(
            selectors.get_installations_for_user(
                user=self.gestionnaire,
                date_debut=date(2026, 5, 10),
                date_fin=date(2026, 5, 10),
            ).values_list("pk", flat=True)
        )
        self.assertEqual(jour, {installation_minuit.pk})

        debut_lendemain = set(
            selectors.get_installations_for_user(
                user=self.gestionnaire,
                date_debut=date(2026, 5, 11),
            ).values_list("pk", flat=True)
        )
        self.assertEqual(debut_lendemain, {installation_lendemain.pk})

        fin_veille = set(
            selectors.get_installations_for_user(
                user=self.gestionnaire,
                date_fin=date(2026, 5, 9),
            ).values_list("pk", flat=True)
        )
        self.assertEqual(fin_veille, {installation_veille.pk})

    def test_bornes_journalieres_retour_inclusives_exclusives(self):
        retour_minuit = self._creer_retour_non_tracable()
        retour_veille = self._creer_retour_non_tracable()
        retour_lendemain = self._creer_retour_non_tracable()
        RetourConsommable.objects.filter(pk=retour_veille.pk).update(
            date_retour=timezone.make_aware(datetime(2026, 5, 9, 23, 59, 59))
        )
        RetourConsommable.objects.filter(pk=retour_minuit.pk).update(
            date_retour=timezone.make_aware(datetime(2026, 5, 10, 0, 0, 0))
        )
        RetourConsommable.objects.filter(pk=retour_lendemain.pk).update(
            date_retour=timezone.make_aware(datetime(2026, 5, 11, 0, 0, 0))
        )

        jour = set(
            selectors.get_retours_for_user(
                user=self.gestionnaire,
                date_debut=date(2026, 5, 10),
                date_fin=date(2026, 5, 10),
            ).values_list("pk", flat=True)
        )
        self.assertEqual(jour, {retour_minuit.pk})

        fin_veille = set(
            selectors.get_retours_for_user(
                user=self.gestionnaire,
                date_fin=date(2026, 5, 9),
            ).values_list("pk", flat=True)
        )
        self.assertEqual(fin_veille, {retour_veille.pk})

        debut_lendemain = set(
            selectors.get_retours_for_user(
                user=self.gestionnaire,
                date_debut=date(2026, 5, 11),
            ).values_list("pk", flat=True)
        )
        self.assertEqual(debut_lendemain, {retour_lendemain.pk})

    def test_rapport_mensuel_bornes_mois_et_bascule_annee(self):
        self.assertEqual(
            _bornes_mois(2026, 12),
            (date(2026, 12, 1), date(2027, 1, 1)),
        )
        self.assertEqual(
            _bornes_mois(2027, 1),
            (date(2027, 1, 1), date(2027, 2, 1)),
        )

        inv_decembre = self._creer_investissement_affecte(
            "OPT-RAP-DEC-INV"
        )
        inv_janvier = self._creer_investissement_affecte(
            "OPT-RAP-JAN-INV"
        )
        services.enregistrer_releve_compteur(
            operateur_it=self.gestionnaire,
            investissement=inv_decembre,
            date_debut_periode=date(2026, 12, 1),
            date_fin_periode=date(2026, 12, 31),
            compteur_debut=0,
            compteur_fin=100,
        )
        services.enregistrer_releve_compteur(
            operateur_it=self.gestionnaire,
            investissement=inv_janvier,
            date_debut_periode=date(2027, 1, 1),
            date_fin_periode=date(2027, 1, 1),
            compteur_debut=0,
            compteur_fin=50,
        )

        retour_decembre = self._creer_retour_non_tracable(1)
        retour_janvier = self._creer_retour_non_tracable(1)
        RetourConsommable.objects.filter(pk=retour_decembre.pk).update(
            date_retour=timezone.make_aware(
                datetime(2026, 12, 31, 23, 59, 59)
            )
        )
        RetourConsommable.objects.filter(pk=retour_janvier.pk).update(
            date_retour=timezone.make_aware(datetime(2027, 1, 1, 0, 0, 0))
        )

        rapport_decembre = generer_rapport_mensuel_compteurs(
            annee=2026, mois=12
        )
        rapport_janvier = generer_rapport_mensuel_compteurs(
            annee=2027, mois=1
        )

        par_dept_dec = {
            entree["departement"]: entree for entree in rapport_decembre
        }
        par_dept_jan = {
            entree["departement"]: entree for entree in rapport_janvier
        }
        self.assertEqual(
            par_dept_dec["Ressources Humaines"]["consommation_compteurs"],
            100,
        )
        self.assertEqual(
            par_dept_dec["Ressources Humaines"]["nb_releves"], 1
        )
        self.assertEqual(
            par_dept_dec["Ressources Humaines"]["nb_retours"], 1
        )
        self.assertEqual(
            par_dept_jan["Ressources Humaines"]["consommation_compteurs"],
            50,
        )
        self.assertEqual(
            par_dept_jan["Ressources Humaines"]["nb_releves"], 1
        )
        self.assertEqual(
            par_dept_jan["Ressources Humaines"]["nb_retours"], 1
        )

    # ------------------------------------------------------------------
    # Dernière lecture SNMP : contrats et requêtes
    # ------------------------------------------------------------------

    def test_derniere_lecture_snmp_api_contrats_et_requetes(self):
        investissement = self._creer_investissement_affecte(
            "OPT-API-SNMP"
        )
        self._activer_snmp(investissement)
        echec = LectureSNMP.objects.create(
            investissement=investissement,
            compteur=None,
            statut=LectureSNMP.Statut.ECHEC,
            message="Timeout",
        )
        succes = LectureSNMP.objects.create(
            investissement=investissement,
            compteur=4321,
            statut=LectureSNMP.Statut.SUCCES,
        )
        url = reverse("tracking:releve-compteur-derniere-lecture")

        self._authenticate()
        self.assertEqual(self.client.get(url).status_code, 400)
        self.assertEqual(
            self.client.get(url, {"investissement_id": "abc"}).status_code,
            400,
        )
        self.assertEqual(
            self.client.get(
                url, {"investissement_id": investissement.pk + 99999}
            ).status_code,
            404,
        )

        self._authenticate(self.employe_fin)
        interdit = self.client.get(
            url, {"investissement_id": investissement.pk}
        )
        self.assertEqual(interdit.status_code, 400)
        self.assertEqual(interdit.data["code"], "departement_incompatible")

        self._authenticate()
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(
                url, {"investissement_id": investissement.pk}
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["lecture"]["id"], succes.pk)
        self.assertEqual(
            response.data["lecture"]["investissement"]["id"],
            investissement.pk,
        )
        self.assertNotEqual(response.data["lecture"]["id"], echec.pk)
        # Dont une lecture des privilèges de l'opérateur IT, ajustables en base.
        self.assertEqual(len(queries), 3)

        LectureSNMP.objects.filter(pk=succes.pk).update(
            statut=LectureSNMP.Statut.ECHEC
        )
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(
                url, {"investissement_id": investissement.pk}
            )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data["lecture"])
        self.assertEqual(len(queries), 3)

    # ------------------------------------------------------------------
    # Relevé alimenté par une lecture SNMP fournie
    # ------------------------------------------------------------------

    def test_enregistrer_releve_utilise_lecture_fournie_sans_rechargement(self):
        investissement = self._creer_investissement_affecte(
            "OPT-REL-LECTURE"
        )
        self._activer_snmp(investissement)
        lecture = LectureSNMP.objects.create(
            investissement=investissement,
            compteur=12500,
            statut=LectureSNMP.Statut.SUCCES,
        )

        with CaptureQueriesContext(connection) as queries:
            releve = services.enregistrer_releve_compteur(
                operateur_it=self.gestionnaire,
                investissement=investissement,
                date_debut_periode=date(2026, 1, 1),
                date_fin_periode=date(2026, 1, 31),
                compteur_debut=12000,
                compteur_fin=12500,
                lecture_snmp=lecture,
            )

        self.assertEqual(releve.lecture_snmp_id, lecture.pk)
        self.assertEqual(releve.source, ReleveCompteur.Source.SNMP)
        self.assertFalse(
            any("FROM \"trk_lecture_snmp\"" in q["sql"] for q in queries)
        )

    # ------------------------------------------------------------------
    # Retours : course sur le doublon
    # ------------------------------------------------------------------

    def test_declarer_retour_capture_integrity_error_en_doublon(self):
        consommable = self._creer_toner_dote("OPT-RET-DOUBLON")
        services.declarer_retour_consommable(
            declarant=self.employe_rh,
            type_consommable=self.type_cons,
            consommable=consommable,
            quantite_retournee=1,
            motif_retour="Retour",
        )
        faux_queryset = MagicMock()
        faux_queryset.exists.return_value = False

        with patch.object(
            RetourConsommable.objects,
            "filter",
            return_value=faux_queryset,
        ), self.assertRaises(BusinessLogicError) as ctx:
            services.declarer_retour_consommable(
                declarant=self.employe_rh,
                type_consommable=self.type_cons,
                consommable=consommable,
                quantite_retournee=1,
                motif_retour="Retour",
            )

        self.assertEqual(ctx.exception.code, "retour_deja_declare")
        self.assertEqual(
            RetourConsommable.objects.filter(
                consommable=consommable
            ).count(),
            1,
        )

    # ------------------------------------------------------------------
    # Diagnostic : lecture SNMP hors transaction et fallbacks
    # ------------------------------------------------------------------

    def _preparer_retour_snmp(self, prefix: str, compteur: int = 1000):
        investissement, consommable, installation = (
            self._preparer_installation(prefix, compteur=compteur)
        )
        self._activer_snmp(investissement)
        retour = services.declarer_retour_consommable(
            declarant=self.employe_rh,
            type_consommable=self.type_cons,
            consommable=consommable,
            quantite_retournee=1,
            motif_retour="Retour",
        )
        return investissement, consommable, installation, retour

    def test_diagnostic_appelle_snmp_une_fois_si_compteur_omis(self):
        investissement, _, _, retour = self._preparer_retour_snmp(
            "OPT-DIAG-SNMP"
        )
        lecture = LectureSNMP(
            investissement=investissement,
            compteur=3800,
            numero_serie_lu=investissement.numero_serie or "",
            statut=LectureSNMP.Statut.SUCCES,
        )

        with patch(
            "apps.tracking.snmp.lire_compteur", return_value=lecture
        ) as lire_compteur:
            retour = services.valider_diagnostic_retour(
                retour=retour,
                employe_it=self.gestionnaire,
            )

        self.assertEqual(lire_compteur.call_count, 1)
        self.assertEqual(
            lire_compteur.call_args.kwargs["investissement"].pk,
            investissement.pk,
        )
        self.assertEqual(retour.usage_verifie_inv, 2800)
        self.assertEqual(
            retour.verdict_diagnostic,
            RetourConsommable.VerdictDiagnostic.USURE_NORMALE,
        )

    def test_diagnostic_n_appelle_pas_snmp_si_compteur_fourni(self):
        _, _, _, retour = self._preparer_retour_snmp("OPT-DIAG-COMPTEUR")

        with patch(
            "apps.tracking.snmp.lire_compteur"
        ) as lire_compteur:
            retour = services.valider_diagnostic_retour(
                retour=retour,
                employe_it=self.gestionnaire,
                compteur_inv_fin=3000,
            )

        lire_compteur.assert_not_called()
        self.assertEqual(retour.usage_verifie_inv, 2000)

    def test_diagnostic_n_appelle_pas_snmp_si_retour_deja_traite(self):
        _, _, _, retour = self._preparer_retour_snmp("OPT-DIAG-DEUX")
        services.valider_diagnostic_retour(
            retour=retour,
            employe_it=self.gestionnaire,
            compteur_inv_fin=3000,
        )

        with patch(
            "apps.tracking.snmp.lire_compteur"
        ) as lire_compteur, self.assertRaises(BusinessLogicError) as ctx:
            services.valider_diagnostic_retour(
                retour=retour,
                employe_it=self.gestionnaire,
            )

        self.assertEqual(ctx.exception.code, "retour_deja_traite")
        lire_compteur.assert_not_called()

    def test_diagnostic_snmp_en_echec_retombe_sur_compteur_actuel(self):
        investissement, _, _, retour = self._preparer_retour_snmp(
            "OPT-DIAG-FALLBACK"
        )
        investissement.compteur_actuel = 3300
        investissement.save(update_fields=["compteur_actuel"])
        lecture_echec = LectureSNMP(
            investissement=investissement,
            compteur=None,
            statut=LectureSNMP.Statut.ECHEC,
            message="Timeout",
        )

        with patch(
            "apps.tracking.snmp.lire_compteur",
            return_value=lecture_echec,
        ):
            retour = services.valider_diagnostic_retour(
                retour=retour,
                employe_it=self.gestionnaire,
            )

        self.assertEqual(retour.usage_verifie_inv, 2300)
        self.assertEqual(
            retour.verdict_diagnostic,
            RetourConsommable.VerdictDiagnostic.DEFAUT_CONSOMMABLE,
        )

    def test_cloturer_installation_sans_snmp_ignore_prelecture_obsolete(self):
        investissement, consommable, installation = (
            self._preparer_installation("OPT-DIAG-CHANGE", compteur=1000)
        )
        investissement.compteur_actuel = 4200
        investissement.save(update_fields=["compteur_actuel"])

        usage = services._cloturer_installation_active(
            consommable=consommable,
            compteur_inv_fin=None,
            prelecture_snmp=(installation.pk + 99999, 9999),
        )

        self.assertEqual(usage, 3200)
        installation.refresh_from_db()
        self.assertEqual(installation.compteur_inv_fin, 4200)
        self.assertFalse(installation.est_active)

    def test_diagnostic_reessaie_avec_prelecture_fraiche_si_installation_change(
        self,
    ):
        investissement, _, installation, retour = self._preparer_retour_snmp(
            "OPT-DIAG-RETRY", compteur=1000
        )
        investissement.compteur_actuel = 1500
        investissement.save(update_fields=["compteur_actuel"])

        with patch(
            "apps.tracking.services._prelire_compteur_snmp_diagnostic",
            side_effect=[
                (installation.pk + 99999, 9999),
                (installation.pk, 3800),
            ],
        ) as prelire:
            retour = services.valider_diagnostic_retour(
                retour=retour,
                employe_it=self.gestionnaire,
            )

        self.assertEqual(prelire.call_count, 2)
        self.assertEqual(retour.usage_verifie_inv, 2800)
        self.assertEqual(
            retour.verdict_diagnostic,
            RetourConsommable.VerdictDiagnostic.USURE_NORMALE,
        )
        installation.refresh_from_db()
        self.assertEqual(installation.compteur_inv_fin, 3800)
        self.assertFalse(installation.est_active)

    def test_diagnostic_conflit_persistant_renvoie_erreur_concurrente(self):
        _, _, installation, retour = self._preparer_retour_snmp(
            "OPT-DIAG-CONFLIT", compteur=1000
        )

        with patch(
            "apps.tracking.services._prelire_compteur_snmp_diagnostic",
            return_value=None,
        ) as prelire, self.assertRaises(BusinessLogicError) as ctx:
            services.valider_diagnostic_retour(
                retour=retour,
                employe_it=self.gestionnaire,
            )

        self.assertEqual(ctx.exception.code, "diagnostic_concurrent")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(
            prelire.call_count, services.MAX_TENTATIVES_DIAGNOSTIC
        )
        installation.refresh_from_db()
        self.assertTrue(installation.est_active)
        retour.refresh_from_db()
        self.assertIsNone(retour.verdict_diagnostic)
        self.assertFalse(retour.est_traite)

    def test_diagnostic_conflit_persistant_api_renvoie_409(self):
        _, _, _, retour = self._preparer_retour_snmp(
            "OPT-DIAG-API-CONFLIT", compteur=1000
        )
        self._authenticate()

        with patch(
            "apps.tracking.services._prelire_compteur_snmp_diagnostic",
            return_value=None,
        ):
            response = self.client.post(
                reverse(
                    "tracking:retour-diagnostiquer",
                    kwargs={"pk": retour.pk},
                ),
                {},
                format="json",
            )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "diagnostic_concurrent")
