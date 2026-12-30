"""Départements, comptes employés et rôles fonctionnels (RBAC)."""

from __future__ import annotations

from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.db import models

from apps.core.fields import JSONTextField
from apps.core.models import TimeStampedModel

from .managers import EmployeManager


class Role(models.TextChoices):
    ADMIN_IT = "ADMIN_IT", "Administrateur IT"
    OPERATEUR_IT = "OPERATEUR_IT", "Opérateur IT"
    EMPLOYE = "EMPLOYE", "Employé"


class RoleMetier(TimeStampedModel):
    """Rôle attribué aux employés, avec ses privilèges.

    ``code`` est la valeur enregistrée dans ``Employe.role``. Un rôle système ne
    se supprime pas ; parmi eux, seuls les privilèges d'``OPERATEUR_IT`` sont
    modifiables (par un ADMIN_IT).
    """

    code = models.CharField("code", max_length=50, unique=True)
    libelle = models.CharField("libellé", max_length=100)
    description = models.CharField("description", max_length=255, blank=True)
    est_systeme = models.BooleanField("rôle système", default=False)
    permissions = JSONTextField("permissions", default=list, blank=True)

    class Meta:
        db_table = "org_role"
        verbose_name = "rôle"
        verbose_name_plural = "rôles"
        ordering = ("est_systeme", "libelle")

    def __str__(self) -> str:
        return f"{self.code} - {self.libelle}"


class Departement(TimeStampedModel):
    """Service de l'entreprise ; un seul porte `est_service_it = True`."""

    nom_departement = models.CharField("nom", max_length=100, unique=True)
    code_departement = models.CharField("code", max_length=20, unique=True)
    est_service_it = models.BooleanField("service informatique", default=False)

    class Meta:
        db_table = "org_departement"
        verbose_name = "département"
        verbose_name_plural = "départements"
        ordering = ("nom_departement",)
        constraints = [
            models.UniqueConstraint(
                fields=["est_service_it"],
                condition=models.Q(est_service_it=True),
                name="uq_departement_un_seul_service_it",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.code_departement} — {self.nom_departement}"


class Employe(AbstractBaseUser, PermissionsMixin):
    """Compte utilisateur identifié par son email professionnel."""

    departement = models.ForeignKey(
        Departement,
        on_delete=models.PROTECT,
        related_name="employes",
        verbose_name="département",
    )
    nom = models.CharField("nom", max_length=100)
    prenom = models.CharField("prénom", max_length=100)
    email = models.EmailField("email", max_length=254, unique=True)
    telephone = models.CharField("téléphone", max_length=30, null=True, blank=True)
    role = models.CharField(
        "rôle",
        max_length=50,
        default=Role.EMPLOYE,
    )
    est_actif = models.BooleanField("actif", default=True, db_index=True)
    is_staff = models.BooleanField("accès admin Django", default=False)
    date_creation = models.DateTimeField("date de création", auto_now_add=True)

    objects = EmployeManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["nom", "prenom"]

    class Meta:
        db_table = "org_employe"
        verbose_name = "employé"
        verbose_name_plural = "employés"
        ordering = ("nom", "prenom")
        indexes = [
            models.Index(
                fields=["departement", "est_actif"],
                name="idx_employe_dept_actif",
            ),
        ]
        constraints = []

    @property
    def is_active(self) -> bool:
        """Alias Django / simplejwt du champ métier `est_actif`."""
        return self.est_actif

    @property
    def est_du_service_it(self) -> bool:
        """Vrai si l'employé est rattaché au service informatique."""
        departement = getattr(self, "departement", None)
        return bool(departement and departement.est_service_it)

    @property
    def nom_complet(self) -> str:
        return f"{self.prenom} {self.nom}".strip()

    def __str__(self) -> str:
        return f"{self.nom_complet} <{self.email}>"
