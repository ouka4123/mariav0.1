"""Pure parsing of Telegram Bot API updates into importer-friendly data."""
from dataclasses import dataclass, field
from datetime import datetime, timezone as dt_timezone
from pathlib import PurePath

from .source import derive_source_url


@dataclass
class ParsedMessage:
    update_id: int | None
    chat_id: int
    message_id: int
    media_group_id: str = ""
    sender_user_id: int | None = None
    chat_type: str = ""
    is_forwarded: bool = False
    forward_origin_present: bool = False
    forward_origin_type: str = ""
    origin_chat_id: int | None = None
    origin_chat_username: str = ""
    origin_chat_title: str = ""
    origin_message_id: int | None = None
    origin_message_date: datetime | None = None
    origin_sender_name: str = ""
    text: str = ""
    caption: str = ""
    media: list = field(default_factory=list)
    raw: dict = field(default_factory=dict)
    source_url: str = ""
    source_url_kind: str = "unavailable"


def _ext_from_name(name, default=".bin"):
    suffix = PurePath(name or "").suffix.lower()
    return suffix[:12] if suffix else default


def _safe_filename(value, fallback="file"):
    name = str(value or "").replace("\\", "/").split("/")[-1].strip()
    return name[:200] or fallback


def _photo_descriptor(photo, position=0):
    return {
        "kind": "original_photo",
        "file_id": photo.get("file_id", ""),
        "file_unique_id": photo.get("file_unique_id", ""),
        "file_size": photo.get("file_size") or 0,
        "width": photo.get("width"),
        "height": photo.get("height"),
        "mime_type": "image/jpeg",
        "original_filename": f"telegram-photo-{position}.jpg",
        "position": position,
    }


def _thumbnail_descriptor(thumb, position=0):
    if not thumb:
        return None
    return {
        "kind": "video_thumbnail",
        "file_id": thumb.get("file_id", ""),
        "file_unique_id": thumb.get("file_unique_id", ""),
        "file_size": thumb.get("file_size") or 0,
        "width": thumb.get("width"),
        "height": thumb.get("height"),
        "mime_type": "image/jpeg",
        "original_filename": f"telegram-video-thumb-{position}.jpg",
        "position": position,
    }


def _document_descriptor(document, position=0):
    mime = (document.get("mime_type") or "").lower()
    if mime.startswith("image/"):
        kind = "original_photo"
    elif mime.startswith("video/"):
        kind = "original_video"
    else:
        return None
    filename = _safe_filename(
        document.get("file_name"),
        f"telegram-document-{position}{_ext_from_name(document.get('file_name'), '.jpg')}",
    )
    return {
        "kind": kind,
        "file_id": document.get("file_id", ""),
        "file_unique_id": document.get("file_unique_id", ""),
        "file_size": document.get("file_size") or 0,
        "width": document.get("width"),
        "height": document.get("height"),
        "mime_type": mime,
        "original_filename": filename,
        "position": position,
    }


def extract_media(message):
    """Return every usable photo/video descriptor in display order."""
    descriptors = []
    position = 0

    photos = message.get("photo") or []
    if photos:
        best = max(
            photos,
            key=lambda item: (
                (item.get("width") or 0) * (item.get("height") or 0),
                item.get("file_size") or 0,
            ),
        )
        descriptors.append(_photo_descriptor(best, position))
        position += 1

    video = message.get("video") or message.get("animation")
    if video:
        mime = (video.get("mime_type") or "video/mp4").lower()
        filename = _safe_filename(
            video.get("file_name"),
            f"telegram-video-{position}{_ext_from_name(video.get('file_name'), '.mp4')}",
        )
        descriptors.append(
            {
                "kind": "original_video",
                "file_id": video.get("file_id", ""),
                "file_unique_id": video.get("file_unique_id", ""),
                "file_size": video.get("file_size") or 0,
                "width": video.get("width"),
                "height": video.get("height"),
                "duration": video.get("duration"),
                "mime_type": mime,
                "original_filename": filename,
                "position": position,
            }
        )
        position += 1
        thumb = _thumbnail_descriptor(
            video.get("thumbnail") or video.get("thumb"), position
        )
        if thumb:
            descriptors.append(thumb)
            position += 1

    document = message.get("document")
    if document:
        descriptor = _document_descriptor(document, position)
        if descriptor:
            descriptors.append(descriptor)

    return descriptors


