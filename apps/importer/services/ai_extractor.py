"""Google Gemini vision/OCR extraction with strict JSON validation.

The model is asked for structured data, but nothing it returns is trusted
blindly: enums are normalised, confidence is retained, and any failure leaves
the draft in manual review instead of inventing product details.
"""
from io import BytesIO
import base64
import hashlib
import json
import logging
import re
import time

from django.conf import settings
from PIL import Image, ImageOps
import requests

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a meticulous product-data extractor for a Moroccan
jewellery shop. You inspect supplier Telegram posts and return one JSON object.

HARD RULES:
- Never invent a name, material, finish, colour, price, size or piece count.
- If a detail is not visible or not stated, return null and a low confidence.
- Distinguish MATERIAL (what the piece is made of), FINISH (surface treatment)
  and COLOUR. They are three different fields.
  * Material: stainless steel, silver, alloy, brass, other identified material.
  * Finish: gold plated, silver plated, rose gold plated, XP gold finish.
  * Colour: gold-tone, silver-tone, rose, black, white, etc.
- A gold-plated stainless-steel gold-tone bracelet has material=stainless steel,
  finish=gold plated, colour=gold-tone.
- Extract a supplier price only when it is explicitly written or clearly visible.
  Never estimate a price. Keep the original price text in "raw".
- Write names and descriptions in English, even if the source is Arabic/Chinese,
  but do not add facts that are not visible.
- Detect the correct situation:
  * individual: one product, possibly several photos.
  * variation: the SAME model offered in different colours/designs.
  * ensemble: several pieces sold together as one set (necklace + earrings).
  * collection: multiple UNRELATED products shown together; each is separate.
- For an ensemble, return ONE product whose included_pieces lists every piece.
- For variations, return ONE product with a variations array. Keep different
  models out of the same variations array.
- For a collection, return one object per product.
- If the post lists SEVERAL distinct products, or several prices, split them into
  grouping_type=collection with one object per product. Each object must carry
  its own supplier_price and its own photo_indexes. Never merge different
  products/prices into one product or into variations.
- If the post lists several colour options for the same model, use
  grouping_type=variation with one variations entry per colour instead.
- photo_indexes are zero-based indexes of the attached images that show the
  product. Use [] when unsure.
- Confidence is 0..1 per field and for the overall product.
- Return JSON only, matching the requested schema.
"""

USER_PROMPT = """Extract the jewellery product data from this supplier post.

Return exactly this JSON shape:
{
  "grouping_type": "individual|variation|ensemble|collection",
  "products": [
    {
      "name": string|null,
      "category": string|null,
      "description": string|null,
      "material": string|null,
      "finish": string|null,
      "color": string|null,
      "product_type": string|null,
      "included_pieces": [{"name": string, "quantity": integer}],
      "supplier_price": {
        "amount": number|null,
        "currency": string|null,
        "raw": string|null,
        "confidence": number
      },
      "confidence": {
        "name": number, "category": number, "description": number,
        "material": number, "finish": number, "color": number,
        "product_type": number, "grouping": number
      },
      "variations": [
        {
          "label": string,
          "color": string|null,
          "supplier_price": {
            "amount": number|null, "currency": string|null,
            "raw": string|null, "confidence": number
          },
          "confidence": number
        }
      ],
      "photo_indexes": [integer]
    }
  ],
  "notes": string|null
}

