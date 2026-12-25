"""
Django settings for Maira Bijouterie.

Base settings shared by all environments (dev/prod). Environment-specific
values are split into dev.py and prod.py which both import from here.
"""
import os
from pathlib import Path

import environ

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# django-environ reads secrets/configuration from the .env file.
env = environ.Env(
    # Default values applied when a key is missing from .env.
    DEBUG=(bool, False),
    SECRET_KEY=(str, "django-insecure-change-me"),
    ALLOWED_HOSTS=(list, ["localhost", "127.0.0.1"]),
    DATABASE_URL=(str, f"sqlite:///{BASE_DIR / 'db.sqlite3'}"),
    CSRF_TRUSTED_ORIGINS=(list, []),
)
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("SECRET_KEY")
DEBUG = env("DEBUG")
ALLOWED_HOSTS = env("ALLOWED_HOSTS")
CSRF_TRUSTED_ORIGINS = env("CSRF_TRUSTED_ORIGINS")

# Google OAuth2 Authentication
GOOGLE_CLIENT_ID = env("GOOGLE_CLIENT_ID", default="")
GOOGLE_CLIENT_SECRET = env("GOOGLE_CLIENT_SECRET", default="")

# Application definition
INSTALLED_APPS = [
    # Django built-in apps
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third-party apps
    "crispy_forms",
    "crispy_bootstrap5",
    # Local apps (Maira Bijouterie)
    "apps.core",
    "apps.accounts",
    "apps.products",
    "apps.packages",
    "apps.cart",
    "apps.orders",
    "apps.payments",
    "apps.reviews",
    "apps.wishlist",
    "apps.dashboard",
    "apps.home",
    "apps.importer",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.cart.context_processors.cart_context",
                "apps.wishlist.context_processors.wishlist_context",
                "apps.home.context_processors.categories_nav",
                "apps.home.context_processors.site_settings",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# Database
# https://docs.djangoproject.com/en/5.1/ref/settings/#databases
# SQLite locally by default; PostgreSQL in production via DATABASE_URL.
DATABASES = {
    "default": env.db("DATABASE_URL", default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}")
}

# Resolve a relative SQLite path against BASE_DIR so the app works no matter
# the process working directory (important for dev servers started anywhere).
if DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3":
    db_name = DATABASES["default"]["NAME"]
    if db_name != ":memory:" and not Path(db_name).is_absolute():
        DATABASES["default"]["NAME"] = BASE_DIR / db_name

# Password validation
# https://docs.djangoproject.com/en/5.1/ref/settings/#auth-password-validators
# Allow normal everyday passwords (only enforce a basic minimum length).
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 6},
    },
]

# Custom user model (email-based login)
AUTH_USER_MODEL = "accounts.User"
# Password login with a limit on repeated wrong attempts.
AUTHENTICATION_BACKENDS = ["apps.accounts.throttle.ThrottledBackend"]

# Internationalization
LANGUAGE_CODE = "en"
LANGUAGES = [
    ("en", "English"),
    ("ar", "العربية"),
]
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = "Africa/Casablanca"
USE_I18N = True
USE_TZ = True

# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/5.1/howto/static-files/
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# Media files (user uploads: product images, reviews, etc.)
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# Static files storage. In production, switch to WhiteNoise compressed storage
# after running collectstatic.
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}

# Default primary key field type
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# django-crispy-forms with Bootstrap 5
CRISPY_ALLOWED_TEMPLATE_PACKS = "bootstrap5"
CRISPY_TEMPLATE_PACK = "bootstrap5"

# Authentication redirects
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "home:index"
LOGOUT_REDIRECT_URL = "home:index"

# Email (dev uses console backend; prod overrides in prod.py)
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="no-reply@maira-bijouterie.ma")
# Staff recipients for new-order alerts (comma-separated). Empty disables email alerts.
ORDER_NOTIFICATION_EMAILS = env.list("ORDER_NOTIFICATION_EMAILS", default=[])

# Shopping cart
SHIPPING_FLAT_RATE = "30.00"
FREE_SHIPPING_THRESHOLD = "400.00"

# Orders / checkout
WHATSAPP_NUMBER = env("WHATSAPP_NUMBER", default="212600000000")
BANK_TRANSFER_DETAILS = (
    "Maira Bijouterie — Banque Populaire\n"
    "RIB: 000 780 0000000000000000 00\n"
    "Bank transfer orders are confirmed once payment is received."
)

