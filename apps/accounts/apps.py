from django.apps import AppConfig
from django.db.models.signals import post_migrate


class AccountsConfig(AppConfig):
    name = "apps.accounts"
    verbose_name = "Accounts"

    def ready(self):
        from .roles import sync_roles

        # Keep the Owner/Staff groups and their permissions up to date after every migrate.
        post_migrate.connect(sync_roles, sender=self)
