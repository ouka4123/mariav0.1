"""Validate, hash and store original supplier media plus derived images."""
from io import BytesIO
from pathlib import PurePath
import ipaddress
import socket
from urllib.parse import urlparse

import requests
from django.conf import settings
from django.core.files.base import ContentFile
from PIL import UnidentifiedImageError

from ..models import (
    ImportLog,
    ImporterSettings,
    MediaAsset,
    MediaKind,
    RightsStatus,
)
from .hashing import dhash_bytes, inspect_image, sha256_bytes
from .telegram_client import TelegramError, download_file

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tiff"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}

ORIGINAL_IMAGE_KINDS = (
    MediaKind.ORIGINAL_PHOTO,
    MediaKind.VIDEO_THUMBNAIL,
    MediaKind.CROPPED,
    MediaKind.ENSEMBLE_PIECE,
    MediaKind.EXTERNAL_SELECTED,
)


def _log(message, stage, level, text, detail=None):
    ImportLog.objects.create(
        message=message,
        stage=stage,
        level=level,
        text=text,
        detail=detail or {},
    )


def _max_media_bytes():
    try:
        mb = ImporterSettings.load().max_media_mb
    except Exception:
        mb = getattr(settings, "IMPORT_MAX_MEDIA_MB", 20)
    return max(1, int(mb or 20)) * 1024 * 1024


def _extension_for(descriptor, content_type):
    filename = descriptor.get("original_filename") or ""
    suffix = PurePath(filename).suffix.lower()
    if suffix in IMAGE_EXTENSIONS or suffix in VIDEO_EXTENSIONS:
        return suffix
    if (content_type or "").startswith("video/"):
        return ".mp4"
    return ".jpg"


def _create_asset(message, descriptor, data, content_type):
    kind = descriptor.get("kind") or MediaKind.ORIGINAL_PHOTO
    is_image = kind != MediaKind.ORIGINAL_VIDEO
    width = descriptor.get("width")
    height = descriptor.get("height")
    dhash = ""
    if is_image:
        width, height, _format = inspect_image(data)
        dhash = dhash_bytes(data)
    else:
        if not (content_type or "").startswith("video/"):
            raise ValueError("Downloaded file is not a video.")
        if not data:
            raise ValueError("Downloaded video is empty.")

    digest = sha256_bytes(data)
    extension = _extension_for(descriptor, content_type)
    safe_unique = str(descriptor.get("file_unique_id") or "")
    filename = f"{safe_unique or 'telegram'}{extension}"
    asset = MediaAsset(
        message=message,
        kind=kind,
        original_filename=(descriptor.get("original_filename") or filename)[:255],
        content_type=(content_type or "")[:100],
        size=len(data),
        sha256=digest,
        dhash=dhash,
        width=width,
        height=height,
        position=int(descriptor.get("position") or 0),
        telegram_file_unique_id=safe_unique[:120],
    )
    asset.file.save(filename, ContentFile(data), save=False)
    asset.save()
    return asset


def store_message_media(message):
    """Download every original photo/video descriptor for a Telegram message.

    Returns the list of created ``MediaAsset`` rows. Failures are logged and do
    not abort the whole product import.
    """
    created = []
    max_bytes = _max_media_bytes()
    for descriptor in message.media or []:
        file_id = descriptor.get("file_id")
        if not file_id:
            continue
        unique_id = str(descriptor.get("file_unique_id") or "")
        kind = descriptor.get("kind") or MediaKind.ORIGINAL_PHOTO
        if unique_id and MediaAsset.objects.filter(
            message=message,
            telegram_file_unique_id=unique_id,
            kind=kind,
        ).exists():
            continue
        declared_size = int(descriptor.get("file_size") or 0)
        if declared_size and declared_size > max_bytes:
            _log(
                message,
                "download",
                "warning",
                f"Skipped {kind}: file is larger than the configured limit.",
                {"file_size": declared_size},
            )
            continue
        try:
            downloaded = download_file(file_id, max_bytes=max_bytes)
            asset = _create_asset(
                message,
                descriptor,
                downloaded.data,
                downloaded.content_type,
            )
            created.append(asset)
        except (TelegramError, UnidentifiedImageError, ValueError, OSError) as exc:
            _log(
                message,
                "download",
                "warning",
                f"Could not store {kind}: {exc}",
                {"file_id": file_id, "kind": kind},
            )
    return created


