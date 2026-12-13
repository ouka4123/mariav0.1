"""Upload existing local importer media to Cloudinary.

Enabling ``CLOUDINARY_URL`` only affects *new* uploads: assets already stored
under ``MEDIA_ROOT`` keep their local names, so their URLs would break (and
Google Lens cannot fetch them). Run this once after switching to Cloudinary:

    python manage.py upload_media_to_cloudinary --dry-run
    python manage.py upload_media_to_cloudinary
"""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.importer.models import MediaAsset


class Command(BaseCommand):
    help = "Upload importer media files that still live on local disk to Cloudinary."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="List what would be uploaded without changing anything.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=0,
            help="Only process the first N assets (0 = all).",
        )

    def handle(self, *args, **options):
        if not getattr(settings, "CLOUDINARY_URL", ""):
            raise CommandError(
                "CLOUDINARY_URL is not set. Add it to .env before running this."
            )
        from apps.importer.storage import CloudinaryStorage

        storage = CloudinaryStorage()
        media_root = Path(settings.MEDIA_ROOT)
        assets = MediaAsset.objects.exclude(file="").order_by("id")
        if options["limit"]:
            assets = assets[: int(options["limit"])]

        uploaded = skipped = missing = 0
        for asset in assets:
            name = asset.file.name
            if not name or name.startswith(("http://", "https://")):
                skipped += 1
                continue
            if name.split("/", 1)[0] in {"image", "video", "raw"}:
                skipped += 1  # already a Cloudinary token
                continue
            path = media_root / name
            if not path.exists():
                missing += 1
                self.stdout.write(self.style.WARNING(f"missing on disk: {name}"))
                continue
            if options["dry_run"]:
                self.stdout.write(f"would upload: {name}")
                uploaded += 1
                continue
            token = storage.upload_path(name, path)
            asset.file.name = token
            asset.save(update_fields=("file", "updated_at"))
            uploaded += 1
            self.stdout.write(f"uploaded: {name} -> {token}")

        self.stdout.write(
            self.style.SUCCESS(
                f"Done. uploaded={uploaded} skipped={skipped} missing={missing}"
            )
        )
