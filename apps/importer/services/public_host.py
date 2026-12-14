"""Make one draft photo reachable by Google Lens.

Lens' ``uploadbyurl`` endpoint must be able to fetch the image itself, so a
``127.0.0.1`` URL always falls back to the generic upload dialog. This module
prefers a true CDN URL (Cloudinary/live tunnel) and, when none exists, uploads a
single temporary public copy to a free host. The public URL is cached on the
asset so each photo is uploaded at most once.
"""
from urllib.parse import urlparse
import logging

from django.conf import settings
from django.utils import timezone
import requests

from ..models import MediaAsset
from .lens import is_public_url

logger = logging.getLogger(__name__)

CATBOX_ENDPOINT = "https://catbox.moe/user/api.php"
UPLOAD_TIMEOUT = 90
MAX_BYTES = 12 * 1024 * 1024


class PublicHostError(RuntimeError):
    pass


def _already_public(asset):
    return bool(asset.public_url) and is_public_url(asset.public_url)


def _public_file_url(asset):
    """A CDN URL when the storage backend already exposes a public file.

    ``absolute_media_url`` falls back to ``SITE_BASE_URL`` for local
    filesystem storage. That URL may look public but the file is not uploaded
    anywhere, so only use URLs the storage backend itself returns as absolute
    (Cloudinary/S3). Local media still goes through the public upload copy.
    """
    url = asset.url or ""
    if url.startswith(("http://", "https://")) and is_public_url(url):
        return url
    return ""


def upload_to_catbox(asset):
    if not asset.file:
        raise PublicHostError("This photo has no stored file.")
    try:
        asset.file.open("rb")
        data = asset.file.read(MAX_BYTES + 1)
    except Exception as exc:
        raise PublicHostError(f"Could not read the photo: {exc}") from exc
    finally:
        try:
            asset.file.close()
        except Exception:
            pass
    if len(data) > MAX_BYTES:
        raise PublicHostError("The photo is larger than the 12 MB Lens limit.")
    name = (asset.original_filename or f"asset-{asset.pk}.jpg").split("/")[-1]
    content_type = asset.content_type or "image/jpeg"
    try:
        response = requests.post(
            CATBOX_ENDPOINT,
            data={"reqtype": "fileupload"},
            files={"fileToUpload": (name, data, content_type)},
            headers={"User-Agent": "MairaImporter/1.0"},
            timeout=UPLOAD_TIMEOUT,
        )
    except requests.RequestException as exc:
        raise PublicHostError(f"Public upload failed: {exc}") from exc
    body = (response.text or "").strip()
    if response.status_code != 200 or not body.startswith(("http://", "https://")):
        raise PublicHostError(
            f"Public upload failed HTTP {response.status_code}: {body[:160]}"
        )
    return body


def public_url_for(asset, *, force=False):
    """Return a public URL for ``asset``, uploading a copy if necessary."""
    if asset is None:
        raise PublicHostError("No photo selected.")
    if not force and _already_public(asset):
        return asset.public_url

    url = _public_file_url(asset)
    if url:
        asset.public_url = url
        asset.public_url_at = timezone.now()
        asset.save(update_fields=("public_url", "public_url_at", "updated_at"))
        return url

    if not getattr(settings, "IMPORT_LENS_ALLOW_PUBLIC_UPLOAD", True):
        raise PublicHostError(
            "Lens needs a public image URL. Add CLOUDINARY_URL or enable "
            "IMPORT_LENS_ALLOW_PUBLIC_UPLOAD."
        )

    host = str(getattr(settings, "IMPORT_LENS_PUBLIC_HOST", "catbox")).lower()
    if host not in {"catbox", ""}:
        raise PublicHostError(f"Unsupported public host: {host}")
    url = upload_to_catbox(asset)
    if not is_public_url(url):
        raise PublicHostError("The public host returned an unusable URL.")
    asset.public_url = url
    asset.public_url_at = timezone.now()
    asset.save(update_fields=("public_url", "public_url_at", "updated_at"))
    logger.info("Cached public Lens URL for asset #%s: %s", asset.pk, url)
    return url


def host_name(url):
    try:
        return urlparse(url).hostname or ""
    except ValueError:
        return ""