Supplier text/caption:
---
{source_text}
---
"""

VALID_GROUPING = {"individual", "variation", "ensemble", "collection"}


class AIExtractionError(RuntimeError):
    pass


def is_configured():
    return bool(getattr(settings, "GEMINI_API_KEY", ""))


def _clean_text(value, limit=2000):
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"null", "none", "n/a", "unknown"}:
        return None
    return text[:limit]


def _confidence(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return round(max(0.0, min(number, 1.0)), 3)


def _price(value):
    if not isinstance(value, dict):
        value = {}
    amount = value.get("amount")
    if amount is not None:
        try:
            amount = round(float(amount), 2)
            if amount <= 0 or amount > 100000:
                amount = None
        except (TypeError, ValueError):
            amount = None
    return {
        "amount": amount,
        "currency": _clean_text(value.get("currency"), 12),
        "raw": _clean_text(value.get("raw"), 200),
        "confidence": _confidence(value.get("confidence")),
    }


def _pieces(value):
    if not isinstance(value, list):
        return []
    pieces = []
    for item in value:
        if isinstance(item, str):
            name = _clean_text(item, 200)
            quantity = 1
        elif isinstance(item, dict):
            name = _clean_text(item.get("name") or item.get("piece"), 200)
            try:
                quantity = max(1, int(item.get("quantity") or 1))
            except (TypeError, ValueError):
                quantity = 1
        else:
            continue
        if name:
            pieces.append({"name": name, "quantity": quantity})
    return pieces


def _variations(value):
    if not isinstance(value, list):
        return []
    variations = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            continue
        label = _clean_text(
            item.get("label") or item.get("name") or item.get("color"),
            150,
        )
        color = _clean_text(item.get("color"), 100)
        if not label and not color:
            continue
        variations.append(
            {
                "label": label or color or f"Variation {index + 1}",
                "color": color,
                "supplier_price": _price(item.get("supplier_price")),
                "confidence": _confidence(
                    item.get("confidence", item.get("price_confidence"))
                ),
            }
        )
    return variations


def _photo_indexes(value):
    if not isinstance(value, list):
        return []
    indexes = []
    for item in value:
        try:
            index = int(item)
        except (TypeError, ValueError):
            continue
        if index >= 0:
            indexes.append(index)
    return sorted(set(indexes))


def normalize_extraction(payload):
    """Coerce untrusted model JSON into a predictable structure."""
    if not isinstance(payload, dict):
        raise AIExtractionError("AI response is not a JSON object.")
    products_raw = payload.get("products")
    if not isinstance(products_raw, list):
        raise AIExtractionError("AI response has no products array.")

    grouping = str(payload.get("grouping_type") or "individual").lower()
    if grouping not in VALID_GROUPING:
        grouping = "individual"

    confidence_keys = (
        "name",
        "category",
        "description",
        "material",
        "finish",
        "color",
        "product_type",
        "grouping",
    )
    products = []
    for raw in products_raw:
        if not isinstance(raw, dict):
            continue
        conf_raw = raw.get("confidence")
        confidence = {
            key: _confidence(conf_raw.get(key) if isinstance(conf_raw, dict) else 0)
            for key in confidence_keys
        }
        products.append(
            {
                "name": _clean_text(raw.get("name"), 200),
                "category": _clean_text(raw.get("category"), 100),
                "description": _clean_text(raw.get("description"), 4000),
                "material": _clean_text(raw.get("material"), 100),
                "finish": _clean_text(raw.get("finish"), 100),
                "color": _clean_text(raw.get("color"), 100),
                "product_type": _clean_text(raw.get("product_type"), 50),
                "included_pieces": _pieces(raw.get("included_pieces")),
                "supplier_price": _price(raw.get("supplier_price")),
                "confidence": confidence,
                "variations": _variations(raw.get("variations")),
                "photo_indexes": _photo_indexes(raw.get("photo_indexes")),
            }
        )

    return {
        "grouping_type": grouping,
        "products": products,
        "notes": _clean_text(payload.get("notes"), 1000),
    }


def _image_part(asset, max_dimension=768):
    try:
        with asset.file.open("rb") as handle:
            data = handle.read()
        with Image.open(BytesIO(data)) as image:
            image = ImageOps.exif_transpose(image)
            if image.mode not in ("RGB", "L"):
                image = image.convert("RGB")
            image.thumbnail((max_dimension, max_dimension))
            buffer = BytesIO()
            image.save(buffer, format="JPEG", quality=70, optimize=True)
            encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
        return {
            "inline_data": {
                "mime_type": "image/jpeg",
                "data": encoded,
            }
        }
    except Exception as exc:
        logger.warning("Skipping unreadable image for AI: %s", exc)
        return None


def _extract_json(text):
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end <= start:
            raise AIExtractionError("AI response did not contain JSON.")
        try:
            return json.loads(text[start:end + 1])
        except json.JSONDecodeError as exc:
            raise AIExtractionError(f"AI returned invalid JSON: {exc}") from exc


def _model_candidates(text_only=False):
    """Configured model first, then the known working fallbacks.

    Text-only posts use the cheaper ``GEMINI_TEXT_MODEL`` (flash-lite) first,
    while posts with photos keep the stronger vision model.
    """
    configured = str(
        getattr(settings, "GEMINI_MODEL", "") or "gemini-3.5-flash"
    ).strip()
    fallbacks = str(
        getattr(
            settings,
            "GEMINI_MODEL_FALLBACKS",
            "gemini-flash-latest,gemini-3.5-flash-lite",
        )
        or ""
    )
    names = []
    if text_only:
        text_model = str(
            getattr(settings, "GEMINI_TEXT_MODEL", "") or ""
        ).strip()
        if text_model:
            names.append(text_model)
    names.append(configured)
    names.extend(part.strip() for part in fallbacks.split(","))
    seen = set()
    ordered = []
    for name in names:
        if name and name not in seen:
            seen.add(name)
            ordered.append(name)
    return ordered


def _is_retired_model(response):
    if response.status_code != 404:
        return False
    body = (response.text or "").lower()
    return any(
        marker in body
        for marker in (
            "no longer available",
            "not found",
            "not supported",
            "is not available",
        )
    )


def extract(text, assets):
    """Call Gemini and return a normalised extraction dict."""
    if not is_configured():
        raise AIExtractionError("GEMINI_API_KEY is not configured.")

    from django.core.cache import cache

    text_only = not assets
    fingerprint = hashlib.sha256()
    fingerprint.update((text or "").encode("utf-8", "ignore"))
    for asset in assets:
        fingerprint.update(
            str(
                getattr(asset, "dhash", "")
                or getattr(asset, "sha256", "")
                or asset.pk
            ).encode("utf-8", "ignore")
        )
    cache_key = "importer:ai:" + fingerprint.hexdigest()
    cached = cache.get(cache_key)
    if cached is not None:
        logger.debug("AI extraction cache hit.")
        return cached

    parts = [
        {
            "text": USER_PROMPT.replace(
                "{source_text}", (text or "")[:6000] or "(no caption)"
            )
        }
    ]
    for asset in assets:
        part = _image_part(asset)
        if part:
            parts.append(part)
    if len(parts) == 1 and not (text or "").strip():
        # Nothing visual and no text: let the caller handle a manual draft.
        raise AIExtractionError("No image or text was available for AI extraction.")

    base = getattr(
        settings,
        "GEMINI_API_BASE",
        "https://generativelanguage.googleapis.com/v1beta",
    ).rstrip("/")
    body = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
            "maxOutputTokens": 2048,
        },
    }
    timeout = int(getattr(settings, "IMPORT_AI_TIMEOUT", 120))

    last_error = None
    for model in _model_candidates(text_only=text_only):
        url = f"{base}/models/{model}:generateContent"
        for attempt in range(2):
            try:
                response = requests.post(
                    url,
                    params={"key": settings.GEMINI_API_KEY},
                    json=body,
                    timeout=timeout,
                )
                if response.status_code in (429, 500, 502, 503, 504) and attempt == 0:
                    time.sleep(1.5)
                    continue
                if _is_retired_model(response):
                    # Retired model: remember it and try the next candidate.
                    last_error = AIExtractionError(
                        f"Gemini model {model} is unavailable: "
                        f"{response.text[:300]}"
                    )
                    logger.warning(
                        "Gemini model %s is retired, trying next candidate.", model
                    )
                    break
                if response.status_code >= 400:
                    raise AIExtractionError(
                        f"Gemini API error HTTP {response.status_code} "
                        f"({model}): {response.text[:300]}"
                    )
                payload = response.json()
                candidates = payload.get("candidates") or []
                if not candidates:
                    raise AIExtractionError("Gemini returned no candidates.")
                response_parts = (
                    candidates[0].get("content", {}).get("parts") or []
                )
                text_out = "\n".join(
                    part.get("text", "")
                    for part in response_parts
                    if part.get("text")
                )
                result = normalize_extraction(_extract_json(text_out))
                cache.set(
                    cache_key,
                    result,
                    int(getattr(settings, "IMPORT_AI_CACHE_SECONDS", 86400)),
                )
                return result
            except (
                requests.RequestException,
                ValueError,
                KeyError,
                IndexError,
            ) as exc:
                last_error = exc
                if attempt == 0:
                    time.sleep(1.0)
                    continue
                break
    raise AIExtractionError(f"Gemini extraction failed: {last_error}")
