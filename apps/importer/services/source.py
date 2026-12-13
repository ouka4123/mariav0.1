"""Build working Telegram source links without inventing missing data."""

PUBLIC_TEMPLATE = "https://t.me/{username}/{message_id}"
PRIVATE_TEMPLATE = "https://t.me/c/{internal_id}/{message_id}"


def _internal_channel_id(chat_id):
    """Convert ``-1001234567890`` to the id used by t.me/c links."""
    if chat_id in (None, ""):
        return ""
    value = str(abs(int(chat_id)))
    if value.startswith("100") and len(value) > 10:
        return value[3:]
    return value


def derive_source_url(*, origin_type, chat_id, username, message_id):
    """Return ``(url, kind)`` where kind is public/private/unavailable.

    Telegram only exposes a channel username for public channels. For private
    channels the ``t.me/c/...`` form works for members who already belong to
    the channel, which is the best link the Bot API can provide.
    """
    if not message_id:
        return "", "unavailable"

    clean_username = (username or "").strip().lstrip("@")
    if clean_username:
        return (
            PUBLIC_TEMPLATE.format(
                username=clean_username,
                message_id=message_id,
            ),
            "public",
        )

    if chat_id and str(origin_type or "") in ("channel", "chat", "supergroup", "group"):
        internal_id = _internal_channel_id(chat_id)
        if internal_id:
            return (
                PRIVATE_TEMPLATE.format(
                    internal_id=internal_id,
                    message_id=message_id,
                ),
                "private",
            )

    return "", "unavailable"
