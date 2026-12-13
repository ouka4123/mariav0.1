"""Offline colour hints for supplier photos.

Suppliers often post the same article once per colour (red stones, blue
stones, ...). Gemini can label those photos, but the importer must also work
without any API key. This module reads the stored image bytes with Pillow and
returns a conservative colour name per photo.

Warm pixels (skin, wood, beige backgrounds) dominate most jewellery photos, so
they are deliberately ignored: otherwise a gold necklace on a model's neck
would be labelled "Orange". Gold metal is only reported when it is the main
subject of the photo (a plain gold product shot), never for small accents.
Uncertain photos produce ``None`` instead of a guess.
"""
import colorsys

from PIL import Image

# Non-warm hue buckets. Warm hues (10-68 degrees) are handled separately.
_HUE_BUCKETS = (
    ("Red", ((345, 360), (0, 10))),
    ("Pink", ((290, 345),)),
    ("Purple", ((255, 290),)),
    ("Blue", ((200, 255),)),
    ("Turquoise", ((165, 200),)),
    ("Green", ((68, 165),)),
)

_MIN_VALUE = 0.15
_MIN_SATURATION = 0.40
# Share of the whole photo that must be vivid colour. The automatic pipeline
# uses the higher bar; the explicit "Detect colours" button passes the lower one
# because a reviewer asked for suggestions.
MIN_COOL_SHARE = 0.005
AUTO_MIN_COOL_SHARE = 0.008

_WARM_START = 10.0
_WARM_END = 68.0

# Gold metal: a muted, bright warm hue. Vivid orange/yellow stones sit above
# these saturation limits and are classified as stones instead.
_GOLD_HUE_MIN = 30.0
_GOLD_HUE_MAX = 58.0
_GOLD_MIN_SAT = 0.45
_GOLD_MAX_SAT = 0.86
_GOLD_MIN_VALUE = 0.55
# Gold is only claimed when it covers a noticeable share of the whole photo.
_GOLD_MIN_SHARE = 0.10


def _bucket_for(hue):
    for name, ranges in _HUE_BUCKETS:
        for start, end in ranges:
            if start <= hue < end:
                return name
    return None


def _analyse(image):
    image = image.convert("RGB")
    image.thumbnail((160, 160))
    pixels = image.load()
    width, height = image.size
    total = max(1, width * height)

    buckets = {name: 0.0 for name, _ in _HUE_BUCKETS}
    buckets["Orange"] = 0.0
    buckets["Yellow"] = 0.0
    gold = 0.0
    for y in range(height):
        for x in range(width):
            red, green, blue = pixels[x, y]
            hue, saturation, value = colorsys.rgb_to_hsv(
                red / 255.0, green / 255.0, blue / 255.0
            )
            if value < _MIN_VALUE or saturation < _MIN_SATURATION:
                continue
            if value > 0.97 and saturation < 0.35:
                continue  # white background / paper
            degrees = hue * 360.0
            weight = saturation * saturation  # vivid pixels matter most

            if (
                _GOLD_HUE_MIN <= degrees <= _GOLD_HUE_MAX
                and _GOLD_MIN_SAT <= saturation <= _GOLD_MAX_SAT
                and value >= _GOLD_MIN_VALUE
            ):
                gold += weight
                continue
            if _WARM_START <= degrees < _WARM_END:
                # A vivid orange/yellow stone is still worth keeping; skin and
                # gold accents do not reach these saturation levels.
                if 49 <= degrees and saturation >= 0.80 and value >= 0.55:
                    buckets["Yellow"] += weight
                elif 20 <= degrees < 49 and saturation >= 0.85 and value >= 0.60:
                    buckets["Orange"] += weight
                continue
            name = _bucket_for(degrees)
            if name:
                buckets[name] += weight
    return {"buckets": buckets, "gold": gold, "total": total}


def suggest_color_from_image(image, min_share=MIN_COOL_SHARE):
    """Return ``{"label": ..., "confidence": ...}`` or ``None`` when unsure."""
    try:
        analysis = _analyse(image)
    except Exception:
        return None

    buckets = analysis["buckets"]
    total = analysis["total"]
    cool_weight = sum(buckets.values())
    gold_weight = analysis["gold"]

    # A plain gold product shot: gold dominates and no other colour competes.
    gold_share = gold_weight / total
    if (
        gold_share >= _GOLD_MIN_SHARE
        and gold_weight >= cool_weight * 1.5
    ):
        confidence = min(0.85, 0.40 + gold_share * 0.4)
        return {"label": "Gold", "confidence": round(confidence, 2)}

    if cool_weight / total < min_share:
        return None

    ranked = sorted(buckets.items(), key=lambda item: item[1], reverse=True)
    best_name, best_weight = ranked[0]
    best_share = best_weight / cool_weight
    if best_share < 0.45:
        strong = [name for name, weight in ranked if weight / cool_weight >= 0.25]
        if len(strong) >= 2:
            return {"label": "Multicolor", "confidence": 0.4}
        return None

    confidence = min(0.85, 0.40 + best_share * 0.5)
    return {"label": best_name, "confidence": round(confidence, 2)}


def suggest_color(asset, min_share=MIN_COOL_SHARE):
    """Open a ``MediaAsset`` and return its suggested colour (or ``None``)."""
    try:
        with asset.file.open("rb") as handle:
            image = Image.open(handle)
            image.load()
    except Exception:
        return None
    return suggest_color_from_image(image, min_share=min_share)


def detect_color_variations(assets, min_share=MIN_COOL_SHARE):
    """Group photos by suggested colour, preserving upload order.

    Each entry is ``{"label", "image", "confidence", "count"}``. Photos the
    detector is unsure about are skipped.
    """
    groups = {}
    order = []
    for asset in assets:
        result = suggest_color(asset, min_share=min_share)
        if not result:
            continue
        label = result["label"]
        if label not in groups:
            groups[label] = {
                "label": label,
                "image": asset,
                "confidence": result["confidence"],
                "count": 0,
            }
            order.append(label)
        group = groups[label]
        group["count"] += 1
        if result["confidence"] > group["confidence"]:
            group["confidence"] = result["confidence"]
            group["image"] = asset
    return [groups[label] for label in order]
