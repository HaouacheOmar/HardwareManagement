"""Taille maximale des demandes envoyées à l'API.

Une très grosse demande verrouillerait le stock trop longtemps pour les autres
utilisateurs. Utilisez ces outils pour toute liste reçue dans une écriture.
"""

from __future__ import annotations

from rest_framework import serializers

MAX_ELEMENTS = 200
MESSAGE_MAX_ELEMENTS = f"{MAX_ELEMENTS} éléments au maximum par enregistrement."

# À passer à un serializer déclaré avec ``many=True``.
LISTE_LIMITEE = {
    "max_length": MAX_ELEMENTS,
    "error_messages": {"max_length": MESSAGE_MAX_ELEMENTS},
}


class IdListField(serializers.ManyRelatedField):
    """Liste d'identifiants limitée en taille.

    La taille est vérifiée avant de chercher les objets, car la recherche fait
    une requête par identifiant.
    """

    def __init__(self, *, queryset, **kwargs):
        super().__init__(
            child_relation=serializers.PrimaryKeyRelatedField(queryset=queryset),
            **kwargs,
        )

    def to_internal_value(self, data):
        if isinstance(data, list) and len(data) > MAX_ELEMENTS:
            raise serializers.ValidationError(MESSAGE_MAX_ELEMENTS)
        return super().to_internal_value(data)
