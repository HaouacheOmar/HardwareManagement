"""Administration Django des mouvements de stock (consultation d'audit)."""

from django.contrib import admin

from .models import (
    Affectation,
    Approvisionnement,
    AttributionConsommable,
    Dotation,
    LigneAffectation,
    LigneDotation,
)


class LigneAffectationInline(admin.TabularInline):
    model = LigneAffectation
    extra = 0
    readonly_fields = ("investissement",)


class LigneDotationInline(admin.TabularInline):
    model = LigneDotation
    extra = 0
    readonly_fields = ("type_consommable", "quantite_dotee")


class AttributionConsommableInline(admin.TabularInline):
    model = AttributionConsommable
    extra = 0
    readonly_fields = ("consommable",)


@admin.register(Approvisionnement)
class ApprovisionnementAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "type_mouvement",
        "type_investissement",
        "type_consommable",
        "quantite_ajoutee",
        "employe_operateur",
        "date_mouvement",
    )
    list_filter = ("type_mouvement", "date_mouvement")
    search_fields = (
        "type_investissement__designation",
        "type_consommable__designation",
        "employe_operateur__email",
    )
    readonly_fields = ("date_mouvement",)


@admin.register(Affectation)
class AffectationAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "dept_source",
        "dept_destinataire",
        "employe_operateur",
        "employe_transmetteur",
        "date_affectation",
        "transporteur",
    )
    list_filter = ("dept_destinataire", "date_affectation")
    search_fields = ("dept_destinataire__nom_departement", "employe_transmetteur__email")
    readonly_fields = ("date_affectation",)
    inlines = (LigneAffectationInline,)


@admin.register(Dotation)
class DotationAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "dept_source",
        "dept_destinataire",
        "employe_operateur",
        "employe_transmetteur",
        "date_dotation",
        "transporteur",
    )
    list_filter = ("dept_destinataire", "date_dotation")
    search_fields = ("dept_destinataire__nom_departement", "employe_transmetteur__email")
    readonly_fields = ("date_dotation",)
    inlines = (LigneDotationInline, AttributionConsommableInline)
