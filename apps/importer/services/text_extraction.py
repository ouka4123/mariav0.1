"""Deterministic caption parsing for supplier posts (no AI key required).

Gemini gives the best results, but the importer must still fill a useful draft
when no key is configured. This module recognises Moroccan/French jewellery
wording (``اصومبل توليب``, ``acier inoxydablle``, ``3 قطع : كورميط + حلاقة +
خاتم``, ``اللون: ذهبي``) and returns the same JSON shape the AI extractor uses,
so the normal mapping/pricing/pieces pipeline is reused.

It is deliberately conservative: only details that are literally present are
filled and the supplier price is never copied into the public description.
"""
import re

from .lexicon import (
    BRANDS,
    COLOURS,
    FINISHES,
    MATERIAL_PATTERNS,
    MATERIALS,
    MOTIFS,
    PIECES,
    SET_WORDS,
    aliases_for,
    colours_after_marker,
    contains_alias,
    find_alias,
    find_all_aliases,
    normalize,
    normalize_arabic,
    piece_count,
)
from .pricing import CURRENCY_AFTER, CURRENCY_BEFORE, normalize_digits

_EMOJI = re.compile(
    "["
    "\U0001F000-\U0001FAFF"
    "\u2190-\u21FF"
    "\u2600-\u27BF"
    "\u2B00-\u2BFF"
    "\uFE0F\u200D\u20E3"
    "]+"
)
_URL = re.compile(
    r"(?:https?://|www\.|t\.me/|wa\.me/|instagram\.com/|snapchat\.com/)\S+",
    re.IGNORECASE,
)
_PHONE = re.compile(r"\+?\d[\d\s().-]{7,}\d")
_MARKERS = re.compile(r"[_*~`|•·#@]+")
_HASHTAG = re.compile(r"#\S+")
_MENTION = re.compile(r"@\w+")
_PRICE_WORDS = re.compile(
    r"(?:الثمن|السعر|سعر|ثمن|prix|price|cost|dh|dhs|mad)\s*(?:فقط)?\s*[:：]?",
    re.IGNORECASE,
)
_CONTACT = re.compile(
    r"(?:whatsapp|instagram|telegram|snapchat|واتساب|انستغرام|تيليغرام|"
    r"للطلب|اطلب|الطلب|رقم الهاتف|الهاتف|contact|commande|order)",
    re.IGNORECASE,
)
_FILLER = re.compile(r"^(?:فقط|only|just)$", re.IGNORECASE)
_BLOCK_MARKER = re.compile(
    r"^\s*(?:[✅✔☑▪▫•●◦■□‣∙·*]|\d{1,2}[).:\-])\s*",
)

_CATEGORY_NAMES = {
    "Bracelet": ("Bracelet", "bracelet"),
    "Earrings": ("Earrings", "earrings"),
    "Ring": ("Ring", "ring"),
    "Necklace": ("Necklace", "necklace"),
    "Anklet": ("Anklet", "anklet"),
    "Watch": ("Watch", "watch"),
    "Brooch": ("Brooch", "brooch"),
    "Pendant": ("Pendant", "pendant"),
}


def _strip_price(text):
    text = CURRENCY_AFTER.sub(" ", text)
    text = CURRENCY_BEFORE.sub(" ", text)
    return _PRICE_WORDS.sub(" ", text)


def _price_matches(text):
    value = normalize_digits(str(text or ""))
    return list(CURRENCY_AFTER.finditer(value)) + list(
        CURRENCY_BEFORE.finditer(value)
    )


def _price_fragment(text):
    matches = _price_matches(text)
    return matches[0].group(0).strip() if matches else ""


def _single_price_fragment(text):
    """Return the one unambiguous price phrase, or "" when several appear."""
    matches = _price_matches(text)
    amounts = {match.group("num") for match in matches}
    if len(amounts) == 1:
        return matches[0].group(0).strip()
    return ""


