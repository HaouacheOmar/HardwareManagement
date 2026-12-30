"""Mouvements de stock : approvisionnements, affectations et dotations.

Les en-têtes de mouvement sont des pièces d'audit : ils ne peuvent jamais être
supprimés (RG-04). Toutes les clés étrangères d'audit utilisent ``PROTECT``,
seules les lignes de détail sont supprimées en cascade avec leur en-tête.
"""

from __future__ import annotations

from django.db import models
from django.db.models import Q

from apps.catalog.models import (
    Consommable,
    Investissement,
    TypeConsommable,
    TypeInvestissement,
)
from apps.core.exceptions import BusinessLogicError
from apps.organization.models import Departement, Employe


class AuditRecordMixin(models.Model):
    """Interdit la suppression physique d'un mouvement historique (RG-04)."""

    class Meta:
        abstract = True

    def delete(self, *args, **kwargs):  # noqa: D401 - signature imposée par Django
        raise BusinessLogicError(
            "Un mouvement d'audit ne peut pas être supprimé physiquement.",
            code="suppression_audit_interdite",
        )


class Approvisionnement(AuditRecordMixin, models.Model):
    """Entrée de stock : stockage initial ou restockage."""

    class TypeMouvement(models.TextChoices):
        STOCKAGE_INITIAL = "STOCKAGE_INITIAL", "Stockage initial"
        RESTOCKAGE = "RESTOCKAGE", "Restockage"

    employe_operateur = models.ForeignKey(
        Employe,
        on_delete=models.PROTECT,
        related_name="approvisionnements_enregistres",
        verbose_name="opérateur IT",
    )
    type_investissement = models.ForeignKey(
        TypeInvestissement,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="approvisionnements",
        verbose_name="type d'investissement",
    )
    type_consommable = models.ForeignKey(
        TypeConsommable,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="approvisionnements",
        verbose_name="type de consommable",
    )
    type_mouvement = models.CharField(
        "type de mouvement",
        max_length=30,
        choices=TypeMouvement.choices,
    )
    date_mouvement = models.DateTimeField("date du mouvement", auto_now_add=True)
    quantite_ajoutee = models.PositiveIntegerField("quantité ajoutée")
    observation = models.CharField("observation", max_length=500, null=True, blank=True)

    class Meta:
        db_table = "inv_approvisionnement"
        verbose_name = "approvisionnement"
        verbose_name_plural = "approvisionnements"
        ordering = ("-date_mouvement",)
        indexes = [
            models.Index(
                fields=["type_mouvement", "-date_mouvement"],
                name="idx_appro_type_date",
            ),
            models.Index(
                fields=["-date_mouvement", "-id"],
                name="idx_appro_date_id",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantite_ajoutee__gt=0),
                name="ck_appro_quantite_positive",
            ),
            models.CheckConstraint(
                condition=(
                    Q(type_investissement__isnull=False, type_consommable__isnull=True)
                    | Q(type_investissement__isnull=True, type_consommable__isnull=False)
                ),
                name="ck_appro_cible_unique",
            ),
        ]

    def __str__(self) -> str:
        cible = self.type_investissement or self.type_consommable
        return f"{self.get_type_mouvement_display()} — {cible} (+{self.quantite_ajoutee})"


class Affectation(AuditRecordMixin, models.Model):
    """Bon de transfert d'équipements du service IT vers un département."""

    dept_source = models.ForeignKey(
        Departement,
        on_delete=models.PROTECT,
        related_name="affectations_emises",
        verbose_name="département émetteur",
    )
    dept_destinataire = models.ForeignKey(
        Departement,
        on_delete=models.PROTECT,
        related_name="affectations_recues",
        verbose_name="département destinataire",
    )
    employe_operateur = models.ForeignKey(
        Employe,
        on_delete=models.PROTECT,
        related_name="affectations_operees",
        verbose_name="opérateur IT",
    )
    employe_transmetteur = models.CharField(
        "employé transmetteur", max_length=255, default=""
    )
    date_affectation = models.DateTimeField("date d'affectation", auto_now_add=True)
    observation = models.CharField("observation", max_length=500, null=True, blank=True)

    investissements = models.ManyToManyField(
        Investissement,
        through="LigneAffectation",
        related_name="affectations",
        verbose_name="investissements affectés",
    )

    class Meta:
        db_table = "inv_affectation"
        verbose_name = "affectation"
        verbose_name_plural = "affectations"
        ordering = ("-date_affectation",)
        indexes = [
            models.Index(fields=["-date_affectation"], name="idx_aff_date"),
            models.Index(
                fields=["dept_destinataire", "-date_affectation", "-id"],
                name="idx_aff_dept_date",
            ),
        ]

    def __str__(self) -> str:
        return f"AFF-{self.pk} | {self.dept_source} → {self.dept_destinataire}"


