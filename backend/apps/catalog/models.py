from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedModel
from apps.organization.models import Departement, Employe


class TypeInvestissement(TimeStampedModel):
    """Modèle d'équipement du catalogue, par exemple « Latitude 5440 »."""

    class Categorie(models.TextChoices):
        PC = "PC", "PC"
        ECRAN = "ECRAN", "Écran"
        SWITCH = "SWITCH", "Switch"
        IMPRIMANTE = "IMPRIMANTE", "Imprimante"
        ONDULEUR = "ONDULEUR", "Onduleur"
        AUTRE = "AUTRE", "Autre"

    class UniteCompteur(models.TextChoices):
        AUCUN = "AUCUN", "Aucun"
        PAGES = "PAGES", "Pages"
        HEURES = "HEURES", "Heures"

    designation = models.CharField(max_length=150, verbose_name="Désignation")
    categorie = models.CharField(
        max_length=50, choices=Categorie.choices, verbose_name="Catégorie"
    )
    marque = models.CharField(max_length=100, verbose_name="Marque")
    reference = models.CharField(
        max_length=100, unique=True, verbose_name="Référence constructeur"
    )
    unite_compteur = models.CharField(
        max_length=20,
        choices=UniteCompteur.choices,
        default=UniteCompteur.AUCUN,
        verbose_name="Unité de compteur",
    )
    quantite_stock_actuelle = models.IntegerField(
        default=0, verbose_name="Stock disponible"
    )
    seuil_alerte = models.IntegerField(
        default=0, verbose_name="Seuil d'alerte stock"
    )

    consommables_compatibles = models.ManyToManyField(
        "TypeConsommable",
        through="Compatibilite",
        related_name="investissements_compatibles",
        blank=True,
        verbose_name="Consommables compatibles",
    )

    class Meta:
        db_table = "cat_type_investissement"
        verbose_name = "Type d'investissement"
        verbose_name_plural = "Types d'investissement"
        constraints = [
            models.CheckConstraint(
                condition=Q(quantite_stock_actuelle__gte=0),
                name="CK_type_inv_stock",
            ),
            models.CheckConstraint(
                condition=Q(seuil_alerte__gte=0),
                name="CK_type_inv_seuil",
            ),
        ]

    def __str__(self):
        return f"{self.designation} ({self.reference})"


class TypeConsommable(TimeStampedModel):
    """Type de consommable du catalogue, par exemple « Toner HP 59A »."""

    class Categorie(models.TextChoices):
        TONER = "TONER", "Toner"
        PAPIER = "PAPIER", "Papier"
        CARTOUCHE = "CARTOUCHE", "Cartouche"
        CABLE = "CABLE", "Câble"
        BATTERIE = "BATTERIE", "Batterie"
        AUTRE = "AUTRE", "Autre"

    class UniteMesure(models.TextChoices):
        UNITE = "UNITE", "Unité"
        RAMETTE = "RAMETTE", "Ramette"
        BOITE = "BOITE", "Boîte"
        METRE = "METRE", "Mètre"

    class UniteUsage(models.TextChoices):
        AUCUN = "AUCUN", "Aucun"
        PAGES = "PAGES", "Pages"
        HEURES = "HEURES", "Heures"
        CYCLES = "CYCLES", "Cycles"

    designation = models.CharField(max_length=150, verbose_name="Désignation")
    categorie = models.CharField(
        max_length=50, choices=Categorie.choices, verbose_name="Catégorie"
    )
    reference = models.CharField(
        max_length=100, unique=True, verbose_name="Référence constructeur"
    )
    unite_mesure = models.CharField(
        max_length=30, choices=UniteMesure.choices, verbose_name="Unité de mesure"
    )
    unite_usage = models.CharField(
        max_length=20,
        choices=UniteUsage.choices,
        default=UniteUsage.AUCUN,
        verbose_name="Unité d'usage",
    )
    rendement_theorique = models.IntegerField(
        null=True, blank=True, verbose_name="Rendement théorique"
    )
    est_tracable_unitairement = models.BooleanField(
        default=True, verbose_name="Traçable unitairement"
    )
    quantite_stock_actuelle = models.IntegerField(
        default=0, verbose_name="Stock disponible"
    )
    seuil_alerte = models.IntegerField(
        default=0, verbose_name="Seuil d'alerte stock"
    )

    class Meta:
        db_table = "cat_type_consommable"
        verbose_name = "Type de consommable"
        verbose_name_plural = "Types de consommable"
        constraints = [
            models.CheckConstraint(
                condition=Q(quantite_stock_actuelle__gte=0),
                name="CK_type_cons_stock",
            ),
            models.CheckConstraint(
                condition=Q(seuil_alerte__gte=0),
                name="CK_type_cons_seuil",
            ),
            models.CheckConstraint(
                condition=Q(rendement_theorique__isnull=True)
                | Q(rendement_theorique__gt=0),
                name="CK_type_cons_rendement",
            ),
        ]

    def __str__(self):
        return f"{self.designation} ({self.reference})"


