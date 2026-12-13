"""Google Lens user-assisted discovery and optional Vision Web Detection."""
from urllib.parse import quote, urlparse
import base64
import ipaddress
import logging

from django.conf import settings
import requests

from ..models import (
    ExternalImageReference,
    ExternalResultType,
    ImporterSettings,
    RightsStatus,
)
from .media import image_assets_for_ai

logger = logging.getLogger(__name__)


class VisionNotConfigured(RuntimeError):
    pass


class VisionError(RuntimeError):
    pass


def absolute_media_url(asset, base_url=""):
    if asset is None:
        return ""
    url = asset.url
    if not url:
        return ""
    if url.startswith(("http://", "https://")):
        return url
    base = (base_url or getattr(settings, "SITE_BASE_URL", "") or "").rstrip("/")
    if not url.startswith("/"):
        url = "/" + url
    return f"{base}{url}"


def is_public_url(url):
    """True only when Google's servers could fetch this URL themselves."""
    try:
        parsed = urlparse(str(url or "").strip())
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False
    if host in {"localhost", "localhost.localdomain", "0.0.0.0"}:
        return False
    if host.endswith((".local", ".localhost", ".internal")):
        return False
    if "." not in host:
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        # A real domain name: Telegram/Cloudinary style URLs are fine.
        return True
    return address.is_global


def lens_search_url(image_url):
    if not is_public_url(image_url):
        # Lens cannot fetch a private URL (127.0.0.1, LAN, ...). Callers show
        # a download + manual upload fallback instead of a dead link.
        return ""
    return "https://lens.google.com/uploadbyurl?url=" + quote(image_url, safe="")


def lens_upload_url():
    return "https://lens.google.com/"


def vision_enabled():
    return bool(getattr(settings, "GOOGLE_VISION_API_KEY", ""))


def _result(title, url, *, result_type=ExternalResultType.IMAGE, score=None):
    if not url:
        return None
    domain = urlparse(url).netloc
    return {
        "title": (title or "")[:255],
        "image_url": url if result_type == ExternalResultType.IMAGE else "",
        "source_url": url,
        "thumbnail_url": url if result_type == ExternalResultType.IMAGE else "",
        "source_site": domain[:255],
        "result_type": result_type,
        "score": score,
    }


def vision_web_detection(asset):
    """Call the supported, paid Cloud Vision Web Detection API.

    Google Lens has no unrestricted public API, so this is an optional
    legitimate integration rather than a scraper.
    """
    if not vision_enabled():
        raise VisionNotConfigured(
            "GOOGLE_VISION_API_KEY is not configured."
        )
    try:
        with asset.file.open("rb") as handle:
            data = handle.read()
    except Exception as exc:
        raise VisionError(f"Could not read the selected image: {exc}") from exc
    if len(data) > 20 * 1024 * 1024:
        raise VisionError("Image is too large for the Vision API.")

    body = {
        "requests": [
            {
                "image": {"content": base64.b64encode(data).decode("ascii")},
                "features": [{"type": "WEB_DETECTION", "maxResults": 20}],
            }
        ]
    }
    try:
        response = requests.post(
            "https://vision.googleapis.com/v1/images:annotate",
            params={"key": settings.GOOGLE_VISION_API_KEY},
            json=body,
            timeout=60,
        )
    except requests.RequestException as exc:
        raise VisionError(f"Vision request failed: {exc}") from exc
    if response.status_code >= 400:
        raise VisionError(
            f"Vision API error HTTP {response.status_code}: {response.text[:200]}"
        )
    payload = response.json()
    responses = payload.get("responses") or []
    web = (responses[0] if responses else {}).get("webDetection") or {}

    results = []
    seen = set()
    for page in web.get("pagesWithMatchingImages") or []:
        item = _result(
            page.get("pageTitle"),
            page.get("url"),
            result_type=ExternalResultType.PAGE,
            score=page.get("score"),
        )
        if item and item["source_url"] not in seen:
            seen.add(item["source_url"])
            results.append(item)
    for collection_name in ("visuallySimilarImages", "fullMatchingImages"):
        for image in web.get(collection_name) or []:
            item = _result(
                image.get("title"),
                image.get("url"),
                result_type=ExternalResultType.IMAGE,
                score=image.get("score"),
            )
            if item and item["image_url"] not in seen:
                seen.add(item["image_url"])
                results.append(item)
    return results


def save_vision_results(draft, results):
    created = 0
    for result in results:
        lookup = (
            {"image_url": result["image_url"]}
            if result.get("image_url")
            else {"source_url": result["source_url"]}
        )
        reference, was_created = ExternalImageReference.objects.get_or_create(
            draft=draft,
            **lookup,
            defaults={
                "title": result.get("title", ""),
                "source_url": result.get("source_url", ""),
                "thumbnail_url": result.get("thumbnail_url", ""),
                "source_site": result.get("source_site", ""),
                "result_type": result.get(
                    "result_type", ExternalResultType.IMAGE
                ),
                "score": result.get("score"),
                "rights_status": RightsStatus.UNKNOWN,
            },
        )
        created += bool(was_created)
    return created


def searchable_assets(draft):
    assets = list(
        draft.photo_assets.filter(
            kind__in=("original_photo", "cropped", "ensemble_piece")
        ).order_by("position", "id")
    )
    if not assets:
        assets = image_assets_for_ai(draft.message)
    return assets
