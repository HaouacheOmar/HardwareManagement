"""Règles métier des retours, des compteurs et des nouvelles dotations."""

from contextlib import contextmanager
from datetime import date
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.catalog import selectors as catalog_selectors
from apps.catalog.models import (
    Compatibilite,
    Consommable,
    HistoriqueStatutInvestissement,
    Investissement,
    TypeConsommable,
    TypeInvestissement,
)
from apps.catalog.services import change_consommable_statut
from apps.core.exceptions import BusinessLogicError, ServiceITRequisError
from apps.inventory import services as inventory_services
from apps.inventory.models import Approvisionnement, AttributionConsommable
from apps.organization.models import Departement, Employe, Role
from apps.tracking import services
from apps.tracking.models import InstallationConsommable, RetourConsommable

Verdict = RetourConsommable.VerdictDiagnostic


class ReglesMetierTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.it = Departement.objects.create(
            nom_departement="Informatique", code_departement="IT", est_service_it=True
        )
        cls.rh = Departement.objects.create(
            nom_departement="Ressources Humaines", code_departement="RH"
        )
        cls.fin = Departement.objects.create(
            nom_departement="Finance", code_departement="FIN"
        )
        cls.admin = cls._employe("admin", cls.it, Role.ADMIN_IT)
        cls.operateur = cls._employe("operateur", cls.it, Role.OPERATEUR_IT)
        # Compte du service IT sans aucun privilège.
        cls.stagiaire = cls._employe("stagiaire", cls.it, Role.EMPLOYE)
        cls.employe_rh = cls._employe("rh", cls.rh, Role.EMPLOYE)
        cls.employe_fin = cls._employe("fin", cls.fin, Role.EMPLOYE)

        cls.type_inv = TypeInvestissement.objects.create(
            designation="Imprimante",
            categorie=TypeInvestissement.Categorie.IMPRIMANTE,
            marque="HP",
            reference="REGLES-INV",
            unite_compteur=TypeInvestissement.UniteCompteur.PAGES,
        )
        cls.toner = TypeConsommable.objects.create(
            designation="Toner",
            categorie=TypeConsommable.Categorie.TONER,
            reference="REGLES-TONER",
            unite_mesure=TypeConsommable.UniteMesure.UNITE,
            rendement_theorique=3000,
            est_tracable_unitairement=True,
        )
        cls.papier = TypeConsommable.objects.create(
            designation="Ramette A4",
            categorie=TypeConsommable.Categorie.PAPIER,
            reference="REGLES-PAPIER",
            unite_mesure=TypeConsommable.UniteMesure.RAMETTE,
            est_tracable_unitairement=False,
        )
        Compatibilite.objects.create(
            type_investissement=cls.type_inv, type_consommable=cls.toner
        )
        cls.imprimante = Investissement.objects.create(
            type_investissement=cls.type_inv,
            departement_actuel=cls.rh,
            code_inventaire="PRN-1",
            date_acquisition=date(2026, 1, 1),
            statut=Investissement.Statut.AFFECTE,
            compteur_actuel=1000,
        )

    @staticmethod
    def _employe(nom, departement, role):
        return Employe.objects.create_user(
            email=f"{nom}@example.com",
            password="Str0ng-Passw0rd!2026",
            nom=nom,
            prenom="Test",
            departement=departement,
            role=role,
        )

    def _doter(self, type_consommable, quantite, dept, pieces=()):
        return inventory_services.creer_dotation(
            operateur_it=self.operateur,
            dept_source=self.it,
            dept_destinataire=dept,
            employe_transmetteur="Karim",
            lignes=[
                {
                    "type_consommable": type_consommable,
                    "quantite_dotee": quantite,
                    "consommables": list(pieces),
                }
            ],
        )

    def _stocker(self, type_consommable, quantite, **kwargs):
        inventory_services.enregistrer_approvisionnement(
            operateur_it=self.operateur,
            type_consommable=type_consommable,
            type_mouvement=Approvisionnement.TypeMouvement.STOCKAGE_INITIAL,
            quantite_ajoutee=quantite,
            **kwargs,
        )

    def _toner_dote(self, dept=None, lot="LOT-1", type_toner=None) -> Consommable:
        type_toner = type_toner or self.toner
        self._stocker(type_toner, 1, consommables=[{"code_barre_lot": lot}])
        piece = Consommable.objects.get(code_barre_lot=lot)
        self._doter(type_toner, 1, dept or self.rh, [piece])
        piece.refresh_from_db()
        return piece

    def _installer(self, piece, debut=1000) -> InstallationConsommable:
        installation = services.installer_consommable(
            operateur_it=self.operateur,
            consommable=piece,
            investissement=self.imprimante,
            compteur_inv_debut=debut,
        )
        piece.refresh_from_db()
        return installation

    def _retourner(self, piece, declarant=None, **kwargs) -> RetourConsommable:
        return services.declarer_retour_consommable(
            declarant=declarant or self.employe_rh,
            type_consommable=self.toner,
            consommable=piece,
            quantite_retournee=1,
            motif_retour="Retour",
            **kwargs,
        )

    def _diagnostiquer(self, retour, verdict=None, compteur=None):
        return services.valider_diagnostic_retour(
            retour=retour,
            employe_it=self.operateur,
            verdict_diagnostic=verdict,
            compteur_inv_fin=compteur,
        )

    @contextmanager
    def _refus(self, code):
        """Vérifie que le bloc ``with`` est refusé avec ce code d'erreur."""
        with self.assertRaises(BusinessLogicError) as ctx:
            yield ctx
        self.assertEqual(ctx.exception.code, code)

    # 1. Pièce remise en stock ------------------------------------------------

    def test_piece_remise_en_stock_puis_dotee_et_retournee_de_nouveau(self):
        piece = self._toner_dote()
        self._diagnostiquer(self._retourner(piece), Verdict.ERREUR_DOTATION)
        piece.refresh_from_db()
        self.toner.refresh_from_db()
        self.assertEqual(piece.statut, Consommable.Statut.EN_STOCK)
        self.assertEqual(self.toner.quantite_stock_actuelle, 1)

        def visible(employe):
            return catalog_selectors.list_consommables(user=employe).count()

        # Revenue en stock, elle n'appartient plus à aucun département.
        self.assertEqual((visible(self.employe_rh), visible(self.employe_fin)), (0, 0))

        self._doter(self.toner, 1, self.fin, [piece])
        piece.refresh_from_db()
        self.assertEqual((visible(self.employe_rh), visible(self.employe_fin)), (0, 1))
        # L'historique des deux dotations est conservé (RG-04).
        self.assertEqual(piece.attributions.count(), 2)

        with self._refus("departement_incompatible"):
            self._retourner(piece, self.employe_rh)
        retour = self._retourner(piece, self.employe_fin)
        self.assertEqual(retour.departement_retour, self.fin)
        with self._refus("retour_deja_declare"):
            self._retourner(piece, self.employe_fin)

    def test_la_base_refuse_deux_attributions_ou_deux_retours_ouverts(self):
        piece = self._toner_dote()
        self._retourner(piece)
        with self.assertRaises(IntegrityError), transaction.atomic():
            AttributionConsommable.objects.create(
                dotation=piece.attributions.get().dotation, consommable=piece
            )
        with self.assertRaises(IntegrityError), transaction.atomic():
            RetourConsommable.objects.create(
                type_consommable=self.toner,
                consommable=piece,
                departement_retour=self.rh,
                quantite_retournee=1,
                motif_retour="Doublon",
            )

    def test_piece_avec_dossier_ouvert_ne_change_pas_de_statut_a_la_main(self):
        piece = self._toner_dote()
        installation = self._installer(piece)
        with self.assertRaisesMessage(ValidationError, "encore notée comme installée"):
            change_consommable_statut(consommable=piece, new_statut="RETOURNE")
        InstallationConsommable.objects.filter(pk=installation.pk).update(
            date_retrait=timezone.now(), compteur_inv_fin=1000
        )
        Consommable.objects.filter(pk=piece.pk).update(statut="DOTE")
        self._retourner(piece)
        with self.assertRaisesMessage(ValidationError, "Un retour est en attente"):
            change_consommable_statut(consommable=piece, new_statut="EN_STOCK")

    # 3. Compteurs -------------------------------------------------------------

    def test_le_retrait_releve_le_compteur_et_refuse_une_baisse(self):
        installation = self._installer(self._toner_dote())
        Investissement.objects.update(compteur_actuel=1500)
        with self._refus("compteur_incoherent"):
            services.retirer_consommable(
                operateur_it=self.operateur,
                installation=installation,
                compteur_inv_fin=1400,
            )
        installation.refresh_from_db()
        self.assertIsNone(installation.date_retrait)

        services.retirer_consommable(
            operateur_it=self.operateur, installation=installation, compteur_inv_fin=2600
        )
        self.imprimante.refresh_from_db()
        self.assertEqual(self.imprimante.compteur_actuel, 2600)

    def test_le_diagnostic_releve_le_compteur_et_refuse_une_baisse(self):
        piece = self._toner_dote()
        self._installer(piece)
        retour = self._retourner(piece)
        Investissement.objects.update(compteur_actuel=1500)
        with self._refus("compteur_incoherent"):
            self._diagnostiquer(retour, compteur=1400)
        self._diagnostiquer(retour, compteur=3900)
        retour.refresh_from_db()
        self.imprimante.refresh_from_db()
        self.assertEqual(retour.verdict_diagnostic, Verdict.USURE_NORMALE)
        self.assertEqual(self.imprimante.compteur_actuel, 3900)

    def test_seul_l_administrateur_peut_baisser_le_compteur(self):
        url = reverse("catalog:investissement-detail", args=[self.imprimante.pk])
        client = APIClient()
        client.force_authenticate(self.operateur)
        for valeur in (900, None):
            response = client.patch(url, {"compteur_actuel": valeur}, format="json")
            self.assertEqual(response.status_code, 400)
            self.assertIn("compteur_actuel", response.data)
        self.assertEqual(
            client.patch(url, {"compteur_actuel": 1100}, format="json").status_code, 200
        )

        # Un relevé mal saisi (15000 au lieu de 1500) reste corrigeable.
        def relever(debut, fin):
            return services.enregistrer_releve_compteur(
                operateur_it=self.operateur,
                investissement=self.imprimante,
                date_debut_periode=date(2026, 1, 1),
                date_fin_periode=date(2026, 1, 31),
                compteur_debut=debut,
                compteur_fin=fin,
            )

        relever(1100, 15000)
        client.force_authenticate(self.admin)
        response = client.patch(url, {"compteur_actuel": 1500}, format="json")
        self.assertEqual(response.data["compteur_actuel"], 1500)
        self.assertEqual(relever(1500, 1600).compteur_fin, 1600)

    # 4 et 5. Verdict ------------------------------------------------------------

    def test_le_service_it_choisit_quand_le_calcul_est_incertain(self):
        piece = self._toner_dote()
        self._installer(piece)
        # 1300 pages réelles pour 1000 déclarées : ni anomalie, ni défaut net.
        retour = self._retourner(piece, usage_declare_dept=1000)
        with self._refus("verdict_requis"):
            self._diagnostiquer(retour, compteur=2300)
        # Le refus n'a rien enregistré à moitié.
        self.imprimante.refresh_from_db()
        self.assertEqual(self.imprimante.compteur_actuel, 1000)
        self._diagnostiquer(retour, Verdict.DEFAUT_CONSOMMABLE, 2300)

    def test_piece_jamais_installee_attend_un_verdict(self):
        piece = self._toner_dote()
        retour = self._retourner(piece)
        with self._refus("verdict_requis"):
            self._diagnostiquer(retour)
        self._diagnostiquer(retour, Verdict.DEFAUT_CONSOMMABLE)
        piece.refresh_from_db()
        self.assertEqual(piece.statut, Consommable.Statut.RETOURNE)

    # Un seul toner actif par référence ----------------------------------------

    def _type_compatible(self, reference, categorie):
        type_consommable = TypeConsommable.objects.create(
            designation=reference,
            categorie=categorie,
            reference=reference,
            unite_mesure=TypeConsommable.UniteMesure.UNITE,
        )
        Compatibilite.objects.create(
            type_investissement=self.type_inv, type_consommable=type_consommable
        )
        return type_consommable

    def test_deuxieme_toner_de_la_meme_reference_refuse_jusqu_au_retrait(self):
        premier = self._installer(self._toner_dote())
        second = self._toner_dote(lot="LOT-2")
        with self._refus("consommable_deja_installe") as ctx:
            self._installer(second)
        self.assertIn("LOT-1", ctx.exception.message)
        second.refresh_from_db()
        self.assertEqual(second.statut, Consommable.Statut.DOTE)

        services.retirer_consommable(
            operateur_it=self.operateur, installation=premier, compteur_inv_fin=1000
        )
        self._installer(second)
        self.assertEqual(second.statut, Consommable.Statut.INSTALLE)

    def test_retour_declare_libere_la_place_avant_le_diagnostic(self):
        premier = self._toner_dote()
        self._installer(premier)
        second = self._toner_dote(lot="LOT-2")
        self._retourner(premier)
        self._installer(second)
        self.assertEqual(second.statut, Consommable.Statut.INSTALLE)

    def test_imprimante_couleur_accepte_un_toner_par_reference(self):
        self._installer(self._toner_dote())
        toner = TypeConsommable.Categorie.TONER
        for couleur in ("CYAN", "MAGENTA", "JAUNE"):
            type_toner = self._type_compatible(couleur, toner)
            self._installer(self._toner_dote(lot=couleur, type_toner=type_toner))
        self.assertEqual(
            self.imprimante.installations_consommables.filter(
                date_retrait__isnull=True
            ).count(),
            4,
        )

    def test_deux_batteries_identiques_restent_possibles(self):
        batterie = self._type_compatible("BAT", TypeConsommable.Categorie.BATTERIE)
        for lot in ("BAT-1", "BAT-2"):
            piece = self._toner_dote(lot=lot, type_toner=batterie)
            self._installer(piece)
            self.assertEqual(piece.statut, Consommable.Statut.INSTALLE)

    def test_piece_avec_retour_en_attente_ne_s_installe_pas(self):
        piece = self._toner_dote()
        self._retourner(piece)
        with self._refus("retour_en_attente"):
            self._installer(piece)

    # 6 et 7. Déclaration des retours ----------------------------------------------

    def test_le_service_it_declare_un_retour_pour_le_departement(self):
        piece = self._toner_dote()
        with self.assertRaises(ServiceITRequisError):
            self._retourner(piece, self.stagiaire)
        retour = self._retourner(piece, self.operateur)
        self.assertEqual(retour.departement_retour, self.rh)

    def test_retour_non_tracable_limite_a_la_quantite_recue(self):
        self._stocker(self.papier, 20)
        self._doter(self.papier, 5, self.rh)
        self._doter(self.papier, 5, self.fin)

        def rendre(quantite, declarant=self.employe_rh, **kwargs):
            return services.declarer_retour_consommable(
                declarant=declarant,
                type_consommable=self.papier,
                quantite_retournee=quantite,
                motif_retour="Trop reçu",
                **kwargs,
            )

        rendre(3)
        with self._refus("quantite_retour_depassee") as ctx:
            rendre(3)
        self.assertIn("encore retourner 2 unité(s)", ctx.exception.message)
        with self._refus("departement_requis"):
            rendre(2, self.operateur)
        with self._refus("departement_incompatible"):
            rendre(1, departement=self.fin)
        self.assertEqual(
            rendre(2, self.operateur, departement=self.rh).departement_retour, self.rh
        )
        with self._refus("quantite_retour_depassee"):
            rendre(1)

    # 2, 8b et 9. Accès par l'API ----------------------------------------------------

    def test_un_departement_ne_voit_pas_la_piece_d_un_autre(self):
        url = reverse("catalog:consommable-detail", args=[self._toner_dote().pk])
        client = APIClient()
        for employe, attendu in (
            (self.employe_rh, 200),
            (self.employe_fin, 404),
            (self.operateur, 200),
        ):
            client.force_authenticate(employe)
            self.assertEqual(client.get(url).status_code, attendu)

    def test_changement_de_statut_historise(self):
        client = APIClient()
        client.force_authenticate(self.operateur)
        client.post(
            reverse("catalog:investissement-statut", args=[self.imprimante.pk]),
            {"statut": "EN_PANNE", "observation": " Bourrage "},
            format="json",
        )
        url = reverse("catalog:investissement-historique", args=[self.imprimante.pk])
        ligne = client.get(url).data["results"][0]
        self.assertEqual(
            (ligne["ancien_statut"], ligne["nouveau_statut"], ligne["observation"]),
            ("AFFECTE", "EN_PANNE", "Bourrage"),
        )
        self.assertEqual(ligne["employe"]["id"], self.operateur.pk)
        client.force_authenticate(self.employe_rh)
        self.assertEqual(client.get(url).status_code, 403)

    def test_une_affectation_apparait_dans_l_historique(self):
        equipement = Investissement.objects.create(
            type_investissement=self.type_inv,
            code_inventaire="PRN-2",
            date_acquisition=date(2026, 1, 1),
        )
        self.type_inv.quantite_stock_actuelle = 1
        self.type_inv.save()
        affectation = inventory_services.creer_affectation(
            operateur_it=self.operateur,
            dept_source=self.it,
            dept_destinataire=self.rh,
            employe_transmetteur="Karim",
            investissements=[equipement],
        )
        ligne = HistoriqueStatutInvestissement.objects.get(investissement=equipement)
        self.assertEqual(ligne.employe, self.operateur)
        self.assertIn(str(affectation.pk), ligne.observation)

    def test_les_reglages_snmp_sont_reserves_au_service_it(self):
        with patch("apps.tracking.snmp.tester_connexion") as tester:
            for appel in (
                lambda: services.tester_connexion_snmp(
                    operateur=self.employe_rh, investissement=self.imprimante
                ),
                lambda: services.installer_equipement(
                    operateur_it=self.employe_rh,
                    investissement=self.imprimante,
                    adresse_ip="10.0.0.1",
                ),
            ):
                with self.assertRaises(ServiceITRequisError):
                    appel()
        tester.assert_not_called()
