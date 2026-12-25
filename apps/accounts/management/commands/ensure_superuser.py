"""Create (or promote) the production superuser from environment variables.

Safe to run on every deploy: if ``DJANGO_SUPERUSER_EMAIL`` or
``DJANGO_SUPERUSER_PASSWORD`` is empty the command does nothing. Existing
accounts are promoted to superuser without resetting their password.
"""
import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

User = get_user_model()


class Command(BaseCommand):
    help = "Idempotently ensure a superuser exists from DJANGO_SUPERUSER_EMAIL/PASSWORD."

    def handle(self, *args, **options):
        email = (os.environ.get("DJANGO_SUPERUSER_EMAIL") or "").strip().lower()
        password = os.environ.get("DJANGO_SUPERUSER_PASSWORD") or ""
        if not email or not password:
            self.stdout.write(
                "Skipping superuser check: DJANGO_SUPERUSER_EMAIL/PASSWORD not set."
            )
            return

        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            User.objects.create_superuser(email=email, password=password)
            self.stdout.write(self.style.SUCCESS(f"Created superuser {email}."))
            return

        changed = []
        if not user.is_staff:
            user.is_staff = True
            changed.append("is_staff")
        if not user.is_superuser:
            user.is_superuser = True
            changed.append("is_superuser")
        if not user.is_active:
            user.is_active = True
            changed.append("is_active")
        if changed:
            user.save(update_fields=changed)
            self.stdout.write(
                self.style.SUCCESS(f"Promoted {email} to superuser ({', '.join(changed)}).")
            )
        else:
            self.stdout.write(f"Superuser {email} already exists; no changes needed.")
