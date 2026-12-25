"""Upload existing local media to Cloudinary.

Enabling ``CLOUDINARY_URL`` only affects *new* uploads: assets already stored
under ``MEDIA_ROOT`` keep their local names, so their URLs would break (and
Google Lens cannot fetch them). Run this once after switching to Cloudinary:

    python manage.py upload_media_to_cloudinary --dry-run
    python manage.py upload_media_to_cloudinary

It migrates every storefront image field (products, categories, gallery,
packages, reviews) plus importer ``MediaAsset`` files.
"""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.importer.models import MediaAsset
from apps.packages.models import Package
from apps.products.models import Category, Product, ProductImage
from apps.reviews.models import Review

# (model, field name, human label)
TARGETS = (
    (MediaAsset, "file", "importer media"),
    (Product, "main_image", "product images"),
    (ProductImage, "image", "gallery images"),
    (Category, "image", "category images"),
    (Package, "image", "package images"),
    (Review, "image", "review images"),
)
_CLOUDINARY_PREFIXES = {"image", "video", "raw"}


class Command(BaseCommand):
    help = (
        "Upload local storefront/importer media files to Cloudinary and "
        "update the database to the Cloudinary tokens."
    )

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
            help="Only process the first N rows per media field (0 = all).",
        )

    def handle(self, *args, **options):
        if not getattr(settings, "CLOUDINARY_URL", ""):
            raise CommandError(
                "CLOUDINARY_URL is not set. Add it to .env before running this."
            )
        from apps.importer.storage import CloudinaryStorage

        storage = CloudinaryStorage()
        media_root = Path(settings.MEDIA_ROOT)
        dry_run = options["dry_run"]
        limit = options["limit"]

        totals = {"uploaded": 0, "skipped": 0, "missing": 0}
        for model, field_name, label in TARGETS:
            self.stdout.write(self.style.MIGRATE_HEADING(f"== {label} =="))
            self._migrate_field(
                model, field_name, storage, media_root, dry_run, limit, totals
            )

        self.stdout.write(
            self.style.SUCCESS(
                "Done. uploaded={uploaded} skipped={skipped} missing={missing}".format(
                    **totals
                )
            )
        )

    def _migrate_field(
        self, model, field_name, storage, media_root, dry_run, limit, totals
    ):
        queryset = (
            model.objects.exclude(**{field_name: ""})
            .exclude(**{f"{field_name}__isnull": True})
            .order_by("id")
        )
        if limit:
            queryset = queryset[:limit]

        for obj in queryset:
            field_file = getattr(obj, field_name)
            name = getattr(field_file, "name", "") or ""
            if not name:
                totals["skipped"] += 1
                continue
            if name.startswith(("http://", "https://")):
                totals["skipped"] += 1
                continue
            if name.split("/", 1)[0] in _CLOUDINARY_PREFIXES:
                totals["skipped"] += 1  # already a Cloudinary token
                continue
            path = media_root / name
            if not path.exists():
                totals["missing"] += 1
                self.stdout.write(self.style.WARNING(f"missing on disk: {name}"))
                continue
            if dry_run:
                self.stdout.write(f"would upload [{model.__name__}] {name}")
                totals["uploaded"] += 1
                continue
            token = storage.upload_path(name, path)
            setattr(obj, field_name, token)
            update_fields = [field_name]
            if hasattr(obj, "updated_at") and obj._meta.get_field("updated_at"):
                update_fields.append("updated_at")
            obj.save(update_fields=tuple(update_fields))
            totals["uploaded"] += 1
            self.stdout.write(
                f"uploaded [{model.__name__}] {name} -> {token}"
            )
