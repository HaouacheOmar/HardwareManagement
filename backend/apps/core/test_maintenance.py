"""Tests du masquage des journaux et de la commande de remise à zéro."""

from datetime import date
from io import StringIO
from types import SimpleNamespace

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from apps.catalog.models import Investissement, TypeInvestissement
from apps.core.error_logging import _request_body, _serialize
from apps.organization.models import Departement
from apps.tracking.models import LectureSNMP, NotificationAlerte


class MasquageJournauxTests(SimpleTestCase):
    def test_aucun_mot_de_passe_dans_le_journal(self):
        for champ in (
            "password",
            "ancien_mot_de_passe",
            "nouveau_mot_de_passe",
            "confirmation",
            "snmp_community",
        ):
            with self.subTest(champ=champ):
                self.assertNotIn("Secret123", _serialize({"a": [{champ: "Secret123"}]}))

    def test_corps_non_json_jamais_journalise(self):
        requete = SimpleNamespace(body=b"email=a&password=Secret123")
        self.assertNotIn("Secret123", _serialize(_request_body(requete)))


class ViderDonneesParcTests(TestCase):
    def test_supprime_aussi_un_equipement_en_alerte(self):
        Departement.objects.create(nom_departement="RH", code_departement="RH")
        type_inv = TypeInvestissement.objects.create(
            designation="Imprimante",
            categorie=TypeInvestissement.Categorie.IMPRIMANTE,
            marque="HP",
            reference="VIDER",
        )
        equipement = Investissement.objects.create(
            type_investissement=type_inv,
            code_inventaire="VIDER-1",
            date_acquisition=date(2026, 1, 1),
        )
        LectureSNMP.objects.create(
            investissement=equipement, statut=LectureSNMP.Statut.ECHEC
        )
        NotificationAlerte.objects.create(
            investissement=equipement, titre="Alerte", message="Série incohérente"
        )

        call_command("vider_donnees_parc", "--yes", "--force", stdout=StringIO())

        self.assertFalse(Investissement.objects.exists())
        self.assertFalse(NotificationAlerte.objects.exists())
        self.assertTrue(Departement.objects.filter(code_departement="RH").exists())
