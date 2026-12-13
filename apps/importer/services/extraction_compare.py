"""Combine Gemini and the offline caption parser so a draft keeps every fact.

Gemini understands photos and messy wording; the offline parser is precise about
Arabic piece names, counts and the ``اللون`` colour. Neither is discarded: the
AI result is the base and any blank or weak field is filled from the offline
parse, with a note recording which fields came from where.
"""
import logging

logger = logging.getLogger(__name__)

_PRODUCT_FIELDS = (
    "name",
    "category",
    "description",
    "material",
    "finish",
    "color",
    "product_type",
)
_WEAK_NAMES = {
    "set",
    "silver",
    "gold",
    "jewellery",
    "jewelry",
    "bracelet",
    "ring",
    "earrings",
    "necklace",
    "watch",
    "alloy",
    "stainless steel",
    "anklet",
    "brooch",
    "pendant",
}


def _products(extraction):
    return [item for item in (extraction or {}).get("products") or [] if isinstance(item, dict)]


def _price_amount(product):
    price = product.get("supplier_price") or {}
    return price.get("amount")


def product_score(product):
    score = 0
    for field in _PRODUCT_FIELDS:
        if field == "description":
            continue
        value = product.get(field)
        if value:
            score += 2 if field == "name" else 1
    if product.get("description"):
        score += 2
    pieces = product.get("included_pieces") or []
    score += min(len(pieces), 4) * 2
    score += min(len(product.get("variations") or []), 4)
    if _price_amount(product) is not None:
        score += 3
    return score


def extraction_score(extraction):
    if not extraction:
        return 0
    products = _products(extraction)
    score = sum(product_score(product) for product in products)
    if extraction.get("grouping_type") in ("ensemble", "collection", "variation"):
        score += 1
    return score


def _weak_name(value):
    if not value:
        return True
    lowered = str(value).strip().lower()
    if lowered in _WEAK_NAMES:
        return True
    return len(lowered.split()) < 2 and lowered not in {"earrings", "bracelet"}


def _merge_product(ai_product, offline_product, used_fields):
    merged = dict(ai_product)
    for field in _PRODUCT_FIELDS:
        if not merged.get(field) and offline_product.get(field):
            merged[field] = offline_product[field]
            used_fields.append(field)
    if _weak_name(merged.get("name")) and offline_product.get("name"):
        if merged.get("name") != offline_product["name"]:
            merged["name"] = offline_product["name"]
            used_fields.append("name")
    if not merged.get("included_pieces") and offline_product.get("included_pieces"):
        merged["included_pieces"] = list(offline_product["included_pieces"])
        used_fields.append("included_pieces")
    if not merged.get("variations") and offline_product.get("variations"):
        merged["variations"] = list(offline_product["variations"])
        used_fields.append("variations")
    if _price_amount(merged) is None and _price_amount(offline_product) is not None:
        merged["supplier_price"] = dict(offline_product.get("supplier_price") or {})
        used_fields.append("supplier_price")

    ai_confidence = merged.get("confidence") or {}
    offline_confidence = offline_product.get("confidence") or {}
    merged["confidence"] = {
        key: max(
            float(ai_confidence.get(key) or 0),
            float(offline_confidence.get(key) or 0),
        )
        for key in set(ai_confidence) | set(offline_confidence)
    }
    return merged


def combine_extractions(ai_extraction, offline_extraction):
    """Return the richest extraction; never throws away a good offline fact."""
    ai_products = _products(ai_extraction)
    offline_products = _products(offline_extraction)

    if not ai_products:
        return offline_extraction
    if not offline_products:
        return ai_extraction

    ai_score = extraction_score(ai_extraction)
    offline_score = extraction_score(offline_extraction)

    if len(offline_products) > len(ai_products) and len(offline_products) > 1:
        # The deterministic splitter found several independently priced products
        # while the AI returned one; the per-block prices are more trustworthy.
        notes = (offline_extraction.get("notes") or "").strip()
        summary = (
            f"Offline parser split {len(offline_products)} products "
            f"(AI {ai_score} / offline {offline_score})."
        )
        result = dict(offline_extraction)
        result["notes"] = f"{notes} {summary}".strip()
        return result

    if len(ai_products) > 1 or len(offline_products) > 1:
        notes = (ai_extraction.get("notes") or "").strip()
        combined_note = (
            f"AI + offline parser (AI {ai_score} / offline {offline_score})."
        )
        result = dict(ai_extraction)
        result["notes"] = f"{notes} {combined_note}".strip()
        return result

    used_fields = []
    merged_product = _merge_product(ai_products[0], offline_products[0], used_fields)

    grouping = ai_extraction.get("grouping_type") or "individual"
    if (
        grouping == "individual"
        and offline_extraction.get("grouping_type") == "ensemble"
        and product_score(offline_products[0]) > product_score(ai_products[0])
    ):
        grouping = "ensemble"
        used_fields.append("grouping_type")

    notes = (ai_extraction.get("notes") or "").strip()
    summary = f"AI + offline parser (AI {ai_score} / offline {offline_score})."
    if used_fields:
        summary += " Filled from offline: " + ", ".join(sorted(set(used_fields))) + "."
    result = {
        "grouping_type": grouping,
        "products": [merged_product],
        "notes": f"{notes} {summary}".strip(),
    }
    logger.debug("Combined extraction: %s", summary)
    return result
