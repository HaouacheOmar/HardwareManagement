from django.urls import path

from .views import (
    ChangerAdresseIpSnmpAPIView,
    CorrigerFicheSnmpAPIView,
    DiagnostiquerRetourAPIView,
    InstallationConsommableDetailAPIView,
    InstallationConsommableListCreateAPIView,
    InstallerEquipementAPIView,
    LectureSNMPListAPIView,
    LireCompteurSNMPAPIView,
    NotificationAlerteListAPIView,
    NotificationAlerteMarquerLueAPIView,
    NotificationAlerteToutLireAPIView,
    ReleveCompteurDetailAPIView,
    ReleveCompteurListCreateAPIView,
    RetirerConsommableAPIView,
    RetourConsommableDetailAPIView,
    RetourConsommableListCreateAPIView,
    TesterConnexionSNMPAPIView,
)

app_name = "tracking"

urlpatterns = [
    # Consumable Installation & Removal on Equipment
    path("installations/", InstallationConsommableListCreateAPIView.as_view(), name="installation-list-create"),
    path("installations/equipement/", InstallerEquipementAPIView.as_view(), name="installation-equipement"),
    path("installations/equipement/tester-snmp/", TesterConnexionSNMPAPIView.as_view(), name="installation-equipement-tester-snmp"),
    path("installations/<int:pk>/", InstallationConsommableDetailAPIView.as_view(), name="installation-detail"),
    path("installations/<int:pk>/retirer/", RetirerConsommableAPIView.as_view(), name="installation-retirer"),

    # Periodic Equipment Meter Readings
    path("releves-compteur/", ReleveCompteurListCreateAPIView.as_view(), name="releve-compteur-list-create"),
    path("releves-compteur/<int:pk>/", ReleveCompteurDetailAPIView.as_view(), name="releve-compteur-detail"),
    path("releves-compteur/lire-snmp/", LireCompteurSNMPAPIView.as_view(), name="releve-compteur-lire-snmp"),
    path("releves-compteur/derniere-lecture/", LectureSNMPListAPIView.as_view(), name="releve-compteur-derniere-lecture"),

    # Consumable Returns & IT Diagnostic Audit
    path("retours/", RetourConsommableListCreateAPIView.as_view(), name="retour-list-create"),
    path("retours/<int:pk>/", RetourConsommableDetailAPIView.as_view(), name="retour-detail"),
    path("retours/<int:pk>/diagnostiquer/", DiagnostiquerRetourAPIView.as_view(), name="retour-diagnostiquer"),

    # SNMP mismatch notifications and correction actions
    path("notifications/", NotificationAlerteListAPIView.as_view(), name="notification-alerte-list"),
    path("notifications/tout-lire/", NotificationAlerteToutLireAPIView.as_view(), name="notification-alerte-tout-lire"),
    path("notifications/<int:pk>/lire/", NotificationAlerteMarquerLueAPIView.as_view(), name="notification-alerte-lire"),
    path("equipements/<int:pk>/corriger-fiche/", CorrigerFicheSnmpAPIView.as_view(), name="equipement-corriger-fiche"),
    path("equipements/<int:pk>/changer-adresse-ip/", ChangerAdresseIpSnmpAPIView.as_view(), name="equipement-changer-adresse-ip"),
]
