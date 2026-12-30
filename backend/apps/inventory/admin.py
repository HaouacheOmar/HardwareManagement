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

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("investissement__type_investissement")
        )


class LigneDotationInline(admin.TabularInline):
    model = LigneDotation
    extra = 0
    readonly_fields = ("type_consommable", "quantite_dotee")

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("type_consommable")


class AttributionConsommableInline(admin.TabularInline):
    model = AttributionConsommable
    extra = 0
    readonly_fields = ("consommable",)

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("consommable__type_consommable")
        )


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
    list_select_related = (
        "type_investissement",
        "type_consommable",
        "employe_operateur",
    )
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
    )
    list_filter = ("dept_destinataire", "date_affectation")
    list_select_related = (
        "dept_source",
        "dept_destinataire",
        "employe_operateur",
    )
    search_fields = ("dept_destinataire__nom_departement", "employe_transmetteur")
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
    )
    list_filter = ("dept_destinataire", "date_dotation")
    list_select_related = (
        "dept_source",
        "dept_destinataire",
        "employe_operateur",
    )
    search_fields = ("dept_destinataire__nom_departement", "employe_transmetteur")
    readonly_fields = ("date_dotation",)
    inlines = (LigneDotationInline, AttributionConsommableInline)
