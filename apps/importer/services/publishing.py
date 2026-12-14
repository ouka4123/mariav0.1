"""Explicit, tested publishing of an approved draft into the live catalogue."""
from decimal import Decimal
import logging

from django.db import transaction
from django.utils import timezone

from apps.products.models import Color, Product, ProductImage, ProductVariant

from ..models import (
    ImportStatus,
    ImporterSettings,
    ImportLog,
    MediaKind,
)
from .mapping import canonical_color

logger = logging.getLogger(__name__)


class PublishError(RuntimeError):
    pass


def _publishable_images(draft):
    return list(
        draft.photo_assets.filter(
            kind__in=(
                MediaKind.ORIGINAL_PHOTO,
                MediaKind.VIDEO_THUMBNAIL,
                MediaKind.CROPPED,
                MediaKind.ENSEMBLE_PIECE,
                MediaKind.EXTERNAL_SELECTED,
            )
        ).order_by("position", "id")
    )


def publish_requirements(draft):
    """Every fact the live catalogue needs, as ``(label, is_ready)`` pairs.

    Kept in one place so the review page, the Approve action and
    :func:`publish_draft` all report the same complete checklist instead of
    failing on only the first missing field.
    """
    images = _publishable_images(draft) if draft.pk else []
    return [
        ("Product name", bool((draft.name or "").strip())),
        ("Category", bool(draft.category_id)),
        (
            "Supplier price confirmed",
            draft.supplier_price is not None
            and not draft.needs_price_confirmation,
        ),
        ("Selling price", draft.selling_price is not None),
        ("At least one photo", bool(images)),
    ]


def missing_requirements(draft):
    return [label for label, ready in publish_requirements(draft) if not ready]


def _validate(draft):
    if draft.is_rejected:
        raise PublishError("This draft was rejected.")
    if draft.published_product_id:
        raise PublishError("This draft is already published.")
    missing = missing_requirements(draft)
    if missing:
        raise PublishError(
            "Before publishing, complete: " + ", ".join(missing) + "."
        )


def _variant_color(variation):
    if variation.color_id:
        return variation.color
    return canonical_color(variation.label)


def publish_draft(draft, *, user=None):
    """Create the live Product, gallery and variants. Supplier price is never copied."""
    _validate(draft)
    settings_obj = ImporterSettings.load()
    images = _publishable_images(draft)
    main_asset = draft.main_media if draft.main_media in images else images[0]
    gallery = [asset for asset in images if asset.pk != main_asset.pk]
    # Publishing is itself the reviewer's decision, so an explicit Approve click
    # is no longer mandatory. Record the approval time for the audit trail.
    approved_now = draft.approved_at is None
    if approved_now:
        draft.approved_at = timezone.now()

    with transaction.atomic():
        active_variations = list(draft.variations.filter(is_active=True))
        product = Product(
            name=draft.name.strip()[:200],
            category=draft.category,
            description=draft.description,
            short_description=(
                draft.short_description or draft.description[:255]
            ),
            material=draft.material,
            finish=draft.finish,
            color=draft.color if len(active_variations) < 2 else None,
            product_type=draft.product_type,
            included_pieces=draft.included_pieces,
            price=Decimal(draft.selling_price),
            quantity=0,
            is_new=True,
            is_active=True,
        )
        product.save()

        # Reference the immutable asset instead of re-uploading its bytes.
        product.main_image.name = main_asset.file.name
        product.save(update_fields=("main_image", "updated_at"))

        for asset in gallery:
            ProductImage.objects.create(
                product=product,
                image=asset.file.name,
                alt_text=draft.name[:200],
            )

        variants = []
        for variation in draft.variations.filter(is_active=True):
            color = _variant_color(variation)
            key = (color.pk if color else None, variation.size_id)
            variants.append((key, variation))

        seen = {}
        for key, variation in variants:
            if key in seen:
                previous = seen[key]
                previous.stock += variation.stock
                if variation.selling_price is not None:
                    previous.price_override = variation.selling_price
                previous.save(update_fields=("stock", "price_override", "updated_at"))
                continue
            variant = ProductVariant.objects.create(
                product=product,
                color=variation.color or _variant_color(variation),
                size=variation.size,
                stock=variation.stock if variation.stock is not None else settings_obj.default_stock,
                price_override=variation.selling_price,
                is_active=True,
            )
            seen[key] = variant

        if seen:
            product.quantity = 0
        else:
            product.quantity = settings_obj.default_stock
        product.save(update_fields=("quantity", "updated_at"))

        draft.published_product = product
        draft.status = ImportStatus.PUBLISHED
        draft.published_at = timezone.now()
        draft.failure_reason = ""
        update_fields = [
            "published_product",
            "status",
            "published_at",
            "failure_reason",
            "updated_at",
        ]
        if approved_now:
            update_fields.append("approved_at")
        draft.save(update_fields=update_fields)

        ImportLog.objects.create(
            message=draft.message,
            draft=draft,
            stage="publish",
            level="info",
            text=f"Published as product #{product.pk} ({product.sku}).",
            detail={"product_id": product.pk, "user_id": getattr(user, "pk", None)},
        )
    return product


def reject_draft(draft):
    if draft.published_product_id:
        raise PublishError("Published products cannot be rejected from the importer.")
    draft.is_rejected = True
    draft.rejected_at = timezone.now()
    draft.approved_at = None
    draft.save(
        update_fields=("is_rejected", "rejected_at", "approved_at", "updated_at")
    )
    ImportLog.objects.create(
        message=draft.message,
        draft=draft,
        stage="review",
        level="info",
        text="Draft rejected by reviewer.",
    )
    return draft


def restore_draft(draft):
    draft.is_rejected = False
    draft.rejected_at = None
    draft.save(update_fields=("is_rejected", "rejected_at", "updated_at"))
    return draft
