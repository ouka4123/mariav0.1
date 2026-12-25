"""Limit repeated wrong passwords (and order-tracking guesses).

Failures are stored in the database so the limit holds across server workers.
"""
from datetime import timedelta

from django.contrib.auth.backends import ModelBackend
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from .models import FailedAttempt

WINDOW = timedelta(minutes=15)
ACCOUNT_LIMIT = 5   # one account (or order number) from one address
ADDRESS_LIMIT = 50  # everything from one address


def client_ip(request):
    if request is None:
        return ""
    # The last entry is the one added by the hosting proxy; earlier ones can be faked.
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    return (forwarded.split(",")[-1] or request.META.get("REMOTE_ADDR", "")).strip()[:64]


def _recent():
    return FailedAttempt.objects.filter(created_at__gte=timezone.now() - WINDOW)


def is_locked(request, key):
    ip = client_ip(request)
    return (
        _recent().filter(ip=ip, key=key.lower()[:200]).count() >= ACCOUNT_LIMIT
        or _recent().filter(ip=ip).count() >= ADDRESS_LIMIT
    )


def record_failure(request, key):
    FailedAttempt.objects.filter(created_at__lt=timezone.now() - WINDOW).delete()
    FailedAttempt.objects.create(ip=client_ip(request), key=key.lower()[:200])


def clear(request, key):
    FailedAttempt.objects.filter(ip=client_ip(request), key=key.lower()[:200]).delete()


class ThrottledBackend(ModelBackend):
    """Normal password login, refused for 15 minutes after too many failures."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        name = str(username or kwargs.get("email") or "")
        if not name or password is None:
            return None
        if is_locked(request, name):
            raise PermissionDenied
        user = super().authenticate(request, username=name, password=password)
        if user is None:
            record_failure(request, name)
        else:
            clear(request, name)
        return user
