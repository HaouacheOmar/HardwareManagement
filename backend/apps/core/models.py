"""Modèles abstraits partagés par toutes les applications métier.

`apps.core` ne définit volontairement aucun modèle concret : il ne doit
dépendre d'aucune application métier (voir IMPLEMENTATION.md §4.1).
"""

import uuid

from django.db import models


class TimeStampedModel(models.Model):
    """Ajoute les horodatages d'audit `created_at` / `updated_at`."""

    created_at = models.DateTimeField("créé le", auto_now_add=True)
    updated_at = models.DateTimeField("modifié le", auto_now=True)

    class Meta:
        abstract = True


class UUIDModel(models.Model):
    """Ajoute un identifiant public non devinable, en complément de la PK."""

    uuid = models.UUIDField("UUID", default=uuid.uuid4, editable=False, unique=True)

    class Meta:
        abstract = True
