"""Tests d'intégration REST du suivi d'exploitation."""

from datetime import date, datetime
from unittest.mock import AsyncMock, patch

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework.throttling import ScopedRateThrottle

from apps.catalog.models import (
    Compatibilite,
    Consommable,
    Investissement,
    TypeConsommable,
    TypeInvestissement,
)
from apps.inventory import services as inventory_services
from apps.inventory.models import Approvisionnement
from apps.organization.models import Departement, Employe, Role
from apps.tracking import services, snmp
from apps.tracking.models import (
    InstallationConsommable,
    LectureSNMP,
    ReleveCompteur,
    RetourConsommable,
)

STRONG_PASSWORD = "Str0ng-Passw0rd!2026"


class TrackingAPITestCase(TestCase):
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
            password=STRONG_PASSWORD,
            nom="Gestion",
            prenom="Stock",
            departement=cls.it,
            role=Role.OPERATEUR_IT,
        )
        cls.admin_it = Employe.objects.create_user(
            email="admin.it@example.com",
            password=STRONG_PASSWORD,
            nom="Admin",
            prenom="IT",
            departement=cls.it,
            role=Role.ADMIN_IT,
        )
        cls.transmetteur = Employe.objects.create_user(
            email="transmetteur@example.com",
            password=STRONG_PASSWORD,
            nom="Trans",
            prenom="Met",
            departement=cls.rh,
            role=Role.EMPLOYE,
        )
        cls.employe_rh = Employe.objects.create_user(
            email="employe.rh@example.com",
            password=STRONG_PASSWORD,
            nom="Employe",
            prenom="Rh",
            departement=cls.rh,
            role=Role.EMPLOYE,
        )
        cls.employe_fin = Employe.objects.create_user(
            email="employe.fin@example.com",
            password=STRONG_PASSWORD,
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
            reference=f"TRK-API-INV-{self._testMethodName}",
            unite_compteur=TypeInvestissement.UniteCompteur.PAGES,
        )
        self.type_cons = TypeConsommable.objects.create(
            designation="Toner HP 59A",
            categorie=TypeConsommable.Categorie.TONER,
            reference=f"TRK-API-CONS-{self._testMethodName}",
            unite_mesure=TypeConsommable.UniteMesure.UNITE,
            unite_usage=TypeConsommable.UniteUsage.PAGES,
            rendement_theorique=3000,
            est_tracable_unitairement=True,
        )
        self.type_papier = TypeConsommable.objects.create(
            designation="Ramette A4",
            categorie=TypeConsommable.Categorie.PAPIER,
            reference=f"TRK-API-PAPIER-{self._testMethodName}",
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
    # Authentification et permissions
    # ------------------------------------------------------------------

    def test_les_endpoints_exigent_une_authentification(self):
        self.assertEqual(
            self.client.get(reverse("tracking:installation-list-create")).status_code,
            401,
        )
        self.assertEqual(
            self.client.get(reverse("tracking:releve-compteur-list-create")).status_code,
            401,
        )
        self.assertEqual(
            self.client.get(reverse("tracking:retour-list-create")).status_code,
            401,
        )

    def test_un_employe_peut_installer_pour_son_departement(self):
        investissement = self._creer_investissement_affecte("API-PERM-INV")
        consommable = self._creer_toner_dote("API-PERM-LOT")
        self._authenticate(self.employe_rh)

        response = self.client.post(
            reverse("tracking:installation-list-create"),
            {
                "consommable_id": consommable.pk,
                "investissement_id": investissement.pk,
                "compteur_inv_debut": 100,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        consommable.refresh_from_db()
        self.assertEqual(consommable.statut, Consommable.Statut.INSTALLE)

    def test_un_employe_ne_peut_pas_installer_pour_un_autre_departement(self):
        investissement = self._creer_investissement_affecte(
            "API-PERM-FIN-INV", dept=self.fin
        )
        consommable = self._creer_toner_dote("API-PERM-FIN-LOT", dept=self.fin)
        self._authenticate(self.employe_rh)

        response = self.client.post(
            reverse("tracking:installation-list-create"),
            {
                "consommable_id": consommable.pk,
                "investissement_id": investissement.pk,
                "compteur_inv_debut": 100,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "departement_incompatible")

    def test_admin_it_peut_installer_un_consommable_pour_un_departement(self):
        investissement = self._creer_investissement_affecte("API-ADMIN-CONS-INV")
        consommable = self._creer_toner_dote("API-ADMIN-CONS-LOT")
        self._authenticate(self.admin_it)

        response = self.client.post(
            reverse("tracking:installation-list-create"),
            {
                "consommable_id": consommable.pk,
                "investissement_id": investissement.pk,
                "compteur_inv_debut": 100,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        consommable.refresh_from_db()
        self.assertEqual(consommable.statut, Consommable.Statut.INSTALLE)

    def test_admin_it_peut_installer_un_equipement(self):
        investissement = self._creer_investissement_affecte("API-ADMIN-EQPT")
        self._authenticate(self.admin_it)

        response = self.client.post(
            reverse("tracking:installation-equipement"),
            {
                "investissement_id": investissement.pk,
                "adresse_ip": "192.168.41.10",
                "snmp_actif": True,
                "snmp_version": "v1",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        investissement.refresh_from_db()
        self.assertEqual(investissement.adresse_ip, "192.168.41.10")

    def test_admin_it_peut_enregistrer_un_releve(self):
        investissement = self._creer_investissement_affecte("API-ADMIN-RELEVE")
        self._authenticate(self.admin_it)

        response = self.client.post(
            reverse("tracking:releve-compteur-list-create"),
            {
                "investissement_id": investissement.pk,
                "date_debut_periode": "2026-02-01",
                "date_fin_periode": "2026-02-28",
                "compteur_debut": 0,
                "compteur_fin": 1500,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)

    def test_liste_des_consommables_limitee_au_departement(self):
        consommable_rh = self._creer_toner_dote("API-CONS-RH")
        consommable_fin = self._creer_toner_dote("API-CONS-FIN", dept=self.fin)

        self._authenticate(self.employe_rh)
        response = self.client.get(reverse("catalog:consommable-list-create"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            {item["id"] for item in response.data["results"]}, {consommable_rh.pk}
        )

        self._authenticate(self.gestionnaire)
        response = self.client.get(reverse("catalog:consommable-list-create"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            {item["id"] for item in response.data["results"]},
            {consommable_rh.pk, consommable_fin.pk},
        )

    # ------------------------------------------------------------------
    # Installations
    # ------------------------------------------------------------------

    def test_installer_un_consommable(self):
        investissement = self._creer_investissement_affecte("API-INST-INV")
        consommable = self._creer_toner_dote("API-INST-LOT")
        self._authenticate()

        response = self.client.post(
            reverse("tracking:installation-list-create"),
            {
                "consommable_id": consommable.pk,
                "investissement_id": investissement.pk,
                "compteur_inv_debut": 12400,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.data["est_active"])
        self.assertEqual(response.data["compteur_inv_debut"], 12400)
        consommable.refresh_from_db()
        self.assertEqual(consommable.statut, Consommable.Statut.INSTALLE)

    def test_lister_les_installations_paginees(self):
        _, _, installation = self._preparer_installation("API-LISTE")
        self._authenticate()

        response = self.client.get(reverse("tracking:installation-list-create"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["id"], installation.pk)

    def test_consulter_une_installation(self):
        _, _, installation = self._preparer_installation("API-DETAIL")
        self._authenticate()

        response = self.client.get(
            reverse("tracking:installation-detail", kwargs={"pk": installation.pk})
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["id"], installation.pk)

    def test_retirer_un_consommable(self):
        _, consommable, installation = self._preparer_installation("API-RETRAIT")
        self._authenticate()

        response = self.client.post(
            reverse(
                "tracking:installation-retirer", kwargs={"pk": installation.pk}
            ),
            {"compteur_inv_fin": 13000},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["est_active"])
        self.assertEqual(response.data["compteur_inv_fin"], 13000)
        consommable.refresh_from_db()
        self.assertEqual(consommable.statut, Consommable.Statut.CONSOMME)

    # ------------------------------------------------------------------
    # Installation d'un équipement (supervision SNMP)
    # ------------------------------------------------------------------

    def test_installer_un_equipement_configure_le_snmp(self):
        investissement = self._creer_investissement_affecte("API-EQPT-SNMP")
        self._authenticate()

        response = self.client.post(
            reverse("tracking:installation-equipement"),
            {
                "investissement_id": investissement.pk,
                "adresse_ip": "192.168.40.15",
                "snmp_actif": True,
                "snmp_port": 161,
                "snmp_version": "v2c",
                "snmp_community": "public",
                "snmp_oid_compteur": "",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("snmp_community", response.data)
        investissement.refresh_from_db()
        self.assertEqual(investissement.adresse_ip, "192.168.40.15")
        self.assertTrue(investissement.snmp_actif)
        self.assertEqual(investissement.snmp_community, "public")
        self.assertEqual(investissement.departement_actuel_id, self.rh.pk)

    def test_installer_un_equipement_accepte_snmp_v1(self):
        investissement = self._creer_investissement_affecte("API-EQPT-V1")
        self._authenticate()

        response = self.client.post(
            reverse("tracking:installation-equipement"),
            {
                "investissement_id": investissement.pk,
                "adresse_ip": "192.168.40.18",
                "snmp_actif": True,
                "snmp_version": "v1",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        investissement.refresh_from_db()
        self.assertEqual(investissement.snmp_version, "v1")

    def test_installer_un_equipement_est_reserve_au_service_it(self):
        investissement = self._creer_investissement_affecte("API-EQPT-AUTRE")
        self._authenticate(self.employe_rh)

        response = self.client.post(
            reverse("tracking:installation-equipement"),
            {
                "investissement_id": investissement.pk,
                "adresse_ip": "192.168.40.16",
                "snmp_actif": True,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 403)
        investissement.refresh_from_db()
        self.assertIsNone(investissement.adresse_ip)

    def test_installer_un_equipement_exige_une_ip_si_snmp_actif(self):
        investissement = self._creer_investissement_affecte("API-EQPT-SANS-IP")
        self._authenticate()

        response = self.client.post(
            reverse("tracking:installation-equipement"),
            {
                "investissement_id": investissement.pk,
                "snmp_actif": True,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("adresse_ip", response.data)

    def test_installer_un_equipement_refuse_une_ip_deja_attribuee(self):
        premier = self._creer_investissement_affecte("API-EQPT-IP-1")
        second = self._creer_investissement_affecte("API-EQPT-IP-2")
        premier.adresse_ip = "192.168.40.17"
        premier.save(update_fields=["adresse_ip"])
        self._authenticate()

        response = self.client.post(
            reverse("tracking:installation-equipement"),
            {
                "investissement_id": second.pk,
                "adresse_ip": "192.168.40.17",
                "snmp_actif": True,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("adresse_ip", response.data)
        second.refresh_from_db()
        self.assertIsNone(second.adresse_ip)

    def test_installer_un_equipement_sans_supervision_conserve_la_communaute(self):
        investissement = self._creer_investissement_affecte("API-EQPT-OFF")
        investissement.snmp_community = "secret"
        investissement.save(update_fields=["snmp_community"])
        self._authenticate()

        response = self.client.post(
            reverse("tracking:installation-equipement"),
            {
                "investissement_id": investissement.pk,
                "snmp_actif": False,
                "snmp_community": "",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        investissement.refresh_from_db()
        self.assertFalse(investissement.snmp_actif)
        self.assertEqual(investissement.snmp_community, "secret")

    def test_modifier_installation_equipement_apres_changement_reseau(self):
        investissement = self._creer_investissement_affecte("API-EQPT-MODIF")
        investissement.adresse_ip = "192.168.1.50"
        investissement.snmp_actif = True
        investissement.snmp_community = "private-net"
        investissement.snmp_port = 161
        investissement.snmp_version = "v2c"
        investissement.save()
        self._authenticate()

        response = self.client.post(
            reverse("tracking:installation-equipement"),
            {
                "investissement_id": investissement.pk,
                "adresse_ip": "10.50.0.25",
                "snmp_actif": True,
                "snmp_port": 1161,
                "snmp_version": "v1",
                "snmp_community": "",
                "snmp_oid_compteur": "1.3.6.1.4.1.11.2.3.9.4.2.1.4.1.2.6.0",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        investissement.refresh_from_db()
        self.assertEqual(investissement.adresse_ip, "10.50.0.25")
        self.assertEqual(investissement.snmp_port, 1161)
        self.assertEqual(investissement.snmp_version, "v1")
        self.assertEqual(investissement.snmp_community, "private-net")
        self.assertEqual(
            investissement.snmp_oid_compteur,
            "1.3.6.1.4.1.11.2.3.9.4.2.1.4.1.2.6.0",
        )

    def test_tester_connexion_snmp_endpoint_succes(self):
        investissement = self._creer_investissement_affecte("API-TEST-SNMP-OK")
        self._authenticate()

        resultat = snmp.ResultatTestSNMP(
            statut=LectureSNMP.Statut.SUCCES,
            message="Connexion SNMP établie : l'équipement répond et expose son compteur.",
            duree_ms=34,
            compteur=8900,
            numero_serie_lu="SN-API-TEST-SNMP-OK",
        )
        with patch("apps.tracking.snmp.tester_connexion", return_value=resultat) as mock_test:
            response = self.client.post(
                reverse("tracking:installation-equipement-tester-snmp"),
                {
                    "investissement_id": investissement.pk,
                    "adresse_ip": "10.10.20.30",
                    "snmp_port": 161,
                    "snmp_version": "v2c",
                    "snmp_community": "public",
                },
                format="json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["statut"], "SUCCES")
        self.assertEqual(response.data["compteur"], 8900)
        self.assertEqual(response.data["duree_ms"], 34)
        self.assertEqual(mock_test.call_args.kwargs["adresse_ip"], "10.10.20.30")

    def test_tester_connexion_snmp_est_reserve_au_service_it(self):
        investissement = self._creer_investissement_affecte("API-TEST-SNMP-RH")
        self._authenticate(self.employe_rh)

        response = self.client.post(
            reverse("tracking:installation-equipement-tester-snmp"),
            {
                "investissement_id": investissement.pk,
                "adresse_ip": "10.10.20.31",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 403)

    # ------------------------------------------------------------------
    # Relevés de compteurs
    # ------------------------------------------------------------------

    def test_enregistrer_un_releve(self):
        investissement = self._creer_investissement_affecte("API-RELEVE-INV")
        self._authenticate()

        response = self.client.post(
            reverse("tracking:releve-compteur-list-create"),
            {
                "investissement_id": investissement.pk,
                "date_debut_periode": "2026-01-01",
                "date_fin_periode": "2026-01-31",
                "compteur_debut": 12000,
                "compteur_fin": 12500,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["consommation"], 500)
        investissement.refresh_from_db()
        self.assertEqual(investissement.compteur_actuel, 12500)

    def test_un_employe_peut_enregistrer_un_releve_pour_son_departement(self):
        investissement = self._creer_investissement_affecte("API-RELEVE-EMP")
        self._authenticate(self.employe_rh)

        response = self.client.post(
            reverse("tracking:releve-compteur-list-create"),
            {
                "investissement_id": investissement.pk,
                "date_debut_periode": "2026-01-01",
                "date_fin_periode": "2026-01-31",
                "compteur_debut": 12000,
                "compteur_fin": 12500,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["consommation"], 500)

    def test_un_employe_ne_peut_pas_relever_un_autre_departement(self):
        investissement = self._creer_investissement_affecte(
            "API-RELEVE-FIN", dept=self.fin
        )
        self._authenticate(self.employe_rh)

        response = self.client.post(
            reverse("tracking:releve-compteur-list-create"),
            {
                "investissement_id": investissement.pk,
                "date_debut_periode": "2026-01-01",
                "date_fin_periode": "2026-01-31",
                "compteur_debut": 12000,
                "compteur_fin": 12500,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "departement_incompatible")

    def test_releve_refuse_des_compteurs_incoherents(self):
        investissement = self._creer_investissement_affecte("API-RELEVE-BAD")
        self._authenticate()

        response = self.client.post(
            reverse("tracking:releve-compteur-list-create"),
            {
                "investissement_id": investissement.pk,
                "date_debut_periode": "2026-01-01",
                "date_fin_periode": "2026-01-31",
                "compteur_debut": 12500,
                "compteur_fin": 12000,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("compteur_fin", response.data)

    def test_consulter_un_releve(self):
        investissement = self._creer_investissement_affecte("API-RELEVE-DETAIL")
        releve = services.enregistrer_releve_compteur(
            operateur_it=self.gestionnaire,
            investissement=investissement,
            date_debut_periode=date(2026, 1, 1),
            date_fin_periode=date(2026, 1, 31),
            compteur_debut=12000,
            compteur_fin=12500,
        )
        self._authenticate()

        response = self.client.get(
            reverse("tracking:releve-compteur-detail", kwargs={"pk": releve.pk})
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["id"], releve.pk)

    # ------------------------------------------------------------------
    # Relevés assistés par SNMP
    # ------------------------------------------------------------------

    def _activer_snmp(self, investissement: Investissement) -> None:
        investissement.adresse_ip = "10.10.0.50"
        investissement.snmp_actif = True
        investissement.save(update_fields=["adresse_ip", "snmp_actif"])

    def test_lire_compteur_snmp_enregistre_une_lecture(self):
        investissement = self._creer_investissement_affecte("API-SNMP-OK")
        self._activer_snmp(investissement)
        self._authenticate()

        resultat = snmp.ResultatLecture(
            statut=LectureSNMP.Statut.SUCCES,
            compteur=12500,
            numero_serie_lu="SN-API-SNMP-OK",
            message="",
            duree_ms=42,
        )
        with patch(
            "apps.tracking.snmp._interroger_async",
            new=AsyncMock(return_value=resultat),
        ):
            response = self.client.post(
                reverse("tracking:releve-compteur-lire-snmp"),
                {"investissement_id": investissement.pk},
                format="json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["statut"], "SUCCES")
        self.assertEqual(response.data["compteur"], 12500)
        self.assertTrue(
            LectureSNMP.objects.filter(
                investissement=investissement,
                statut=LectureSNMP.Statut.SUCCES,
                compteur=12500,
            ).exists()
        )

    def test_lire_compteur_snmp_journalise_un_echec(self):
        investissement = self._creer_investissement_affecte("API-SNMP-KO")
        self._activer_snmp(investissement)
        self._authenticate()

        resultat = snmp.ResultatLecture(
            statut=LectureSNMP.Statut.ECHEC,
            compteur=None,
            numero_serie_lu="",
            message="Aucune réponse SNMP reçue avant le délai d'attente.",
            duree_ms=2000,
        )
        with patch(
            "apps.tracking.snmp._interroger_async",
            new=AsyncMock(return_value=resultat),
        ):
            response = self.client.post(
                reverse("tracking:releve-compteur-lire-snmp"),
                {"investissement_id": investissement.pk},
                format="json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["statut"], "ECHEC")
        self.assertIsNone(response.data["compteur"])
        lecture = LectureSNMP.objects.get(investissement=investissement)
        self.assertIn("délai d'attente", lecture.message)

    def test_lire_compteur_snmp_refuse_un_autre_departement(self):
        investissement = self._creer_investissement_affecte(
            "API-SNMP-FIN", dept=self.fin
        )
        self._activer_snmp(investissement)
        self._authenticate(self.employe_rh)

        response = self.client.post(
            reverse("tracking:releve-compteur-lire-snmp"),
            {"investissement_id": investissement.pk},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "departement_incompatible")
        self.assertFalse(
            LectureSNMP.objects.filter(investissement=investissement).exists()
        )

    def test_releve_alimente_par_une_lecture_snmp(self):
        investissement = self._creer_investissement_affecte("API-SNMP-REL")
        self._activer_snmp(investissement)
        lecture = LectureSNMP.objects.create(
            investissement=investissement,
            compteur=12500,
            numero_serie_lu="SN-API-SNMP-REL",
            statut=LectureSNMP.Statut.SUCCES,
        )
        self._authenticate()

        response = self.client.post(
            reverse("tracking:releve-compteur-list-create"),
            {
                "investissement_id": investissement.pk,
                "date_debut_periode": "2026-01-01",
                "date_fin_periode": "2026-01-31",
                "compteur_debut": 12000,
                "compteur_fin": 12500,
                "lecture_snmp_id": lecture.pk,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["source"], "SNMP")
        releve = ReleveCompteur.objects.get(pk=response.data["id"])
        self.assertEqual(releve.lecture_snmp_id, lecture.pk)

    def test_releve_refuse_une_lecture_snmp_incoherente(self):
        investissement = self._creer_investissement_affecte("API-SNMP-BAD")
        self._activer_snmp(investissement)
        lecture = LectureSNMP.objects.create(
            investissement=investissement,
            compteur=12500,
            statut=LectureSNMP.Statut.SUCCES,
        )
        self._authenticate()

        response = self.client.post(
            reverse("tracking:releve-compteur-list-create"),
            {
                "investissement_id": investissement.pk,
                "date_debut_periode": "2026-01-01",
                "date_fin_periode": "2026-01-31",
                "compteur_debut": 12000,
                "compteur_fin": 12600,
                "lecture_snmp_id": lecture.pk,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "compteur_incoherent")

    # ------------------------------------------------------------------
    # Retours et diagnostics
    # ------------------------------------------------------------------

    def test_declarer_un_retour(self):
        consommable = self._creer_toner_dote("API-RETOUR-LOT")
        self._authenticate(self.employe_rh)

        response = self.client.post(
            reverse("tracking:retour-list-create"),
            {
                "type_consommable_id": self.type_cons.pk,
                "consommable_id": consommable.pk,
                "quantite_retournee": 1,
                "motif_retour": "Arrêt prématuré",
                "usage_declare_dept": 400,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertIsNone(response.data["employe_it"])
        self.assertFalse(response.data["est_traite"])
        self.assertEqual(response.data["usage_declare_dept"], 400)

    def test_retour_exige_une_piece_pour_un_consommable_tracable(self):
        self._authenticate(self.employe_rh)

        response = self.client.post(
            reverse("tracking:retour-list-create"),
            {
                "type_consommable_id": self.type_cons.pk,
                "quantite_retournee": 1,
                "motif_retour": "Retour",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("consommable_id", response.data)

    def test_consulter_un_retour(self):
        investissement, consommable, installation = self._preparer_installation(
            "API-RETOUR-DETAIL", compteur=5000
        )
        retour = services.declarer_retour_consommable(
            declarant=self.employe_rh,
            type_consommable=self.type_cons,
            consommable=consommable,
            quantite_retournee=1,
            motif_retour="Retour",
        )
        self._authenticate(self.employe_rh)

        response = self.client.get(
            reverse("tracking:retour-detail", kwargs={"pk": retour.pk})
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["id"], retour.pk)
        self.assertIsNotNone(response.data["installation_active"])
        self.assertEqual(
            response.data["installation_active"]["investissement_id"],
            investissement.pk,
        )
        self.assertEqual(
            response.data["installation_active"]["compteur_inv_debut"],
            installation.compteur_inv_debut,
        )

    def test_diagnostiquer_un_retour(self):
        _, consommable, installation = self._preparer_installation(
            "API-DIAG", compteur=12400
        )
        retour = services.declarer_retour_consommable(
            declarant=self.employe_rh,
            type_consommable=self.type_cons,
            consommable=consommable,
            quantite_retournee=1,
            motif_retour="Arrêt prématuré",
            usage_declare_dept=400,
        )
        self._authenticate()

        response = self.client.post(
            reverse("tracking:retour-diagnostiquer", kwargs={"pk": retour.pk}),
            {"compteur_inv_fin": 15350},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["usage_verifie_inv"], 2950)
        self.assertEqual(
            response.data["verdict_diagnostic"],
            RetourConsommable.VerdictDiagnostic.ANOMALIE_DEPT,
        )
        self.assertTrue(response.data["est_traite"])
        installation.refresh_from_db()
        self.assertFalse(installation.est_active)

    def test_un_employe_ne_peut_pas_diagnostiquer(self):
        consommable = self._creer_toner_dote("API-DIAG-PERM")
        retour = services.declarer_retour_consommable(
            declarant=self.employe_rh,
            type_consommable=self.type_cons,
            consommable=consommable,
            quantite_retournee=1,
            motif_retour="Retour",
        )
        self._authenticate(self.employe_rh)

        response = self.client.post(
            reverse("tracking:retour-diagnostiquer", kwargs={"pk": retour.pk}),
            {
                "verdict_diagnostic": (
                    RetourConsommable.VerdictDiagnostic.ERREUR_DOTATION
                )
            },
            format="json",
        )

        self.assertEqual(response.status_code, 403)

    # ------------------------------------------------------------------
    # Filtres par plage de dates
    # ------------------------------------------------------------------

    def test_liste_installations_filtree_par_dates(self):
        _, _, installation = self._preparer_installation("API-DATE-INST")
        InstallationConsommable.objects.filter(pk=installation.pk).update(
            date_installation=timezone.make_aware(datetime(2026, 5, 10, 9, 0))
        )
        self._authenticate()
        url = reverse("tracking:installation-list-create")

        dans_la_plage = self.client.get(
            url, {"date_debut": "2026-05-10", "date_fin": "2026-05-10"}
        )
        hors_plage = self.client.get(url, {"date_debut": "2026-05-11"})

        self.assertEqual(dans_la_plage.status_code, 200)
        self.assertEqual(dans_la_plage.data["count"], 1)
        self.assertEqual(hors_plage.data["count"], 0)

    def test_liste_releves_filtree_par_chevauchement_de_periode(self):
        investissement = self._creer_investissement_affecte("API-DATE-REL")
        releve = services.enregistrer_releve_compteur(
            operateur_it=self.gestionnaire,
            investissement=investissement,
            date_debut_periode=date(2026, 5, 1),
            date_fin_periode=date(2026, 5, 31),
            compteur_debut=0,
            compteur_fin=500,
        )
        ReleveCompteur.objects.filter(pk=releve.pk).update(
            date_debut_periode=date(2026, 5, 1),
            date_fin_periode=date(2026, 5, 31),
        )
        self._authenticate()
        url = reverse("tracking:releve-compteur-list-create")

        chevauchement = self.client.get(
            url, {"date_debut": "2026-05-10", "date_fin": "2026-05-20"}
        )
        hors_plage = self.client.get(url, {"date_debut": "2026-06-01"})

        self.assertEqual(chevauchement.status_code, 200)
        self.assertEqual(chevauchement.data["count"], 1)
        self.assertEqual(hors_plage.data["count"], 0)

    def test_liste_retours_filtree_par_dates(self):
        self._doter_papier()
        retour = services.declarer_retour_consommable(
            declarant=self.employe_rh,
            type_consommable=self.type_papier,
            quantite_retournee=2,
            motif_retour="Ramettes abîmées",
        )
        RetourConsommable.objects.filter(pk=retour.pk).update(
            date_retour=timezone.make_aware(datetime(2026, 5, 15, 14, 0))
        )
        self._authenticate()
        url = reverse("tracking:retour-list-create")

        dans_la_plage = self.client.get(
            url, {"date_debut": "2026-05-15", "date_fin": "2026-05-15"}
        )
        hors_plage = self.client.get(url, {"date_fin": "2026-05-14"})

        self.assertEqual(dans_la_plage.status_code, 200)
        self.assertEqual(dans_la_plage.data["count"], 1)
        self.assertEqual(hors_plage.data["count"], 0)

    def test_filtre_est_traite(self):
        _, consommable, _ = self._preparer_installation("API-FILTRE")
        retour = services.declarer_retour_consommable(
            declarant=self.employe_rh,
            type_consommable=self.type_cons,
            quantite_retournee=1,
            motif_retour="Cartouche vide",
            consommable=consommable,
        )
        self._authenticate()
        url = reverse("tracking:retour-list-create")

        en_attente = self.client.get(url, {"est_traite": "false"}).data["results"]
        traites = self.client.get(url, {"est_traite": "true"}).data["results"]

        self.assertEqual([r["id"] for r in en_attente], [retour.pk])
        self.assertEqual(traites, [])

    def test_tests_et_lectures_snmp_partagent_une_limite(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self._authenticate()
        urls = [
            reverse("tracking:installation-equipement-tester-snmp"),
            reverse("tracking:releve-compteur-lire-snmp"),
        ]
        with patch.dict(ScopedRateThrottle.THROTTLE_RATES, {"snmp": "2/min"}):
            codes = [
                self.client.post(url, {}, format="json").status_code
                for url in (*urls, urls[0])
            ]
            self.assertEqual(codes, [400, 400, 429])

            # La limite est propre à chaque utilisateur.
            self._authenticate(self.admin_it)
            response = self.client.post(urls[0], {}, format="json")
            self.assertEqual(response.status_code, 400)
