from django.apps import AppConfig


class WriterConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "writer"
    verbose_name = "EOY Report Writer"
