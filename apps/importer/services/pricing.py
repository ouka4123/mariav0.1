"""Deterministic supplier-price parsing and selling-price calculation.

The AI may read a price from an image, but the arithmetic and ambiguity rules
live here, in plain Python with ``Decimal``. A missing or uncertain supplier
price always leaves the selling price empty.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re

CURRENCY_WORDS = r"(?:mad|dh|dhs|dirhams?|درهم|د\.?\s*م)"
CURRENCY_AFTER = re.compile(
    rf"(?P<num>\d{{1,6}}(?:[.,]\d{{1,2}})?)\s*{CURRENCY_WORDS}",
    re.IGNORECASE,
)
CURRENCY_BEFORE = re.compile(
    rf"{CURRENCY_WORDS}\s*(?P<num>\d{{1,6}}(?:[.,]\d{{1,2}})?)",
    re.IGNORECASE,
)
RANGE = re.compile(
    r"(?P<a>\d{1,6}(?:[.,]\d{1,2})?)\s*(?:-|–|—|to|à|au)\s*"
    r"(?P<b>\d{1,6}(?:[.,]\d{1,2})?)",
    re.IGNORECASE,
)
NUMBER = re.compile(r"(?<![\d.,])(?P<num>\d{1,6}(?:[.,]\d{1,2})?)(?![\d.,])")
METRIC_AFTER = re.compile(
    r"^\s*(?:cm|mm|kg|g|gr|ml|k|pcs|pieces?|days?|hours?|h|in)\b",
    re.IGNORECASE,
)
PRICE_CONTEXT = re.compile(
    r"(?:price|prix|cost|tarif|pp)\s*[:=]?\s*$",
    re.IGNORECASE,
)
SIZE_CONTEXT = re.compile(
    r"(?:size|taille|diameter|diamètre|length|longueur|weight|poids)"
    r"\s*[:=]?\s*$",
    re.IGNORECASE,
)
ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
MAX_REASONABLE_PRICE = Decimal("100000")


@dataclass
class PriceParse:
    amount: Decimal | None
    confidence: float
    raw: str
    reason: str

    @property
    def is_reliable(self):
        return self.amount is not None and self.confidence >= 0.6


@dataclass
class ResolvedPrice:
    amount: Decimal | None
    confidence: float
    raw: str
    source: str
    reason: str
    needs_confirmation: bool
    selling_price: Decimal | None


def normalize_digits(value):
    return str(value or "").translate(ARABIC_DIGITS)


def _to_decimal(value):
    try:
        amount = Decimal(str(value).replace(",", ".")).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError):
        return None
    if amount <= 0 or amount > MAX_REASONABLE_PRICE:
        return None
    return amount


def calculate_selling_price(supplier_price, margin):
    if supplier_price is None:
        return None
    try:
        return (Decimal(supplier_price) + Decimal(margin)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _context_before(text, start, window=28):
    return text[max(0, start - window):start]


def parse_supplier_price(raw):
    """Parse a supplier price from text, preserving ambiguity.

    Examples accepted with high confidence: ``10 DH``, ``10dh``, ``10,00 MAD``,
    ``10 درهم``. A bare number is only medium confidence, and ranges or
    multiple conflicting amounts deliberately return no amount.
    """
    text = normalize_digits(raw).strip()
    if not text:
        return PriceParse(None, 0.0, "", "empty")

    range_match = RANGE.search(text)
    if range_match:
        return PriceParse(None, 0.2, text[:120], "price range is ambiguous")

    currency_amounts = []
    for pattern in (CURRENCY_AFTER, CURRENCY_BEFORE):
        for match in pattern.finditer(text):
            amount = _to_decimal(match.group("num"))
            if amount is not None:
                currency_amounts.append(amount)

    distinct_currency = sorted(set(currency_amounts))
    if len(distinct_currency) == 1:
        return PriceParse(
            distinct_currency[0], 0.92, text[:120], "single currency-marked amount"
        )
    if len(distinct_currency) > 1:
        return PriceParse(None, 0.25, text[:120], "multiple currency amounts")

    candidates = []
    for match in NUMBER.finditer(text):
        tail = text[match.end():match.end() + 12]
        if METRIC_AFTER.search(tail):
            continue
        before = _context_before(text, match.start())
        if SIZE_CONTEXT.search(before):
            continue
        amount = _to_decimal(match.group("num"))
        if amount is not None:
            candidates.append((amount, bool(PRICE_CONTEXT.search(before))))

    distinct = sorted({amount for amount, _ in candidates})
    if len(distinct) == 1:
        amount, has_context = candidates[0]
        confidence = 0.75 if has_context else 0.55
        reason = "single number with price context" if has_context else "bare number"
        return PriceParse(amount, confidence, text[:120], reason)
    if len(distinct) > 1:
        return PriceParse(None, 0.3, text[:120], "multiple numbers without clear price")

    return PriceParse(None, 0.1, text[:120], "no number found")


def _ai_amount(ai_price):
    if not isinstance(ai_price, dict):
        return None, 0.0, ""
    amount = _to_decimal(ai_price.get("amount"))
    try:
        confidence = float(ai_price.get("confidence") or 0)
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = max(0.0, min(confidence, 1.0))
    raw = str(ai_price.get("raw") or "")
    # Re-parse the AI's own raw string when possible; it is often more precise.
    if raw:
        parsed = parse_supplier_price(raw)
        if parsed.amount is not None and parsed.confidence >= confidence:
            return parsed.amount, parsed.confidence, raw
    return amount, confidence, raw


def resolve_price(*, text="", ai_price=None, margin=Decimal("20.00"),
                  threshold=0.6):
    """Combine deterministic text parsing with the AI's structured reading."""
    parsed = parse_supplier_price(text)
    ai_amount, ai_confidence, ai_raw = _ai_amount(ai_price)

    if (
        parsed.amount is not None
        and ai_amount is not None
        and parsed.amount != ai_amount
    ):
        # Two independent sources disagree: never silently choose one.
        return ResolvedPrice(
            amount=None,
            confidence=round(min(parsed.confidence, ai_confidence, 0.4), 3),
            raw=(parsed.raw or ai_raw or "")[:120],
            source="none",
            reason="text and AI disagree on the supplier price",
            needs_confirmation=True,
            selling_price=None,
        )

    amount = None
    confidence = 0.0
    source = "none"
    reason = parsed.reason
    raw = parsed.raw or ai_raw

    if parsed.amount is not None and parsed.confidence >= threshold:
        amount = parsed.amount
        confidence = parsed.confidence
        source = "text"
    elif ai_amount is not None and ai_confidence >= 0.5:
        amount = ai_amount
        confidence = min(max(ai_confidence, 0.5), 0.85)
        source = "ai"
        if parsed.reason in (
            "price range is ambiguous",
            "multiple currency amounts",
            "multiple numbers without clear price",
        ):
            amount = None
            confidence = min(ai_confidence, 0.45)
            reason = f"AI price conflicts with ambiguous text ({parsed.reason})"
    else:
        confidence = max(parsed.confidence, ai_confidence if ai_amount else 0.0)
        reason = parsed.reason if parsed.amount is not None else (
            ai_raw and "AI price below confidence threshold" or parsed.reason
        )

    try:
        threshold = float(threshold)
    except (TypeError, ValueError):
        threshold = 0.6

    needs_confirmation = amount is None or confidence < threshold
    selling = None if needs_confirmation else calculate_selling_price(amount, margin)
    return ResolvedPrice(
        amount=amount,
        confidence=round(confidence, 3),
        raw=(raw or "")[:120],
        source=source,
        reason=reason,
        needs_confirmation=needs_confirmation,
        selling_price=selling,
    )