class Compatibilite(models.Model):
    """Indique qu'un type de consommable convient à un type d'équipement."""

    type_investissement = models.ForeignKey(
        TypeInvestissement,
        on_delete=models.CASCADE,
        related_name="compatibilites",
    )
    type_consommable = models.ForeignKey(
        TypeConsommable,
        on_delete=models.CASCADE,
        related_name="compatibilites",
    )

    class Meta:
        db_table = "cat_compatibilite"
        verbose_name = "Compatibilité"
        verbose_name_plural = "Compatibilités"
        constraints = [
            models.UniqueConstraint(
                fields=["type_investissement", "type_consommable"],
                name="UQ_cat_compatibilite",
            ),
        ]

    def __str__(self):
        return f"{self.type_investissement} ↔ {self.type_consommable}"


class Investissement(TimeStampedModel):
    """Équipement réel, avec son code d'inventaire et son numéro de série."""

    class Statut(models.TextChoices):
        EN_STOCK = "EN_STOCK", "En stock"
        AFFECTE = "AFFECTE", "Affecté"
        EN_PANNE = "EN_PANNE", "En panne"
        REFORME = "REFORME", "Réformé"

    type_investissement = models.ForeignKey(
        TypeInvestissement,
        on_delete=models.PROTECT,
        related_name="investissements",
        verbose_name="Type d'investissement",
    )
    departement_actuel = models.ForeignKey(
        Departement,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="investissements_detenus",
        verbose_name="Département détenteur actuel",
    )
    code_inventaire = models.CharField(
        max_length=100, unique=True, verbose_name="Code inventaire"
    )
    numero_serie = models.CharField(
        max_length=100, null=True, blank=True, verbose_name="Numéro de série"
    )
    date_acquisition = models.DateField(verbose_name="Date d'acquisition")
    statut = models.CharField(
        max_length=20,
        choices=Statut.choices,
        default=Statut.EN_STOCK,
        verbose_name="Statut",
    )
    compteur_actuel = models.IntegerField(
        null=True, blank=True, verbose_name="Compteur actuel"
    )
    adresse_ip = models.GenericIPAddressField(
        null=True, blank=True, verbose_name="Adresse IP"
    )
    snmp_actif = models.BooleanField(
        default=False, verbose_name="Supervision SNMP"
    )
    snmp_port = models.PositiveSmallIntegerField(
        default=161, verbose_name="Port SNMP"
    )
    snmp_version = models.CharField(
        max_length=4,
        choices=(("v1", "v1"), ("v2c", "v2c"), ("v3", "v3")),
        default="v2c",
        verbose_name="Version SNMP",
    )
    snmp_community = models.CharField(
        max_length=255, blank=True, verbose_name="Communauté SNMP"
    )
    snmp_oid_compteur = models.CharField(
        max_length=128, blank=True, verbose_name="OID du compteur"
    )

    class Meta:
        db_table = "cat_investissement"
        verbose_name = "Investissement"
        verbose_name_plural = "Investissements"
        indexes = [
            models.Index(
                fields=["departement_actuel", "statut"],
                name="idx_inv_dept_statut",
            ),
            models.Index(
                fields=["type_investissement", "statut"],
                name="idx_inv_type_statut",
            ),
            models.Index(
                fields=["departement_actuel", "-created_at", "code_inventaire"],
                name="idx_inv_dept_created",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["numero_serie"],
                condition=Q(numero_serie__isnull=False),
                name="uq_inv_numero_serie_not_null",
            ),
            models.CheckConstraint(
                condition=Q(compteur_actuel__isnull=True)
                | Q(compteur_actuel__gte=0),
                name="CK_inv_compteur",
            ),
            models.UniqueConstraint(
                fields=["adresse_ip"],
                condition=Q(adresse_ip__isnull=False),
                name="uq_inv_adresse_ip_not_null",
            ),
        ]

    def __str__(self):
        return f"{self.code_inventaire} – {self.type_investissement.designation}"


