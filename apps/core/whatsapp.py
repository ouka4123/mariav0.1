"""Single source of truth for WhatsApp click-to-chat links.

Both the floating widget and the product-detail button normalise and build
their links through this module so the two surfaces can never disagree.
"""
from urllib.parse import quote

WHATSAPP_PLACEHOLDER = "212600000000"
GENERIC_MESSAGE = "Hello Maira Bijouterie! I have a question about your jewellery."
PRODUCT_MESSAGE_PREFIX = "Hello Maira Bijouterie! I'd like to know more about: "
_NUMBER_MIN_DIGITS = 8
_NUMBER_MAX_DIGITS = 15


def normalize_whatsapp_number(value):
    """Return the number as bare international digits, or ``""`` when unusable.

    Digits only (``+``, spaces, dashes, parentheses and dots are dropped), a
    leading ``00`` is removed, and the result must be 8-15 digits long and not
    the ``212600000000`` placeholder. A local Moroccan number written with a
    leading zero (``0708054974``) is converted to its international form
    (``212708054974``) so ``wa.me`` links actually open a chat.
    """
    if not value:
        return ""
    digits = "".join(char for char in str(value) if char in "0123456789")
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 10 and digits.startswith("0"):
        digits = "212" + digits[1:]
    if not digits or not (_NUMBER_MIN_DIGITS <= len(digits) <= _NUMBER_MAX_DIGITS):
        return ""
    if digits == WHATSAPP_PLACEHOLDER:
        return ""
    return digits


def build_product_message(product, absolute_url):
    """Return the prefilled enquiry for a product detail page."""
    return (
        f"{PRODUCT_MESSAGE_PREFIX}{product.name} — "
        f"{product.current_price:.2f} MAD. {absolute_url}"
    )


def build_whatsapp_url(number, message):
    """Return ``https://wa.me/<digits>?text=<encoded>`` or ``""`` if hidden."""
    digits = normalize_whatsapp_number(number)
    if not digits:
        return ""
    return f"https://wa.me/{digits}?text={quote(message, safe='')}"