def apply_pricing(draft, resolved, margin, *, manual_selling=None):
    """Copy resolved pricing onto an ImportedProduct without saving it."""
    draft.supplier_price = resolved.amount
    draft.supplier_price_raw = resolved.raw
    draft.price_confidence = resolved.confidence
    draft.price_margin = Decimal(margin)
    draft.needs_price_confirmation = resolved.needs_confirmation
    if manual_selling is not None:
        draft.price_is_manual = True
        draft.selling_price = Decimal(manual_selling).quantize(Decimal("0.01"))
    else:
        draft.price_is_manual = False
        draft.selling_price = resolved.selling_price
    return draft


def recalculate_draft(draft, *, margin=None, threshold=None):
    """Recompute a draft's automatic selling price after a settings change."""
    from ..models import ImporterSettings  # local import avoids app-load cycle

    settings_obj = ImporterSettings.load()
    margin = Decimal(margin if margin is not None else settings_obj.profit_margin)
    threshold = (
        threshold
        if threshold is not None
        else settings_obj.price_confidence_threshold
    )
    draft.price_margin = margin
    if draft.supplier_price is None:
        draft.needs_price_confirmation = True
        if not draft.price_is_manual:
            draft.selling_price = None
        return draft

    confidence = draft.price_confidence if draft.price_confidence is not None else 0.0
    draft.needs_price_confirmation = confidence < threshold
    if not draft.price_is_manual:
        draft.selling_price = (
            None
            if draft.needs_price_confirmation
            else calculate_selling_price(draft.supplier_price, margin)
        )
    return draft


def recalculate_variation(variation, *, margin=None, threshold=None):
    from ..models import ImporterSettings

    settings_obj = ImporterSettings.load()
    margin = Decimal(margin if margin is not None else settings_obj.profit_margin)
    threshold = (
        threshold
        if threshold is not None
        else settings_obj.price_confidence_threshold
    )
    if variation.supplier_price is None:
        variation.needs_price_confirmation = True
        if not variation.price_is_manual:
            variation.selling_price = None
        return variation
    confidence = variation.price_confidence if variation.price_confidence is not None else 0.0
    variation.needs_price_confirmation = confidence < threshold
    if not variation.price_is_manual:
        variation.selling_price = (
            None
            if variation.needs_price_confirmation
            else calculate_selling_price(variation.supplier_price, margin)
        )
    return variation
