"""Deterministically map AI extraction into reviewable product drafts."""
from decimal import Decimal
import logging
import re

from django.conf import settings
from django.db import transaction

from apps.products.models import Category, Color, Finish, Material

from ..models import (
    EnsemblePiece,
    GroupingType,
    ImportStatus,
    ImporterSettings,
    ImportedProduct,
    MediaKind,
    SupplierChannel,
    VariationDraft,
)
from .ai_extractor import extract
from .pricing import apply_pricing, resolve_price

logger = logging.getLogger(__name__)

CATEGORY_ALIASES = {
    "necklace": "Necklaces",
    "necklaces": "Necklaces",
    "chain": "Necklaces",
    "chains": "Necklaces",
    "choker": "Necklaces",
    "pendant": "Necklaces",
    "bracelet": "Bracelets",
    "bracelets": "Bracelets",
    "bangle": "Bracelets",
    "bangles": "Bracelets",
    "cuff": "Bracelets",
    "earring": "Earrings",
    "earrings": "Earrings",
    "stud": "Earrings",
    "studs": "Earrings",
    "hoop": "Earrings",
    "hoops": "Earrings",
    "ring": "Rings",
    "rings": "Rings",
    "watch": "Watches",
    "watches": "Watches",
    "set": "Sets",
    "sets": "Sets",
    "ensemble": "Sets",
    "jewelry set": "Sets",
    "jewellery set": "Sets",
}

MATERIAL_ALIASES = {
    "stainless steel": "Stainless Steel",
    "stainless-steel": "Stainless Steel",
    "stainlesssteel": "Stainless Steel",
    "steel": "Stainless Steel",
    "inox": "Stainless Steel",
    "acier inoxydable": "Stainless Steel",
    "silver": "Silver",
    "925": "Silver",
    "925 silver": "Silver",
    "sterling silver": "Silver",
    "argent": "Silver",
    "alloy": "Alloy",
    "zinc alloy": "Alloy",
    "metal alloy": "Alloy",
    "brass": "Brass",
    "copper": "Copper",
}

FINISH_ALIASES = {
    "gold plated": "Gold plated",
    "gold-plated": "Gold plated",
    "gold plating": "Gold plated",
    "goldplate": "Gold plated",
    "18k gold plated": "Gold plated",
    "gilt": "Gold plated",
    "silver plated": "Silver plated",
    "silver-plated": "Silver plated",
    "silver plating": "Silver plated",
    "rose gold plated": "Rose gold plated",
    "rose-gold plated": "Rose gold plated",
    "rose gold plating": "Rose gold plated",
    "xp gold": "XP gold finish",
    "xp gold finish": "XP gold finish",
    "xuping gold": "XP gold finish",
    "xuping": "XP gold finish",
    "unknown": "Unknown",
    "not specified": "Unknown",
}

COLOR_ALIASES = {
    "gold": "Gold",
    "golden": "Gold",
    "gold tone": "Gold",
    "gold-tone": "Gold",
    "silver": "Silver",
    "silver tone": "Silver",
    "silver-tone": "Silver",
    "rose gold": "Rose Gold",
    "rosegold": "Rose Gold",
    "rose": "Rose Gold",
    "black": "Black",
    "white": "White",
    "blue": "Blue",
    "green": "Green",
    "red": "Red",
    "pink": "Pink",
    "multicolor": "Multicolor",
    "multi-color": "Multi-color",
}

PRODUCT_TYPE_ALIASES = {
    "necklace": "necklace",
    "chain": "necklace",
    "choker": "necklace",
    "bracelet": "bracelet",
    "bangle": "bracelet",
    "cuff": "bracelet",
    "earring": "earrings",
    "earrings": "earrings",
    "stud": "earrings",
    "studs": "earrings",
    "hoop": "earrings",
    "hoops": "earrings",
    "ring": "ring",
    "watch": "watch",
    "set": "set",
    "ensemble": "set",
    "jewelry set": "set",
    "jewellery set": "set",
    "anklet": "anklet",
    "brooch": "brooch",
    "pendant": "pendant",
}

GROUPING_LABELS = {
    "individual": GroupingType.INDIVIDUAL,
    "variation": GroupingType.VARIATION,
    "ensemble": GroupingType.ENSEMBLE,
    "collection": GroupingType.COLLECTION,
}