class HistoriqueStatutInvestissement(models.Model):
    """Trace d'un changement de statut : qui, quand et pourquoi."""

    investissement = models.ForeignKey(
        Investissement,
        on_delete=models.PROTECT,
        related_name="historique_statuts",
        verbose_name="Équipement",
    )
    ancien_statut = models.CharField(
        max_length=20,
        choices=Investissement.Statut.choices,
        verbose_name="Ancien statut",
    )
    nouveau_statut = models.CharField(
        max_length=20,
        choices=Investissement.Statut.choices,
        verbose_name="Nouveau statut",
    )
    employe = models.ForeignKey(
        Employe,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="Auteur du changement",
    )
    observation = models.CharField(
        max_length=500, blank=True, verbose_name="Observation"
    )
    date_changement = models.DateTimeField(
        auto_now_add=True, verbose_name="Date du changement"
    )

    class Meta:
        db_table = "cat_historique_statut_investissement"
        verbose_name = "Historique de statut"
        verbose_name_plural = "Historiques de statut"
        ordering = ("-date_changement", "-id")

    def __str__(self):
        return f"{self.ancien_statut} → {self.nouveau_statut}"


class Consommable(TimeStampedModel):
    """Pièce physique individuelle d'un consommable traçable unitairement."""

    class Statut(models.TextChoices):
        EN_STOCK = "EN_STOCK", "En stock"
        DOTE = "DOTE", "Doté"
        INSTALLE = "INSTALLE", "Installé"
        RETOURNE = "RETOURNE", "Retourné"
        CONSOMME = "CONSOMME", "Consommé"

    type_consommable = models.ForeignKey(
        TypeConsommable,
        on_delete=models.PROTECT,
        related_name="consommables",
        verbose_name="Type de consommable",
    )
    code_barre_lot = models.CharField(
        max_length=100,
        null=True,
        blank=True,
        verbose_name="Code-barres / lot",
    )
    statut = models.CharField(
        max_length=20,
        choices=Statut.choices,
        default=Statut.EN_STOCK,
        verbose_name="Statut",
    )
    usage_declare = models.IntegerField(
        null=True, blank=True, verbose_name="Usage déclaré"
    )

    class Meta:
        db_table = "cat_consommable"
        verbose_name = "Consommable"
        verbose_name_plural = "Consommables"
        indexes = [
            models.Index(
                fields=["type_consommable", "statut"],
                name="idx_cons_type_statut",
            ),
            models.Index(
                fields=["-created_at", "id"],
                name="idx_cons_created",
            ),
            models.Index(
                fields=["statut", "-created_at", "id"],
                name="idx_cons_statut_created",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["code_barre_lot"],
                condition=Q(code_barre_lot__isnull=False),
                name="uq_cons_code_barre_not_null",
            ),
            models.CheckConstraint(
                condition=Q(usage_declare__isnull=True)
                | Q(usage_declare__gte=0),
                name="CK_cons_usage",
            ),
        ]

    def __str__(self):
        label = self.code_barre_lot or str(self.pk)
        return f"{self.type_consommable.designation} – {label}"


# Exposés au niveau du module pour SPECTACULAR_SETTINGS.ENUM_NAME_OVERRIDES
# (drf-spectacular ne résout pas les classes imbriquées dans les modèles).
CATEGORIE_INVESTISSEMENT_CHOICES = TypeInvestissement.Categorie.choices
CATEGORIE_CONSOMMABLE_CHOICES = TypeConsommable.Categorie.choices
STATUT_INVESTISSEMENT_CHOICES = Investissement.Statut.choices
STATUT_CONSOMMABLE_CHOICES = Consommable.Statut.choices
