import uuid
from django.db import models
from apps.organization.models import Employe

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


class RefreshSession(models.Model) : 
    user = models.OneToOneField(
        Employe,
        on_delete=models.CASCADE,
        related_name='refresh_session'
    )
    token_hash= models.CharField(
        max_length=64,
        unique=True
    )
    created_at= models.DateTimeField(
        auto_now_add=True
    )
    expires_at = models.DateTimeField()
    is_revoked = models.BooleanField(default=False)


    def __str__(self):
        return f"refresh session for {self.user.nom} - {self.user.prenom}"