def image_assets_for_ai(message, limit=None):
    limit = limit or getattr(settings, "IMPORT_AI_MAX_IMAGES", 6)
    return list(
        message.media_assets.filter(
            kind__in=(
                MediaKind.ORIGINAL_PHOTO,
                MediaKind.VIDEO_THUMBNAIL,
            )
        ).order_by("position", "id")[:limit]
    )


def _hamming(left, right):
    if not left or not right or len(left) != len(right):
        return 999
    return bin(int(left, 16) ^ int(right, 16)).count("1")


def dedupe_assets(assets, max_distance=2):
    """Drop visually identical photos (re-saved copies) before paying for AI.

    The threshold is deliberately tiny so different colour options of the same
    model, which share a silhouette, are still sent to the model.
    """
    kept = []
    fingerprints = []
    for asset in assets:
        digits = getattr(asset, "dhash", "") or ""
        if digits and any(_hamming(digits, other) <= max_distance for other in fingerprints):
            continue
        kept.append(asset)
        if digits:
            fingerprints.append(digits)
    return kept


def store_external_image(
    draft,
    *,
    data,
    content_type,
    source_url="",
    source_site="",
    filename="external.jpg",
):
    """Store a rights-confirmed external image as a new immutable asset."""
    width, height, _format = inspect_image(data)
    digest = sha256_bytes(data)
    asset = MediaAsset(
        draft=draft,
        kind=MediaKind.EXTERNAL_SELECTED,
        original_filename=PurePath(filename or "external.jpg").name[:255],
        content_type=(content_type or "image/jpeg")[:100],
        size=len(data),
        sha256=digest,
        dhash=dhash_bytes(data),
        width=width,
        height=height,
        source_url=(source_url or "")[:1000],
        source_site=(source_site or "")[:255],
        rights_status=RightsStatus.PERMITTED,
    )
    asset.file.save(
        PurePath(filename or "external.jpg").name,
        ContentFile(data),
        save=False,
    )
    asset.save()
    draft.photo_assets.add(asset)
    if draft.main_media_id is None:
        draft.main_media = asset
        draft.save(update_fields=("main_media", "updated_at"))
    return asset


def _validate_remote_host(hostname):
    if not hostname:
        raise ValueError("Image URL has no hostname.")
    try:
        addresses = socket.getaddrinfo(hostname, None)
    except socket.gaierror as exc:
        raise ValueError(f"Could not resolve image host: {exc}") from exc
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if not ip.is_global:
            raise ValueError("Refusing to download from a private address.")


def download_external_image(url, *, max_bytes=None):
    """Safely download a user-supplied image (SSRF-aware, size-limited)."""
    max_bytes = max_bytes or 12 * 1024 * 1024
    current = (url or "").strip()
    for _redirect in range(4):
        parsed = urlparse(current)
        if parsed.scheme not in ("http", "https"):
            raise ValueError("Only http(s) image URLs are supported.")
        if parsed.username or parsed.password:
            raise ValueError("URLs with embedded credentials are not allowed.")
        _validate_remote_host(parsed.hostname)
        response = requests.get(
            current,
            stream=True,
            timeout=30,
            allow_redirects=False,
            headers={"User-Agent": "MairaImporter/1.0"},
        )
        if response.status_code in (301, 302, 303, 307, 308):
            target = response.headers.get("Location")
            if not target:
                raise ValueError("Redirect without a target.")
            current = requests.compat.urljoin(current, target)
            response.close()
            continue
        response.raise_for_status()
        content_type = (
            response.headers.get("Content-Type", "").split(";")[0].strip().lower()
        )
        if not content_type.startswith("image/"):
            response.close()
            raise ValueError("The remote URL did not return an image.")
        chunks = []
        total = 0
        for chunk in response.iter_content(chunk_size=64 * 1024):
            if not chunk:
                continue
            total += len(chunk)
            if total > max_bytes:
                response.close()
                raise ValueError("Remote image exceeds the size limit.")
            chunks.append(chunk)
        response.close()
        return {
            "data": b"".join(chunks),
            "content_type": content_type,
            "final_url": current,
        }
    raise ValueError("Too many redirects while downloading the image.")
