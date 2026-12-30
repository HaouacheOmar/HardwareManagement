"""Tests de la création des bons : isolement, limite et repli HTML."""

import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from apps.core.exceptions import ServiceOccupeError
from apps.inventory import bons


@patch("apps.inventory.bons.render_to_string", return_value="<p>bon</p>")
class CreationBonTests(SimpleTestCase):
    def test_deux_bons_en_meme_temps_ne_se_melangent_pas(self, _render):
        """Chaque demande écrit dans son dossier, supprimé ensuite."""
        rendez_vous = threading.Barrier(2, timeout=5)
        chemins = []

        def faux_navigateur(command, **_kwargs):
            pdf = next(a for a in command if a.startswith("--print-to-pdf="))
            pdf = Path(pdf.split("=", 1)[1])
            chemins.append(pdf)
            pdf.write_bytes(str(pdf).encode())
            rendez_vous.wait()  # Les deux créations se chevauchent vraiment.

        with (
            patch.object(bons, "_browser_candidates", return_value=[__file__]),
            patch.object(bons.subprocess, "run", side_effect=faux_navigateur),
            ThreadPoolExecutor(2) as executor,
        ):
            resultats = list(
                executor.map(lambda _: bons._creer_bon("bon.html", {}), range(2))
            )

        self.assertEqual(
            {bon.contenu for bon in resultats},
            {str(chemin).encode() for chemin in chemins},
        )
        self.assertEqual(len(set(chemins)), 2)
        self.assertFalse(any(chemin.parent.exists() for chemin in chemins))

    @override_settings(PDF_ATTENTE_SECONDES=0.01)
    def test_serveur_occupe_puis_de_nouveau_libre(self, _render):
        places = threading.BoundedSemaphore(1)
        with (
            patch.object(bons, "_places", places),
            patch.object(bons, "_imprimer_en_pdf", return_value=b"%PDF"),
        ):
            with places, self.assertRaises(ServiceOccupeError) as ctx:
                bons._creer_bon("bon.html", {})
            self.assertEqual(ctx.exception.status_code, 503)
            self.assertEqual(bons._creer_bon("bon.html", {}).extension, "pdf")

    def test_une_erreur_libere_la_place(self, _render):
        places = threading.BoundedSemaphore(1)
        with (
            patch.object(bons, "_places", places),
            patch.object(bons, "_imprimer_en_pdf", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            bons._creer_bon("bon.html", {})
        self.assertTrue(places.acquire(blocking=False))

    def test_sans_navigateur_le_bon_est_en_html(self, _render):
        with patch.object(bons, "_browser_candidates", return_value=[]):
            bon = bons._creer_bon("bon.html", {})
        self.assertEqual((bon.extension, bon.contenu), ("html", b"<p>bon</p>"))