# Words that unambiguously describe a colour or a material must never be
# promoted to a finish, and vice versa.
COLOR_ONLY_KEYS = {
    "gold",
    "golden",
    "gold tone",
    "gold-tone",
    "silver",
    "silver tone",
    "silver-tone",
    "rose",
    "rose gold",
    "rosegold",
    "black",
    "white",
    "blue",
    "green",
    "red",
    "pink",
    "yellow",
    "purple",
    "orange",
    "multicolor",
    "multi-color",
}
MATERIAL_ONLY_KEYS = {
    "stainless steel",
    "steel",
    "stainless-steel",
    "inox",
    "silver 925",
    "925 silver",
    "sterling silver",
    "alloy",
    "brass",
    "copper",
    "titanium",
    "leather",
    "wood",
}


def _key(value):
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def _named(model, name, max_length):
    name = (name or "").strip()
    if not name:
        return None
    name = name[:max_length]
    existing = model.objects.filter(name__iexact=name).first()
    if existing:
        return existing
    return model.objects.create(name=name)


def canonical_category(value):
    key = _key(value)
    if not key:
        return None
    name = CATEGORY_ALIASES.get(key)
    if not name:
        return None
    return _named(Category, name, 100)


def canonical_material(value):
    key = _key(value)
    if not key:
        return None
    name = MATERIAL_ALIASES.get(key)
    if not name:
        if len(key) > 60 or key in {"gold", "gold plated", "metal", "jewelry"}:
            return None
        name = key.title()
    return _named(Material, name, 100)


def canonical_finish(value):
    key = _key(value)
    if not key:
        return None
    name = FINISH_ALIASES.get(key)
    if not name:
        if (
            len(key) > 60
            or key in COLOR_ONLY_KEYS
            or key in MATERIAL_ONLY_KEYS
        ):
            return None
        name = key.title()
    return _named(Finish, name, 100)


def canonical_color(value):
    key = _key(value)
    if not key:
        return None
    name = COLOR_ALIASES.get(key)
    if not name:
        if (
            len(key) > 40
            or "plated" in key
            or key in MATERIAL_ONLY_KEYS
            or key in FINISH_ALIASES
        ):
            return None
        name = key.title()
    return _named(Color, name, 50)


def canonical_product_type(value):
    return PRODUCT_TYPE_ALIASES.get(_key(value), "")


def _effective_confidence(product, field):
    """A provided value with omitted confidence is treated as medium."""
    confidence = product.get("confidence") or {}
    try:
        value = float(confidence.get(field) or 0)
    except (TypeError, ValueError):
        value = 0.0
    if value <= 0:
        return 0.5 if product.get(field) else 0.0
    return max(0.0, min(value, 1.0))


def _merge_ensemble(products):
    """Collapse several AI 'products' that are actually pieces of one set."""
    base = dict(products[0])
    pieces = []
    seen = set()
    for product in products:
        raw_pieces = product.get("included_pieces") or []
        if raw_pieces:
            for piece in raw_pieces:
                name = piece.get("name")
                if name:
                    key = (
                        str(name).strip().lower(),
                        int(piece.get("quantity") or 1),
                    )
                    if key in seen:
                        continue
                    seen.add(key)
                    pieces.append(
                        {"name": name, "quantity": piece.get("quantity") or 1}
                    )
        elif product.get("name"):
            key = (str(product["name"]).strip().lower(), 1)
            if key not in seen:
                seen.add(key)
                pieces.append({"name": product["name"], "quantity": 1})
    base["included_pieces"] = pieces
    return base


def _set_source(draft, message, source_text):
    draft.source_chat_id = message.origin_chat_id
    draft.source_chat_username = message.origin_chat_username
    draft.source_chat_title = message.origin_chat_title
    draft.source_message_id = message.origin_message_id
    draft.source_message_date = message.origin_message_date
    draft.source_text = source_text
    draft.source_url = message.source_url
    draft.source_url_kind = message.source_url_kind


def _draft_channel(message):
    if not message.origin_chat_id:
        return None
    return SupplierChannel.objects.filter(
        telegram_chat_id=message.origin_chat_id
    ).first()


def _selected_photos(product, originals, grouping):
    """Attach originals. Only collections narrow the photo set.

    Individual products, variations and ensembles keep every original photo so
    the complete supplier imagery is never lost.
    """
    images = [asset for asset in originals if asset.is_image]
    if not images:
        return []
    if grouping != "collection":
        return images
    indexes = product.get("photo_indexes") or []
    if indexes:
        selected = [images[index] for index in indexes if 0 <= index < len(images)]
        if selected:
            return selected
    return images


def _included_pieces_text(piece_rows):
    return "\n".join(
        f"{piece.quantity} × {piece.name}" if piece.quantity != 1 else piece.name
        for piece in piece_rows
    )


