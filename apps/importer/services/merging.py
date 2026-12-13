"""Fold follow-up supplier messages into the draft they belong to.

Suppliers usually post the photos first and then send the description and
price as a separate forwarded message (sometimes the other way around).
Without merging, the description becomes an extra "no photo" draft. These
helpers attach that text to the recent media draft instead.

Only messages forwarded from the same supplier chat are merged: a note typed
by the shop owner can never hijack a draft.
"""
from datetime import timedelta
from decimal import Decimal, InvalidOperation
import logging

from django.conf import settings
from django.utils import timezone

from ..models import ImportedProduct, ImportStatus, ImporterSettings
from .ai_extractor import AIExtractionError, is_configured
from .mapping import (
    apply_single_extraction,
    compute_missing_fields,
    fill_blank_fields,
    reextract_draft,
    refresh_status,
)
from .pricing import apply_pricing, resolve_price
from .text_extraction import parse_supplier_text

logger = logging.getLogger(__name__)

# Drafts that have not been approved, rejected or published yet.
UNDECIDED_STATUSES = (
    ImportStatus.RECEIVED,
    ImportStatus.PROCESSING,
    ImportStatus.NEEDS_REVIEW,
    ImportStatus.MISSING_PRICE,
    ImportStatus.FAILED,
)

# A draft is considered "untouched" (safe to re-extract) when nobody edited it.
FRESH_SECONDS = 10


def merge_window_minutes():
    try:
        return max(0, int(getattr(settings, "IMPORT_TEXT_MERGE_MINUTES", 15) or 0))
    except (TypeError, ValueError):
        return 15


def merge_cutoff():
    return timezone.now() - timedelta(minutes=merge_window_minutes())


def find_recent_media_draft(origin_chat_id, *, exclude_pk=None):
    """Newest undecided draft with photos from the same forwarded chat."""
    minutes = merge_window_minutes()
    if not origin_chat_id or not minutes:
        return None
    queryset = ImportedProduct.objects.filter(
        source_chat_id=origin_chat_id,
        created_at__gte=merge_cutoff(),
        is_rejected=False,
        approved_at__isnull=True,
        published_at__isnull=True,
        status__in=UNDECIDED_STATUSES,
        photo_assets__isnull=False,
    ).distinct().order_by("-created_at")
    if exclude_pk:
        queryset = queryset.exclude(pk=exclude_pk)
    return queryset.first()


def find_recent_text_draft(origin_chat_id, *, exclude_pk=None):
    """Newest undecided text-only draft from the same forwarded chat."""
    minutes = merge_window_minutes()
    if not origin_chat_id or not minutes:
        return None
    queryset = ImportedProduct.objects.filter(
        source_chat_id=origin_chat_id,
        created_at__gte=merge_cutoff(),
        is_rejected=False,
        approved_at__isnull=True,
        published_at__isnull=True,
        status__in=UNDECIDED_STATUSES,
    ).filter(photo_assets__isnull=True).distinct().order_by("-created_at")
    if exclude_pk:
        queryset = queryset.exclude(pk=exclude_pk)
    return queryset.first()


def _text_price(text):
    """Best-effort supplier price from a single follow-up message."""
    try:
        resolved = resolve_price(text=text or "", margin=0, threshold=0.0)
    except Exception:  # pricing must never break message intake
        logger.exception("Price detection failed while checking a merge")
        return None
    return resolved.amount


def should_merge_text(draft, text):
    """Refuse to glue a different product's details onto an existing draft.

    The common failure is forwarding product A (photos + 35 MAD) and then
    product B (text + 45 MAD) within the merge window: the old rule appended
    B to A, producing mixed names, photos and prices. When both sides carry a
    price, different prices mean different products. Returns ``(allowed, reason)``.
    """
    incoming = _text_price(text)
    if incoming is None or draft.supplier_price is None:
        return True, ""
    try:
        existing = Decimal(str(draft.supplier_price))
        new = Decimal(str(incoming))
    except (InvalidOperation, TypeError, ValueError):
        return True, ""
    if abs(existing - new) < Decimal("0.01"):
        return True, ""
    return False, f"different supplier price {new:g} vs draft {existing:g}"


def _join(existing, text):
    existing = (existing or "").strip()
    text = (text or "").strip()
    if not text:
        return existing
    if not existing:
        return text
    if text in existing:
        return existing
    return f"{existing}\n\n{text}"


def _is_fresh(draft):
    try:
        age = (draft.updated_at - draft.created_at).total_seconds()
    except TypeError:
        return False
    return age <= FRESH_SECONDS


def merge_text_into_draft(draft, text, *, force_reextract=False):
    """Append text to a draft, parse its price and refresh its status."""
    text = (text or "").strip()
    if not text:
        return draft

    was_fresh = _is_fresh(draft)
    draft.source_text = _join(draft.source_text, text)

    settings_obj = ImporterSettings.load()
    resolved = resolve_price(
        text=draft.source_text,
        margin=settings_obj.profit_margin,
        threshold=settings_obj.price_confidence_threshold,
    )
    if resolved.amount is not None and (
        draft.supplier_price is None or not draft.price_is_manual
    ):
        apply_pricing(draft, resolved, settings_obj.profit_margin)

    offline = parse_supplier_text(draft.source_text)
    ai_reextracted = False
    if (was_fresh or force_reextract) and settings_obj.ai_enabled and is_configured():
        try:
            reextract_draft(draft)
            ai_reextracted = True
        except (AIExtractionError, ValueError) as exc:
            logger.warning(
                "Merged text but AI re-extraction failed for draft #%s: %s",
                draft.pk,
                exc,
            )
    if not ai_reextracted and offline:
        # Without AI (or when it failed) the merged text must still fill the
        # empty fields, and the generated English description never contains
        # the supplier price.
        fill_blank_fields(draft, offline)

    draft.missing_fields = compute_missing_fields(draft)
    refresh_status(draft)
    draft.save()
    return draft


def absorb_media(message, originals, source_text, *, extraction=None, ai_model=""):
    """Attach photos to a recent text-only draft instead of creating a new one."""
    draft = find_recent_text_draft(message.origin_chat_id)
    if draft is None:
        return None
    images = [asset for asset in originals if asset.is_image]
    if images:
        draft.photo_assets.set(images)
        if draft.main_media_id is None:
            draft.main_media = images[0]
    draft.message = message
    draft.failure_reason = ""

    products = (extraction or {}).get("products") or []
    if extraction and len(products) == 1:
        try:
            return apply_single_extraction(
                draft,
                extraction,
                images,
                source_text=source_text,
                ai_model=ai_model,
            )
        except ValueError as exc:
            logger.warning("Could not absorb photos into draft #%s: %s", draft.pk, exc)

    merge_text_into_draft(draft, source_text, force_reextract=True)
    return draft
