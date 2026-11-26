import uuid

from django.db import models


class TimeStampedModel(models.Model):
    """modele abstrait fournissant les champs d'horodatage created_at / updated_at."""

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class UUIDModel(models.Model):
    """modele abstrait fournissant un identifiant UUID unique en complément de la PK."""

    uuid = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)

    class Meta:
        abstract = True