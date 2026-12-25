"""Review drafts inside Telegram: buttons, questions and replies.

Stateless on purpose: the draft number travels in the button data or in the
question text, so nothing is lost when the bot restarts.
"""
import logging
import re
from decimal import Decimal

from apps.products.models import Category

from ..models import ImportedProduct, ImporterSettings, ImportStatus
from . import learning
from .mapping import compute_missing_fields, refresh_status
from .pricing import normalize_digits, recalculate_draft
from .publishing import PublishError, publish_draft, reject_draft
from .telegram_client import answer_callback, send_message

logger = logging.getLogger(__name__)

PRICE_Q = "What is the supplier price"
NAME_Q = "What is the new name"
_REF = re.compile(r"\(draft #(\d+)\)\s*$")
_PRICE = re.compile(r"^\s*(\d{1,6}(?:[.,]\d{1,2})?)\s*(?:dhs?|mad|درهم)?\s*$", re.I)


def _button(text, data):
    return {"text": text, "callback_data": data}


def keyboard(draft):
    pk = draft.pk
    return {"inline_keyboard": [
        [_button("✅ Publish", f"pub:{pk}"), _button("❌ Reject", f"rej:{pk}")],
        [_button("💰 Price", f"price:{pk}"), _button("✏️ Name", f"name:{pk}"),
         _button("🗂 Category", f"cats:{pk}")],
    ]}


def card(draft):
    currency = ImporterSettings.load().currency

    def money(value):
        return f"{value} {currency}" if value is not None else "?"

    category = draft.category.name if draft.category_id else "?"
    return (
        f"{draft.display_name}\nCategory: {category}\n"
        f"Supplier: {money(draft.supplier_price)} → Selling: {money(draft.selling_price)}\n"
        f"(draft #{draft.pk})"
    )


def send_card(chat_id, draft):
    send_message(chat_id, card(draft), reply_markup=keyboard(draft))


def ask(chat_id, question, draft):
    send_message(
        chat_id,
        f"{question} for “{draft.display_name}”? Reply to this message.\n(draft #{draft.pk})",
        reply_markup={"force_reply": True},
    )


def follow_up(chat_id, draft):
    """After an import: ask for a missing price, otherwise offer the buttons."""
    if draft.published_product_id or draft.is_rejected:
        return
    if draft.supplier_price is None or draft.needs_price_confirmation:
        ask(chat_id, PRICE_Q, draft)
    else:
        send_card(chat_id, draft)


def _is_owner(user_id, chat):
    """Fail closed: buttons never work unless an owner is configured."""
    from .ingest import owner_chat_id, owner_user_ids

    allowed, owner_chat = owner_user_ids(), owner_chat_id()
    if not allowed and owner_chat is None:
        return False
    if chat.get("type") != "private":
        return False
    if owner_chat is not None and chat.get("id") != owner_chat:
        return False
    return not allowed or user_id in allowed


def _open_draft(pk):
    draft = ImportedProduct.objects.filter(pk=pk).first()
    if draft is None:
        return None, "That draft no longer exists."
    if draft.published_product_id or draft.status == ImportStatus.PUBLISHED:
        return None, "Already published."
    if draft.is_rejected:
        return None, "That draft was rejected. Restore it on the website."
    return draft, ""


def _save(draft):
    draft.missing_fields = compute_missing_fields(draft)
    refresh_status(draft)
    draft.save()


def _on_button(query):
    chat = (query.get("message") or {}).get("chat") or {}
    if not _is_owner((query.get("from") or {}).get("id"), chat):
        return
    action, _, rest = str(query.get("data", "")).partition(":")
    pk, _, extra = rest.partition(":")
    if not pk.isdigit():
        return
    chat_id = chat["id"]
    try:
        answer_callback(query.get("id"))
    except Exception as exc:  # the button spinner is cosmetic
        logger.warning("Could not answer button press: %s", exc)
    draft, problem = _open_draft(int(pk))
    if draft is None:
        send_message(chat_id, problem)
        return
    if action == "pub":
        try:
            product = publish_draft(draft)
        except PublishError as exc:
            send_message(chat_id, f"Not published yet. {exc}")
            send_card(chat_id, draft)
        else:
            send_message(chat_id, f"✅ Published: {product.name} ({product.current_price} MAD)")
    elif action == "rej":
        reject_draft(draft)
        send_message(chat_id, f"❌ Rejected: {draft.display_name}")
    elif action == "price":
        ask(chat_id, PRICE_Q, draft)
    elif action == "name":
        ask(chat_id, NAME_Q, draft)
    elif action == "cats":
        rows = [[_button(c.name, f"cat:{draft.pk}:{c.pk}")] for c in Category.objects.all()[:30]]
        send_message(chat_id, "Choose the category:", reply_markup={"inline_keyboard": rows})
    elif action == "cat" and extra.isdigit():
        category = Category.objects.filter(pk=int(extra)).first()
        if category:
            before = learning.snapshot(draft)
            draft.category = category
            _save(draft)
            learning.record(draft, before)
            send_card(chat_id, draft)


def _on_reply(message):
    """Handle a reply to one of our questions. Returns True when consumed."""
    original = message.get("reply_to_message") or {}
    question = original.get("text") or ""
    ref = _REF.search(question)
    if not ref or not (original.get("from") or {}).get("is_bot"):
        return False
    if not question.startswith((PRICE_Q, NAME_Q)) or message.get("forward_origin"):
        return False
    chat = message.get("chat") or {}
    if not _is_owner((message.get("from") or {}).get("id"), chat):
        return False
    text = (message.get("text") or "").strip()
    if not text:
        return False
    draft, problem = _open_draft(int(ref.group(1)))
    if draft is None:
        send_message(chat["id"], problem)
        return True
    if question.startswith(PRICE_Q):
        found = _PRICE.match(normalize_digits(text))
        value = Decimal(found.group(1).replace(",", ".")) if found else None
        if not value:
            ask(chat["id"], PRICE_Q + " (numbers only, like 80)", draft)
            return True
        draft.supplier_price = value
        draft.supplier_price_raw = text[:120]
        draft.price_confidence = 1.0
        draft.price_is_manual = False
        recalculate_draft(draft)
    else:
        draft.name = text[:200]
    _save(draft)
    send_card(chat["id"], draft)
    return True


def handle_update(update):
    """Return True when the update was a button press or an answer to us."""
    try:
        if update.get("callback_query"):
            _on_button(update["callback_query"])
            return True
        return _on_reply(update.get("message") or {})
    except Exception:
        logger.exception("Telegram review action failed")
        return True