def _apply_product_fields(draft, product, *, source_text, margin, threshold):
    draft.name = (product.get("name") or "")[:200]
    draft.category = canonical_category(product.get("category"))
    draft.description = product.get("description") or ""
    draft.short_description = (draft.description or "")[:255]

    if _effective_confidence(product, "material") >= 0.5:
        draft.material = canonical_material(product.get("material"))
    else:
        draft.material = None
    if _effective_confidence(product, "finish") >= 0.5:
        draft.finish = canonical_finish(product.get("finish"))
    else:
        draft.finish = None
    if _effective_confidence(product, "color") >= 0.5:
        draft.color = canonical_color(product.get("color"))
    else:
        draft.color = None

    draft.product_type = canonical_product_type(product.get("product_type"))
    if not draft.product_type and draft.category_id:
        draft.product_type = canonical_product_type(draft.category.name)

    draft.ai_confidence = product.get("confidence") or {}

    price_data = product.get("supplier_price") or {}
    resolved = resolve_price(
        text=price_data.get("raw") or source_text,
        ai_price=price_data,
        margin=Decimal(margin),
        threshold=threshold,
    )
    apply_pricing(draft, resolved, margin)
    return resolved


def compute_missing_fields(draft):
    missing = []
    # A multi-colour product takes its colours from the variation rows, so the
    # single top-level colour is not needed in that case.
    has_variation_colours = bool(
        draft.pk
        and draft.variations.filter(is_active=True).count() >= 2
    )
    checks = {
        "name": bool(draft.name),
        "category": bool(draft.category_id),
        "material": bool(draft.material_id),
        "finish": bool(draft.finish_id),
        "color": bool(draft.color_id) or has_variation_colours,
        "product_type": bool(draft.product_type),
    }
    for field, present in checks.items():
        if not present:
            missing.append(field)
    if draft.supplier_price is None:
        missing.append("supplier_price")
    if draft.needs_price_confirmation:
        missing.append("price_confirmation")
    if draft.pk and not draft.photo_assets.filter(
        kind__in=(
            MediaKind.ORIGINAL_PHOTO,
            MediaKind.VIDEO_THUMBNAIL,
            MediaKind.CROPPED,
            MediaKind.ENSEMBLE_PIECE,
            MediaKind.EXTERNAL_SELECTED,
        )
    ).exists():
        missing.append("photos")
    return missing


def refresh_status(draft):
    """Maintain the requested status machine without overriding review."""
    if draft.status == ImportStatus.PUBLISHED or draft.is_rejected:
        return draft
    if draft.supplier_price is None or draft.needs_price_confirmation:
        draft.status = ImportStatus.MISSING_PRICE
    elif draft.approved_at:
        draft.status = ImportStatus.READY
    else:
        draft.status = ImportStatus.NEEDS_REVIEW
    return draft


def _create_variations(draft, product, *, margin, threshold, settings_obj):
    draft.variations.all().delete()
    raw_variations = product.get("variations") or []
    if not raw_variations:
        return
    for index, variation in enumerate(raw_variations):
        label = (variation.get("label") or variation.get("color") or "").strip()
        if not label:
            continue
        color = canonical_color(variation.get("color") or label)
        price_data = variation.get("supplier_price") or {}
        resolved = resolve_price(
            text=price_data.get("raw") or "",
            ai_price=price_data,
            margin=Decimal(margin),
            threshold=threshold,
        )
        row = VariationDraft(
            draft=draft,
            label=label[:150],
            color=color,
            supplier_price=resolved.amount,
            supplier_price_raw=resolved.raw,
            price_confidence=resolved.confidence,
            selling_price=resolved.selling_price,
            needs_price_confirmation=resolved.needs_confirmation,
            stock=settings_obj.default_stock,
            position=index,
        )
        row.save()


