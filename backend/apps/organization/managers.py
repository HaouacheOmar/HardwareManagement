"""Gestionnaire de comptes employés (hachage et création sécurisée)."""

from __future__ import annotations

from django.contrib.auth.base_user import BaseUserManager


class EmployeManager(BaseUserManager):
    """Crée des comptes avec un mot de passe haché, jamais en clair."""

    use_in_migrations = True

    def _create_user(self, email: str, password: str | None, **extra_fields):
        if not email:
            raise ValueError("L'adresse email est obligatoire.")

        email = self.normalize_email(email).lower()
        employe = self.model(email=email, **extra_fields)
        employe.set_password(password)
        employe.save(using=self._db)
        return employe

    def create_user(self, email: str, password: str | None = None, **extra_fields):
        extra_fields.setdefault("role", "EMPLOYE")
        extra_fields.setdefault("est_actif", True)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email: str, password: str | None = None, **extra_fields):
        departement = extra_fields.get("departement")
        if departement is None:
            raise ValueError("Un superutilisateur doit être rattaché à un département.")
        if not getattr(departement, "est_service_it", False):
            raise ValueError(
                "Un superutilisateur doit appartenir au département du service informatique."
            )

        extra_fields.setdefault("role", "ADMIN_IT")
        extra_fields.setdefault("est_actif", True)
        extra_fields["is_staff"] = True
        extra_fields["is_superuser"] = True
        return self._create_user(email, password, **extra_fields)
