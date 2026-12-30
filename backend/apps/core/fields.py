"""Champs de modèle partagés, compatibles avec SQL Server 2012."""

from django.db import models


class JSONTextField(models.JSONField):
    """JSONField stocké en texte simple, sans fonction JSON côté serveur.

    ``models.JSONField`` exige SQL Server 2016 (``ISJSON``). Ici Django seul
    sérialise et valide : ne pas filtrer sur le contenu (``champ__cle=...``),
    ces recherches échoueraient sur SQL Server 2012.
    """

    def _check_supported(self, databases):
        return []

    def db_check(self, connection):
        return None
