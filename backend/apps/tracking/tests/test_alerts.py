"""Tests des alertes d'incohérence SNMP et des actions de correction."""

from datetime import date
from unittest.mock import AsyncMock, patch

from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from apps.catalog.models import Investissement, TypeInvestissement
from apps.core.exceptions import BusinessLogicError, ServiceITRequisError
from apps.organization.models import Departement, Employe, Role, RoleMetier
from apps.tracking import services, snmp
from apps.tracking.models import LectureSNMP, NotificationAlerte

STRONG_PASSWORD = "Str0ng-Passw0rd!2026"


class SnmpAlertTestCase(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.it = Departement.objects.create(
            nom_departement="Informatique",
            code_departement="IT",
            est_service_it=True,
        )
        self.rh = Departement.objects.create(
            nom_departement="Ressources Humaines",
            code_departement="RH",
        )
        self.admin = Employe.objects.create_user(
            email="admin.it@example.com",
            password=STRONG_PASSWORD,
            nom="Admin",
            prenom="IT",
            departement=self.it,
            role=Role.ADMIN_IT,
        )
        self.operateur = Employe.objects.create_user(
            email="operateur@example.com",
            password=STRONG_PASSWORD,
            nom="Operateur",
            prenom="IT",
            departement=self.it,
            role=Role.OPERATEUR_IT,
        )
        self.employe = Employe.objects.create_user(
            email="employe.rh@example.com",
            password=STRONG_PASSWORD,
            nom="Employe",
            prenom="RH",
            departement=self.rh,
            role=Role.EMPLOYE,
        )
        self.type_inv = TypeInvestissement.objects.create(
            designation="Imprimante Canon LBP246",
            categorie=TypeInvestissement.Categorie.IMPRIMANTE,
            marque="Canon",
            reference=f"SNMP-ALERT-{self._testMethodName}",
            unite_compteur=TypeInvestissement.UniteCompteur.PAGES,
        )
        self.investissement = Investissement.objects.create(
            type_investissement=self.type_inv,
            departement_actuel=self.rh,
            code_inventaire=f"EQ-SNMP-{self._testMethodName}",
            numero_serie="SERIE-FICHE",
            date_acquisition=date(2026, 1, 1),
            statut=Investissement.Statut.AFFECTE,
            adresse_ip="10.10.0.50",
            snmp_actif=True,
            snmp_version="v2c",
            snmp_community="public",
        )

    @staticmethod
    def _var_bind(oid: str, valeur):
        return (oid, valeur)

    def _patch_snmp(self, var_binds):
        return patch.multiple(
            "pysnmp.hlapi.v3arch.asyncio",
            UdpTransportTarget=type(
                "FauxTarget",
                (),
                {"create": AsyncMock(return_value=object())},
            ),
            get_cmd=AsyncMock(return_value=(None, 0, 0, tuple(var_binds))),
        )

    def _lire_incoherent(self):
        var_binds = (
            self._var_bind("1.3.6.1.2.1.43.10.2.1.4.1.1", 1200),
            self._var_bind("1.3.6.1.2.1.43.5.1.1.17.1", "SERIE-LUE"),
        )
        with self._patch_snmp(var_binds):
            return snmp.lire_compteur(investissement=self.investissement)

    def _creer_alerte(self):
        self.investissement.refresh_from_db()
        lecture = self._lire_incoherent()
        return lecture, NotificationAlerte.objects.get(investissement=self.investissement)

    def _authenticate(self, user):
        self.client.force_authenticate(user=user)

    # ------------------------------------------------------------------
    # Code d'erreur et champs structurés
    # ------------------------------------------------------------------

    def test_incoherence_renvoie_code_et_series_et_journalise_un_echec(self):
        lecture = self._lire_incoherent()

        self.assertEqual(lecture.statut, LectureSNMP.Statut.ECHEC)
        self.assertEqual(lecture.code_erreur, "numero_serie_incoherent")
        self.assertEqual(lecture.numero_serie_lu, "SERIE-LUE")
        self.assertEqual(lecture.numero_serie_attendu, "SERIE-FICHE")
        self.assertIn("SERIE-LUE", lecture.message)
        self.assertIn("SERIE-FICHE", lecture.message)
        self.assertIn("IP incohérente", lecture.message)
        self.investissement.refresh_from_db()
        self.assertIsNone(self.investissement.compteur_actuel)

    def test_incoherence_cree_une_notification_structuree(self):
        lecture, notification = self._creer_alerte()

        self.assertEqual(notification.type_notification, "INCOHERENCE_SERIE_SNMP")
        self.assertEqual(notification.niveau, "AVERTISSEMENT")
        self.assertFalse(notification.est_lue)
        self.assertFalse(notification.est_resolue)
        self.assertEqual(notification.donnees["code_erreur"], "numero_serie_incoherent")
        self.assertEqual(notification.donnees["numero_serie_lu"], "SERIE-LUE")
        self.assertEqual(
            notification.donnees["numero_serie_attendu"], "SERIE-FICHE"
        )
        self.assertEqual(notification.donnees["investissement_id"], self.investissement.pk)
        self.assertEqual(
            [action["code"] for action in notification.donnees["actions"]],
            ["corriger_fiche", "changer_adresse_ip"],
        )
        self.assertEqual(notification.donnees["lecture_snmp_id"], lecture.pk)

    def test_notifications_dedupliquees_par_equipement_et_reactivees(self):
        _, notification = self._creer_alerte()
        notification.est_lue = True
        notification.save(update_fields=["est_lue"])

        second = self._lire_incoherent()

        self.assertEqual(
            NotificationAlerte.objects.filter(investissement=self.investissement).count(),
            1,
        )
        notification.refresh_from_db()
        self.assertEqual(notification.donnees["lecture_snmp_id"], second.pk)
        self.assertFalse(notification.est_lue)
        self.assertFalse(notification.est_resolue)

    def test_lecture_coherente_ne_cree_pas_de_notification(self):
        var_binds = (
            self._var_bind("1.3.6.1.2.1.43.10.2.1.4.1.1", 1200),
            self._var_bind("1.3.6.1.2.1.43.5.1.1.17.1", "SERIE-FICHE"),
        )
        with self._patch_snmp(var_binds):
            lecture = snmp.lire_compteur(investissement=self.investissement)

        self.assertEqual(lecture.statut, LectureSNMP.Statut.SUCCES)
        self.assertEqual(lecture.code_erreur, "")
        self.assertFalse(
            NotificationAlerte.objects.filter(investissement=self.investissement).exists()
        )

    def test_tester_connexion_propage_le_code_et_les_series(self):
        var_binds = (
            self._var_bind("1.3.6.1.2.1.43.10.2.1.4.1.1", 1200),
            self._var_bind("1.3.6.1.2.1.43.5.1.1.17.1", "SERIE-LUE"),
        )
        with self._patch_snmp(var_binds):
            resultat = snmp.tester_connexion(
                investissement=self.investissement,
                adresse_ip="10.10.0.50",
            )

        self.assertEqual(resultat.statut, LectureSNMP.Statut.ECHEC)
        self.assertEqual(resultat.code_erreur, "numero_serie_incoherent")
        self.assertEqual(resultat.numero_serie_lu, "SERIE-LUE")
        self.assertEqual(resultat.numero_serie_attendu, "SERIE-FICHE")

    # ------------------------------------------------------------------
    # API notification : audience et lecture
    # ------------------------------------------------------------------

    def test_notifications_visibles_uniquement_admin_et_operateur_it(self):
        self._creer_alerte()
        for user in (self.admin, self.operateur):
            self._authenticate(user)
            response = self.client.get(reverse("tracking:notification-alerte-list"))
            self.assertEqual(response.status_code, 200, user.email)
            self.assertEqual(response.data["count"], 1)
            item = response.data["results"][0]
            self.assertEqual(item["code_erreur"], "numero_serie_incoherent")
            self.assertEqual(item["numero_serie_lu"], "SERIE-LUE")
            self.assertEqual(item["numero_serie_attendu"], "SERIE-FICHE")
            self.assertEqual(item["adresse_ip"], "10.10.0.50")
            self.assertEqual(
                [action["code"] for action in item["actions"]],
                ["corriger_fiche", "changer_adresse_ip"],
            )

        self._authenticate(self.employe)
        response = self.client.get(reverse("tracking:notification-alerte-list"))
        self.assertEqual(response.status_code, 403)

    def test_role_personnalise_meme_avec_permission_ne_voit_pas_les_alertes(self):
        role = RoleMetier.objects.create(
            code="TECH_SNMP",
            libelle="Technicien SNMP",
            permissions=["corriger_equipement_snmp"],
        )
        technicien = Employe.objects.create_user(
            email="tech.snmp@example.com",
            password=STRONG_PASSWORD,
            nom="Tech",
            prenom="SNMP",
            departement=self.it,
            role=role.code,
        )
        self._creer_alerte()
        self._authenticate(technicien)
        response = self.client.get(reverse("tracking:notification-alerte-list"))
        self.assertEqual(response.status_code, 403)

    def test_operateur_inactif_ne_voit_pas_les_alertes(self):
        self._creer_alerte()
        self.operateur.est_actif = False
        self.operateur.save(update_fields=["est_actif"])
        self._authenticate(self.operateur)
        response = self.client.get(reverse("tracking:notification-alerte-list"))
        self.assertEqual(response.status_code, 403)

    def test_marquer_lue_et_tout_lire(self):
        _, notification = self._creer_alerte()
        self._authenticate(self.operateur)

        response = self.client.post(
            reverse("tracking:notification-alerte-lire", args=[notification.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["est_lue"])
        notification.refresh_from_db()
        self.assertTrue(notification.est_lue)
        self.assertFalse(notification.est_resolue)

        # Une nouvelle incohérence réactive l'alerte non lue.
        notification.est_lue = False
        notification.save(update_fields=["est_lue"])
        response = self.client.post(
            reverse("tracking:notification-alerte-tout-lire")
        )
        self.assertEqual(response.status_code, 200)
        notification.refresh_from_db()
        self.assertTrue(notification.est_lue)

    def test_alertes_resolues_exclues_par_defaut(self):
        _, notification = self._creer_alerte()
        notification.est_resolue = True
        notification.save(update_fields=["est_resolue"])
        self._authenticate(self.admin)

        response = self.client.get(reverse("tracking:notification-alerte-list"))
        self.assertEqual(response.data["count"], 0)

        response = self.client.get(
            reverse("tracking:notification-alerte-list"),
            {"inclure_resolues": "1"},
        )
        self.assertEqual(response.data["count"], 1)

    # ------------------------------------------------------------------
    # Actions de correction
    # ------------------------------------------------------------------

    def test_corriger_fiche_applique_la_serie_lue_et_resout_lalerte(self):
        _, notification = self._creer_alerte()
        self._authenticate(self.operateur)

        response = self.client.post(
            reverse("tracking:equipement-corriger-fiche", args=[self.investissement.pk]),
            {},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["numero_serie"], "SERIE-LUE")
        self.investissement.refresh_from_db()
        self.assertEqual(self.investissement.numero_serie, "SERIE-LUE")
        notification.refresh_from_db()
        self.assertTrue(notification.est_resolue)
        self.assertTrue(notification.est_lue)
        self.assertIsNotNone(notification.date_resolution)

    def test_changer_adresse_ip_met_a_jour_et_resout_lalerte(self):
        _, notification = self._creer_alerte()
        self._authenticate(self.admin)

        response = self.client.post(
            reverse(
                "tracking:equipement-changer-adresse-ip",
                args=[self.investissement.pk],
            ),
            {"adresse_ip": "10.10.0.77"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["adresse_ip"], "10.10.0.77")
        self.investissement.refresh_from_db()
        self.assertEqual(str(self.investissement.adresse_ip), "10.10.0.77")
        notification.refresh_from_db()
        self.assertTrue(notification.est_resolue)

    def test_actions_correction_refusees_pour_employe_et_role_personnalise(self):
        self._creer_alerte()
        role = RoleMetier.objects.create(
            code="TECH_SNMP_2",
            libelle="Technicien SNMP 2",
            permissions=["corriger_equipement_snmp"],
        )
        technicien = Employe.objects.create_user(
            email="tech.snmp2@example.com",
            password=STRONG_PASSWORD,
            nom="Tech",
            prenom="SNMP2",
            departement=self.it,
            role=role.code,
        )
        for user in (self.employe, technicien):
            self._authenticate(user)
            for name in (
                "tracking:equipement-corriger-fiche",
                "tracking:equipement-changer-adresse-ip",
            ):
                response = self.client.post(
                    reverse(name, args=[self.investissement.pk]),
                    {"adresse_ip": "10.10.0.88"},
                    format="json",
                )
                self.assertEqual(response.status_code, 403, (user.email, name))

    def test_service_correction_refuse_un_employe(self):
        self._creer_alerte()
        with self.assertRaises(ServiceITRequisError) as ctx:
            services.corriger_fiche_snmp(
                operateur=self.employe,
                investissement=self.investissement,
            )
        self.assertEqual(ctx.exception.code, "correction_snmp_non_autorisee")

    def test_changer_adresse_ip_refuse_ip_invalide_et_doublon(self):
        self._creer_alerte()
        autre = Investissement.objects.create(
            type_investissement=self.type_inv,
            departement_actuel=self.rh,
            code_inventaire=f"EQ-AUTRE-{self._testMethodName}",
            numero_serie="AUTRE-SERIE",
            date_acquisition=date(2026, 1, 1),
            statut=Investissement.Statut.AFFECTE,
            adresse_ip="10.10.0.60",
        )

        with self.assertRaises(BusinessLogicError) as ctx:
            services.changer_adresse_ip_snmp(
                operateur=self.operateur,
                investissement=self.investissement,
                adresse_ip="999.1.1.1",
            )
        self.assertEqual(ctx.exception.code, "adresse_ip_invalide")

        with self.assertRaises(BusinessLogicError) as ctx:
            services.changer_adresse_ip_snmp(
                operateur=self.operateur,
                investissement=self.investissement,
                adresse_ip=str(autre.adresse_ip),
            )
        self.assertEqual(ctx.exception.code, "adresse_ip_doublon")

    def test_corriger_fiche_sans_serie_ni_alerte_refuse(self):
        with self.assertRaises(BusinessLogicError) as ctx:
            services.corriger_fiche_snmp(
                operateur=self.operateur,
                investissement=self.investissement,
            )
        self.assertEqual(ctx.exception.code, "numero_serie_obligatoire")

    def test_corriger_fiche_avec_serie_fournie(self):
        self._creer_alerte()
        updated = services.corriger_fiche_snmp(
            operateur=self.admin,
            investissement=self.investissement,
            numero_serie="SERIE-CORRIGEE",
        )
        self.assertEqual(updated.numero_serie, "SERIE-CORRIGEE")

    def test_modification_catalogue_serie_resout_les_alertes(self):
        from apps.catalog import services as catalog_services

        _, notification = self._creer_alerte()
        catalog_services.update_investissement(
            investissement=self.investissement,
            numero_serie="SERIE-MODIFIEE",
        )
        notification.refresh_from_db()
        self.assertTrue(notification.est_resolue)

    def test_enregistrer_la_fiche_sans_changer_la_serie_garde_l_alerte(self):
        from apps.catalog import services as catalog_services

        _, notification = self._creer_alerte()
        catalog_services.update_investissement(
            investissement=self.investissement,
            numero_serie=self.investissement.numero_serie,
        )
        notification.refresh_from_db()
        self.assertFalse(notification.est_resolue)


class CorrigerFicheDoublonTests(SnmpAlertTestCase):
    def test_serial_already_used_returns_business_error(self):
        Investissement.objects.create(
            type_investissement=self.type_inv,
            code_inventaire="EQ-AUTRE",
            numero_serie="SERIE-PRISE",
            date_acquisition=date(2026, 1, 1),
        )
        self.client.force_authenticate(self.admin)

        response = self.client.post(
            reverse("tracking:equipement-corriger-fiche", args=[self.investissement.pk]),
            {"numero_serie": "SERIE-PRISE"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "numero_serie_doublon")
        self.investissement.refresh_from_db()
        self.assertEqual(self.investissement.numero_serie, "SERIE-FICHE")
