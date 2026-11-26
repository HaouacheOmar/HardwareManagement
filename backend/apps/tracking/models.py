from django.db import models
from django.db.models import F, Q

from apps.organization.models import Departement, Employe
from apps.catalog.models import Consommable, Investissement, TypeConsommable



class InstallationConsommable(models.Model):
    """Pose (et retrait) d'un consommable unitaire sur un équipement précis."""

    consommable = models.ForeignKey(
        Consommable,
        on_delete=models.PROTECT,
        related_name="installations",
        verbose_name="Consommable installé",
    )
    investissement = models.ForeignKey(
        Investissement,
        on_delete=models.PROTECT,
        related_name="installations_consommables",
        verbose_name="Équipement hôte",
    )
    date_installation = models.DateTimeField(
        auto_now_add=True, verbose_name="Date d'installation"
    )
    date_retrait = models.DateTimeField(
        null=True, blank=True, verbose_name="Date de retrait"
    )
    compteur_inv_debut = models.IntegerField(
        verbose_name="Compteur machine à la pose"
    )
    compteur_inv_fin = models.IntegerField(
        null=True, blank=True, verbose_name="Compteur machine au retrait"
    )

    class Meta:
        db_table = "trk_installation_consommable"
        verbose_name = "Installation de consommable"
        verbose_name_plural = "Installations de consommables"
        indexes = [
            models.Index(
                fields=["consommable", "investissement"],
                name="idx_inst_cons_inv",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(compteur_inv_debut__gte=0)
                    & (
                        Q(compteur_inv_fin__isnull=True)
                        | Q(compteur_inv_fin__gte=F("compteur_inv_debut"))
                    )
                ),
                name="CK_inst_compteurs",
            ),
        ]

    def __str__(self):
        return (
            f"{self.consommable} sur {self.investissement} "
            f"(depuis {self.date_installation:%Y-%m-%d})"
        )



class ReleveCompteur(models.Model):
    """Relevé périodique d'activité d'un équipement doté d'un compteur."""

    investissement = models.ForeignKey(
        Investissement,
        on_delete=models.PROTECT,
        related_name="releves_compteur",
        verbose_name="Équipement mesuré",
    )
    date_debut_periode = models.DateField(
        verbose_name="Début de période"
    )
    date_fin_periode = models.DateField(
        verbose_name="Fin de période"
    )
    compteur_debut = models.IntegerField(
        verbose_name="Compteur début"
    )
    compteur_fin = models.IntegerField(
        verbose_name="Compteur fin"
    )

    class Meta:
        db_table = "trk_releve_compteur"
        verbose_name = "Relevé de compteur"
        verbose_name_plural = "Relevés de compteur"
        indexes = [
            models.Index(
                fields=["investissement", "-date_fin_periode"],
                name="idx_releve_inv_date",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(date_fin_periode__gte=F("date_debut_periode")),
                name="CK_releve_dates",
            ),
            models.CheckConstraint(
                condition=Q(compteur_debut__gte=0)
                & Q(compteur_fin__gte=F("compteur_debut")),
                name="CK_releve_compteurs",
            ),
        ]

    def __str__(self):
        return (
            f"Relevé {self.investissement} "
            f"({self.date_debut_periode} → {self.date_fin_periode})"
        )



class RetourConsommable(models.Model):
    """Dossier de restitution d'un consommable par un département et audit IT."""

    class VerdictDiagnostic(models.TextChoices):
        DEFAUT_CONSOMMABLE = "DEFAUT_CONSOMMABLE", "Défaut du consommable"
        ANOMALIE_DEPT = "ANOMALIE_DEPT", "Anomalie département"
        USURE_NORMALE = "USURE_NORMALE", "Usure normale"
        ERREUR_DOTATION = "ERREUR_DOTATION", "Erreur de dotation"

    type_consommable = models.ForeignKey(
        TypeConsommable,
        on_delete=models.PROTECT,
        related_name="retours",
        verbose_name="Type de consommable",
    )
    consommable = models.ForeignKey(
        Consommable,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="retours",
        verbose_name="Pièce physique retournée",
    )
    departement_retour = models.ForeignKey(
        Departement,
        on_delete=models.PROTECT,
        related_name="retours_consommables",
        verbose_name="Département restituant",
    )
    employe_it = models.ForeignKey(
        Employe,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="retours_controles",
        verbose_name="Contrôleur IT",
    )
    date_retour = models.DateTimeField(
        auto_now_add=True, verbose_name="Date de retour"
    )
    quantite_retournee = models.IntegerField(
        verbose_name="Quantité retournée"
    )
    motif_retour = models.CharField(
        max_length=500, verbose_name="Motif du retour"
    )
    usage_declare_dept = models.IntegerField(
        null=True, blank=True, verbose_name="Usage déclaré par le département"
    )
    usage_verifie_inv = models.IntegerField(
        null=True, blank=True, verbose_name="Usage vérifié sur l'équipement"
    )
    verdict_diagnostic = models.CharField(
        max_length=30,
        choices=VerdictDiagnostic.choices,
        null=True,
        blank=True,
        verbose_name="Verdict du diagnostic",
    )
    commentaire_it = models.TextField(
        null=True, blank=True, verbose_name="Commentaire technique IT"
    )

    class Meta:
        db_table = "trk_retour_consommable"
        verbose_name = "Retour de consommable"
        verbose_name_plural = "Retours de consommables"
        indexes = [
            models.Index(
                fields=["verdict_diagnostic", "-date_retour"],
                name="idx_retour_verdict_date",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["consommable"],
                condition=Q(consommable__isnull=False),
                name="uq_retour_consommable_not_null",
            ),
            models.CheckConstraint(
                condition=Q(quantite_retournee__gt=0),
                name="CK_retour_qte",
            ),
            models.CheckConstraint(
                condition=Q(usage_declare_dept__isnull=True)
                | Q(usage_declare_dept__gte=0),
                name="CK_retour_usage_dept",
            ),
            models.CheckConstraint(
                condition=Q(usage_verifie_inv__isnull=True)
                | Q(usage_verifie_inv__gte=0),
                name="CK_retour_usage_inv",
            ),
        ]

    def __str__(self):
        return (
            f"RET-{self.pk} | {self.type_consommable} "
            f"← {self.departement_retour}"
        )