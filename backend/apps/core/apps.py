from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"
    verbose_name = "Socle technique"

    def ready(self) -> None:
        # Enregistre le schéma `cookieAuth` auprès de drf-spectacular.
        from apps.core import schema  # noqa: F401
