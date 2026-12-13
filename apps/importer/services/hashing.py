"""Content and perceptual hashing used for duplicate detection."""
from io import BytesIO
import hashlib

from PIL import Image, ImageOps, UnidentifiedImageError


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _open_image(data):
    image = Image.open(BytesIO(data))
    image.load()
    return image


def inspect_image(data):
    """Validate bytes and return ``(width, height, format)``.

    Raises ``UnidentifiedImageError`` or ``ValueError`` for invalid files.
    """
    try:
        with Image.open(BytesIO(data)) as image:
            image.verify()
    except UnidentifiedImageError:
        raise
    except Exception as exc:  # truncated images raise OSError/ValueError
        raise ValueError(f"Invalid image file: {exc}") from exc

    with Image.open(BytesIO(data)) as image:
        image = ImageOps.exif_transpose(image)
        return image.width, image.height, (image.format or "").upper()


def dhash_bytes(data):
    """64-bit difference hash as 16 hex characters (pure Pillow)."""
    try:
        with Image.open(BytesIO(data)) as image:
            image = ImageOps.exif_transpose(image).convert("L").resize(
                (9, 8), Image.Resampling.LANCZOS
            )
            pixels = list(image.getdata())
    except Exception:
        return ""

    value = 0
    for row in range(8):
        offset = row * 9
        for column in range(8):
            left = pixels[offset + column]
            right = pixels[offset + column + 1]
            value = (value << 1) | (1 if left > right else 0)
    return f"{value:016x}"


def hamming_distance(first, second):
    if not first or not second:
        return 64
    try:
        return bin(int(first, 16) ^ int(second, 16)).count("1")
    except (TypeError, ValueError):
        return 64
