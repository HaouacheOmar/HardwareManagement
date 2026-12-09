"""Commande de supervision : lecture SNMP des compteurs d'impression."""

from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.catalog.models import Investissement
from apps.tracking import snmp
from apps.tracking.models import LectureSNMP


class Command(BaseCommand):
    help = (
        "Interroge par SNMP les équipements supervisables et journalise "
        "leur compteur d'impression."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--equipement",
            type=int,
            default=None,
            help="Limiter la lecture à un identifiant d'équipement.",
        )

    def handle(self, *args, **options):
        equipement_id = options.get("equipement")

        if equipement_id is not None:
            try:
                equipements = [Investissement.objects.get(pk=equipement_id)]
            except Investissement.DoesNotExist:
                self.stderr.write(
                    self.style.ERROR(
                        f"Équipement {equipement_id} introuvable."
                    )
                )
                return
        else:
            equipements = list(
                Investissement.objects.filter(snmp_actif=True)
                .exclude(adresse_ip__isnull=True)
                .order_by("code_inventaire")
            )

        if not equipements:
            self.stdout.write("Aucun équipement supervisable configuré.")
            return

        succes = 0
        echecs = 0
        for equipement in equipements:
            lecture = snmp.lire_compteur(
                investissement=equipement,
                source=LectureSNMP.Source.PLANIFIE,
            )
            if lecture.statut == LectureSNMP.Statut.SUCCES:
                succes += 1
                self.stdout.write(
                    self.style.SUCCESS(
                        f"{equipement.code_inventaire} : "
                        f"{lecture.compteur} pages"
                    )
                )
            else:
                echecs += 1
                self.stderr.write(
                    self.style.WARNING(
                        f"{equipement.code_inventaire} : {lecture.message}"
                    )
                )

        self.stdout.write(
            f"Terminé : {succes} succès, {echecs} échec(s) "
            f"sur {len(equipements)} équipement(s)."
        )
