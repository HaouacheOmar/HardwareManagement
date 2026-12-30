from django.urls import path

from .views import (
    ConsommableChangeStatutAPIView,
    ConsommableDetailAPIView,
    ConsommableListCreateAPIView,
    InvestissementChangeStatutAPIView,
    InvestissementDetailAPIView,
    InvestissementHistoriqueAPIView,
    InvestissementListCreateAPIView,
    InvestissementNextCodeAPIView,
    TypeConsommableDetailAPIView,
    TypeConsommableListCreateAPIView,
    TypeInvestissementCompatibiliteAPIView,
    TypeInvestissementDetailAPIView,
    TypeInvestissementListCreateAPIView,
)

app_name = "catalog"

urlpatterns = [
    # Types d'équipement et compatibilités
    path("types-investissement/", TypeInvestissementListCreateAPIView.as_view(), name="type-inv-list-create"),
    path("types-investissement/<int:pk>/", TypeInvestissementDetailAPIView.as_view(), name="type-inv-detail"),
    path(
        "types-investissement/<int:pk>/compatibilites/",
        TypeInvestissementCompatibiliteAPIView.as_view(),
        name="type-inv-compatibilites",
    ),

    # Équipements
    path("investissements/", InvestissementListCreateAPIView.as_view(), name="investissement-list-create"),
    path("investissements/next-code/", InvestissementNextCodeAPIView.as_view(), name="investissement-next-code"),
    path("investissements/<int:pk>/", InvestissementDetailAPIView.as_view(), name="investissement-detail"),
    path("investissements/<int:pk>/statut/", InvestissementChangeStatutAPIView.as_view(), name="investissement-statut"),
    path("investissements/<int:pk>/historique/", InvestissementHistoriqueAPIView.as_view(), name="investissement-historique"),

    # Types de consommable
    path("types-consommable/", TypeConsommableListCreateAPIView.as_view(), name="type-cons-list-create"),
    path("types-consommable/<int:pk>/", TypeConsommableDetailAPIView.as_view(), name="type-cons-detail"),

    # Consommables suivis à l'unité
    path("consommables/", ConsommableListCreateAPIView.as_view(), name="consommable-list-create"),
    path("consommables/<int:pk>/", ConsommableDetailAPIView.as_view(), name="consommable-detail"),
    path("consommables/<int:pk>/statut/", ConsommableChangeStatutAPIView.as_view(), name="consommable-statut"),
]
