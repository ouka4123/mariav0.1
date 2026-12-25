"""Long-poll Telegram for forwarded posts and process them immediately."""
import os
import re
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.importer.models import (
    ImportedProduct,
    ImportJob,
    ImportStatus,
    JobStatus,
)
from apps.importer.services.ingest import ingest_update, owner_chat_id, owner_user_ids
from apps.importer.services.jobs import run_due_jobs
from apps.importer.services.telegram_client import (
    TelegramError,
    delete_webhook,
    get_me,
    get_updates,
    is_configured,
)


def _pending_jobs():
    return ImportJob.objects.filter(
        status__in=(JobStatus.PENDING, JobStatus.RETRY)
    ).count()


def _drafts_to_review():
    return (
        ImportedProduct.objects.filter(is_rejected=False)
        .exclude(status=ImportStatus.PUBLISHED)
        .count()
    )


def _set_window_title(text):
    if os.name == "nt":
        try:
            os.system(f"title {text}")
        except Exception:
            pass


class Command(BaseCommand):
    help = (
        "Long-poll the private Telegram bot. Every forwarded post is queued and "
        "processed immediately; albums wait for the settle window."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--once",
            action="store_true",
            help="Fetch one batch, run due jobs, then exit.",
        )
        parser.add_argument(
            "--timeout",
            type=int,
            default=5,
            help="Telegram long-poll timeout in seconds (default: 5).",
        )
        parser.add_argument(
            "--check",
            action="store_true",
            help="Call getMe to verify the bot token, then exit.",
        )

    def handle(self, *args, **options):
        if not is_configured():
            raise CommandError(
                "TELEGRAM_BOT_TOKEN is not set. Add it to .env before polling."
            )
        token = str(settings.TELEGRAM_BOT_TOKEN or "").strip()
        colon_count = token.count(":")
        if colon_count != 1:
            raise CommandError(
                f"TELEGRAM_BOT_TOKEN contains {colon_count} ':' characters, "
                "but a valid token has exactly one. Delete the whole value in "
                ".env and paste the token from BotFather again."
            )
        if not re.fullmatch(r"\d+:[A-Za-z0-9_-]+", token):
            raise CommandError(
                "TELEGRAM_BOT_TOKEN is malformed. It must look like "
                "123456789:AAH... (digits, a colon, then letters/numbers). "
                "Remove quotes and spaces, then copy the token from BotFather."
            )
        if options["check"]:
            try:
                me = get_me()
            except TelegramError as exc:
                message = str(exc)
                if "Not Found" in message:
                    hint = (
                        " The token is empty, quoted, or contains a space - "
                        "paste it exactly as BotFather shows it."
                    )
                elif "Unauthorized" in message:
                    hint = " The token was revoked or is incorrect."
                else:
                    hint = " Check the token and your internet connection."
                raise CommandError(
                    f"Telegram token check failed: {message}{hint}"
                ) from exc
            username = me.get("username") or "(no username)"
            self.stdout.write(
                self.style.SUCCESS(
                    f"Bot connected: @{username} ({me.get('first_name', '')})"
                )
            )
            return

        # Telegram refuses getUpdates while a webhook is registered. The webhook
        # is an optional production mode, so a local poller must remove it first.
        try:
            delete_webhook()
        except TelegramError as exc:
            self.stderr.write(
                self.style.WARNING(
                    f"Could not remove the Telegram webhook ({exc}); "
                    "polling may fail."
                )
            )
        self.stdout.write(
            self.style.SUCCESS(
                "Telegram poller started. Forward supplier posts to the bot. "
                "Press Ctrl+C to stop."
            )
        )

        try:
            me = get_me()
            bot_label = "@" + (me.get("username") or "(no username)")
        except TelegramError:
            bot_label = "(token verified)"
        owners = owner_user_ids()
        owner_chat = owner_chat_id()
        owner_label = ", ".join(str(owner) for owner in owners)
        if not owner_label:
            owner_label = (
                f"private chat {owner_chat}"
                if owner_chat is not None
                else "not configured (all updates rejected)"
            )
        ai_label = (
            getattr(settings, "GEMINI_MODEL", "Gemini")
            if is_configured()
            else "offline parser only (no GEMINI_API_KEY)"
        )
        self.stdout.write(f"  Bot      : {bot_label}")
        self.stdout.write(f"  Owner(s) : {owner_label}")
        self.stdout.write(f"  AI       : {ai_label}")
        self.stdout.write(f"  Website  : {getattr(settings, 'SITE_BASE_URL', '')}")
        self.stdout.write(
            f"  Queue    : {_pending_jobs()} pending · "
            f"{_drafts_to_review()} draft(s) to review"
        )
        self.stdout.write("-" * 64)

        offset = None
        last_heartbeat = 0.0
        last_result = "waiting for a post"
        try:
            while True:
                try:
                    updates = get_updates(
                        offset=offset,
                        timeout=max(1, options["timeout"]),
                    )
                except TelegramError as exc:
                    # If the webhook came back (e.g. a deployment re-registered
                    # it), clear it and retry instead of spinning on the error.
                    if "webhook is active" in str(exc):
                        try:
                            delete_webhook()
                            self.stdout.write(
                                self.style.WARNING(
                                    "Removed a Telegram webhook that was "
                                    "blocking polling."
                                )
                            )
                            time.sleep(0.5)
                            continue
                        except TelegramError:
                            pass
                    self.stderr.write(self.style.ERROR(f"{exc}  (retrying in 3s)"))
                    time.sleep(3)
                    updates = []

                for update in updates:
                    update_id = update.get("update_id")
                    if update_id is not None:
                        offset = int(update_id) + 1
                    message, created = ingest_update(update)
                    if created:
                        self.stdout.write(
                            f"Queued message {message.message_id} "
                            f"from {message.source_channel}."
                        )

                for job, ok, drafts in run_due_jobs(limit=5):
                    source = job.message.source_channel or "Telegram"
                    if ok and drafts:
                        names = ", ".join(
                            (draft.name or f"draft #{draft.pk}")[:40]
                            for draft in drafts[:3]
                        )
                        extra = (
                            f" +{len(drafts) - 3} more"
                            if len(drafts) > 3
                            else ""
                        )
                        self.stdout.write(
                            self.style.SUCCESS(
                                f"  ✓ {source}: {len(drafts)} draft(s) — "
                                f"{names}{extra}"
                            )
                        )
                        last_result = f"{len(drafts)} draft(s) from {source}"
                    elif not ok:
                        self.stdout.write(
                            self.style.ERROR(
                                f"  ✗ {source}: processing failed "
                                "(retry scheduled)"
                            )
                        )
                        last_result = f"failure on {source}"

                if options["once"]:
                    break

                now = time.time()
                if now - last_heartbeat >= 15:
                    last_heartbeat = now
                    stamp = time.strftime("%H:%M:%S")
                    pending = _pending_jobs()
                    review = _drafts_to_review()
                    self.stdout.write(
                        f"[{stamp}] connected · queue {pending} · "
                        f"to review {review} · last: {last_result}"
                    )
                    _set_window_title(
                        f"Maira Bot · queue {pending} · review {review}"
                    )

                if not updates:
                    time.sleep(0.5)
        except KeyboardInterrupt:
            self.stdout.write(self.style.WARNING("Telegram poller stopped."))