def sync_detected_variations(draft, *, replace_auto=False):
    """Create or refresh colour variations from the draft's own photos.

    Works offline (no Gemini key). Only undecided drafts are touched, and only
    rows created by this detector are ever updated: as soon as a reviewer edits
    a variation it becomes manual and is preserved.
    """
    from .colors import AUTO_MIN_COOL_SHARE, MIN_COOL_SHARE, detect_color_variations

    if (
        draft.is_rejected
        or draft.approved_at
        or draft.status == ImportStatus.PUBLISHED
        or draft.grouping_type == GroupingType.COLLECTION
    ):
        return []
    if draft.variations.exclude(auto_detected=True).exists():
        return []

    images = list(
        draft.photo_assets.filter(
            kind__in=(MediaKind.ORIGINAL_PHOTO, MediaKind.CROPPED)
        ).order_by("position", "id")
    )
    groups = detect_color_variations(
        images, min_share=MIN_COOL_SHARE if replace_auto else AUTO_MIN_COOL_SHARE
    )
    if len(groups) < 2:
        return []

    settings_obj = ImporterSettings.load()
    if replace_auto:
        draft.variations.filter(auto_detected=True).delete()
    existing = {variation.label.lower(): variation for variation in draft.variations.all()}

    synced = []
    for index, group in enumerate(groups):
        label = group["label"]
        variation = existing.get(label.lower())
        if variation is None:
            variation = VariationDraft(
                draft=draft, label=label, auto_detected=True
            )
        elif not variation.auto_detected:
            continue
        variation.color = canonical_color(label)
        variation.image = group["image"]
        variation.supplier_price = draft.supplier_price
        variation.supplier_price_raw = draft.supplier_price_raw
        variation.price_confidence = draft.price_confidence
        variation.selling_price = draft.selling_price
        variation.needs_price_confirmation = (
            draft.needs_price_confirmation or draft.supplier_price is None
        )
        variation.price_is_manual = draft.price_is_manual
        variation.stock = settings_obj.default_stock
        variation.position = index
        variation.save()
        synced.append(variation)
    return synced


def fill_blank_fields(draft, extraction):
    """Fill only empty fields from an offline/heuristic extraction.

    Used when a description message is merged into an existing draft: reviewer
    values and anything already parsed are left untouched.
    """
    products = extraction.get("products") or []
    if not products:
        return False
    product = products[0]
    changed = False

    if not (draft.name or "").strip() and product.get("name"):
        draft.name = (product["name"] or "")[:200]
        changed = True
    if not draft.category_id and product.get("category"):
        draft.category = canonical_category(product["category"])
        changed = True
    if not draft.material_id and product.get("material"):
        draft.material = canonical_material(product["material"])
        changed = True
    if not draft.finish_id and product.get("finish"):
        draft.finish = canonical_finish(product["finish"])
        changed = True
    if not draft.color_id and product.get("color"):
        draft.color = canonical_color(product["color"])
        changed = True
    if not (draft.description or "").strip() and product.get("description"):
        draft.description = product["description"]
        draft.short_description = draft.description[:255]
        changed = True

    pieces = product.get("included_pieces") or []
    if pieces and not draft.pieces.exists():
        _create_pieces(draft, pieces)
        draft.included_pieces = _included_pieces_text(list(draft.pieces.all()))
        if len(pieces) >= 2:
            draft.grouping_type = GroupingType.ENSEMBLE
            if not draft.category_id:
                draft.category = canonical_category("set")
            draft.product_type = "set"
        changed = True
    if not draft.product_type and product.get("product_type"):
        draft.product_type = canonical_product_type(product["product_type"])
        changed = True
    return changed


def _create_pieces(draft, pieces):
    draft.pieces.all().delete()
    for index, piece in enumerate(pieces or []):
        name = (piece.get("name") or "").strip()
        if not name:
            continue
        try:
            quantity = max(1, int(piece.get("quantity") or 1))
        except (TypeError, ValueError):
            quantity = 1
        EnsemblePiece.objects.create(
            draft=draft,
            name=name[:200],
            quantity=quantity,
            position=index,
        )


def build_drafts(message, extraction, originals, *, source_text="", ai_model=""):
    """Create one or more drafts from a normalised AI extraction."""
    settings_obj = ImporterSettings.load()
    margin = settings_obj.profit_margin
    threshold = settings_obj.price_confidence_threshold
    grouping = extraction.get("grouping_type", "individual")
    products = list(extraction.get("products") or [])
    channel = _draft_channel(message)

    if grouping == "ensemble" and products:
        products = [_merge_ensemble(products)]
    elif len(products) > 1:
        # Multiple unrelated products must never be merged into a variation.
        grouping = "collection"
    if not products:
        grouping = "individual"

    drafts = []
    with transaction.atomic():
        for product in products:
            draft = ImportedProduct(
                message=message,
                channel=channel,
                grouping_type=GROUPING_LABELS.get(
                    grouping, GroupingType.INDIVIDUAL
                ),
                status=ImportStatus.PROCESSING,
                ai_model=ai_model,
                ai_raw=extraction,
            )
            _set_source(draft, message, source_text)
            _apply_product_fields(
                draft,
                product,
                source_text=source_text,
                margin=margin,
                threshold=threshold,
            )
            draft.save()

            photos = _selected_photos(product, originals, grouping)
            if photos:
                draft.photo_assets.set(photos)
                draft.main_media = photos[0]
            if grouping == "collection":
                draft.needs_crop = len(photos) != 1
            draft.save()

            if grouping == "variation":
                _create_variations(
                    draft,
                    product,
                    margin=margin,
                    threshold=threshold,
                    settings_obj=settings_obj,
                )
            if grouping == "ensemble":
                _create_pieces(draft, product.get("included_pieces"))
                draft.included_pieces = _included_pieces_text(
                    list(draft.pieces.all())
                )
                draft.product_type = "set"

            if grouping not in ("variation", "ensemble"):
                _create_variations(
                    draft,
                    product,
                    margin=margin,
                    threshold=threshold,
                    settings_obj=settings_obj,
                )
                _create_pieces(draft, product.get("included_pieces"))
                draft.included_pieces = _included_pieces_text(
                    list(draft.pieces.all())
                )

            draft.missing_fields = compute_missing_fields(draft)
            refresh_status(draft)
            draft.save()
            drafts.append(draft)
    return drafts


