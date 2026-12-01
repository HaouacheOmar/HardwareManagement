"""Suivi d'exploitation : installations, relevés de compteurs et retours.

Les trois entités sont des pièces d'audit : elles ne peuvent pas être
supprimées physiquement (RG-04). Les clés étrangères utilisent ``PROTECT``
pour préserver l'historique sous SQL Server.
"""

from __future__ import annotations

from django.db import models
from django.db.models import Q

from apps.catalog.models import Consommable, Investissement, TypeConsommable
from apps.inventory.models import AuditRecordMixin
from apps.organization.models import Departement, Employe


class InstallationConsommable(AuditRecordMixin, models.Model):
    """Pose et retrait d'un consommable unitaire sur un équipement précis."""

    consommable = models.ForeignKey(
        Consommable,
        on_delete=models.PROTECT,
        related_name="installations",
        verbose_name="consommable",
    )
    investissement = models.ForeignKey(
        Investissement,
        on_delete=models.PROTECT,
        related_name="installations_consommables",
        verbose_name="équipement hôte",
    )
    date_installation = models.DateTimeField("date d'installation", auto_now_add=True)
    date_retrait = models.DateTimeField("date de retrait", null=True, blank=True)
    compteur_inv_debut = models.PositiveIntegerField("compteur de début")
    compteur_inv_fin = models.PositiveIntegerField(
        "compteur de fin", null=True, blank=True
    )

    class Meta:
        db_table = "trk_installation_consommable"
        verbose_name = "installation de consommable"
        verbose_name_plural = "installations de consommables"
        ordering = ("-date_installation",)
        indexes = [
            models.Index(
                fields=["consommable", "investissement"],
                name="idx_inst_cons_inv",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(compteur_inv_debut__gte=0),
                name="ck_installation_compteur_debut",
            ),
            models.CheckConstraint(
                condition=Q(compteur_inv_fin__isnull=True)
                | Q(compteur_inv_fin__gte=models.F("compteur_inv_debut")),
                name="ck_installation_compteurs",
            ),
        ]

    @property
    def est_active(self) -> bool:
        return self.date_retrait is None

    def __str__(self) -> str:
        return f"INST-{self.pk} | {self.consommable} → {self.investissement}"


class ReleveCompteur(AuditRecordMixin, models.Model):
    """Relevé périodique du compteur d'activité d'un équipement."""

    investissement = models.ForeignKey(
        Investissement,
        on_delete=models.PROTECT,
        related_name="releves_compteur",
        verbose_name="équipement mesuré",
    )
    date_debut_periode = models.DateField("début de période")
    date_fin_periode = models.DateField("fin de période")
    compteur_debut = models.PositiveIntegerField("compteur de début")
    compteur_fin = models.PositiveIntegerField("compteur de fin")

    class Meta:
        db_table = "trk_releve_compteur"
        verbose_name = "relevé de compteur"
        verbose_name_plural = "relevés de compteurs"
        ordering = ("-date_fin_periode", "-id")
        indexes = [
            models.Index(
                fields=["investissement", "-date_fin_periode"],
                name="idx_releve_inv_date",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(date_fin_periode__gte=models.F("date_debut_periode")),
                name="ck_releve_dates",
            ),
            models.CheckConstraint(
                condition=Q(compteur_debut__gte=0)
                & Q(compteur_fin__gte=models.F("compteur_debut")),
                name="ck_releve_compteurs",
            ),
        ]

    @property
    def consommation(self) -> int:
        return self.compteur_fin - self.compteur_debut

    def __str__(self) -> str:
        return (
            f"REL-{self.pk} | {self.investissement.code_inventaire} "
            f"({self.date_debut_periode} → {self.date_fin_periode})"
        )


class RetourConsommable(AuditRecordMixin, models.Model):
    """Restitution d'un consommable par un département et audit technique IT."""

    class VerdictDiagnostic(models.TextChoices):
        DEFAUT_CONSOMMABLE = "DEFAUT_CONSOMMABLE", "Défaut du consommable"
        ANOMALIE_DEPT = "ANOMALIE_DEPT", "Anomalie du département"
        USURE_NORMALE = "USURE_NORMALE", "Usure normale"
        ERREUR_DOTATION = "ERREUR_DOTATION", "Erreur de dotation"

    type_consommable = models.ForeignKey(
        TypeConsommable,
        on_delete=models.PROTECT,
        related_name="retours",
        verbose_name="type de consommable",
    )
    consommable = models.ForeignKey(
        Consommable,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="retours",
        verbose_name="pièce physique retournée",
    )
    departement_retour = models.ForeignKey(
        Departement,
        on_delete=models.PROTECT,
        related_name="retours_consommables",
        verbose_name="département retourneur",
    )
    employe_it = models.ForeignKey(
        Employe,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="retours_traites",
        verbose_name="gestionnaire IT",
    )
    date_retour = models.DateTimeField("date de retour", auto_now_add=True)
    quantite_retournee = models.PositiveIntegerField("quantité retournée")
    motif_retour = models.CharField("motif du retour", max_length=500)
    usage_declare_dept = models.PositiveIntegerField(
        "usage déclaré par le département", null=True, blank=True
    )
    usage_verifie_inv = models.PositiveIntegerField(
        "usage vérifié par l'IT", null=True, blank=True
    )
    verdict_diagnostic = models.CharField(
        "verdict du diagnostic",
        max_length=30,
        choices=VerdictDiagnostic.choices,
        null=True,
        blank=True,
    )
    commentaire_it = models.TextField("commentaire IT", null=True, blank=True)

    class Meta:
        db_table = "trk_retour_consommable"
        verbose_name = "retour de consommable"
        verbose_name_plural = "retours de consommables"
        ordering = ("-date_retour", "-id")
        indexes = [
            models.Index(
                fields=["verdict_diagnostic", "-date_retour"],
                name="idx_retour_verdict_date",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantite_retournee__gt=0),
                name="ck_retour_quantite_positive",
            ),
            models.UniqueConstraint(
                fields=["consommable"],
                condition=Q(consommable__isnull=False),
                name="uq_retour_consommable_not_null",
            ),
        ]

    @property
    def est_traite(self) -> bool:
        return self.verdict_diagnostic is not None

    def __str__(self) -> str:
        return (
            f"RET-{self.pk} | {self.type_consommable.designation} "
            f"({self.departement_retour})"
        )
