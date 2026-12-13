"""Register or remove the Telegram webhook (optional, production mode)."""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.importer.services.telegram_client import (
    TelegramError,
    delete_webhook,
    set_webhook,
)


class Command(BaseCommand):
    help = "Set the Telegram webhook to https://<host>/telegram/webhook/<secret>/"

    def add_arguments(self, parser):
        parser.add_argument("url", nargs="?", help="Public HTTPS base URL.")
        parser.add_argument("--delete", action="store_true")

    def handle(self, *args, **options):
        if options["delete"]:
            try:
                delete_webhook()
            except TelegramError as exc:
                raise CommandError(str(exc))
            self.stdout.write(self.style.SUCCESS("Webhook removed."))
            return

        secret = settings.TELEGRAM_WEBHOOK_SECRET
        base = options.get("url") or settings.SITE_BASE_URL
        if not base:
            raise CommandError("Pass the public base URL or set SITE_BASE_URL.")
        if not secret:
            raise CommandError("TELEGRAM_WEBHOOK_SECRET must be set.")
        webhook_url = base.rstrip("/") + f"/telegram/webhook/{secret}/"
        try:
            set_webhook(webhook_url, secret=secret)
        except TelegramError as exc:
            raise CommandError(str(exc))
        self.stdout.write(self.style.SUCCESS(f"Webhook set: {webhook_url}"))
