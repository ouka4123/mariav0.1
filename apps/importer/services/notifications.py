"""Owner notifications. Notification failures never break an import."""
import logging

from django.conf import settings

from .telegram_client import TelegramError, send_message

logger = logging.getLogger(__name__)


def _owner_chat(message=None):
    configured = str(getattr(settings, "TELEGRAM_OWNER_CHAT_ID", "") or "").strip()
    if configured:
        try:
            return int(configured)
        except ValueError:
            pass
    return getattr(message, "chat_id", None)


def _dashboard_url(path=""):
    base = (getattr(settings, "SITE_BASE_URL", "") or "").rstrip("/")
    if not base:
        return ""
    return f"{base}/dashboard/imports/{path}"


def _send(message, text):
    chat_id = _owner_chat(message)
    if not chat_id:
        logger.info("No owner chat id configured; skipping notification.")
        return False
    try:
        send_message(chat_id, text)
        return True
    except (TelegramError, Exception) as exc:
        logger.warning("Could not send Telegram notification: %s", exc)
        return False


def notify_processing_complete(message, drafts):
    from ..models import ImporterSettings

    currency = ImporterSettings.load().currency
    drafts = list(drafts)
    if not drafts:
        text = "Import failed: no product draft could be created."
    else:
        lines = [f"Processed {len(drafts)} draft(s) from {message.source_channel}."]
        for draft in drafts[:8]:
            price = (
                f"{draft.supplier_price} {currency}"
                if draft.supplier_price is not None
                else "price missing"
            )
            lines.append(
                f"• {draft.display_name} — {draft.get_status_display()} — {price}"
            )
        if len(drafts) > 8:
            lines.append(f"…and {len(drafts) - 8} more.")
        text = "\n".join(lines)
    if message.source_url:
        text += f"\nSource: {message.source_url}"
    url = _dashboard_url()
    if url:
        text += f"\nDashboard: {url}"
    sent = _send(message, text)
    if sent:
        _send_follow_ups(message, drafts[:8])
    return sent


def _send_follow_ups(message, drafts):
    from .assistant import follow_up

    for draft in drafts:
        try:
            follow_up(_owner_chat(message), draft)
        except Exception as exc:
            logger.warning("Could not send draft buttons: %s", exc)


def notify_published(draft, product):
    text = f"Published: {product.name}\nPrice: {product.current_price} MAD"
    if draft.source_url:
        text += f"\nSource: {draft.source_url}"
    url = _dashboard_url(f"{draft.pk}/")
    if url:
        text += f"\nDraft: {url}"
    return _send(draft.message, text)


def notify_failure(message, reason):
    text = "Import failed.\n"
    if message:
        text += f"Source: {message.source_channel}\n"
        if message.source_url:
            text += f"{message.source_url}\n"
    text += f"Reason: {reason}"
    return _send(message, text[:3900])