# Automatically allow Vercel deployment and preview URLs
if ".vercel.app" not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(".vercel.app")
if "https://*.vercel.app" not in CSRF_TRUSTED_ORIGINS:
    CSRF_TRUSTED_ORIGINS.append("https://*.vercel.app")

# ---------------------------------------------------------------------------
# Telegram jewellery importer
# ---------------------------------------------------------------------------
# Everything here is optional at boot so the storefront keeps working when the
# importer has not been configured yet.
TELEGRAM_BOT_TOKEN = env("TELEGRAM_BOT_TOKEN", default="").strip().strip("\"'").strip()
TELEGRAM_OWNER_USER_IDS = env.list("TELEGRAM_OWNER_USER_IDS", default=[])
TELEGRAM_OWNER_CHAT_ID = env("TELEGRAM_OWNER_CHAT_ID", default="").strip()
TELEGRAM_WEBHOOK_SECRET = env("TELEGRAM_WEBHOOK_SECRET", default="").strip()
TELEGRAM_API_BASE = env("TELEGRAM_API_BASE", default="https://api.telegram.org").strip()
TELEGRAM_MODE = env("TELEGRAM_MODE", default="polling")

# AI vision / OCR provider (Google Gemini Flash via REST).
GEMINI_API_KEY = env("GEMINI_API_KEY", default="").strip().strip("\"'").strip()
GEMINI_MODEL = env("GEMINI_MODEL", default="gemini-3.5-flash")
# Cheaper model used first for text-only captions (no images to read).
GEMINI_TEXT_MODEL = env("GEMINI_TEXT_MODEL", default="gemini-3.5-flash-lite")
# When the configured model answers 404 the extractor retries these in order.
GEMINI_MODEL_FALLBACKS = env(
    "GEMINI_MODEL_FALLBACKS",
    default="gemini-flash-latest,gemini-3.5-flash-lite",
)
GEMINI_API_BASE = env(
    "GEMINI_API_BASE",
    default="https://generativelanguage.googleapis.com/v1beta",
)

# Optional visual-search integration (Google Cloud Vision).
GOOGLE_VISION_API_KEY = env("GOOGLE_VISION_API_KEY", default="")

# Cloudinary is only enabled when a URL is supplied. Local development keeps
# using the filesystem so the importer works offline.
CLOUDINARY_URL = env("CLOUDINARY_URL", default="")

# Importer behaviour.
SITE_BASE_URL = env("SITE_BASE_URL", default="http://127.0.0.1:8000")
IMPORT_PROFIT_MARGIN = env("IMPORT_PROFIT_MARGIN", default="20")
IMPORT_DEFAULT_STOCK = env.int("IMPORT_DEFAULT_STOCK", default=10)
IMPORT_MAX_MEDIA_MB = env.int("IMPORT_MAX_MEDIA_MB", default=20)
IMPORT_PRICE_CONFIDENCE = env.float("IMPORT_PRICE_CONFIDENCE", default=0.6)
IMPORT_ALBUM_SETTLE_SECONDS = env.int("IMPORT_ALBUM_SETTLE_SECONDS", default=3)
IMPORT_TEXT_SETTLE_SECONDS = env.int("IMPORT_TEXT_SETTLE_SECONDS", default=25)
IMPORT_TEXT_MERGE_MINUTES = env.int("IMPORT_TEXT_MERGE_MINUTES", default=15)
IMPORT_AI_MAX_IMAGES = env.int("IMPORT_AI_MAX_IMAGES", default=10)
IMPORT_LENS_ALLOW_PUBLIC_UPLOAD = env.bool(
    "IMPORT_LENS_ALLOW_PUBLIC_UPLOAD", default=True
)
IMPORT_LENS_PUBLIC_HOST = env("IMPORT_LENS_PUBLIC_HOST", default="catbox")
IMPORT_AI_TIMEOUT = env.int("IMPORT_AI_TIMEOUT", default=120)
IMPORT_AI_SKIP_TEXT = env.bool("IMPORT_AI_SKIP_TEXT", default=True)
IMPORT_AI_CACHE_SECONDS = env.int("IMPORT_AI_CACHE_SECONDS", default=86400)
IMPORT_WEBHOOK_SYNC = env.bool("IMPORT_WEBHOOK_SYNC", default=True)

if CLOUDINARY_URL:
    STORAGES["default"] = {
        "BACKEND": "apps.importer.storage.CloudinaryStorage",
    }
