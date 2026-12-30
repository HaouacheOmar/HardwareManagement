"""Services métier du suivi d'exploitation, rangés par sujet.

Chaque écriture se fait dans une transaction et verrouille d'abord les objets
concernés. Importez les services depuis ce paquet, pas depuis ses fichiers.
"""

from .alertes import (
    changer_adresse_ip_snmp,
    corriger_fiche_snmp,
    resoudre_alertes_incoherence,
)
from .installations import (
    installer_consommable,
    installer_equipement,
    retirer_consommable,
    tester_connexion_snmp,
)
from .releves import (
    derniere_lecture_snmp_pour_investissement_id,
    enregistrer_releve_compteur,
    lire_compteur_snmp,
)
from .retours import (
    declarer_retour_consommable,
    valider_diagnostic_retour,
)

__all__ = [
    "changer_adresse_ip_snmp",
    "corriger_fiche_snmp",
    "declarer_retour_consommable",
    "derniere_lecture_snmp_pour_investissement_id",
    "enregistrer_releve_compteur",
    "installer_consommable",
    "installer_equipement",
    "lire_compteur_snmp",
    "resoudre_alertes_incoherence",
    "retirer_consommable",
    "tester_connexion_snmp",
    "valider_diagnostic_retour",
]
