"""Deterministic settings for the test suite.

The dev settings read the developer's real ``.env`` (WhatsApp number, site
base URL, secrets). Tests must not depend on that, so they run with safe,
fixed values instead. ``manage.py test`` selects this module automatically.
"""
from .dev import *  # noqa: F403,F401

DEBUG = False

# Fixed values so assertions never depend on the local .env file.
WHATSAPP_NUMBER = "212612345678"
SITE_BASE_URL = "https://maira.test"

# Never send real email from tests.
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

# PBKDF2 makes the suite slow; these databases are throwaway.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
