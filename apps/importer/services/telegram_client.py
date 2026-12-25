"""Minimal Telegram Bot API client (no third-party bot framework)."""
from dataclasses import dataclass
import mimetypes

import requests
from django.conf import settings

TELEGRAM_API_BASE = "https://api.telegram.org"


class TelegramNotConfigured(RuntimeError):
    pass


class TelegramError(RuntimeError):
    pass


@dataclass
class DownloadedFile:
    data: bytes
    content_type: str
    file_path: str


def is_configured():
    return bool(getattr(settings, "TELEGRAM_BOT_TOKEN", ""))


def _token():
    token = getattr(settings, "TELEGRAM_BOT_TOKEN", "")
    if not token:
        raise TelegramNotConfigured(
            "TELEGRAM_BOT_TOKEN is not configured; the importer is idle."
        )
    return token


def _api_base():
    return (
        getattr(settings, "TELEGRAM_API_BASE", TELEGRAM_API_BASE)
        or TELEGRAM_API_BASE
    ).rstrip("/")


def api_call(method, *, request_timeout=30, **params):
    token = _token()
    url = f"{_api_base()}/bot{token}/{method}"
    try:
        response = requests.post(url, json=params, timeout=request_timeout)
    except requests.RequestException as exc:
        raise TelegramError(f"Telegram API {method} failed: {exc}") from exc

    try:
        payload = response.json()
    except ValueError as exc:
        raise TelegramError(
            f"Telegram API {method} returned a non-JSON response "
            f"(HTTP {response.status_code})."
        ) from exc

    if not payload.get("ok"):
        description = payload.get("description") or f"HTTP {response.status_code}"
        raise TelegramError(f"Telegram API {method} error: {description}")
    return payload.get("result")


def get_me():
    """Return the bot account; used to verify the token before polling."""
    return api_call("getMe")


def get_updates(*, offset=None, timeout=25, limit=100):
    params = {
        "timeout": max(0, int(timeout)),
        "limit": max(1, min(int(limit), 100)),
        "allowed_updates": ["message", "callback_query"],
    }
    if offset is not None:
        params["offset"] = offset
    return api_call(
        "getUpdates",
        request_timeout=int(timeout) + 15,
        **params,
    ) or []


def get_file(file_id):
    return api_call("getFile", file_id=file_id)


def download_file(file_id, *, max_bytes):
    """Download a Telegram file while enforcing a hard byte limit."""
    info = get_file(file_id)
    file_path = info.get("file_path") or ""
    if not file_path:
        raise TelegramError("Telegram did not return a file_path.")
    token = _token()
    url = f"{_api_base()}/file/bot{token}/{file_path}"
    content_type = mimetypes.guess_type(file_path)[0] or "application/octet-stream"
    chunks = []
    total = 0
    try:
        with requests.get(url, stream=True, timeout=120) as response:
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", content_type).split(
                ";"
            )[0]
            for chunk in response.iter_content(chunk_size=64 * 1024):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    raise TelegramError(
                        f"File exceeds the {max_bytes // (1024 * 1024)} MB limit."
                    )
                chunks.append(chunk)
    except requests.RequestException as exc:
        raise TelegramError(f"Telegram file download failed: {exc}") from exc
    return DownloadedFile(
        data=b"".join(chunks),
        content_type=content_type,
        file_path=file_path,
    )


def send_message(chat_id, text, *, disable_web_page_preview=True, reply_markup=None):
    """Send a plain-text message, splitting Telegram's 4096-char limit."""
    if not chat_id:
        raise TelegramError("No owner chat id configured for notifications.")
    text = (text or "").strip()
    if not text:
        return None
    sent = None
    for start in range(0, len(text), 4000):
        params = {
            "chat_id": chat_id,
            "text": text[start:start + 4000],
            "disable_web_page_preview": disable_web_page_preview,
        }
        if reply_markup:
            params["reply_markup"] = reply_markup
        sent = api_call("sendMessage", **params)
    return sent


def send_document(chat_id, path):
    url = f"{_api_base()}/bot{_token()}/sendDocument"
    try:
        with open(path, "rb") as handle:
            response = requests.post(url, data={"chat_id": chat_id}, files={"document": handle}, timeout=120)
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        # The exception text can contain the bot token, so it is not repeated.
        raise TelegramError(f"Telegram file upload failed ({type(exc).__name__}).") from None
    if not payload.get("ok"):
        raise TelegramError(f"Telegram file upload error: {payload.get('description')}")
    return payload.get("result")


def answer_callback(callback_id):
    return api_call("answerCallbackQuery", callback_query_id=callback_id)


def set_webhook(url, *, secret=""):
    params = {"url": url, "allowed_updates": ["message", "callback_query"]}
    if secret:
        params["secret_token"] = secret
    return api_call("setWebhook", **params)


def delete_webhook():
    return api_call("deleteWebhook")