class LigneAffectation(models.Model):
    """Appareil physique précis transféré dans un bon d'affectation."""

    affectation = models.ForeignKey(
        Affectation,
        on_delete=models.CASCADE,
        related_name="lignes",
    )
    investissement = models.ForeignKey(
        Investissement,
        on_delete=models.PROTECT,
        related_name="lignes_affectation",
    )

    class Meta:
        db_table = "inv_ligne_affectation"
        verbose_name = "ligne d'affectation"
        verbose_name_plural = "lignes d'affectation"
        constraints = [
            models.UniqueConstraint(
                fields=["affectation", "investissement"],
                name="uq_inv_ligne_affectation",
            ),
        ]

    def __str__(self) -> str:
        return f"AFF-{self.affectation_id} → {self.investissement}"


class Dotation(AuditRecordMixin, models.Model):
    """Bon de distribution de consommables du service IT vers un département."""

    dept_source = models.ForeignKey(
        Departement,
        on_delete=models.PROTECT,
        related_name="dotations_emises",
        verbose_name="département émetteur",
    )
    dept_destinataire = models.ForeignKey(
        Departement,
        on_delete=models.PROTECT,
        related_name="dotations_recues",
        verbose_name="département destinataire",
    )
    employe_operateur = models.ForeignKey(
        Employe,
        on_delete=models.PROTECT,
        related_name="dotations_operees",
        verbose_name="opérateur IT",
    )
    employe_transmetteur = models.CharField(
        "employé transmetteur", max_length=255, default=""
    )
    date_dotation = models.DateTimeField("date de dotation", auto_now_add=True)
    observation = models.CharField("observation", max_length=500, null=True, blank=True)

    consommables_attribues = models.ManyToManyField(
        Consommable,
        through="AttributionConsommable",
        related_name="dotations",
        blank=True,
        verbose_name="consommables attribués",
    )

    class Meta:
        db_table = "inv_dotation"
        verbose_name = "dotation"
        verbose_name_plural = "dotations"
        ordering = ("-date_dotation",)
        indexes = [
            models.Index(fields=["-date_dotation"], name="idx_dot_date"),
            models.Index(
                fields=["dept_destinataire", "-date_dotation", "-id"],
                name="idx_dot_dept_date",
            ),
        ]

    def __str__(self) -> str:
        return f"DOT-{self.pk} | {self.dept_source} → {self.dept_destinataire}"


class LigneDotation(models.Model):
    """Quantité d'un type de consommable distribuée dans une dotation."""

    dotation = models.ForeignKey(
        Dotation,
        on_delete=models.CASCADE,
        related_name="lignes",
    )
    type_consommable = models.ForeignKey(
        TypeConsommable,
        on_delete=models.PROTECT,
        related_name="lignes_dotation",
        verbose_name="type de consommable",
    )
    quantite_dotee = models.PositiveIntegerField("quantité dotée")

    class Meta:
        db_table = "inv_ligne_dotation"
        verbose_name = "ligne de dotation"
        verbose_name_plural = "lignes de dotation"
        constraints = [
            models.UniqueConstraint(
                fields=["dotation", "type_consommable"],
                name="uq_inv_ligne_dotation",
            ),
            models.CheckConstraint(
                condition=Q(quantite_dotee__gt=0),
                name="ck_ligne_dotation_quantite_positive",
            ),
        ]

    def __str__(self) -> str:
        return f"DOT-{self.dotation_id} | {self.type_consommable} × {self.quantite_dotee}"


class AttributionConsommable(models.Model):
    """Pièce physique traçable remise lors d'une dotation.

    Une pièce remise en stock peut être dotée de nouveau : ses anciennes
    attributions restent comme historique et une seule est active, celle du
    département qui détient (ou a utilisé) la pièce.
    """

    dotation = models.ForeignKey(
        Dotation,
        on_delete=models.CASCADE,
        related_name="attributions",
    )
    consommable = models.ForeignKey(
        Consommable,
        on_delete=models.PROTECT,
        related_name="attributions",
        verbose_name="consommable attribué",
    )
    est_active = models.BooleanField("attribution en cours", default=True)

    class Meta:
        db_table = "inv_attribution_consommable"
        verbose_name = "attribution de consommable"
        verbose_name_plural = "attributions de consommables"
        constraints = [
            models.UniqueConstraint(
                fields=["consommable"],
                condition=Q(est_active=True),
                name="uq_attribution_active_consommable",
            ),
        ]

    def __str__(self) -> str:
        return f"DOT-{self.dotation_id} → {self.consommable}"
