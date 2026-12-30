from datetime import date

from django.core.cache import cache
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from apps.catalog.models import (
    Compatibilite,
    Consommable,
    Investissement,
    TypeConsommable,
    TypeInvestissement,
)
from apps.organization.models import Departement, Employe, Role


class CatalogAPITestBase(APITestCase):
    def setUp(self):
        cache.clear()
        self.dept_it = Departement.objects.create(
            nom_departement="Service IT",
            code_departement="IT",
            est_service_it=True,
        )
        self.dept_fin = Departement.objects.create(
            nom_departement="Finance",
            code_departement="FIN",
            est_service_it=False,
        )
        self.admin_it = Employe.objects.create_user(
            email="admin.it@example.com",
            password="Password123!",
            nom="Admin",
            prenom="IT",
            departement=self.dept_it,
            role=Role.ADMIN_IT,
        )
        self.employe_fin = Employe.objects.create_user(
            email="user.fin@example.com",
            password="Password123!",
            nom="User",
            prenom="Fin",
            departement=self.dept_fin,
            role=Role.EMPLOYE,
        )


class TypeInvestissementAPITests(CatalogAPITestBase):
    def setUp(self):
        super().setUp()
        self.type_inv = TypeInvestissement.objects.create(
            designation="LaserJet M404",
            categorie=TypeInvestissement.Categorie.IMPRIMANTE,
            marque="HP",
            reference="HP-M404",
            unite_compteur=TypeInvestissement.UniteCompteur.PAGES,
            seuil_alerte=2,
        )
        self.type_cons = TypeConsommable.objects.create(
            designation="Toner 59A",
            categorie=TypeConsommable.Categorie.TONER,
            reference="CF259A",
            unite_mesure=TypeConsommable.UniteMesure.UNITE,
        )

    def test_unauthenticated_list_rejected(self):
        url = reverse("catalog:type-inv-list-create")
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_list_and_create_type_investissement(self):
        self.client.force_authenticate(user=self.admin_it)
        url = reverse("catalog:type-inv-list-create")

        get_resp = self.client.get(url)
        self.assertEqual(get_resp.status_code, status.HTTP_200_OK)

        payload = {
            "designation": "ThinkPad T14",
            "categorie": TypeInvestissement.Categorie.PC,
            "marque": "Lenovo",
            "reference": "LEN-T14",
            "unite_compteur": TypeInvestissement.UniteCompteur.AUCUN,
            "seuil_alerte": 3,
        }
        post_resp = self.client.post(url, payload, format="json")
        self.assertEqual(post_resp.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            TypeInvestissement.objects.filter(reference="LEN-T14").exists()
        )

    def test_detail_update_type_investissement(self):
        self.client.force_authenticate(user=self.admin_it)
        url = reverse("catalog:type-inv-detail", kwargs={"pk": self.type_inv.pk})

        get_resp = self.client.get(url)
        self.assertEqual(get_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(get_resp.data["reference"], "HP-M404")

        patch_resp = self.client.patch(
            url, {"designation": "LaserJet M404dn"}, format="json"
        )
        self.assertEqual(patch_resp.status_code, status.HTTP_200_OK)
        self.type_inv.refresh_from_db()
        self.assertEqual(self.type_inv.designation, "LaserJet M404dn")

    def test_compatibilites_get_and_put(self):
        self.client.force_authenticate(user=self.admin_it)
        url = reverse(
            "catalog:type-inv-compatibilites", kwargs={"pk": self.type_inv.pk}
        )

        put_resp = self.client.put(
            url, {"type_consommable_ids": [self.type_cons.pk]}, format="json"
        )
        self.assertIn(put_resp.status_code, (status.HTTP_200_OK, status.HTTP_201_CREATED))
        self.assertTrue(
            Compatibilite.objects.filter(
                type_investissement=self.type_inv,
                type_consommable=self.type_cons,
            ).exists()
        )

        get_resp = self.client.get(url)
        self.assertEqual(get_resp.status_code, status.HTTP_200_OK)


class InvestissementAPITests(CatalogAPITestBase):
    def setUp(self):
        super().setUp()
        self.type_inv = TypeInvestissement.objects.create(
            designation="Latitude 5440",
            categorie=TypeInvestissement.Categorie.PC,
            marque="Dell",
            reference="DELL-5440",
            quantite_stock_actuelle=1,
        )
        self.inv_stock = Investissement.objects.create(
            type_investissement=self.type_inv,
            code_inventaire="INV-STOCK-1",
            date_acquisition=date(2026, 3, 1),
            statut=Investissement.Statut.EN_STOCK,
        )
        self.inv_fin = Investissement.objects.create(
            type_investissement=self.type_inv,
            departement_actuel=self.dept_fin,
            code_inventaire="INV-FIN-1",
            date_acquisition=date(2026, 3, 2),
            statut=Investissement.Statut.AFFECTE,
        )

    def test_list_scoped_for_non_it_user(self):
        self.client.force_authenticate(user=self.employe_fin)
        url = reverse("catalog:investissement-list-create")
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        items = resp.data["results"] if isinstance(resp.data, dict) and "results" in resp.data else resp.data
        codes = {item["code_inventaire"] for item in items}
        self.assertEqual(codes, {"INV-FIN-1"})

    def test_create_investissement_as_admin_it(self):
        self.client.force_authenticate(user=self.admin_it)
        url = reverse("catalog:investissement-list-create")
        payload = {
            "type_investissement_id": self.type_inv.pk,
            "code_inventaire": "INV-NEW-1",
            "numero_serie": "SN-NEW-1",
            "date_acquisition": "2026-03-10",
        }
        resp = self.client.post(url, payload, format="json")
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            Investissement.objects.filter(code_inventaire="INV-NEW-1").exists()
        )

    def test_next_code_inventaire_uses_model_suffix_and_increments(self):
        self.client.force_authenticate(user=self.admin_it)
        url = reverse("catalog:investissement-next-code")
        params = {
            "type_investissement_id": self.type_inv.pk,
            "date_acquisition": "2026-03-10",
        }

        resp = self.client.get(url, params)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data["code_inventaire"], "INV-2026-5440-0001")

        Investissement.objects.create(
            type_investissement=self.type_inv,
            code_inventaire="INV-2026-5440-0001",
            date_acquisition=date(2026, 3, 10),
        )
        resp = self.client.get(url, params)
        self.assertEqual(resp.data["code_inventaire"], "INV-2026-5440-0002")

        # Un autre millésime repart à 1.
        resp = self.client.get(
            url,
            {
                "type_investissement_id": self.type_inv.pk,
                "date_acquisition": "2027-01-05",
            },
        )
        self.assertEqual(resp.data["code_inventaire"], "INV-2027-5440-0001")

    def test_next_code_inventaire_supports_quantity(self):
        self.client.force_authenticate(user=self.admin_it)
        url = reverse("catalog:investissement-next-code")
        params = {
            "type_investissement_id": self.type_inv.pk,
            "date_acquisition": "2026-03-10",
            "quantite": 3,
        }

        resp = self.client.get(url, params)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data["code_inventaire"], "INV-2026-5440-0001")
        self.assertEqual(
            resp.data["codes"],
            [
                "INV-2026-5440-0001",
                "INV-2026-5440-0002",
                "INV-2026-5440-0003",
            ],
        )

        Investissement.objects.create(
            type_investissement=self.type_inv,
            code_inventaire="INV-2026-5440-0001",
            date_acquisition=date(2026, 3, 10),
        )
        resp = self.client.get(url, params)
        self.assertEqual(
            resp.data["codes"],
            [
                "INV-2026-5440-0002",
                "INV-2026-5440-0003",
                "INV-2026-5440-0004",
            ],
        )

    def test_next_code_inventaire_rejects_invalid_quantity(self):
        self.client.force_authenticate(user=self.admin_it)
        url = reverse("catalog:investissement-next-code")
        base = {
            "type_investissement_id": self.type_inv.pk,
            "date_acquisition": "2026-03-10",
        }

        for quantite in (0, 101, "abc"):
            resp = self.client.get(url, {**base, "quantite": quantite})
            self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_next_code_inventaire_requires_valid_model(self):
        self.client.force_authenticate(user=self.admin_it)
        url = reverse("catalog:investissement-next-code")

        resp = self.client.get(url)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

        resp = self.client.get(
            url,
            {
                "type_investissement_id": self.type_inv.pk,
                "date_acquisition": "10/03/2026",
            },
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_create_investissement_generates_code_when_omitted(self):
        self.client.force_authenticate(user=self.admin_it)
        url = reverse("catalog:investissement-list-create")
        payload = {
            "type_investissement_id": self.type_inv.pk,
            "date_acquisition": "2026-03-10",
        }

        resp = self.client.post(url, payload, format="json")
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(resp.data["code_inventaire"], "INV-2026-5440-0001")

    def test_list_filtre_par_date_acquisition(self):
        self.client.force_authenticate(user=self.admin_it)
        url = reverse("catalog:investissement-list-create")

        resp = self.client.get(
            url, {"date_debut": "2026-03-02", "date_fin": "2026-03-02"}
        )

        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        items = (
            resp.data["results"]
            if isinstance(resp.data, dict) and "results" in resp.data
            else resp.data
        )
        self.assertEqual(
            {item["code_inventaire"] for item in items},
            {"INV-FIN-1"},
        )

    def test_detail_and_change_statut_investissement(self):
        self.client.force_authenticate(user=self.admin_it)
        detail_url = reverse(
            "catalog:investissement-detail", kwargs={"pk": self.inv_stock.pk}
        )
        self.assertEqual(self.client.get(detail_url).status_code, status.HTTP_200_OK)

        statut_url = reverse(
            "catalog:investissement-statut", kwargs={"pk": self.inv_stock.pk}
        )
        resp = self.client.post(
            statut_url,
            {"statut": Investissement.Statut.EN_PANNE},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.inv_stock.refresh_from_db()
        self.assertEqual(self.inv_stock.statut, Investissement.Statut.EN_PANNE)


class TypeConsommableAndConsommableAPITests(CatalogAPITestBase):
    def setUp(self):
        super().setUp()
        self.type_cons = TypeConsommable.objects.create(
            designation="Toner 59A",
            categorie=TypeConsommable.Categorie.TONER,
            reference="CF259A",
            unite_mesure=TypeConsommable.UniteMesure.UNITE,
            est_tracable_unitairement=True,
            quantite_stock_actuelle=1,
        )
        self.cons = Consommable.objects.create(
            type_consommable=self.type_cons,
            code_barre_lot="CB-100",
            statut=Consommable.Statut.EN_STOCK,
        )

    def test_type_consommable_list_create_and_detail(self):
        self.client.force_authenticate(user=self.admin_it)
        list_url = reverse("catalog:type-cons-list-create")
        self.assertEqual(self.client.get(list_url).status_code, status.HTTP_200_OK)

        post_resp = self.client.post(
            list_url,
            {
                "designation": "Papier A4",
                "categorie": TypeConsommable.Categorie.PAPIER,
                "reference": "PAP-A4",
                "unite_mesure": TypeConsommable.UniteMesure.RAMETTE,
                "est_tracable_unitairement": False,
                "seuil_alerte": 10,
            },
            format="json",
        )
        self.assertEqual(post_resp.status_code, status.HTTP_201_CREATED)

        detail_url = reverse(
            "catalog:type-cons-detail", kwargs={"pk": self.type_cons.pk}
        )
        self.assertEqual(self.client.get(detail_url).status_code, status.HTTP_200_OK)

    def test_consommable_list_create_detail_and_statut(self):
        self.client.force_authenticate(user=self.admin_it)
        list_url = reverse("catalog:consommable-list-create")
        self.assertEqual(self.client.get(list_url).status_code, status.HTTP_200_OK)

        post_resp = self.client.post(
            list_url,
            {
                "type_consommable_id": self.type_cons.pk,
                "code_barre_lot": "CB-101",
            },
            format="json",
        )
        self.assertEqual(post_resp.status_code, status.HTTP_201_CREATED)

        detail_url = reverse(
            "catalog:consommable-detail", kwargs={"pk": self.cons.pk}
        )
        self.assertEqual(self.client.get(detail_url).status_code, status.HTTP_200_OK)

        statut_url = reverse(
            "catalog:consommable-statut", kwargs={"pk": self.cons.pk}
        )
        statut_resp = self.client.post(
            statut_url,
            {"statut": Consommable.Statut.DOTE},
            format="json",
        )
        self.assertEqual(statut_resp.status_code, status.HTTP_200_OK)
        self.cons.refresh_from_db()
        self.assertEqual(self.cons.statut, Consommable.Statut.DOTE)


class InvestissementFiltreReseauTests(CatalogAPITestBase):
    """Le filtre ``reseau`` évite au client de charger tout le parc."""

    def setUp(self):
        super().setUp()
        type_inv = TypeInvestissement.objects.create(
            designation="Imprimante",
            categorie=TypeInvestissement.Categorie.IMPRIMANTE,
            marque="HP",
            reference="FILTRE-RESEAU",
        )
        for code, ip, snmp_actif in (
            ("SANS-IP", None, False),
            ("AVEC-IP", "10.0.0.1", False),
            ("AVEC-SNMP", "10.0.0.2", True),
        ):
            Investissement.objects.create(
                type_investissement=type_inv,
                departement_actuel=self.dept_fin,
                code_inventaire=code,
                date_acquisition=date(2026, 1, 1),
                statut=Investissement.Statut.AFFECTE,
                adresse_ip=ip,
                snmp_actif=snmp_actif,
            )
        self.client.force_authenticate(self.admin_it)

    def _codes(self, **params):
        response = self.client.get(reverse("catalog:investissement-list-create"), params)
        self.assertEqual(response.status_code, 200)
        return {item["code_inventaire"] for item in response.data["results"]}

    def test_filtre_reseau(self):
        self.assertEqual(self._codes(reseau="installe"), {"AVEC-IP", "AVEC-SNMP"})
        self.assertEqual(self._codes(reseau="snmp"), {"AVEC-SNMP"})
        self.assertEqual(self._codes(reseau="a_installer"), {"SANS-IP"})

    def test_recherche_par_adresse_ip(self):
        self.assertEqual(self._codes(search="10.0.0.2"), {"AVEC-SNMP"})


class ConsommableRechercheTests(CatalogAPITestBase):
    """Recherches utilisées par les listes de choix du client."""

    def test_plusieurs_statuts_et_recherche_par_numero(self):
        type_cons = TypeConsommable.objects.create(
            designation="Toner",
            categorie=TypeConsommable.Categorie.TONER,
            reference="RECHERCHE",
            unite_mesure=TypeConsommable.UniteMesure.UNITE,
            est_tracable_unitairement=True,
        )
        pieces = {
            statut: Consommable.objects.create(type_consommable=type_cons, statut=statut)
            for statut in ("EN_STOCK", "DOTE", "INSTALLE")
        }
        self.client.force_authenticate(self.admin_it)

        def ids(**params):
            response = self.client.get(
                reverse("catalog:consommable-list-create"), params
            )
            return {item["id"] for item in response.data["results"]}

        self.assertEqual(
            ids(statut="DOTE,INSTALLE"), {pieces["DOTE"].pk, pieces["INSTALLE"].pk}
        )
        self.assertEqual(ids(search=f"#{pieces['DOTE'].pk}"), {pieces["DOTE"].pk})
        self.assertEqual(ids(search="9" * 30), set())
