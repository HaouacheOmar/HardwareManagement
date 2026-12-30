"""Administration Django du suivi d'exploitation (consultation d'audit)."""

from django.contrib import admin

from .models import InstallationConsommable, ReleveCompteur, RetourConsommable


@admin.register(InstallationConsommable)
class InstallationConsommableAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "consommable",
        "investissement",
        "date_installation",
        "date_retrait",
        "compteur_inv_debut",
        "compteur_inv_fin",
    )
    list_filter = ("date_installation", "date_retrait")
    list_select_related = (
        "consommable__type_consommable",
        "investissement__type_investissement",
    )
    search_fields = (
        "consommable__code_barre_lot",
        "investissement__code_inventaire",
        "investissement__numero_serie",
    )
    readonly_fields = ("date_installation",)


@admin.register(ReleveCompteur)
class ReleveCompteurAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "investissement",
        "date_debut_periode",
        "date_fin_periode",
        "compteur_debut",
        "compteur_fin",
    )
    list_filter = ("date_fin_periode",)
    list_select_related = ("investissement__type_investissement",)
    search_fields = (
        "investissement__code_inventaire",
        "investissement__numero_serie",
    )


@admin.register(RetourConsommable)
class RetourConsommableAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "type_consommable",
        "consommable",
        "departement_retour",
        "date_retour",
        "quantite_retournee",
        "verdict_diagnostic",
        "employe_it",
    )
    list_filter = ("verdict_diagnostic", "departement_retour", "date_retour")
    list_select_related = (
        "type_consommable",
        "consommable__type_consommable",
        "departement_retour",
        "employe_it",
    )
    search_fields = (
        "type_consommable__designation",
        "consommable__code_barre_lot",
        "motif_retour",
    )
    readonly_fields = ("date_retour",)
