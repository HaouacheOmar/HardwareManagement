"""Tests des rôles dynamiques, privilèges et protections des rôles système."""

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.core.exceptions import BusinessLogicError
from apps.organization import services
from apps.organization.models import Role, RoleMetier
from apps.organization.rbac import (
    user_has_permission,
    user_permissions,
)

STRONG_PASSWORD = "Str0ng-Passw0rd!2026"


class RoleMetierServiceTests(TestCase):
    def setUp(self):
        self.it = services.creer_departement(
            nom_departement="Informatique",
            code_departement="IT",
            est_service_it=True,
        )
        self.rh = services.creer_departement(
            nom_departement="Ressources Humaines",
            code_departement="RH",
        )

    def _create_employe(self, email="user@example.com", role=Role.EMPLOYE, departement=None):
        return services.creer_employe(
            email=email,
            password=STRONG_PASSWORD,
            nom="Nom",
            prenom="Prenom",
            role=role,
            departement=departement or self.rh,
        )

    def test_system_roles_are_seeded_and_protected(self):
        self.assertEqual(
            set(RoleMetier.objects.filter(est_systeme=True).values_list("code", flat=True)),
            {"ADMIN_IT", "OPERATEUR_IT", "EMPLOYE"},
        )
        operateur = RoleMetier.objects.get(code=Role.OPERATEUR_IT)
        self.assertEqual(operateur.libelle, "Opérateur IT")
        self.assertIn("corriger_equipement_snmp", operateur.permissions)
        self.assertNotIn("gerer_roles", operateur.permissions)
        self.assertEqual(Role.OPERATEUR_IT, "OPERATEUR_IT")
        self.assertNotIn("GESTIONNAIRE_STOCK", Role.values)

    def test_creation_role_genere_un_code_et_normalise_les_permissions(self):
        role = services.creer_role(
            libelle="Responsable parc",
            description="Gère le parc.",
            permissions=["gerer_suivi", "gerer_catalogue", "gerer_suivi"],
        )

        self.assertEqual(role.code, "RESPONSABLE_PARC")
        self.assertFalse(role.est_systeme)
        self.assertEqual(role.permissions, ["gerer_catalogue", "gerer_suivi"])

    def test_creation_role_avec_code_explicite_et_doublon(self):
        role = services.creer_role(
            libelle="Auditeur",
            permissions=["gerer_suivi"],
            code="auditeur",
        )
        self.assertEqual(role.code, "AUDITEUR")

        with self.assertRaises(BusinessLogicError) as ctx:
            services.creer_role(libelle="Autre", code="AUDITEUR")
        self.assertEqual(ctx.exception.code, "role_deja_existe")

    def test_creation_role_refuse_permission_inconnue_et_libelle_vide(self):
        with self.assertRaises(BusinessLogicError) as ctx:
            services.creer_role(libelle="Test", permissions=["inconnue"])
        self.assertEqual(ctx.exception.code, "permission_inconnue")

        with self.assertRaises(BusinessLogicError) as ctx:
            services.creer_role(libelle="  ")
        self.assertEqual(ctx.exception.code, "role_invalide")

        with self.assertRaises(BusinessLogicError) as ctx:
            services.creer_role(libelle="Test", code="bad code!")
        self.assertEqual(ctx.exception.code, "code_role_invalide")

    def test_modifier_et_supprimer_role_personnalise(self):
        role = services.creer_role(libelle="Support", permissions=["gerer_stock"])

        role = services.modifier_role(
            role,
            libelle="Support IT",
            description="Support de proximité",
            permissions=["gerer_suivi"],
        )
        self.assertEqual(role.libelle, "Support IT")
        self.assertEqual(role.description, "Support de proximité")
        self.assertEqual(role.permissions, ["gerer_suivi"])

        services.supprimer_role(role)
        self.assertFalse(RoleMetier.objects.filter(pk=role.pk).exists())

    def test_roles_systeme_ne_peuvent_etre_modifies_ni_supprimes(self):
        for code in ("ADMIN_IT", "OPERATEUR_IT", "EMPLOYE"):
            role = RoleMetier.objects.get(code=code)
            with self.assertRaises(BusinessLogicError) as ctx:
                services.modifier_role(role, libelle="Modifié")
            self.assertEqual(ctx.exception.code, "role_systeme_protege")

            with self.assertRaises(BusinessLogicError) as ctx:
                services.supprimer_role(role)
            self.assertEqual(ctx.exception.code, "role_systeme_protege")

    def test_suppression_role_utilise_est_refusee(self):
        role = services.creer_role(libelle="Support", permissions=["gerer_suivi"])
        self._create_employe(role=role.code)

        with self.assertRaises(BusinessLogicError) as ctx:
            services.supprimer_role(role)
        self.assertEqual(ctx.exception.code, "role_utilise")

    def test_employe_avec_role_personnalise_resout_ses_permissions(self):
        role = services.creer_role(
            libelle="Assistant catalogue",
            permissions=["gerer_catalogue"],
        )
        employe = self._create_employe(
            email="assistant@example.com",
            role=role.code,
            departement=self.it,
        )

        self.assertIn("gerer_catalogue", user_permissions(employe))
        self.assertTrue(user_has_permission(employe, "gerer_catalogue"))
        self.assertFalse(user_has_permission(employe, "gerer_roles"))

        # Le privilège catalogue est limité au service informatique.
        employe_rh = self._create_employe(
            email="assistant.rh@example.com",
            role=role.code,
            departement=self.rh,
        )
        self.assertIn("gerer_catalogue", user_permissions(employe_rh))
        self.assertFalse(user_has_permission(employe_rh, "gerer_catalogue"))

    def test_role_inconnu_est_refuse_a_la_creation_employe(self):
        with self.assertRaises(BusinessLogicError) as ctx:
            self._create_employe(role="ROLE_INEXISTANT")
        self.assertEqual(ctx.exception.code, "role_inconnu")

    def test_role_it_hors_service_it_refuse(self):
        with self.assertRaises(BusinessLogicError) as ctx:
            self._create_employe(
                role=Role.OPERATEUR_IT,
                departement=self.rh,
            )
        self.assertEqual(ctx.exception.code, "role_it_hors_service_it")

    def test_compte_inactif_ne_possede_aucune_permission(self):
        admin = self._create_employe(
            email="admin@example.com",
            role=Role.ADMIN_IT,
            departement=self.it,
        )
        admin.est_actif = False
        admin.save(update_fields=["est_actif"])

        self.assertEqual(user_permissions(admin), ())
        self.assertFalse(user_has_permission(admin, "gerer_roles"))


