"""Tests de l'initialisation optionnelle de Sentry."""

import os
from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from config.sentry import init_sentry


class SentryInitTests(SimpleTestCase):
    def test_inactif_sans_dsn(self):
        with (
            patch.dict(os.environ, {"SENTRY_DSN": ""}),
            patch("sentry_sdk.init") as init_mock,
        ):
            self.assertFalse(init_sentry())
            init_mock.assert_not_called()

    def test_initialise_en_desactivant_les_donnees_personnelles(self):
        env = {
            "SENTRY_DSN": "https://public@example.invalid/1",
            "SENTRY_ENVIRONMENT": "staging",
            "SENTRY_TRACES_SAMPLE_RATE": "0.25",
        }
        with (
            patch.dict(os.environ, env, clear=False),
            patch("sentry_sdk.init") as init_mock,
        ):
            self.assertTrue(init_sentry())

        init_mock.assert_called_once()
        kwargs = init_mock.call_args.kwargs
        self.assertEqual(kwargs["dsn"], env["SENTRY_DSN"])
        self.assertEqual(kwargs["environment"], "staging")
        self.assertEqual(kwargs["traces_sample_rate"], 0.25)
        self.assertEqual(kwargs["max_request_body_size"], "never")
        self.assertFalse(kwargs["data_collection"]["user_info"])
        self.assertEqual(kwargs["data_collection"]["cookies"], {"mode": "off"})
        self.assertEqual(kwargs["data_collection"]["http_bodies"], [])
        self.assertFalse(kwargs["data_collection"]["stack_frame_variables"])
        self.assertFalse(kwargs["data_collection"]["database_query_data"])

    def test_refuse_un_taux_d_echantillonnage_invalide(self):
        env = {
            "SENTRY_DSN": "https://public@example.invalid/1",
            "SENTRY_TRACES_SAMPLE_RATE": "2",
        }
        with (
            patch.dict(os.environ, env, clear=False),
            self.assertRaises(ImproperlyConfigured),
        ):
            init_sentry()
