from django.urls import path

from .views import (
    AffectationBonPDFAPIView,
    AffectationDetailAPIView,
    AffectationListCreateAPIView,
    ApprovisionnementDetailAPIView,
    ApprovisionnementListCreateAPIView,
    DotationBonPDFAPIView,
    DotationDetailAPIView,
    DotationListCreateAPIView,
)

app_name = "inventory"

urlpatterns = [
    # Stock Intake (Initial Stocking & Restocking)
    path("approvisionnements/", ApprovisionnementListCreateAPIView.as_view(), name="approvisionnement-list-create"),
    path("approvisionnements/<int:pk>/", ApprovisionnementDetailAPIView.as_view(), name="approvisionnement-detail"),

    # Equipment Assignments (IT -> Departments)
    path("affectations/", AffectationListCreateAPIView.as_view(), name="affectation-list-create"),
    path("affectations/<int:pk>/", AffectationDetailAPIView.as_view(), name="affectation-detail"),
    path("affectations/<int:pk>/bon-pdf/", AffectationBonPDFAPIView.as_view(), name="affectation-bon-pdf"),

    # Consumable Allocations (IT -> Departments)
    path("dotations/", DotationListCreateAPIView.as_view(), name="dotation-list-create"),
    path("dotations/<int:pk>/", DotationDetailAPIView.as_view(), name="dotation-detail"),
    path("dotations/<int:pk>/bon-pdf/", DotationBonPDFAPIView.as_view(), name="dotation-bon-pdf"),
]
