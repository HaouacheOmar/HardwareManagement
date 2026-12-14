"""Vide les données d'exploitation pour repartir sur des tests E2E propres.

La commande conserve uniquement l'organisation : départements, comptes
employés, rôles et permissions. Elle supprime le catalogue, les mouvements,
le suivi d'exploitation et leurs pièces d'audit.

Les mouvements et le suivi interdisent ``delete()`` au niveau modèle (RG-04).
La commande passe donc par des suppressions de masse et exige ``--yes``.
Elle refuse de s'exécuter hors d'un environnement de développement, sauf avec
``--force``.
"""

from __future__ import annotations

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from apps.core.cache import CacheKeys, invalidate, invalidate_prefix

# Ordre imposé par les ForeignKey PROTECT (et les cascades de lignes).
# Chaque entrée est un couple (application, modèle).
ORDRE_SUPPRESSION: tuple[tuple[str, str], ...] = (
    ("tracking", "RetourConsommable"),
    ("tracking", "InstallationConsommable"),
    ("tracking", "ReleveCompteur"),
    ("tracking", "LectureSNMP"),
    # Les en-têtes suppriment en cascade leurs lignes et attributions.
    ("inventory", "Affectation"),
    ("inventory", "Dotation"),
    ("inventory", "Approvisionnement"),
    ("catalog", "Investissement"),
    ("catalog", "Consommable"),
    ("catalog", "Compatibilite"),
    ("catalog", "TypeInvestissement"),
    ("catalog", "TypeConsommable"),
)

# Tables vidées par cascade dont la séquence SQLite doit aussi repartir à 1.
TABLES_CASCADE: tuple[str, ...] = (
    "inv_ligne_affectation",
    "inv_ligne_dotation",
    "inv_attribution_consommable",
)


class Command(BaseCommand):
    help = (
        "Supprime le catalogue, les mouvements et le suivi d'exploitation "
        "et ne conserve que les départements et les comptes employés."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--yes",
            action="store_true",
            help="Applique réellement la suppression (sinon simple simulation).",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Autorise la suppression même quand DEBUG est désactivé.",
        )

    def handle(self, *args, **options):
        if not settings.DEBUG and not options["force"]:
            raise CommandError(
                "Suppression refusée hors développement : relancez avec --force "
                "si vous êtes certain de cibler une base de test."
            )

        models = [
            (f"{app_label}.{model_name}", apps.get_model(app_label, model_name))
            for app_label, model_name in ORDRE_SUPPRESSION
        ]

        self.stdout.write("Données actuellement présentes :")
        total = 0
        for label, model in models:
            count = model._base_manager.count()
            total += count
            self.stdout.write(f"  {label:<45} {count:>6}")
        self.stdout.write(f"  {'TOTAL':<45} {total:>6}")

        if not options["yes"]:
            self.stdout.write(
                self.style.WARNING(
                    "\nSimulation : aucune donnée supprimée. "
                    "Relancez avec --yes pour appliquer."
                )
            )
            return

        with transaction.atomic():
            for label, model in models:
                deleted, _ = model._base_manager.all().delete()
                if deleted:
                    self.stdout.write(f"  supprimé : {label} ({deleted})")

        self._reset_sqlite_sequences(models)

        invalidate(
            CacheKeys.TYPES_INVESTISSEMENT_LIST,
            CacheKeys.TYPES_CONSOMMABLE_LIST,
            CacheKeys.DASHBOARD_IT_SUMMARY,
        )
        invalidate_prefix("catalog:dept:")

        self.stdout.write(
            self.style.SUCCESS(
                "\nBase réinitialisée : départements, comptes et permissions "
                "conservés."
            )
        )

    def _reset_sqlite_sequences(self, models) -> None:
        """Remet les identifiants à 1 sur SQLite pour des bons AFF-1, DOT-1…"""
        if connection.vendor != "sqlite":
            return
        tables = [model._meta.db_table for _label, model in models]
        tables.extend(TABLES_CASCADE)
        with connection.cursor() as cursor:
            cursor.execute("SELECT name FROM sqlite_master WHERE name = 'sqlite_sequence'")
            if cursor.fetchone() is None:
                return
            placeholders = ", ".join(["%s"] * len(tables))
            cursor.execute(
                f"DELETE FROM sqlite_sequence WHERE name IN ({placeholders})",
                tables,
            )
