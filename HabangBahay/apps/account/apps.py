from django.apps import AppConfig
from django.db.models.signals import post_migrate

class AccountConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.account'

    def ready(self):
        # This signal runs when the server starts (after migrations)
        # It clears all database sessions, forcing everyone to log in again.
        import django.contrib.sessions.models
        from django.contrib.sessions.models import Session
        
        # WARNING: This logs out ALL users every time you restart the server.
        # Since you are using a database for sessions, this is the safest way to wipe them.
        try:
            Session.objects.all().delete()
            print("All active sessions cleared. Everyone must log in again.")
        except Exception:
            pass # Table might not exist yet during the very first migration