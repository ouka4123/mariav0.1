"""Cloudinary-backed Django storage used only when ``CLOUDINARY_URL`` is set.

The storefront already uses ``ImageField.url`` everywhere, so implementing the
Django storage contract keeps all existing templates working while moving
persistent media off ephemeral filesystems.
"""
from io import BytesIO
import mimetypes
from pathlib import Path

import cloudinary
import cloudinary.uploader
import cloudinary.utils
import requests
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.files import File
from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible


@deconstructible
class CloudinaryStorage(Storage):
    """Store image/video assets in Cloudinary and return a compact token.

    The token stored in the database is ``"<resource_type>/<public_id>"``.
    ``url()`` converts it back to an HTTPS Cloudinary URL, so no secret or
    temporary signature is persisted in the model.
    """

    def __init__(self):
        self._configured = False

    def _configure(self):
        if not self._configured:
            url = getattr(settings, "CLOUDINARY_URL", "")
            if not url:
                raise ImproperlyConfigured(
                    "CLOUDINARY_URL is required for CloudinaryStorage."
                )
            cloudinary.config(cloudinary_url=url, secure=True)
            self._configured = True

    def _save(self, name, content):
        self._configure()
        path = Path(name)
        folder = str(path.parent).replace("\\", "/")
        if folder in ("", "."):
            folder = None
        content_type = (
            getattr(content, "content_type", None)
            or mimetypes.guess_type(str(path))[0]
            or ""
        )
        resource_type = "video" if content_type.startswith("video/") else "image"
        result = cloudinary.uploader.upload(
            content,
            resource_type=resource_type,
            folder=folder,
            public_id=path.stem,
            use_filename=False,
            unique_filename=True,
            overwrite=False,
            invalidate=False,
        )
        actual_type = result.get("resource_type", resource_type)
        return f"{actual_type}/{result['public_id']}"

    def _parse(self, name):
        resource_type, separator, public_id = name.partition("/")
        if separator and resource_type in ("image", "video", "raw"):
            return resource_type, public_id
        return "image", name

    def url(self, name):
        if not name:
            return ""
        if str(name).startswith(("http://", "https://")):
            return str(name)
        self._configure()
        resource_type, public_id = self._parse(str(name))
        url, _options = cloudinary.utils.cloudinary_url(
            public_id,
            resource_type=resource_type,
            secure=True,
        )
        return url

    def exists(self, name):
        return bool(name)

    def delete(self, name):
        if not name:
            return
        self._configure()
        resource_type, public_id = self._parse(str(name))
        cloudinary.uploader.destroy(public_id, resource_type=resource_type)

    def size(self, name):
        # Cloudinary does not expose this cheaply; MediaAsset stores its own.
        return 0

    def upload_path(self, name, path):
        """Upload a local file and return the storage token (one-off migration)."""
        with open(path, "rb") as handle:
            return self._save(name, handle)

    def open(self, name, mode="rb"):
        response = requests.get(self.url(name), stream=True, timeout=60)
        response.raise_for_status()
        return File(BytesIO(response.content), name=str(name))