class RoleMetierAPITests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.it = services.creer_departement(
            nom_departement="Informatique",
            code_departement="IT",
            est_service_it=True,
        )
        self.rh = services.creer_departement(
            nom_departement="Ressources Humaines",
            code_departement="RH",
        )
        self.admin = services.creer_employe(
            email="admin@example.com",
            password=STRONG_PASSWORD,
            nom="Admin",
            prenom="IT",
            role=Role.ADMIN_IT,
            departement=self.it,
        )
        self.operateur = services.creer_employe(
            email="operateur@example.com",
            password=STRONG_PASSWORD,
            nom="Operateur",
            prenom="IT",
            role=Role.OPERATEUR_IT,
            departement=self.it,
        )
        self.employe = services.creer_employe(
            email="employe@example.com",
            password=STRONG_PASSWORD,
            nom="Employe",
            prenom="RH",
            role=Role.EMPLOYE,
            departement=self.rh,
        )

    def _login(self, email="admin@example.com"):
        response = self.client.post(
            "/api/v1/auth/login/",
            {"email": email, "password": STRONG_PASSWORD},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        return response

    def test_profil_expose_libelle_et_permissions(self):
        response = self._login("operateur@example.com")

        self.assertEqual(response.data["role"], "OPERATEUR_IT")
        self.assertEqual(response.data["role_libelle"], "Opérateur IT")
        self.assertIn("gerer_catalogue", response.data["permissions"])
        self.assertIn("corriger_equipement_snmp", response.data["permissions"])
        self.assertNotIn("gerer_roles", response.data["permissions"])

    def test_admin_liste_roles_et_catalogue_permissions(self):
        self._login()

        roles = self.client.get("/api/v1/organization/roles/")
        self.assertEqual(roles.status_code, 200)
        codes = {item["code"] for item in roles.data["results"]}
        self.assertTrue({"ADMIN_IT", "OPERATEUR_IT", "EMPLOYE"} <= codes)

        catalogue = self.client.get("/api/v1/organization/permissions/")
        self.assertEqual(catalogue.status_code, 200)
        permission_codes = {item["code"] for item in catalogue.data["permissions"]}
        self.assertEqual(
            permission_codes,
            {
                "gerer_roles",
                "gerer_organisation",
                "gerer_employes",
                "gerer_catalogue",
                "gerer_stock",
                "gerer_suivi",
                "corriger_equipement_snmp",
            },
        )
        self.assertIn("OPERATEUR_IT", catalogue.data["roles_systeme"])

    def test_admin_cree_modifie_et_supprime_un_role_personnalise(self):
        self._login()

        created = self.client.post(
            "/api/v1/organization/roles/",
            {
                "libelle": "Gestionnaire parc",
                "description": "Gère le parc.",
                "permissions": ["gerer_catalogue", "gerer_stock"],
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data["code"], "GESTIONNAIRE_PARC")
        self.assertFalse(created.data["est_systeme"])
        role_id = created.data["id"]

        updated = self.client.patch(
            f"/api/v1/organization/roles/{role_id}/",
            {"libelle": "Gestionnaire parc IT", "permissions": ["gerer_suivi"]},
            format="json",
        )
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(updated.data["libelle"], "Gestionnaire parc IT")
        self.assertEqual(updated.data["permissions"], ["gerer_suivi"])

        deleted = self.client.delete(f"/api/v1/organization/roles/{role_id}/")
        self.assertEqual(deleted.status_code, 204)
        self.assertFalse(RoleMetier.objects.filter(pk=role_id).exists())

    def test_admin_ne_peut_pas_modifier_ni_supprimer_un_role_systeme(self):
        self._login()
        role = RoleMetier.objects.get(code=Role.OPERATEUR_IT)

        response = self.client.patch(
            f"/api/v1/organization/roles/{role.pk}/",
            {"libelle": "Autre"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "role_systeme_protege")

        response = self.client.delete(f"/api/v1/organization/roles/{role.pk}/")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "role_systeme_protege")

    def test_operateur_et_employe_ne_gèrent_pas_les_roles(self):
        for email in ("operateur@example.com", "employe@example.com"):
            self.client.cookies.clear()
            self._login(email)
            response = self.client.post(
                "/api/v1/organization/roles/",
                {"libelle": "Interdit", "permissions": []},
                format="json",
            )
            self.assertEqual(response.status_code, 403, email)

    def test_admin_ajuste_les_privileges_de_l_operateur(self):
        role = RoleMetier.objects.get(code=Role.OPERATEUR_IT)
        url = f"/api/v1/organization/roles/{role.pk}/"
        self.client.force_authenticate(self.admin)
        response = self.client.put(
            url,
            {
                "libelle": role.libelle,
                "description": role.description,
                "permissions": ["gerer_catalogue"],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)

        # Effet immédiat : le stock est refusé, le catalogue reste permis.
        self.client.force_authenticate(self.operateur)
        me = self.client.get("/api/v1/auth/me/")
        self.assertEqual(me.data["permissions"], ["gerer_catalogue"])
        dotation = self.client.post("/api/v1/inventory/dotations/", {}, format="json")
        self.assertEqual(dotation.status_code, 403)
        type_inv = self.client.post(
            "/api/v1/catalog/types-investissement/", {}, format="json"
        )
        self.assertEqual(type_inv.status_code, 400)

        # Et réversible.
        self.client.force_authenticate(self.admin)
        self.client.patch(url, {"permissions": ["gerer_stock"]}, format="json")
        self.client.force_authenticate(self.operateur)
        dotation = self.client.post("/api/v1/inventory/dotations/", {}, format="json")
        self.assertEqual(dotation.status_code, 400)

    def test_privileges_admin_et_employe_restent_figes(self):
        self.client.force_authenticate(self.admin)
        for code in (Role.ADMIN_IT, Role.EMPLOYE):
            role = RoleMetier.objects.get(code=code)
            response = self.client.patch(
                f"/api/v1/organization/roles/{role.pk}/",
                {"permissions": ["gerer_stock"]},
                format="json",
            )
            self.assertEqual(response.data["code"], "role_systeme_protege")

    def test_seul_admin_it_gere_les_roles(self):
        cible = services.creer_role(libelle="Cible", permissions=["gerer_suivi"])
        # Contourne le service : même un rôle qui détiendrait gerer_roles est refusé.
        role = RoleMetier.objects.create(
            code="FAUX_ADMIN", libelle="Faux admin", permissions=["gerer_roles"]
        )
        compte = services.creer_employe(
            email="faux.admin@example.com",
            password=STRONG_PASSWORD,
            nom="Faux",
            prenom="Admin",
            role=role.code,
            departement=self.it,
        )
        url = f"/api/v1/organization/roles/{cible.pk}/"
        for acteur in (compte, self.operateur, self.employe):
            self.client.force_authenticate(acteur)
            with self.subTest(role=acteur.role):
                for methode in ("patch", "put", "delete"):
                    response = getattr(self.client, methode)(
                        url, {"libelle": "X", "permissions": []}, format="json"
                    )
                    self.assertEqual(response.status_code, 403, methode)
        cible.refresh_from_db()
        self.assertEqual(cible.permissions, ["gerer_suivi"])

    def test_gerer_roles_ne_peut_pas_etre_attribue(self):
        self._login()
        response = self.client.post(
            "/api/v1/organization/roles/",
            {"libelle": "Bis", "permissions": ["gerer_roles"]},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "permission_non_attribuable")

    def test_role_personnalise_avec_gerer_employes_peut_gerer_les_comptes(self):
        role = services.creer_role(
            libelle="Gestionnaire RH",
            permissions=["gerer_employes"],
        )
        gestionnaire = services.creer_employe(
            email="rh.manager@example.com",
            password=STRONG_PASSWORD,
            nom="Manager",
            prenom="RH",
            role=role.code,
            departement=self.it,
        )
        self.assertEqual(gestionnaire.role, role.code)
        self._login("rh.manager@example.com")

        response = self.client.post(
            "/api/v1/organization/employes/",
            {
                "nom": "Nouveau",
                "prenom": "Compte",
                "email": "nouveau@example.com",
                "role": Role.EMPLOYE,
                "departement": self.rh.pk,
                "password": STRONG_PASSWORD,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)

    def test_role_personnalise_sans_gerer_employes_est_refuse(self):
        role = services.creer_role(
            libelle="Lecture seule",
            permissions=["gerer_catalogue"],
        )
        lecteur = services.creer_employe(
            email="lecteur@example.com",
            password=STRONG_PASSWORD,
            nom="Lecteur",
            prenom="IT",
            role=role.code,
            departement=self.it,
        )
        self.assertEqual(lecteur.role, role.code)
        self._login("lecteur@example.com")

        response = self.client.get("/api/v1/organization/employes/")
        self.assertEqual(response.status_code, 403)

    def test_creation_employe_avec_role_personnalise_et_role_inconnu(self):
        role = services.creer_role(libelle="Technicien", permissions=["gerer_suivi"])
        self._login()

        ok = self.client.post(
            "/api/v1/organization/employes/",
            {
                "nom": "Tech",
                "prenom": "IT",
                "email": "tech@example.com",
                "role": role.code,
                "departement": self.it.pk,
                "password": STRONG_PASSWORD,
            },
            format="json",
        )
        self.assertEqual(ok.status_code, 201, ok.data)
        self.assertEqual(ok.data["role"], role.code)
        self.assertEqual(ok.data["role_libelle"], "Technicien")
        self.assertEqual(ok.data["permissions"], ["gerer_suivi"])

        ko = self.client.post(
            "/api/v1/organization/employes/",
            {
                "nom": "Bad",
                "prenom": "Role",
                "email": "bad@example.com",
                "role": "INCONNU",
                "departement": self.rh.pk,
                "password": STRONG_PASSWORD,
            },
            format="json",
        )
        self.assertEqual(ko.status_code, 400)
        self.assertEqual(ko.data["code"], "role_inconnu")

    def test_mouvements_de_stock_exigent_gerer_stock(self):
        """Le retrait d'un consommable accepte aussi le privilège de suivi."""
        mouvements = [
            f"/api/v1/inventory/{nom}/"
            for nom in ("approvisionnements", "affectations", "dotations")
        ]
        # 400 (corps vide) et 404 (installation absente) : permission accordée.
        for permission, statut_mouvement, statut_retrait in (
            ("gerer_suivi", 403, 404),
            ("gerer_stock", 400, 404),
            ("gerer_catalogue", 403, 403),
        ):
            role = services.creer_role(libelle=permission, permissions=[permission])
            compte = services.creer_employe(
                email=f"{permission}@example.com",
                password=STRONG_PASSWORD,
                nom="Compte",
                prenom="IT",
                role=role.code,
                departement=self.it,
            )
            self.client.force_authenticate(compte)
            with self.subTest(permission=permission):
                for url in mouvements:
                    response = self.client.post(url, {}, format="json")
                    self.assertEqual(response.status_code, statut_mouvement, url)
                response = self.client.post(
                    "/api/v1/tracking/installations/999999/retirer/", {}, format="json"
                )
                self.assertEqual(response.status_code, statut_retrait)

    def test_liste_roles_accessible_aux_utilisateurs_authentifies(self):
        self._login("employe@example.com")
        response = self.client.get("/api/v1/organization/roles/")
        self.assertEqual(response.status_code, 200)
        self.assertGreaterEqual(response.data["count"], 3)

    def test_acces_non_authentifie_refuse(self):
        response = self.client.get("/api/v1/organization/roles/")
        self.assertEqual(response.status_code, 401)
