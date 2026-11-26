from django.db import models
from django.db.models import Q

from apps.organization.models import Departement, Employe
from apps.catalog.models import (
    Consommable,
    Investissement,
    TypeConsommable,
    TypeInvestissement,
)


class Approvisionnement(models.Model):
    """Mouvement d'entrée en stock (stockage initial ou restockage)."""

    class TypeMouvement(models.TextChoices):
        STOCKAGE_INITIAL = "STOCKAGE_INITIAL", "Stockage initial"
        RESTOCKAGE = "RESTOCKAGE", "Restockage"

    employe_operateur = models.ForeignKey(
        Employe,
        on_delete=models.PROTECT,
        related_name="approvisionnements_enregistres",
        verbose_name="Opérateur IT",
    )
    type_investissement = models.ForeignKey(
        TypeInvestissement,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="approvisionnements",
        verbose_name="Type d'investissement",
    )
    type_consommable = models.ForeignKey(
        TypeConsommable,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="approvisionnements",
        verbose_name="Type de consommable",
    )
    type_mouvement = models.CharField(
        max_length=30,
        choices=TypeMouvement.choices,
        verbose_name="Type de mouvement",
    )
    date_mouvement = models.DateTimeField(
        auto_now_add=True, verbose_name="Date du mouvement"
    )
    quantite_ajoutee = models.IntegerField(verbose_name="Quantité ajoutée")
    observation = models.CharField(
        max_length=500, blank=True, null=True, verbose_name="Observation"
    )

    class Meta:
        db_table = "inv_approvisionnement"
        verbose_name = "Approvisionnement"
        verbose_name_plural = "Approvisionnements"
        indexes = [
            models.Index(
                fields=["type_mouvement", "-date_mouvement"],
                name="idx_appro_type_date",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantite_ajoutee__gt=0),
                name="CK_appro_qte",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        type_investissement__isnull=False,
                        type_consommable__isnull=True,
                    )
                    | Q(
                        type_investissement__isnull=True,
                        type_consommable__isnull=False,
                    )
                ),
                name="CK_appro_cible_unique",
            ),
        ]

    def __str__(self):
        cible = self.type_investissement or self.type_consommable
        return f"{self.type_mouvement} – {cible} (+{self.quantite_ajoutee})"


class Affectation(models.Model):
    """Bon de transfert d'équipements immobilisés du service IT vers un département."""

    dept_source = models.ForeignKey(
        Departement,
        on_delete=models.PROTECT,
        related_name="affectations_emises",
        verbose_name="Département émetteur",
    )
    dept_destinataire = models.ForeignKey(
        Departement,
        on_delete=models.PROTECT,
        related_name="affectations_recues",
        verbose_name="Département destinataire",
    )
    employe_operateur = models.ForeignKey(
        Employe,
        on_delete=models.PROTECT,
        related_name="affectations_operees",
        verbose_name="Opérateur IT",
    )
    employe_transmetteur = models.ForeignKey(
        Employe,
        on_delete=models.PROTECT,
        related_name="affectations_transmises",
        verbose_name="Transmetteur",
    )
    date_affectation = models.DateTimeField(
        auto_now_add=True, verbose_name="Date d'affectation"
    )
    observation = models.CharField(
        max_length=500, blank=True, null=True, verbose_name="Observation"
    )

    investissements = models.ManyToManyField(
        Investissement,
        through="LigneAffectation",
        related_name="affectations",
        verbose_name="Investissements affectés",
    )

    class Meta:
        db_table = "inv_affectation"
        verbose_name = "Affectation"
        verbose_name_plural = "Affectations"
        indexes = [
            models.Index(
                fields=["-date_affectation"], name="idx_aff_date"
            ),
        ]

    def __str__(self):
        return (
            f"AFF-{self.pk} | {self.dept_source} → {self.dept_destinataire}"
        )


class LigneAffectation(models.Model):
    """Ligne de détail associant un investissement à un bon d'affectation."""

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
        verbose_name = "Ligne d'affectation"
        verbose_name_plural = "Lignes d'affectation"
        constraints = [
            models.UniqueConstraint(
                fields=["affectation", "investissement"],
                name="UQ_inv_ligne_affectation",
            ),
        ]

    def __str__(self):
        return f"AFF-{self.affectation_id} → {self.investissement}"



class Dotation(models.Model):
    """Bon de distribution de consommables du service IT vers un département."""

    dept_source = models.ForeignKey(
        Departement,
        on_delete=models.PROTECT,
        related_name="dotations_emises",
        verbose_name="Département émetteur",
    )
    dept_destinataire = models.ForeignKey(
        Departement,
        on_delete=models.PROTECT,
        related_name="dotations_recues",
        verbose_name="Département destinataire",
    )
    employe_operateur = models.ForeignKey(
        Employe,
        on_delete=models.PROTECT,
        related_name="dotations_operees",
        verbose_name="Opérateur IT",
    )
    employe_transmetteur = models.ForeignKey(
        Employe,
        on_delete=models.PROTECT,
        related_name="dotations_transmises",
        verbose_name="Transmetteur",
    )
    date_dotation = models.DateTimeField(
        auto_now_add=True, verbose_name="Date de dotation"
    )
    observation = models.CharField(
        max_length=500, blank=True, null=True, verbose_name="Observation"
    )

    consommables_attribues = models.ManyToManyField(
        Consommable,
        through="AttributionConsommable",
        related_name="dotations",
        blank=True,
        verbose_name="Consommables attribués",
    )

    class Meta:
        db_table = "inv_dotation"
        verbose_name = "Dotation"
        verbose_name_plural = "Dotations"
        indexes = [
            models.Index(
                fields=["-date_dotation"], name="idx_dot_date"
            ),
        ]

    def __str__(self):
        return (
            f"DOT-{self.pk} | {self.dept_source} → {self.dept_destinataire}"
        )


class LigneDotation(models.Model):
    """Ligne de détail indiquant le type et la quantité de consommables distribués."""

    dotation = models.ForeignKey(
        Dotation,
        on_delete=models.CASCADE,
        related_name="lignes",
    )
    type_consommable = models.ForeignKey(
        TypeConsommable,
        on_delete=models.PROTECT,
        related_name="lignes_dotation",
        verbose_name="Type de consommable",
    )
    quantite_dotee = models.IntegerField(verbose_name="Quantité dotée")

    class Meta:
        db_table = "inv_ligne_dotation"
        verbose_name = "Ligne de dotation"
        verbose_name_plural = "Lignes de dotation"
        constraints = [
            models.UniqueConstraint(
                fields=["dotation", "type_consommable"],
                name="UQ_inv_ligne_dotation",
            ),
            models.CheckConstraint(
                condition=Q(quantite_dotee__gt=0),
                name="CK_ligne_dot_qte",
            ),
        ]

    def __str__(self):
        return (
            f"DOT-{self.dotation_id} | "
            f"{self.type_consommable} × {self.quantite_dotee}"
        )


class AttributionConsommable(models.Model):
    """Liaison unitaire entre une dotation et chaque pièce traçable attribuée."""

    dotation = models.ForeignKey(
        Dotation,
        on_delete=models.CASCADE,
        related_name="attributions",
    )
    consommable = models.OneToOneField(
        Consommable,
        on_delete=models.PROTECT,
        related_name="attribution",
        verbose_name="Consommable attribué",
    )

    class Meta:
        db_table = "inv_attribution_consommable"
        verbose_name = "Attribution de consommable"
        verbose_name_plural = "Attributions de consommables"

    def __str__(self):
        return f"DOT-{self.dotation_id} → {self.consommable}"