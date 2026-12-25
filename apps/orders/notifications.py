"""Staff alerts for new orders: email + Telegram.

Both channels are best-effort. Any failure is logged and swallowed so a
misconfigured SMTP server or Telegram token can never break checkout.
"""
import logging

from django.conf import settings
from django.core.mail import send_mail
from django.urls import reverse

from apps.importer.services.telegram_client import send_message

logger = logging.getLogger(__name__)


def _order_lines(order):
    lines = [
        f"New order {order.order_number}: {order.total:.2f} MAD",
        f"Customer: {order.full_name}",
        f"Phone: {order.phone}",
        f"City: {order.city}",
        f"Address: {order.address}",
        f"Payment: {order.get_payment_method_display()}",
        "",
        "Items:",
    ]
    for item in order.items.all():
        label = item.product_name
        if item.variant_label:
            label += f" ({item.variant_label})"
        lines.append(
            f"- {item.quantity} x {label} = {item.line_total:.2f} MAD"
        )
    if order.notes:
        lines.extend(["", f"Notes: {order.notes}"])
    base = (getattr(settings, "SITE_BASE_URL", "") or "").rstrip("/")
    if base:
        try:
            path = reverse("admin:orders_order_change", args=[order.pk])
            lines.extend(["", f"Admin: {base}{path}"])
        except Exception:  # pragma: no cover - URL conf always has admin here
            pass
    return "\n".join(lines)


def notify_new_order(order_id):
    """Send new-order alerts for ``order_id`` on every configured channel.

    Never raises: returns a tuple of booleans ``(email_sent, telegram_sent)``.
    """
    from .models import Order

    try:
        order = Order.objects.prefetch_related("items").filter(pk=order_id).first()
    except Exception as exc:  # pragma: no cover - DB outage
        logger.warning("Could not load order %s for notification: %s", order_id, exc)
        return False, False
    if order is None:
        return False, False

    try:
        text = _order_lines(order)
    except Exception as exc:
        logger.warning("Could not format order %s for notification: %s", order_id, exc)
        return False, False
    email_sent = _send_email(order, text)
    telegram_sent = _send_telegram(text)
    return email_sent, telegram_sent


def _send_email(order, text):
    recipients = [
        str(address).strip()
        for address in (getattr(settings, "ORDER_NOTIFICATION_EMAILS", []) or [])
        if str(address).strip()
    ]
    if not recipients:
        logger.info("ORDER_NOTIFICATION_EMAILS is empty; skipping email alert.")
        return False
    try:
        send_mail(
            f"New order {order.order_number} - {order.total:.2f} MAD",
            text,
            getattr(settings, "DEFAULT_FROM_EMAIL", None),
            recipients,
            fail_silently=False,
        )
        return True
    except Exception as exc:
        logger.warning("Could not send new-order email alert: %s", exc)
        return False


def _send_telegram(text):
    chat_id = str(getattr(settings, "TELEGRAM_OWNER_CHAT_ID", "") or "").strip()
    if not chat_id:
        logger.info("TELEGRAM_OWNER_CHAT_ID is empty; skipping Telegram alert.")
        return False
    try:
        try:
            chat_id = int(chat_id)
        except ValueError:
            pass
        send_message(chat_id, text)
        return True
    except Exception as exc:
        logger.warning("Could not send new-order Telegram alert: %s", exc)
        return False
