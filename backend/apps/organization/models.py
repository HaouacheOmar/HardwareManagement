from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.db import models

from apps.core.models import TimeStampedModel
from apps.organization.managers import EmployeManager


class Departement(TimeStampedModel):
    """département de l'entreprise."""

    nom_departement = models.CharField(
        max_length=100, unique=True, verbose_name="Nom du département"
    )
    code_departement = models.CharField(
        max_length=20, unique=True, verbose_name="Code département"
    )
    est_service_it = models.BooleanField(
        default=False, verbose_name="Est le service IT"
    )

    class Meta:
        db_table = "org_departement"
        verbose_name = "Département"
        verbose_name_plural = "Départements"

    def __str__(self):
        return f"{self.code_departement} – {self.nom_departement}"



class Employe(AbstractBaseUser, PermissionsMixin):
    """compte utilisateur de la plateforme, identifié par son email."""

    class Role(models.TextChoices):
        ADMIN_IT = "ADMIN_IT", "Administrateur IT"
        GESTIONNAIRE_STOCK = "GESTIONNAIRE_STOCK", "Gestionnaire de Stock"
        EMPLOYE = "EMPLOYE", "Employé"

    departement = models.ForeignKey(
        Departement,
        on_delete=models.PROTECT,
        related_name="employes",
        verbose_name="Département",
    )
    nom = models.CharField(max_length=100, verbose_name="Nom")
    prenom = models.CharField(max_length=100, verbose_name="Prénom")
    email = models.EmailField(max_length=254, unique=True, verbose_name="Email")
    telephone = models.CharField(
        max_length=30, blank=True, null=True, verbose_name="Téléphone"
    )
    role = models.CharField(
        max_length=30, choices=Role.choices, verbose_name="Rôle"
    )
    est_actif = models.BooleanField(default=True, verbose_name="Compte actif")
    is_staff = models.BooleanField(
        default=False, verbose_name="Accès administration Django"
    )
    date_creation = models.DateTimeField(
        auto_now_add=True, verbose_name="Date de création"
    )

    objects = EmployeManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["nom", "prenom", "departement"]

    class Meta:
        db_table = "org_employe"
        verbose_name = "Employé"
        verbose_name_plural = "Employés"
        indexes = [
            models.Index(
                fields=["departement", "est_actif"],
                name="idx_employe_dept_actif",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    role__in=["ADMIN_IT", "GESTIONNAIRE_STOCK", "EMPLOYE"]
                ),
                name="CK_employe_role",
            ),
        ]

    def __str__(self):
        return f"{self.prenom} {self.nom} ({self.email})"

    @property
    def is_active(self):
        return self.est_actif

    @is_active.setter
    def is_active(self, value):
        self.est_actif = value