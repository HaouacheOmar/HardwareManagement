from django.urls import path

from .views import (
    ChangePasswordAPIView,
    CurrentEmployeAPIView,
    DepartementDetailAPIView,
    DepartementListCreateAPIView,
    EmployeDetailAPIView,
    EmployeListCreateAPIView,
    EmployeResetPasswordAPIView,
    EmployeToggleActiveAPIView,
    LoginAPIView,
    LogoutAPIView,
    PermissionCatalogueAPIView,
    RefreshTokenAPIView,
    RoleMetierDetailAPIView,
    RoleMetierListCreateAPIView,
)

app_name = "organization"

urlpatterns = [
    # Authentication (HttpOnly JWT Cookies)
    path("auth/login/", LoginAPIView.as_view(), name="auth-login"),
    path("auth/refresh/", RefreshTokenAPIView.as_view(), name="auth-refresh"),
    path("auth/logout/", LogoutAPIView.as_view(), name="auth-logout"),
    path("auth/me/", CurrentEmployeAPIView.as_view(), name="auth-me"),
    path("auth/change-password/", ChangePasswordAPIView.as_view(), name="auth-change-password"),

    # Departments (Admin IT)
    path("organization/departements/", DepartementListCreateAPIView.as_view(), name="departement-list-create"),
    path("organization/departements/<int:pk>/", DepartementDetailAPIView.as_view(), name="departement-detail"),

    # Employees (Admin IT)
    path("organization/employes/", EmployeListCreateAPIView.as_view(), name="employe-list-create"),
    path("organization/employes/<int:pk>/", EmployeDetailAPIView.as_view(), name="employe-detail"),
    path("organization/employes/<int:pk>/toggle-active/", EmployeToggleActiveAPIView.as_view(), name="employe-toggle-active"),
    path("organization/employes/<int:pk>/reset-password/", EmployeResetPasswordAPIView.as_view(), name="employe-reset-password"),

    # Dynamic roles and permissions
    path("organization/roles/", RoleMetierListCreateAPIView.as_view(), name="role-list-create"),
    path("organization/roles/<int:pk>/", RoleMetierDetailAPIView.as_view(), name="role-detail"),
    path("organization/permissions/", PermissionCatalogueAPIView.as_view(), name="permission-catalogue"),
]