def _split_blocks(text):
    """Split a caption into per-product blocks.

    A new block starts at a bullet/number marker once the current block already
    contains a price. That is the reliable signal for "several products, each
    with its own price" while a single product's piece list stays together.
    """
    lines = str(text or "").splitlines()
    blocks = []
    current = []
    for line in lines:
        is_marker = bool(_BLOCK_MARKER.match(line))
        current_has_price = bool(_price_matches("\n".join(current))) if current else False
        line_has_price = bool(_price_matches(line))
        if current and current_has_price and (is_marker or line_has_price):
            blocks.append("\n".join(current))
            current = []
        if line.strip():
            current.append(line)
    if current:
        blocks.append("\n".join(current))
    return [block for block in blocks if block.strip()]


def clean_caption(text):
    """Normalise Arabic and remove emojis, links, prices and contact noise."""
    value = normalize_digits(normalize_arabic(str(text or "")))
    value = _URL.sub(" ", value)
    value = _HASHTAG.sub(" ", value)
    value = _MENTION.sub(" ", value)
    value = _EMOJI.sub(" ", value)
    value = _strip_price(value)
    value = _PHONE.sub(" ", value)
    value = _MARKERS.sub(" ", value)
    lines = []
    for line in value.splitlines():
        line = line.strip(" \t-–—:;،,.")
        if not line or _FILLER.fullmatch(line):
            continue
        if _CONTACT.fullmatch(line):
            continue
        lines.append(re.sub(r"\s{2,}", " ", line))
    return "\n".join(lines).strip()


def _detect_material(text):
    material = find_alias(text, MATERIALS)
    if material:
        return material
    for name, pattern in MATERIAL_PATTERNS:
        if pattern.search(text):
            return name
    return None


def _detect_finish(text):
    return find_alias(text, FINISHES)


def _detect_motif(text):
    return find_alias(text, MOTIFS)


def _detect_brand(text):
    return find_alias(text, BRANDS)


def _detect_pieces(text):
    found = []
    for canonical, aliases in aliases_for(PIECES):
        if any(contains_alias(text, alias) for alias in aliases):
            found.append(canonical)
    return found


def _detect_colours(text):
    explicit = colours_after_marker(text)
    if explicit:
        return explicit

    found = find_all_aliases(text, COLOURS)
    # "rose" doubles as a flower motif; do not turn "parure rose" into Pink.
    if "Pink" in found and _detect_motif(text) == "Rose":
        found.remove("Pink")
    # A bare "gold"/"silver" is usually the material or finish, not a colour.
    if "Gold" in found and _detect_material(text) == "Silver":
        found.remove("Gold")
    return found


def _build_name(brand, motif, material, finish, pieces, is_set, count):
    type_label = None
    if is_set or len(pieces) >= 2:
        if count >= 2 and len(pieces) >= 2:
            type_label = f"{count}-Piece Set"
        elif count >= 2:
            type_label = f"{count}-Piece Jewellery Set"
        elif len(pieces) >= 2:
            type_label = " & ".join(pieces[:3]) + " Set"
        else:
            type_label = "Jewellery Set"
    elif pieces:
        type_label = pieces[0]

    parts = []
    if brand:
        parts.append(brand)
    if motif:
        parts.append(motif)
    if material:
        parts.append(material.title())
    elif finish:
        parts.append(finish.title())
    if type_label:
        parts.append(type_label)
    elif parts:
        parts.append("Jewellery")
    return " ".join(parts).strip()


def _piece_rows(piece_names, count):
    rows = [{"name": name, "quantity": 1} for name in piece_names]
    if not rows or not count:
        return rows
    if len(rows) == 1:
        rows[0]["quantity"] = count
    elif count > len(rows):
        rows[0]["quantity"] = count - (len(rows) - 1)
    return rows


def _description(brand, motif, material, finish, pieces, is_set, count):
    adjectives = []
    if brand:
        adjectives.append(brand)
    if material:
        adjectives.append(material)
    elif finish:
        adjectives.append(finish)
    if motif:
        adjectives.append(f"{motif.lower()} design")

    if is_set or len(pieces) >= 2:
        total = count or len(pieces)
        noun = "set"
    elif pieces:
        total = None
        noun = pieces[0].lower()
    else:
        total = None
        noun = "piece"

    prefix = f"{total}-piece " if total else ""
    detail = " ".join(adjective for adjective in adjectives if adjective)
    sentence = f"{prefix}{detail} {noun}".replace("  ", " ").strip()
    sentence = sentence[:1].upper() + sentence[1:]

    if len(pieces) >= 2:
        listed = ", ".join(name.lower() for name in pieces[:-1])
        sentence += f", including {listed} and {pieces[-1].lower()}."
    else:
        sentence += "."
    return sentence