def _parse_forward_origin(message):
    """Return a dict with normalised origin metadata."""
    result = {
        "is_forwarded": False,
        "forward_origin_present": False,
        "origin_type": "",
        "chat_id": None,
        "username": "",
        "title": "",
        "message_id": None,
        "date": None,
        "sender_name": "",
    }

    origin = message.get("forward_origin")
    if isinstance(origin, dict) and origin:
        result["is_forwarded"] = True
        result["forward_origin_present"] = True
        origin_type = origin.get("type", "")
        result["origin_type"] = origin_type
        result["message_id"] = origin.get("message_id")
        timestamp = origin.get("date")
        if timestamp:
            result["date"] = datetime.fromtimestamp(timestamp, tz=dt_timezone.utc)

        if origin_type in ("channel", "chat"):
            chat = origin.get("chat") or {}
            result["chat_id"] = chat.get("id")
            result["username"] = chat.get("username") or ""
            result["title"] = chat.get("title") or chat.get("first_name") or ""
        elif origin_type == "user":
            user = origin.get("sender_user") or {}
            result["sender_name"] = " ".join(
                part for part in (user.get("first_name"), user.get("last_name")) if part
            )
        elif origin_type == "hidden_user":
            result["sender_name"] = origin.get("sender_user_name") or ""
        return result

    # Legacy Bot API fields, kept for older clients and forwarded messages.
    forward_chat = message.get("forward_from_chat")
    forward_user = message.get("forward_from")
    hidden_name = message.get("forward_sender_name") or message.get(
        "forward_signature"
    )
    if forward_chat or forward_user or hidden_name:
        result["is_forwarded"] = True
        result["origin_type"] = "chat" if forward_chat else (
            "user" if forward_user else "hidden_user"
        )
        if forward_chat:
            result["chat_id"] = forward_chat.get("id")
            result["username"] = forward_chat.get("username") or ""
            result["title"] = forward_chat.get("title") or ""
        elif forward_user:
            result["sender_name"] = " ".join(
                part
                for part in (
                    forward_user.get("first_name"),
                    forward_user.get("last_name"),
                )
                if part
            )
        result["message_id"] = message.get("forward_from_message_id")
        timestamp = message.get("forward_date")
        if timestamp:
            result["date"] = datetime.fromtimestamp(timestamp, tz=dt_timezone.utc)
        else:
            result["sender_name"] = hidden_name or result["sender_name"]
    return result


def parse_update(update):
    """Parse ``message`` updates; ignore edits, callbacks and channel posts."""
    if not isinstance(update, dict):
        return None
    message = update.get("message")
    if not isinstance(message, dict):
        return None

    chat = message.get("chat") or {}
    sender = message.get("from") or {}
    origin = _parse_forward_origin(message)
    source_url, source_url_kind = derive_source_url(
        origin_type=origin["origin_type"],
        chat_id=origin["chat_id"],
        username=origin["username"],
        message_id=origin["message_id"],
    )

    return ParsedMessage(
        update_id=update.get("update_id"),
        chat_id=chat.get("id") or 0,
        message_id=message.get("message_id") or 0,
        media_group_id=str(message.get("media_group_id") or ""),
        sender_user_id=sender.get("id"),
        chat_type=chat.get("type") or "",
        is_forwarded=origin["is_forwarded"],
        forward_origin_present=origin["forward_origin_present"],
        forward_origin_type=origin["origin_type"],
        origin_chat_id=origin["chat_id"],
        origin_chat_username=origin["username"],
        origin_chat_title=origin["title"],
        origin_message_id=origin["message_id"],
        origin_message_date=origin["date"],
        origin_sender_name=origin["sender_name"],
        text=(message.get("text") or "").strip(),
        caption=(message.get("caption") or "").strip(),
        media=extract_media(message),
        raw=update,
        source_url=source_url,
        source_url_kind=source_url_kind,
    )


def combined_text(messages):
    """De-duplicated caption/text across an album."""
    parts = []
    for message in messages:
        text = (
            getattr(message, "caption", "")
            or getattr(message, "text", "")
            or ""
        ).strip()
        if text and text not in parts:
            parts.append(text)
    return "\n\n".join(parts)
