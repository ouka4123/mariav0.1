"""Turn a raw Telegram update into a durable, deduplicated import work item."""
from datetime import timedelta
import logging

from django.conf import settings
from django.utils import timezone

from ..models import (
    ImportJob,
    ImportLog,
    IntakeStatus,
    SupplierChannel,
    TelegramMessage,
)
from .merging import find_recent_media_draft, merge_text_into_draft, should_merge_text
from .telegram_parse import parse_update

logger = logging.getLogger(__name__)


def owner_user_ids():
    raw = getattr(settings, "TELEGRAM_OWNER_USER_IDS", []) or []
    if isinstance(raw, str):
        raw = raw.split(",")
    ids = set()
    for value in raw:
        try:
            ids.add(int(str(value).strip()))
        except (TypeError, ValueError):
            continue
    return ids


def owner_chat_id():
    value = getattr(settings, "TELEGRAM_OWNER_CHAT_ID", "")
    try:
        return int(str(value).strip()) if value else None
    except (TypeError, ValueError):
        return None


def is_authorized(parsed):
    """Only the shop owner may feed the bot, and only in a private chat."""
    if parsed is None:
        return False
    if parsed.chat_type and parsed.chat_type != "private":
        return False
    owner_chat = owner_chat_id()
    allowed = owner_user_ids()
    if owner_chat is None and not allowed:
        return False
    if owner_chat is not None and parsed.chat_id != owner_chat:
        return False
    if allowed and parsed.sender_user_id not in allowed:
        return False
    return True


def _upsert_channel(parsed):
    if not parsed.origin_chat_id:
        return None
    channel, created = SupplierChannel.objects.get_or_create(
        telegram_chat_id=parsed.origin_chat_id,
        defaults={
            "username": parsed.origin_chat_username[:150],
            "title": parsed.origin_chat_title[:255],
            "is_private": not bool(parsed.origin_chat_username),
        },
    )
    updates = []
    if parsed.origin_chat_username and channel.username != parsed.origin_chat_username:
        channel.username = parsed.origin_chat_username[:150]
        updates.append("username")
    if parsed.origin_chat_title and channel.title != parsed.origin_chat_title:
        channel.title = parsed.origin_chat_title[:255]
        updates.append("title")
    channel.last_seen_at = timezone.now()
    updates.append("last_seen_at")
    if updates:
        channel.save(update_fields=updates)
    if created:
        logger.info("New supplier channel: %s", channel)
    return channel


def ingest_update(update):
    """Create a ``TelegramMessage`` + ``ImportJob`` once per Telegram message.

    Returns ``(message, created)`` or ``(None, reason)`` when ignored.
    """
    from .assistant import handle_update

    if handle_update(update):
        return None, False
    parsed = parse_update(update)
    if parsed is None:
        return None, "ignored_update_type"
    if not is_authorized(parsed):
        logger.warning(
            "Ignored Telegram update from unauthorized chat/user %s/%s",
            parsed.chat_id,
            parsed.sender_user_id,
        )
        return None, "unauthorized"
    if not parsed.chat_id or not parsed.message_id:
        return None, "missing_ids"

    if parsed.update_id:
        existing = TelegramMessage.objects.filter(update_id=parsed.update_id).first()
        if existing:
            return existing, False

    channel = _upsert_channel(parsed)
    now = timezone.now()

    # A description sent as its own forwarded message joins the recent photo
    # draft from the same supplier chat instead of becoming an empty draft.
    text_only = not parsed.media and bool(parsed.text)
    merge_target = None
    merge_block_reason = ""
    if text_only and parsed.origin_chat_id:
        merge_target = find_recent_media_draft(parsed.origin_chat_id)
        if merge_target is not None:
            allowed, merge_block_reason = should_merge_text(
                merge_target, parsed.text
            )
            if not allowed:
                merge_target = None

    if parsed.media_group_id:
        delay = int(getattr(settings, "IMPORT_ALBUM_SETTLE_SECONDS", 3) or 0)
    elif text_only and parsed.origin_chat_id:
        # Wait briefly so a photo/album sent right after the details can absorb
        # the text into one draft.
        delay = int(getattr(settings, "IMPORT_TEXT_SETTLE_SECONDS", 25) or 0)
    else:
        delay = 0
    scheduled_at = now + timedelta(seconds=max(0, delay))
    if merge_target is not None:
        scheduled_at = now

    message, created = TelegramMessage.objects.get_or_create(
        chat_id=parsed.chat_id,
        message_id=parsed.message_id,
        defaults={
            "update_id": parsed.update_id,
            "media_group_id": parsed.media_group_id,
            "sender_user_id": parsed.sender_user_id,
            "chat_type": parsed.chat_type,
            "is_forwarded": parsed.is_forwarded,
            "forward_origin_present": parsed.forward_origin_present,
            "forward_origin_type": parsed.forward_origin_type,
            "origin_chat_id": parsed.origin_chat_id,
            "origin_chat_username": parsed.origin_chat_username[:150],
            "origin_chat_title": parsed.origin_chat_title[:255],
            "origin_message_id": parsed.origin_message_id,
            "origin_message_date": parsed.origin_message_date,
            "origin_sender_name": parsed.origin_sender_name[:255],
            "text": parsed.text,
            "caption": parsed.caption,
            "media": parsed.media,
            "raw_payload": parsed.raw,
            "source_url": parsed.source_url,
            "source_url_kind": parsed.source_url_kind,
            "intake_status": (
                IntakeStatus.PROCESSED
                if merge_target is not None
                else IntakeStatus.RECEIVED
            ),
            "scheduled_at": scheduled_at,
        },
    )
    if not created:
        return message, False

    if merge_target is not None:
        message.processed_at = now
        message.save(update_fields=("processed_at", "updated_at"))
        merge_text_into_draft(merge_target, parsed.text)
        ImportLog.objects.create(
            message=message,
            draft=merge_target,
            stage="merge",
            level="info",
            text="Follow-up description merged into this draft.",
            detail={"merged_into": merge_target.pk},
        )
        return message, False

    if merge_block_reason:
        ImportLog.objects.create(
            message=message,
            stage="merge",
            level="info",
            text=f"Kept as a separate draft: {merge_block_reason}.",
            detail={"reason": merge_block_reason},
        )

    ImportJob.objects.create(
        message=message,
        stage="process",
        scheduled_at=scheduled_at,
    )
    ImportLog.objects.create(
        message=message,
        stage="ingest",
        level="info",
        text="Telegram message received.",
        detail={
            "media_group_id": parsed.media_group_id,
            "forward_origin": parsed.forward_origin_present,
            "source_url_kind": parsed.source_url_kind,
            "channel": channel.title if channel else "",
            "media_count": len(parsed.media),
        },
    )
    return message, True
