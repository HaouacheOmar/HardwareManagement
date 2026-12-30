"""Tests d'intégration REST des mouvements de stock."""

from datetime import date, datetime
from unittest.mock import patch

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.catalog.models import Consommable, Investissement, TypeConsommable, TypeInvestissement
from apps.inventory import services
from apps.inventory.bons import Bon
from apps.inventory.models import Affectation, Approvisionnement, Dotation
from apps.organization.models import Departement, Employe, Role

STRONG_PASSWORD = "Str0ng-Passw0rd!2026"


class InventoryAPITestCase(TestCase):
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
            reference=f"API-INV-{self._testMethodName}",
            unite_compteur=TypeInvestissement.UniteCompteur.PAGES,
        )
        self.type_cons = TypeConsommable.objects.create(
            designation="Toner HP 59A",
            categorie=TypeConsommable.Categorie.TONER,
            reference=f"API-CONS-{self._testMethodName}",
            unite_mesure=TypeConsommable.UniteMesure.UNITE,
            unite_usage=TypeConsommable.UniteUsage.PAGES,
            rendement_theorique=3000,
            est_tracable_unitairement=True,
        )
        self.type_cons_non_tracable = TypeConsommable.objects.create(
            designation="Ramette A4",
            categorie=TypeConsommable.Categorie.PAPIER,
            reference=f"API-PAPIER-{self._testMethodName}",
            unite_mesure=TypeConsommable.UniteMesure.RAMETTE,
            est_tracable_unitairement=False,
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _authenticate(self, user=None):
        self.client.force_authenticate(user=user or self.gestionnaire)

    def _stock_investissements(self, quantite: int = 1, prefix: str = "API"):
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

    def _stock_consommables(self, quantite: int = 1, prefix: str = "API-LOT"):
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

    def _affectation_payload(self, prefix: str = "API-AFF"):
        self._stock_investissements(1, prefix=prefix)
        investissement = Investissement.objects.get(code_inventaire=f"{prefix}-0")
        return {
            "dept_source_id": self.it.pk,
            "dept_destinataire_id": self.rh.pk,
            "employe_transmetteur": "Karim Bensalem",
            "investissement_ids": [investissement.pk],
        }

    def _dotation_payload(self, quantite: int = 1, prefix: str = "API-DOT"):
        self._stock_consommables(quantite, prefix=prefix)
        unites = list(
            Consommable.objects.filter(code_barre_lot__startswith=prefix).values_list(
                "pk", flat=True
            )
        )
        return {
            "dept_source_id": self.it.pk,
            "dept_destinataire_id": self.rh.pk,
            "employe_transmetteur": "Karim Bensalem",
            "lignes": [
                {
                    "type_consommable_id": self.type_cons.pk,
                    "quantite_dotee": quantite,
                    "consommable_ids": unites,
                }
            ],
        }

    # ------------------------------------------------------------------
    # Authentification et permissions
    # ------------------------------------------------------------------

    def test_les_endpoints_exigent_une_authentification(self):
        url = reverse("inventory:approvisionnement-list-create")
        self.assertEqual(self.client.get(url).status_code, 401)
        self.assertEqual(self.client.post(url, {}, format="json").status_code, 401)

    def test_un_employe_ne_peut_pas_enregistrer_de_mouvement(self):
        self._authenticate(self.transmetteur)

        response = self.client.post(
            reverse("inventory:approvisionnement-list-create"),
            {
                "type_consommable_id": self.type_cons_non_tracable.pk,
                "type_mouvement": "RESTOCKAGE",
                "quantite_ajoutee": 1,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 403)

    def test_un_employe_hors_it_ne_peut_pas_lister_les_approvisionnements(self):
        self._authenticate(self.transmetteur)

        response = self.client.get(reverse("inventory:approvisionnement-list-create"))

        self.assertEqual(response.status_code, 403)

    # ------------------------------------------------------------------
    # Approvisionnements
    # ------------------------------------------------------------------

    def test_creation_approvisionnement_investissement(self):
        self._authenticate()

        response = self.client.post(
            reverse("inventory:approvisionnement-list-create"),
            {
                "type_investissement_id": self.type_inv.pk,
                "type_mouvement": "STOCKAGE_INITIAL",
                "quantite_ajoutee": 2,
                "equipements": [
                    {"code_inventaire": "API-INV-A", "numero_serie": "SN-A"},
                    {"code_inventaire": "API-INV-B", "numero_serie": "SN-B"},
                ],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["quantite_ajoutee"], 2)
        self.assertEqual(
            Investissement.objects.filter(type_investissement=self.type_inv).count(), 2
        )
        self.type_inv.refresh_from_db()
        self.assertEqual(self.type_inv.quantite_stock_actuelle, 2)

    def test_creation_approvisionnement_consommable_tracable(self):
        self._authenticate()

        response = self.client.post(
            reverse("inventory:approvisionnement-list-create"),
            {
                "type_consommable_id": self.type_cons.pk,
                "type_mouvement": "STOCKAGE_INITIAL",
                "quantite_ajoutee": 2,
                "consommables": [
                    {"code_barre_lot": "API-TONER-1"},
                    {"code_barre_lot": "API-TONER-2"},
                ],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(
            Consommable.objects.filter(type_consommable=self.type_cons).count(), 2
        )

    def test_creation_approvisionnement_payload_invalide(self):
        self._authenticate()

        response = self.client.post(
            reverse("inventory:approvisionnement-list-create"),
            {
                "type_investissement_id": self.type_inv.pk,
                "type_consommable_id": self.type_cons.pk,
                "type_mouvement": "STOCKAGE_INITIAL",
                "quantite_ajoutee": 1,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_liste_approvisionnements_paginee(self):
        self._stock_investissements(1, prefix="API-LISTE")
        self._authenticate()

        response = self.client.get(reverse("inventory:approvisionnement-list-create"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(len(response.data["results"]), 1)

    def test_detail_approvisionnement(self):
        appro = self._stock_investissements(1, prefix="API-DETAIL")
        self._authenticate()

        response = self.client.get(
            reverse("inventory:approvisionnement-detail", args=[appro.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["id"], appro.pk)

    # ------------------------------------------------------------------
    # Affectations
    # ------------------------------------------------------------------

    def test_creation_affectation(self):
        payload = self._affectation_payload(prefix="API-AFF-OK")
        self._authenticate()

        response = self.client.post(
            reverse("inventory:affectation-list-create"), payload, format="json"
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(len(response.data["lignes"]), 1)
        investissement = Investissement.objects.get(code_inventaire="API-AFF-OK-0")
        self.assertEqual(investissement.statut, Investissement.Statut.AFFECTE)
        self.assertEqual(investissement.departement_actuel, self.rh)

    def test_affectation_source_non_it_renvoie_403(self):
        payload = self._affectation_payload(prefix="API-AFF-RG01")
        payload["dept_source_id"] = self.rh.pk
        payload["dept_destinataire_id"] = self.fin.pk
        self._authenticate()

        response = self.client.post(
            reverse("inventory:affectation-list-create"), payload, format="json"
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.data["code"], "service_it_requis")

    def test_detail_affectation_visible_par_le_departement_destinataire(self):
        payload = self._affectation_payload(prefix="API-AFF-VIS")
        self._authenticate()
        created = self.client.post(
            reverse("inventory:affectation-list-create"), payload, format="json"
        )
        affectation_id = created.data["id"]

        self._authenticate(self.transmetteur)
        response = self.client.get(
            reverse("inventory:affectation-detail", args=[affectation_id])
        )
        self.assertEqual(response.status_code, 200)

        self._authenticate(self.employe_fin)
        response = self.client.get(
            reverse("inventory:affectation-detail", args=[affectation_id])
        )
        self.assertEqual(response.status_code, 404)

    def test_liste_affectations_filtree_par_departement(self):
        payload = self._affectation_payload(prefix="API-AFF-LISTE")
        self._authenticate()
        self.client.post(
            reverse("inventory:affectation-list-create"), payload, format="json"
        )

        self._authenticate(self.transmetteur)
        response = self.client.get(reverse("inventory:affectation-list-create"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)

        self._authenticate(self.employe_fin)
        response = self.client.get(reverse("inventory:affectation-list-create"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 0)

    def test_pdf_affectation_est_telecharge(self):
        payload = self._affectation_payload(prefix="API-AFF-PDF")
        self._authenticate()
        created = self.client.post(
            reverse("inventory:affectation-list-create"), payload, format="json"
        )
        affectation_id = created.data["id"]

        with patch(
            "apps.inventory.views.generer_bon_affectation",
            return_value=Bon(contenu=b"%PDF-1.4 bon affectation", extension="pdf"),
        ) as generate:
            response = self.client.get(
                reverse("inventory:affectation-bon-pdf", args=[affectation_id])
            )
            content = b"".join(response.streaming_content)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertIn(
            f"bon-affectation-{affectation_id}.pdf",
            response["Content-Disposition"],
        )
        self.assertEqual(content, b"%PDF-1.4 bon affectation")
        generate.assert_called_once_with(affectation_id)

    def test_pdf_affectation_introuvable(self):
        self._authenticate()

        response = self.client.get(
            reverse("inventory:affectation-bon-pdf", args=[9999])
        )

        self.assertEqual(response.status_code, 404)

    # ------------------------------------------------------------------
    # Dotations
    # ------------------------------------------------------------------

    def test_creation_dotation_tracable(self):
        payload = self._dotation_payload(quantite=2, prefix="API-DOT-OK")
        self._authenticate()

        response = self.client.post(
            reverse("inventory:dotation-list-create"),
            payload,
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(len(response.data["lignes"]), 1)
        self.assertEqual(len(response.data["attributions"]), 2)
        dotation = Dotation.objects.get(pk=response.data["id"])
        self.assertEqual(dotation.attributions.count(), 2)

    def test_creation_dotation_non_tracable(self):
        services.enregistrer_approvisionnement(
            operateur_it=self.gestionnaire,
            type_consommable=self.type_cons_non_tracable,
            type_mouvement=Approvisionnement.TypeMouvement.STOCKAGE_INITIAL,
            quantite_ajoutee=10,
        )
        self._authenticate()

        response = self.client.post(
            reverse("inventory:dotation-list-create"),
            {
                "dept_source_id": self.it.pk,
                "dept_destinataire_id": self.rh.pk,
                "employe_transmetteur": "Karim Bensalem",
                "lignes": [
                    {
                        "type_consommable_id": self.type_cons_non_tracable.pk,
                        "quantite_dotee": 4,
                    }
                ],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.type_cons_non_tracable.refresh_from_db()
        self.assertEqual(self.type_cons_non_tracable.quantite_stock_actuelle, 6)

    def test_dotation_stock_insuffisant_renvoie_409(self):
        services.enregistrer_approvisionnement(
            operateur_it=self.gestionnaire,
            type_consommable=self.type_cons_non_tracable,
            type_mouvement=Approvisionnement.TypeMouvement.STOCKAGE_INITIAL,
            quantite_ajoutee=1,
        )
        self._authenticate()

        response = self.client.post(
            reverse("inventory:dotation-list-create"),
            {
                "dept_source_id": self.it.pk,
                "dept_destinataire_id": self.rh.pk,
                "employe_transmetteur": "Karim Bensalem",
                "lignes": [
                    {
                        "type_consommable_id": self.type_cons_non_tracable.pk,
                        "quantite_dotee": 2,
                    }
                ],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "stock_insuffisant")

    def test_dotation_refuse_une_ligne_incoherente(self):
        payload = self._dotation_payload(quantite=1, prefix="API-DOT-INCOHERENT")
        payload["lignes"][0]["quantite_dotee"] = 2
        self._authenticate()

        response = self.client.post(
            reverse("inventory:dotation-list-create"), payload, format="json"
        )

        self.assertEqual(response.status_code, 400)

    def test_pdf_dotation_est_telecharge(self):
        payload = self._dotation_payload(quantite=1, prefix="API-DOT-PDF")
        self._authenticate()
        created = self.client.post(
            reverse("inventory:dotation-list-create"), payload, format="json"
        )
        dotation_id = created.data["id"]

        with patch(
            "apps.inventory.views.generer_bon_dotation",
            return_value=Bon(contenu=b"%PDF-1.4 bon dotation", extension="pdf"),
        ) as generate:
            response = self.client.get(
                reverse("inventory:dotation-bon-pdf", args=[dotation_id])
            )
            content = b"".join(response.streaming_content)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertIn(
            f"bon-dotation-{dotation_id}.pdf",
            response["Content-Disposition"],
        )
        self.assertEqual(content, b"%PDF-1.4 bon dotation")
        generate.assert_called_once_with(dotation_id)

    # ------------------------------------------------------------------
    # Filtres par plage de dates
    # ------------------------------------------------------------------

    def test_liste_approvisionnements_filtree_par_dates(self):
        appro = self._stock_investissements(1, prefix="API-DATE-APPRO")
        Approvisionnement.objects.filter(pk=appro.pk).update(
            date_mouvement=timezone.make_aware(datetime(2026, 5, 10, 9, 30))
        )
        self._authenticate()
        url = reverse("inventory:approvisionnement-list-create")

        dans_la_plage = self.client.get(
            url, {"date_debut": "2026-05-10", "date_fin": "2026-05-10"}
        )
        hors_plage = self.client.get(url, {"date_debut": "2026-05-11"})

        self.assertEqual(dans_la_plage.status_code, 200)
        self.assertEqual(dans_la_plage.data["count"], 1)
        self.assertEqual(hors_plage.data["count"], 0)

    def test_liste_affectations_filtree_par_dates(self):
        payload = self._affectation_payload(prefix="API-DATE-AFF")
        self._authenticate()
        created = self.client.post(
            reverse("inventory:affectation-list-create"), payload, format="json"
        )
        Affectation.objects.filter(pk=created.data["id"]).update(
            date_affectation=timezone.make_aware(datetime(2026, 5, 12, 8, 0))
        )
        url = reverse("inventory:affectation-list-create")

        dans_la_plage = self.client.get(
            url, {"date_debut": "2026-05-12", "date_fin": "2026-05-12"}
        )
        hors_plage = self.client.get(url, {"date_fin": "2026-05-11"})

        self.assertEqual(dans_la_plage.status_code, 200)
        self.assertEqual(dans_la_plage.data["count"], 1)
        self.assertEqual(hors_plage.data["count"], 0)

    def test_liste_dotations_filtree_par_dates(self):
        payload = self._dotation_payload(quantite=1, prefix="API-DATE-DOT")
        self._authenticate()
        created = self.client.post(
            reverse("inventory:dotation-list-create"), payload, format="json"
        )
        Dotation.objects.filter(pk=created.data["id"]).update(
            date_dotation=timezone.make_aware(datetime(2026, 5, 14, 10, 0))
        )
        url = reverse("inventory:dotation-list-create")

        dans_la_plage = self.client.get(
            url, {"date_debut": "2026-05-14", "date_fin": "2026-05-14"}
        )
        hors_plage = self.client.get(url, {"date_debut": "2026-05-15"})

        self.assertEqual(dans_la_plage.status_code, 200)
        self.assertEqual(dans_la_plage.data["count"], 1)
        self.assertEqual(hors_plage.data["count"], 0)

    def test_filtre_date_invalide_renvoie_400(self):
        self._authenticate()
        url = reverse("inventory:approvisionnement-list-create")

        format_invalide = self.client.get(url, {"date_debut": "10/05/2026"})
        periode_inversee = self.client.get(
            url, {"date_debut": "2026-05-12", "date_fin": "2026-05-01"}
        )

        self.assertEqual(format_invalide.status_code, 400)
        self.assertEqual(format_invalide.data["code"], "date_invalide")
        self.assertEqual(periode_inversee.status_code, 400)
        self.assertEqual(periode_inversee.data["code"], "periode_invalide")

    def test_liste_affectations_filtree_par_parametre_departement(self):
        payload = self._affectation_payload(prefix="API-DEPT-AFF")
        self._authenticate()
        self.client.post(
            reverse("inventory:affectation-list-create"), payload, format="json"
        )
        url = reverse("inventory:affectation-list-create")

        beneficiaire = self.client.get(url, {"departement_id": self.rh.pk})
        autre = self.client.get(url, {"departement_id": self.fin.pk})

        self.assertEqual(beneficiaire.status_code, 200)
        self.assertEqual(beneficiaire.data["count"], 1)
        self.assertEqual(autre.data["count"], 0)

    def test_liste_dotations_filtree_par_departement(self):
        payload = self._dotation_payload(quantite=1, prefix="API-DEPT-DOT")
        self._authenticate()
        self.client.post(
            reverse("inventory:dotation-list-create"), payload, format="json"
        )
        url = reverse("inventory:dotation-list-create")

        beneficiaire = self.client.get(url, {"departement_id": self.rh.pk})
        autre = self.client.get(url, {"departement_id": self.fin.pk})

        self.assertEqual(beneficiaire.status_code, 200)
        self.assertEqual(beneficiaire.data["count"], 1)
        self.assertEqual(autre.data["count"], 0)

    def test_filtre_departement_invalide_renvoie_400(self):
        self._authenticate()

        response = self.client.get(
            reverse("inventory:affectation-list-create"),
            {"departement_id": "rh"},
        )

        self.assertEqual(response.status_code, 400)

    # ------------------------------------------------------------------
    # Transmetteur libre et droits administrateur IT
    # ------------------------------------------------------------------

    def test_admin_it_peut_creer_une_affectation_avec_transmetteur_libre(self):
        payload = self._affectation_payload(prefix="API-ADMIN-AFF")
        payload["employe_transmetteur"] = "Jean Dupont"
        self._authenticate(self.admin_it)

        response = self.client.post(
            reverse("inventory:affectation-list-create"), payload, format="json"
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["employe_transmetteur"], "Jean Dupont")
        affectation = Affectation.objects.get(pk=response.data["id"])
        self.assertEqual(affectation.employe_operateur, self.admin_it)
        self.assertEqual(affectation.employe_transmetteur, "Jean Dupont")

    def test_admin_it_peut_creer_une_dotation_avec_transmetteur_libre(self):
        payload = self._dotation_payload(quantite=1, prefix="API-ADMIN-DOT")
        payload["employe_transmetteur"] = "Marie Durand"
        self._authenticate(self.admin_it)

        response = self.client.post(
            reverse("inventory:dotation-list-create"), payload, format="json"
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["employe_transmetteur"], "Marie Durand")
        dotation = Dotation.objects.get(pk=response.data["id"])
        self.assertEqual(dotation.employe_operateur, self.admin_it)
        self.assertEqual(dotation.employe_transmetteur, "Marie Durand")

    def test_transmetteur_est_obligatoire(self):
        payload = self._affectation_payload(prefix="API-SANS-TRANSMETTEUR")
        payload.pop("employe_transmetteur")
        self._authenticate()

        response = self.client.post(
            reverse("inventory:affectation-list-create"), payload, format="json"
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("employe_transmetteur", response.data)

    def test_transporteur_n_est_plus_expose(self):
        payload = self._affectation_payload(prefix="API-SANS-TRANSPORTEUR")
        self._authenticate()

        response = self.client.post(
            reverse("inventory:affectation-list-create"), payload, format="json"
        )

        self.assertEqual(response.status_code, 201)
        self.assertNotIn("transporteur", response.data)

    # ------------------------------------------------------------------
    # Taille maximale d'une demande
    # ------------------------------------------------------------------

    def _poster_trop_d_elements(self, url_name: str, payload: dict):
        """Envoie la demande et vérifie qu'aucun objet n'a été cherché en base."""
        self._authenticate()
        with CaptureQueriesContext(connection) as queries:
            response = self.client.post(reverse(url_name), payload, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("200 éléments au maximum", str(response.data))
        self.assertLess(len(queries), 10)

    def test_affectation_trop_grande_refusee(self):
        self._poster_trop_d_elements(
            "inventory:affectation-list-create",
            {
                "dept_source_id": self.it.pk,
                "dept_destinataire_id": self.rh.pk,
                "employe_transmetteur": "Karim",
                "investissement_ids": list(range(1, 202)),
            },
        )

    def test_dotation_limitee_sur_l_ensemble_des_lignes(self):
        ligne = {
            "type_consommable_id": 1,
            "quantite_dotee": 101,
            "consommable_ids": list(range(1, 102)),
        }
        self._poster_trop_d_elements(
            "inventory:dotation-list-create",
            {
                "dept_source_id": self.it.pk,
                "dept_destinataire_id": self.rh.pk,
                "employe_transmetteur": "Karim",
                "lignes": [ligne, ligne],
            },
        )

    def test_approvisionnement_trop_grand_refuse(self):
        self._poster_trop_d_elements(
            "inventory:approvisionnement-list-create",
            {
                "type_investissement_id": self.type_inv.pk,
                "type_mouvement": "STOCKAGE_INITIAL",
                "quantite_ajoutee": 201,
                "equipements": [{"code_inventaire": f"X{i}"} for i in range(201)],
            },
        )
