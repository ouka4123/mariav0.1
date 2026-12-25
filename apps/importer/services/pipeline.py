"""End-to-end processing of one forwarded post or forwarded album."""
from datetime import timedelta
import logging

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ..models import (
    ImportedProduct,
    ImportJob,
    ImportLog,
    ImporterSettings,
    ImportStatus,
    IntakeStatus,
    JobStatus,
    MediaAsset,
    MediaKind,
    TelegramMessage,
)
from .ai_extractor import AIExtractionError, extract, is_configured
from .duplicates import run_duplicate_checks
from . import learning
from .mapping import build_drafts, compute_missing_fields, fallback_draft, refresh_status, sync_detected_variations
from .media import (
    dedupe_assets,
    image_assets_for_ai,
    store_message_media,
)
from .merging import absorb_media, find_recent_text_draft, merge_text_into_draft, should_merge_text
from .notifications import notify_failure, notify_processing_complete
from .telegram_parse import combined_text
from .text_extraction import parse_supplier_text, parse_supplier_text_products
from .extraction_compare import combine_extractions

logger = logging.getLogger(__name__)


class ProcessingError(RuntimeError):
    pass


def log(message, stage, level, text, *, draft=None, detail=None):
    return ImportLog.objects.create(
        message=message,
        draft=draft,
        stage=stage,
        level=level,
        text=text,
        detail=detail or {},
    )


def _pending_text_messages(message):
    """Text-only messages still waiting for their photo/album, same supplier."""
    minutes = int(getattr(settings, "IMPORT_TEXT_MERGE_MINUTES", 15) or 0)
    if not message.origin_chat_id or minutes <= 0:
        return []
    cutoff = timezone.now() - timedelta(minutes=minutes)
    candidates = TelegramMessage.objects.filter(
        chat_id=message.chat_id,
        origin_chat_id=message.origin_chat_id,
        intake_status=IntakeStatus.RECEIVED,
        created_at__gte=cutoff,
    ).exclude(pk=message.pk).order_by("message_id")
    return [
        item
        for item in candidates
        if not item.media and (item.text or item.caption)
    ]


def _group_messages(message):
    if message.media_group_id:
        siblings = list(
            TelegramMessage.objects.filter(
                chat_id=message.chat_id,
                media_group_id=message.media_group_id,
            ).order_by("message_id")
        )
        group = siblings or [message]
    else:
        group = [message]
    # Details sent just before the photos belong to the same product.
    if any(item.media for item in group):
        known = {item.pk for item in group}
        group.extend(
            item for item in _pending_text_messages(message) if item.pk not in known
        )
    return group


def _mark_processed(messages, canonical):
    now = timezone.now()
    ids = [item.pk for item in messages]
    TelegramMessage.objects.filter(pk__in=ids).update(
        intake_status=IntakeStatus.PROCESSED,
        processed_at=now,
        error="",
    )
    ImportJob.objects.filter(
        message_id__in=ids,
        status__in=(JobStatus.PENDING, JobStatus.RETRY),
    ).update(status=JobStatus.CANCELLED, finished_at=now)


def _attach_late_album_media(message, drafts):
    """A sibling arriving after the album was processed joins existing drafts."""
    from .media import store_message_media as _store

    assets = _store(message)
    images = [asset for asset in assets if asset.is_image]
    if not images:
        return
    for draft in drafts:
        existing_ids = set(draft.photo_assets.values_list("id", flat=True))
        for asset in images:
            if asset.pk not in existing_ids:
                draft.photo_assets.add(asset)
        if draft.main_media_id is None:
            draft.main_media = images[0]
            draft.save(update_fields=("main_media", "updated_at"))


def _auto_detect_variations(draft):
    """Suggest colour variations for multi-photo posts (no AI required)."""
    images = draft.photo_assets.filter(
        kind__in=(MediaKind.ORIGINAL_PHOTO, MediaKind.CROPPED)
    ).count()
    if images < 3:
        return []
    try:
        detected = sync_detected_variations(draft)
    except Exception as exc:  # detection must never break an import
        logger.warning("Colour detection failed for draft #%s: %s", draft.pk, exc)
        return []
    if detected:
        log(
            draft.message,
            "variations",
            "info",
            f"{len(detected)} colour variation(s) suggested from the photos.",
            draft=draft,
        )
    return detected