def parse_supplier_text(source_text):
    """Return an AI-shaped extraction dict, or ``None`` when unsure."""
    cleaned = clean_caption(source_text)
    if not cleaned:
        return None
    price_raw = _single_price_fragment(source_text)

    normalised = normalize(cleaned)
    material = _detect_material(normalised)
    finish = _detect_finish(normalised)
    motif = _detect_motif(normalised)
    brand = _detect_brand(normalised)
    pieces = _detect_pieces(normalised)
    is_set = any(contains_alias(normalised, normalize(word)) for word in SET_WORDS)
    count = piece_count(normalised)
    colours = _detect_colours(normalised)

    # A caption with no product signal at all (e.g. "35 درهم فقط") stays
    # unparsed so a price-only follow-up can still merge into its photo draft.
    if not (material or pieces or is_set or motif or brand):
        return None

    grouping = "ensemble" if (is_set or len(pieces) >= 2 or count >= 2) else "individual"
    name = _build_name(brand, motif, material, finish, pieces, is_set, count)
    rows = _piece_rows(pieces, count)

    category = None
    product_type = None
    if grouping == "ensemble":
        category = "set"
        product_type = "set"
    elif pieces:
        category, product_type = _CATEGORY_NAMES[pieces[0]]

    description = _description(brand, motif, material, finish, pieces, is_set, count)
    notes = "Parsed offline from the caption text."
    if count and not pieces:
        notes += f" The seller states {count} pieces but does not name them."

    variations = []
    if len(colours) >= 2:
        variations = [
            {
                "label": colour,
                "color": colour,
                "supplier_price": {
                    "amount": None,
                    "currency": None,
                    "raw": "",
                    "confidence": 0.0,
                },
                "confidence": 0.6,
            }
            for colour in colours
        ]

    confidence = {
        "name": 0.75 if name else 0.0,
        "category": 0.7 if category else 0.0,
        "description": 0.65 if description else 0.0,
        "material": 0.75 if material else 0.0,
        "finish": 0.7 if finish else 0.0,
        "color": 0.7 if colours else 0.0,
        "product_type": 0.7 if product_type else 0.0,
        "grouping": 0.65,
    }
    return {
        "grouping_type": grouping,
        "products": [
            {
                "name": name or None,
                "category": category,
                "description": description or None,
                "material": material.lower() if material else None,
                "finish": finish.lower() if finish else None,
                "color": colours[0].lower() if len(colours) == 1 else None,
                "product_type": product_type,
                "included_pieces": rows,
                "supplier_price": {
                    "amount": None,
                    "currency": None,
                    "raw": price_raw,
                    "confidence": 0.0,
                },
                "confidence": confidence,
                "variations": variations,
                "photo_indexes": [],
            }
        ],
        "notes": notes,
    }


def parse_supplier_text_products(source_text):
    """Return a ``collection`` when one caption lists several priced products.

    This is the offline equivalent of the AI's collection mode: it lets a single
    forwarded message ("image(s) + text") become several independent drafts
    without any API call. It is conservative - two blocks, each with its own
    price, are required - so ordinary single-product captions are untouched.
    """
    blocks = _split_blocks(source_text)
    if len(blocks) < 2:
        return None

    products = []
    for block in blocks:
        price_raw = _price_fragment(block)
        if not price_raw:
            continue
        parsed = parse_supplier_text(block)
        if not parsed:
            continue
        product = dict(parsed["products"][0])
        product["supplier_price"] = {
            "amount": None,
            "currency": None,
            "raw": price_raw,
            "confidence": 0.6,
        }
        product["photo_indexes"] = []
        products.append(product)

    if len(products) < 2:
        return None
    # Different prices are the clearest proof that these are separate products.
    if len({product["supplier_price"]["raw"] for product in products}) < 2:
        return None

    return {
        "grouping_type": "collection",
        "products": products,
        "notes": (
            f"Split offline into {len(products)} priced products; verify each "
            "price and photo before publishing."
        ),
    }