def fallback_draft(message, originals, *, source_text="", error=""):
    """Create a reviewable draft when AI is unavailable or fails."""
    settings_obj = ImporterSettings.load()
    draft = ImportedProduct(
        message=message,
        channel=_draft_channel(message),
        grouping_type=GroupingType.INDIVIDUAL,
        status=ImportStatus.NEEDS_REVIEW,
        source_text=source_text,
        failure_reason=(error or "")[:2000],
    )
    _set_source(draft, message, source_text)
    # Even without AI, a clearly stated "50 درهم" should fill the price.
    resolved = resolve_price(
        text=source_text,
        margin=settings_obj.profit_margin,
        threshold=settings_obj.price_confidence_threshold,
    )
    if resolved.amount is not None:
        apply_pricing(draft, resolved, settings_obj.profit_margin)
    draft.save()
    images = [asset for asset in originals if asset.is_image]
    if images:
        draft.photo_assets.set(images)
        draft.main_media = images[0]
    draft.missing_fields = compute_missing_fields(draft)
    refresh_status(draft)
    draft.save()
    return draft


def apply_single_extraction(draft, extraction, originals, *, source_text="", ai_model=""):
    """Update an existing draft from a single-product re-extraction."""
    products = extraction.get("products") or []
    if len(products) != 1:
        raise ValueError(
            "Re-extraction returned a different product grouping; "
            "edit the draft manually or retry the whole message."
        )
    settings_obj = ImporterSettings.load()
    product = products[0]
    if extraction.get("grouping_type") == "ensemble":
        product = _merge_ensemble(products)
    draft.ai_raw = extraction
    draft.ai_model = ai_model
    draft.source_text = source_text
    _apply_product_fields(
        draft,
        product,
        source_text=source_text,
        margin=settings_obj.profit_margin,
        threshold=settings_obj.price_confidence_threshold,
    )
    photos = _selected_photos(
        product, originals, extraction.get("grouping_type", "individual")
    )
    if photos:
        draft.photo_assets.set(photos)
        draft.main_media = photos[0]
    draft.approved_at = None
    _create_variations(
        draft,
        product,
        margin=settings_obj.profit_margin,
        threshold=settings_obj.price_confidence_threshold,
        settings_obj=settings_obj,
    )
    _create_pieces(draft, product.get("included_pieces"))
    draft.included_pieces = _included_pieces_text(list(draft.pieces.all()))
    if extraction.get("grouping_type") == "ensemble":
        draft.grouping_type = GroupingType.ENSEMBLE
        draft.product_type = "set"
    draft.missing_fields = compute_missing_fields(draft)
    refresh_status(draft)
    draft.save()
    return draft


def reextract_draft(draft):
    """Re-run AI for one existing draft without creating duplicates."""
    from .extraction_compare import combine_extractions
    from .media import image_assets_for_ai
    from .text_extraction import parse_supplier_text

    assets = list(
        draft.photo_assets.filter(
            kind__in=(MediaKind.ORIGINAL_PHOTO, MediaKind.CROPPED)
        ).order_by("position", "id")[: getattr(settings, "IMPORT_AI_MAX_IMAGES", 10)]
    )
    if not assets:
        assets = image_assets_for_ai(draft.message)
    extraction = extract(draft.source_text, assets)
    offline = parse_supplier_text(draft.source_text)
    if offline:
        extraction = combine_extractions(extraction, offline)
    return apply_single_extraction(
        draft,
        extraction,
        [asset for asset in assets if asset.is_image],
        source_text=draft.source_text,
        ai_model=getattr(settings, "GEMINI_MODEL", ""),
    )