def _offline_is_complete(extraction):
    """True when the offline parse already has a name and price per product."""
    products = (extraction or {}).get("products") or []
    if not products:
        return False
    for product in products:
        price = (product.get("supplier_price") or {}).get("raw")
        if not product.get("name") or not price:
            return False
    return True


def _try_auto_publish(drafts):
    """Publish only fully-ready drafts when the reviewer enabled auto-publish."""
    from .notifications import notify_published
    from .publishing import PublishError, missing_requirements, publish_draft

    for draft in drafts:
        missing = missing_requirements(draft)
        if missing:
            log(
                draft.message,
                "publish",
                "info",
                "Auto-publish skipped: " + ", ".join(missing) + ".",
                draft=draft,
            )
            continue
        try:
            product = publish_draft(draft)
        except PublishError as exc:
            log(
                draft.message,
                "publish",
                "warning",
                f"Auto-publish failed: {exc}",
                draft=draft,
            )
            continue
        log(
            draft.message,
            "publish",
            "info",
            f"Auto-published as product #{product.pk}.",
            draft=draft,
        )
        notify_published(draft, product)


def process_message(message):
    """Process a Telegram message (and album siblings) immediately.

    This function is idempotent: retries never create a second set of drafts
    for a message that already produced some.
    """
    now = timezone.now()
    claimed = TelegramMessage.objects.filter(
        pk=message.pk,
        intake_status__in=(IntakeStatus.RECEIVED, IntakeStatus.FAILED),
    ).update(
        intake_status=IntakeStatus.PROCESSING,
        processing_started_at=now,
        attempts=message.attempts + 1,
    )
    if not claimed:
        message.refresh_from_db()
        if message.intake_status == IntakeStatus.PROCESSED:
            return list(ImportedProduct.objects.filter(message=message))
        raise ProcessingError("This message is already being processed.")
    message.refresh_from_db()

    group = _group_messages(message)
    media_messages = [item for item in group if item.media]
    canonical = min(media_messages or group, key=lambda item: item.message_id)
    existing_drafts = list(
        ImportedProduct.objects.filter(message__in=group).distinct()
    )

    try:
        if existing_drafts:
            _attach_late_album_media(message, existing_drafts)
            pending_text = combined_text(
                [item for item in group if not item.media]
            )
            if pending_text:
                for draft in existing_drafts:
                    merge_text_into_draft(draft, pending_text)
            _mark_processed(group, canonical)
            log(
                message,
                "process",
                "info",
                "Late album item attached to the existing draft(s).",
            )
            return existing_drafts

        for item in group:
            if item.pk == message.pk or item.intake_status in (
                IntakeStatus.RECEIVED,
                IntakeStatus.FAILED,
            ):
                store_message_media(item)

        originals = list(
            MediaAsset.objects.filter(
                message__in=group,
                kind__in=(MediaKind.ORIGINAL_PHOTO, MediaKind.VIDEO_THUMBNAIL),
            ).order_by("message__message_id", "position", "id")
        )
        source_text = combined_text(group)
        if not originals and not source_text:
            raise ProcessingError(
                "The forwarded message contained no usable text, photo or video."
            )

        # Photos arriving after a text-only draft absorb that draft instead of
        # creating a second, empty one.
        text_draft = find_recent_text_draft(message.origin_chat_id) if originals else None
        if text_draft is not None:
            allowed, reason = should_merge_text(text_draft, source_text)
            if not allowed:
                log(
                    message,
                    "merge",
                    "info",
                    f"Photos kept as a new draft: {reason}.",
                )
                text_draft = None
        if text_draft is not None:
            source_text = "\n\n".join(
                part.strip()
                for part in (text_draft.source_text, source_text)
                if part and part.strip()
            )

        settings_obj = ImporterSettings.load()
        extraction = None
        ai_model = ""
        image_assets = dedupe_assets(
            [asset for asset in originals if asset.is_image]
        )[: getattr(settings, "IMPORT_AI_MAX_IMAGES", 6)]
        offline_extraction = parse_supplier_text_products(source_text) or parse_supplier_text(source_text)

        skip_ai_for_text = (
            not image_assets
            and offline_extraction
            and getattr(settings, "IMPORT_AI_SKIP_TEXT", True)
            and _offline_is_complete(offline_extraction)
        )

        if skip_ai_for_text:
            extraction = offline_extraction
            log(
                message,
                "ai",
                "info",
                "Caption parsed offline and complete; skipped the AI call to save tokens.",
            )
        elif settings_obj.ai_enabled and is_configured():
            try:
                extraction = extract(source_text, image_assets)
                ai_model = getattr(settings, "GEMINI_MODEL", "")
                log(
                    message,
                    "ai",
                    "info",
                    "AI extraction completed.",
                    detail={
                        "grouping_type": extraction.get("grouping_type"),
                        "products": len(extraction.get("products") or []),
                    },
                )
                if offline_extraction:
                    extraction = combine_extractions(
                        extraction, offline_extraction
                    )
                    log(
                        message,
                        "ai",
                        "info",
                        "Merged AI with the offline caption parser.",
                        detail={"notes": extraction.get("notes", "")[:300]},
                    )
            except AIExtractionError as exc:
                log(message, "ai", "warning", f"AI extraction failed: {exc}")
        elif not settings_obj.ai_enabled:
            log(message, "ai", "info", "AI extraction is disabled in settings.")
        else:
            log(
                message,
                "ai",
                "warning",
                "AI extraction skipped: GEMINI_API_KEY is not configured.",
            )

        # No AI key (or AI returned nothing): parse the caption text offline so
        # the draft still gets a name, material, pieces and a clean description.
        if not (extraction and extraction.get("products")):
            extraction = offline_extraction
            if extraction:
                log(
                    message,
                    "ai",
                    "info",
                    "Caption parsed offline (no AI key required).",
                    detail={"grouping_type": extraction.get("grouping_type")},
                )

        with transaction.atomic():
            absorbed = None
            if text_draft is not None:
                absorbed = absorb_media(
                    message,
                    originals,
                    source_text,
                    extraction=extraction,
                    ai_model=ai_model,
                )
            if absorbed is not None:
                drafts = [absorbed]
            elif extraction and extraction.get("products"):
                drafts = build_drafts(
                    canonical,
                    extraction,
                    originals,
                    source_text=source_text,
                    ai_model=ai_model,
                )
            else:
                drafts = [
                    fallback_draft(
                        canonical,
                        originals,
                        source_text=source_text,
                        error="AI extraction unavailable; manual review required.",
                    )
                ]

        # Words the seller taught us by correcting earlier drafts. Skipped for
        # multi-product captions, where one text describes several items.
        if len(drafts) == 1 and drafts[0].pk and learning.apply(drafts[0]):
            drafts[0].missing_fields = compute_missing_fields(drafts[0])
            drafts[0].save()

        for draft in drafts:
            run_duplicate_checks(draft)
            _auto_detect_variations(draft)
            log(
                draft.message,
                "duplicates",
                "info",
                f"Duplicate flags: {draft.duplicate_count}",
                draft=draft,
            )

        if settings_obj.auto_publish:
            _try_auto_publish(drafts)

        _mark_processed(group, canonical)
        log(
            message,
            "process",
            "info",
            f"Created {len(drafts)} draft(s).",
            detail={"draft_ids": [draft.pk for draft in drafts]},
        )
        notify_processing_complete(canonical, drafts)
        return drafts
    except Exception as exc:
        TelegramMessage.objects.filter(pk__in=[item.pk for item in group]).update(
            intake_status=IntakeStatus.FAILED,
            error=str(exc)[:2000],
        )
        # Make an unrecoverable processing failure visible in the dashboard
        # without touching anything already published or rejected.
        ImportedProduct.objects.filter(message__in=group).exclude(
            status=ImportStatus.PUBLISHED
        ).exclude(is_rejected=True).update(
            status=ImportStatus.FAILED,
            failure_reason=str(exc)[:2000],
        )
        log(message, "process", "error", f"Processing failed: {exc}")
        notify_failure(canonical, str(exc))
        raise


def reapprove_after_edit(draft):
    """Recompute status/missing fields after manual edits (no save)."""
    from .mapping import compute_missing_fields

    if draft.pk:
        draft.missing_fields = compute_missing_fields(draft)
    refresh_status(draft)
    return draft
