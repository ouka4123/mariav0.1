"""Duplicate detection. Flags only; never deletes or merges automatically."""
import logging
import re

from apps.products.models import Product

from ..models import (
    DuplicateFlag,
    DuplicateReason,
    DuplicateReview,
    ImportedProduct,
    MediaAsset,
)
from .hashing import hamming_distance

logger = logging.getLogger(__name__)

PERCEPTUAL_DISTANCE = 6
SIMILARITY_THRESHOLD = 0.72


def _flag(draft, *, reason, matched_draft=None, matched_product=None,
          score=None, details=None):
    if matched_draft and matched_draft.pk == draft.pk:
        return None
    if matched_draft:
        reverse = DuplicateFlag.objects.filter(
            draft=matched_draft,
            matched_draft=draft,
            reason=reason,
            review_status=DuplicateReview.PENDING,
        ).exists()
        if reverse:
            return None
        exists = DuplicateFlag.objects.filter(
            draft=draft,
            matched_draft=matched_draft,
            reason=reason,
            review_status=DuplicateReview.PENDING,
        ).exists()
        if exists:
            return None
    if matched_product:
        exists = DuplicateFlag.objects.filter(
            draft=draft,
            matched_product=matched_product,
            reason=reason,
            review_status=DuplicateReview.PENDING,
        ).exists()
        if exists:
            return None
    return DuplicateFlag.objects.create(
        draft=draft,
        matched_draft=matched_draft,
        matched_product=matched_product,
        reason=reason,
        score=score,
        details=details or {},
    )


def _other_drafts_for_asset(draft, asset):
    drafts = set(asset.drafts.exclude(pk=draft.pk))
    if asset.draft_id and asset.draft_id != draft.pk:
        drafts.add(asset.draft)
    return [item for item in drafts if item and item.message_id != draft.message_id]


def check_media_duplicates(draft):
    assets = list(
        draft.photo_assets.filter(
            kind__in=(
                "original_photo",
                "cropped",
                "ensemble_piece",
                "external_selected",
            )
        )
    )
    if not assets:
        return 0
    created = 0
    hashes = [asset.sha256 for asset in assets if asset.sha256]
    if hashes:
        candidates = (
            MediaAsset.objects.filter(sha256__in=hashes)
            .exclude(pk__in=[asset.pk for asset in assets])
            .prefetch_related("drafts")
            .select_related("draft")[:200]
        )
        for candidate in candidates:
            for other in _other_drafts_for_asset(draft, candidate):
                flag = _flag(
                    draft,
                    matched_draft=other,
                    reason=DuplicateReason.MEDIA_HASH,
                    score=1.0,
                    details={"sha256": candidate.sha256},
                )
                created += bool(flag)

    dhashes = [asset.dhash for asset in assets if asset.dhash]
    if dhashes:
        recent = (
            MediaAsset.objects.exclude(dhash="")
            .exclude(pk__in=[asset.pk for asset in assets])
            .prefetch_related("drafts")
            .select_related("draft")
            .order_by("-created_at")[:400]
        )
        for candidate in recent:
            for digest in dhashes:
                distance = hamming_distance(digest, candidate.dhash)
                if distance > PERCEPTUAL_DISTANCE:
                    continue
                for other in _other_drafts_for_asset(draft, candidate):
                    flag = _flag(
                        draft,
                        matched_draft=other,
                        reason=DuplicateReason.PERCEPTUAL_HASH,
                        score=1 - (distance / 64),
                        details={"distance": distance},
                    )
                    created += bool(flag)
    return created


def _tokens(name):
    return {
        token
        for token in re.findall(r"[a-z0-9]+", (name or "").lower())
        if len(token) > 2 and token not in {"the", "and", "with", "for", "set"}
    }


def _similarity(first, second):
    left, right = _tokens(first), _tokens(second)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def check_product_similarity(draft):
    if not draft.name:
        return 0
    created = 0
    drafts = (
        ImportedProduct.objects.exclude(pk=draft.pk)
        .exclude(message_id=draft.message_id)
        .exclude(is_rejected=True)
        .select_related("category")[:200]
    )
    for other in drafts:
        score = _similarity(draft.name, other.name)
        if score >= SIMILARITY_THRESHOLD and (
            not draft.category_id
            or not other.category_id
            or draft.category_id == other.category_id
        ):
            flag = _flag(
                draft,
                matched_draft=other,
                reason=DuplicateReason.PRODUCT_SIMILARITY,
                score=score,
            )
            created += bool(flag)

    if draft.category_id:
        products = Product.objects.filter(
            category_id=draft.category_id
        ).order_by("-created_at")[:200]
        for product in products:
            score = _similarity(draft.name, product.name)
            if score >= SIMILARITY_THRESHOLD:
                flag = _flag(
                    draft,
                    matched_product=product,
                    reason=DuplicateReason.PRODUCT_SIMILARITY,
                    score=score,
                )
                created += bool(flag)
    return created


def check_telegram_identity(draft):
    """Flag drafts that point at the same original supplier message.

    A copied post loses ``forward_origin``; when Telegram still reports the
    original chat/message, two drafts can represent the same source. This is a
    flag only: the reviewer decides what to keep.
    """
    if not draft.source_chat_id or not draft.source_message_id:
        return 0
    others = (
        ImportedProduct.objects.filter(
            source_chat_id=draft.source_chat_id,
            source_message_id=draft.source_message_id,
        )
        .exclude(pk=draft.pk)
        .exclude(message_id=draft.message_id)[:5]
    )
    created = 0
    for other in others:
        flag = _flag(
            draft,
            matched_draft=other,
            reason=DuplicateReason.TELEGRAM_IDENTITY,
            score=1.0,
            details={
                "source_chat_id": draft.source_chat_id,
                "source_message_id": draft.source_message_id,
            },
        )
        created += bool(flag)
    return created


def run_duplicate_checks(draft):
    try:
        return (
            check_telegram_identity(draft)
            + check_media_duplicates(draft)
            + check_product_similarity(draft)
        )
    except Exception as exc:  # duplicate detection must never break an import
        logger.warning("Duplicate check failed for draft %s: %s", draft.pk, exc)
        return 0
