"""Save a compressed copy of the shop data.

    python manage.py backup_db              # writes to ./backups
    python manage.py backup_db --telegram   # also sends it to your Telegram

Restore into an empty database:
    python manage.py migrate
    python manage.py loaddata backups/<file>.json.gz

Product photos are not included. The file holds customer details: keep it private.
"""
import gzip
import os
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone


class Command(BaseCommand):
    help = "Back up the database to a compressed JSON file."

    def add_arguments(self, parser):
        parser.add_argument("--dir", default=str(Path(settings.BASE_DIR) / "backups"))
        parser.add_argument("--keep", type=int, default=14)
        parser.add_argument("--telegram", action="store_true")

    def handle(self, *args, **options):
        folder = Path(options["dir"])
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"shop-{timezone.now():%Y%m%d-%H%M%S}.json.gz"
        part = path.with_suffix(".part")
        with gzip.open(part, "wt", encoding="utf-8") as out:
            call_command(
                "dumpdata", stdout=out, natural_foreign=True, natural_primary=True,
                exclude=["contenttypes", "auth.permission", "sessions",
                         "admin.logentry", "accounts.failedattempt"],
            )
        os.replace(part, path)
        for old in sorted(folder.glob("shop-*.json.gz"))[: -max(options["keep"], 1)]:
            old.unlink()
        self.stdout.write(f"Backup saved: {path}")

        if options["telegram"]:
            from apps.importer.services.telegram_client import send_document

            chat = str(settings.TELEGRAM_OWNER_CHAT_ID or "").strip()
            if not chat:
                raise CommandError("Set TELEGRAM_OWNER_CHAT_ID to send backups.")
            send_document(int(chat), path)
            self.stdout.write("Backup sent to Telegram.")
