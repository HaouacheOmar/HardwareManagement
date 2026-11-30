"""Interface d'administration Django de secours pour l'organisation."""

from django.contrib import admin

from .models import Departement, Employe


@admin.register(Departement)
class DepartementAdmin(admin.ModelAdmin):
    list_display = ("code_departement", "nom_departement", "est_service_it")
    list_filter = ("est_service_it",)
    search_fields = ("code_departement", "nom_departement")
    ordering = ("nom_departement",)


@admin.register(Employe)
class EmployeAdmin(admin.ModelAdmin):
    list_display = ("email", "nom", "prenom", "role", "departement", "est_actif")
    list_filter = ("role", "est_actif", "departement")
    search_fields = ("email", "nom", "prenom")
    ordering = ("nom", "prenom")
    readonly_fields = ("last_login", "date_creation")
