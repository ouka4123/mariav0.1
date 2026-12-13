"""Non-destructive rotation/crop editing for draft photos.

Every edit creates a *new* immutable asset; the supplier original is never
modified. Coordinates arrive as permille (0–1000) of the rotated image, which
keeps the browser preview and the server result in the same coordinate space.
"""
from io import BytesIO
from pathlib import PurePath

from django.core.files.base import ContentFile
from PIL import Image, ImageOps

from ..models import MediaAsset, MediaKind
from .hashing import dhash_bytes, sha256_bytes

MAX_PERMILLE = 1000


class CropError(ValueError):
    pass


def _permille(value, label, *, minimum=0, maximum=MAX_PERMILLE):
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        raise CropError(f"{label} must be a number.")
    if number < minimum or number > maximum:
        raise CropError(f"{label} must be between {minimum} and {maximum}.")
    return number


def _rotation(value):
    try:
        angle = int(value or 0) % 360
    except (TypeError, ValueError):
        raise CropError("Rotation must be 0, 90, 180 or 270 degrees.")
    if angle not in (0, 90, 180, 270):
        raise CropError("Rotation must be 0, 90, 180 or 270 degrees.")
    return angle


def _to_rgb(image):
    if image.mode == "RGB":
        return image
    if image.mode in ("RGBA", "LA", "P"):
        converted = image.convert("RGBA")
        background = Image.new("RGB", converted.size, "white")
        background.paste(converted, mask=converted.split()[-1])
        return background
    return image.convert("RGB")


def edit_asset(
    draft,
    source,
    *,
    x=0,
    y=0,
    width=MAX_PERMILLE,
    height=MAX_PERMILLE,
    rotation=0,
    make_main=False,
    variation=None,
):
    """Rotate and crop ``source`` into a new gallery image."""
    if source is None:
        raise CropError("Choose an image to edit.")

    x = _permille(x, "Crop X")
    y = _permille(y, "Crop Y")
    width = _permille(width, "Crop width", minimum=1)
    height = _permille(height, "Crop height", minimum=1)
    if x + width > MAX_PERMILLE:
        width = MAX_PERMILLE - x
    if y + height > MAX_PERMILLE:
        height = MAX_PERMILLE - y
    if width < 5 or height < 5:
        raise CropError("The crop is too small.")
    angle = _rotation(rotation)

    try:
        with source.file.open("rb") as handle:
            data = handle.read()
    except Exception as exc:
        raise CropError(f"Could not read the source image: {exc}") from exc

    try:
        with Image.open(BytesIO(data)) as raw:
            image = ImageOps.exif_transpose(raw)
            if angle:
                # PIL rotates counter-clockwise; the browser preview turns
                # clockwise, so invert the sign to match what the user saw.
                image = image.rotate(-angle, expand=True)
            image = _to_rgb(image)
            full_width, full_height = image.size

            left = int(full_width * x / MAX_PERMILLE)
            top = int(full_height * y / MAX_PERMILLE)
            right = int(full_width * (x + width) / MAX_PERMILLE)
            bottom = int(full_height * (y + height) / MAX_PERMILLE)
            right = min(full_width, max(left + 1, right))
            bottom = min(full_height, max(top + 1, bottom))
            if right - left < 8 or bottom - top < 8:
                raise CropError("The crop is too small.")

            cropped = image.crop((left, top, right, bottom))
            buffer = BytesIO()
            cropped.save(buffer, format="JPEG", quality=92, optimize=True)
            output = buffer.getvalue()
            output_width, output_height = cropped.size
    except CropError:
        raise
    except Exception as exc:
        raise CropError(f"Could not edit the image: {exc}") from exc

    asset = MediaAsset(
        draft=draft,
        kind=MediaKind.CROPPED,
        parent=source,
        crop_box={
            "x": x,
            "y": y,
            "width": width,
            "height": height,
            "rotation": angle,
            "unit": "permille",
        },
        original_filename=(
            f"edit-{PurePath(source.original_filename or 'image').stem}.jpg"
        ),
        content_type="image/jpeg",
        size=len(output),
        sha256=sha256_bytes(output),
        dhash=dhash_bytes(output),
        width=output_width,
        height=output_height,
        position=source.position,
        rights_status=source.rights_status,
        source_url=source.source_url,
        source_site=source.source_site,
    )
    asset.file.save("edit.jpg", ContentFile(output), save=False)
    asset.save()
    draft.photo_assets.add(asset)

    if make_main or draft.main_media_id is None:
        draft.main_media = asset
        draft.save(update_fields=("main_media", "updated_at"))

    if variation is not None:
        variation.image = asset
        variation.save(update_fields=("image", "updated_at"))

    return asset


def crop_asset(draft, source, x, y, width, height):
    """Legacy pixel crop kept for callers/tests that still pass pixels."""
    if source is None:
        raise CropError("Choose a source image to crop.")
    try:
        with source.file.open("rb") as handle:
            data = handle.read()
    except Exception as exc:
        raise CropError(f"Could not read the source image: {exc}") from exc

    with Image.open(BytesIO(data)) as raw:
        image = ImageOps.exif_transpose(raw)
        full_width, full_height = image.size
    if full_width <= 0 or full_height <= 0:
        raise CropError("The source image is empty.")
    x = max(0, int(float(x)))
    y = max(0, int(float(y)))
    width = max(1, int(float(width)))
    height = max(1, int(float(height)))
    right = min(full_width, x + width)
    bottom = min(full_height, y + height)
    return edit_asset(
        draft,
        source,
        x=round(x * MAX_PERMILLE / full_width),
        y=round(y * MAX_PERMILLE / full_height),
        width=round((right - x) * MAX_PERMILLE / full_width),
        height=round((bottom - y) * MAX_PERMILLE / full_height),
    )
