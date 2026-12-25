"""Tests for the Telegram importer staging app.

No test touches Telegram, Gemini, Cloudinary or Google Vision: every network
boundary is mocked and all media is written to a temporary MEDIA_ROOT.
"""
from decimal import Decimal
from io import BytesIO, StringIO
from unittest.mock import patch
import shutil
import tempfile

from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image, ImageDraw

from apps.accounts.models import User
from apps.products.models import Category, Color, Finish, Material, Product

from .models import (
    DuplicateFlag,
    DuplicateReview,
    ImportJob,
    ImportLog,
    ImportedProduct,
    ImporterSettings,
    ImportStatus,
    IntakeStatus,
    MediaAsset,
    MediaKind,
    SupplierChannel,
    TelegramMessage,
)
from .services.duplicates import check_media_duplicates
from .services.ingest import ingest_update, is_authorized
from .services.mapping import build_drafts, canonical_color, canonical_finish, canonical_material
from .services.pricing import (
    calculate_selling_price,
    parse_supplier_price,
    resolve_price,
)
from .services.publishing import PublishError, publish_draft, reject_draft
from .services.source import derive_source_url
from .services.telegram_client import get_updates
from .services.telegram_parse import combined_text, parse_update


def text_update(message_id=11, text="Details 50 DH", **kwargs):
    """A forwarded description with no photo (like a second supplier message)."""
    kwargs.setdefault("update_id", message_id)
    update = telegram_update(message_id=message_id, caption="", **kwargs)
    message = update["message"]
    message.pop("photo", None)
    message.pop("caption", None)
    message["text"] = text
    return update


def make_image(color="red", size=(160, 120), fmt="JPEG"):
    buffer = BytesIO()
    Image.new("RGB", size, color).save(buffer, format=fmt)
    return buffer.getvalue()


def make_color_image(color=(220, 20, 60), size=(160, 120), fmt="JPEG"):
    """A vivid stone-coloured disc on a white studio background."""
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    width, height = size
    draw.ellipse(
        (width // 4, height // 6, width * 3 // 4, height * 5 // 6),
        fill=color,
    )
    buffer = BytesIO()
    image.save(buffer, format=fmt)
    return buffer.getvalue()


def telegram_update(
    *,
    update_id=1,
    message_id=10,
    chat_id=555,
    user_id=777,
    caption="Bracelet 10 DH",
    media_group_id=None,
    username="supplier",
    chat_type="private",
):
    message = {
        "message_id": message_id,
        "date": 1700000000,
        "chat": {"id": chat_id, "type": chat_type},
        "from": {"id": user_id, "first_name": "Owner"},
        "caption": caption,
        "photo": [
            {
                "file_id": f"file-{message_id}",
                "file_unique_id": f"unique-{message_id}",
                "width": 800,
                "height": 600,
                "file_size": 2048,
            }
        ],
        "forward_origin": {
            "type": "channel",
            "chat": {
                "id": -1001234567890,
                "username": username,
                "title": "Supplier Channel",
            },
            "message_id": 99,
            "date": 1699990000,
        },
    }
    if media_group_id:
        message["media_group_id"] = media_group_id
    return {"update_id": update_id, "message": message}


class ImporterTestBase(TestCase):
    def setUp(self):
        self._media_root = tempfile.mkdtemp(prefix="importer-test-")
        self._override = override_settings(
            MEDIA_ROOT=self._media_root,
            TELEGRAM_OWNER_USER_IDS=[777],
            TELEGRAM_OWNER_CHAT_ID="555",
            GEMINI_API_KEY="",
            CLOUDINARY_URL="",
            IMPORT_ALBUM_SETTLE_SECONDS=0,
        )
        self._override.enable()
        self.addCleanup(self._override.disable)
        self.addCleanup(shutil.rmtree, self._media_root, True)

    def make_message(self, **kwargs):
        message, created = ingest_update(telegram_update(**kwargs))
        self.assertTrue(created)
        return message

    def make_draft(self, message, *, with_photo=True, name="Test Bracelet"):
        draft = ImportedProduct.objects.create(
            message=message,
            name=name,
            category=Category.objects.get_or_create(name="Bracelets")[0],
            supplier_price=Decimal("10.00"),
            price_confidence=1.0,
            selling_price=Decimal("30.00"),
            needs_price_confirmation=False,
            status=ImportStatus.READY,
            approved_at=timezone.now(),
        )
        if with_photo:
            asset = MediaAsset(
                message=message,
                kind=MediaKind.ORIGINAL_PHOTO,
                original_filename="photo.jpg",
                content_type="image/jpeg",
                size=1024,
                sha256="a" * 64,
                dhash="0f0f0f0f0f0f0f0f",
                width=100,
                height=100,
            )
            asset.file.save(
                "photo.jpg", ContentFile(make_image()), save=False
            )
            asset.save()
            draft.photo_assets.add(asset)
            draft.main_media = asset
            draft.save()
        return draft


class TelegramAuthorizationTests(SimpleTestCase):
    def test_rejects_updates_when_no_owner_is_configured(self):
        parsed = parse_update(telegram_update())
        with override_settings(TELEGRAM_OWNER_USER_IDS=[], TELEGRAM_OWNER_CHAT_ID=""):
            self.assertFalse(is_authorized(parsed))

    def test_allows_configured_owner_user_id_without_chat_id(self):
        parsed = parse_update(telegram_update())
        with override_settings(TELEGRAM_OWNER_USER_IDS=[777], TELEGRAM_OWNER_CHAT_ID=""):
            self.assertTrue(is_authorized(parsed))

    def test_allows_configured_owner_chat_id_without_user_ids(self):
        parsed = parse_update(telegram_update())
        with override_settings(TELEGRAM_OWNER_USER_IDS=[], TELEGRAM_OWNER_CHAT_ID="555"):
            self.assertTrue(is_authorized(parsed))

    def test_rejects_invalid_owner_configuration(self):
        parsed = parse_update(telegram_update())
        with override_settings(
            TELEGRAM_OWNER_USER_IDS=["not-a-user-id"],
            TELEGRAM_OWNER_CHAT_ID="not-a-chat-id",
        ):
            self.assertFalse(is_authorized(parsed))


class PricingTests(TestCase):
    def test_currency_marked_price_is_parsed(self):
        parsed = parse_supplier_price("Prix: 120 DH seulement")
        self.assertEqual(parsed.amount, Decimal("120.00"))
        self.assertGreaterEqual(parsed.confidence, 0.9)

    def test_arabic_digits_and_dirham(self):
        parsed = parse_supplier_price("١٢٠ درهم")
        self.assertEqual(parsed.amount, Decimal("120.00"))

    def test_bare_number_is_medium_confidence(self):
        parsed = parse_supplier_price("bracelet acier 45")
        self.assertEqual(parsed.amount, Decimal("45.00"))
        self.assertLess(parsed.confidence, 0.6)

    def test_range_is_ambiguous(self):
        parsed = parse_supplier_price("10 - 15 DH")
        self.assertIsNone(parsed.amount)

    def test_conflicting_currency_amounts(self):
        parsed = parse_supplier_price("10 DH or 20 DH")
        self.assertIsNone(parsed.amount)

    def test_missing_price_leaves_selling_price_empty(self):
        resolved = resolve_price(text="beautiful bracelet", ai_price=None)
        self.assertIsNone(resolved.amount)
        self.assertIsNone(resolved.selling_price)
        self.assertTrue(resolved.needs_confirmation)

    def test_margin_is_added_deterministically(self):
        self.assertEqual(
            calculate_selling_price(Decimal("10.00"), Decimal("20.00")),
            Decimal("30.00"),
        )
        resolved = resolve_price(
            text="10 DH", ai_price=None, margin=Decimal("20.00")
        )
        self.assertEqual(resolved.amount, Decimal("10.00"))
        self.assertEqual(resolved.selling_price, Decimal("30.00"))
        self.assertFalse(resolved.needs_confirmation)

    def test_text_and_ai_disagreement_blocks_pricing(self):
        resolved = resolve_price(
            text="10 DH",
            ai_price={"amount": 25, "confidence": 0.95, "raw": "25 DH"},
        )
        self.assertIsNone(resolved.amount)
        self.assertIsNone(resolved.selling_price)
        self.assertTrue(resolved.needs_confirmation)


class SourceUrlTests(TestCase):
    def test_public_channel_link(self):
        url, kind = derive_source_url(
            origin_type="channel", chat_id=-1001, username="shop", message_id=42
        )
        self.assertEqual((url, kind), ("https://t.me/shop/42", "public"))

    def test_private_channel_link(self):
        url, kind = derive_source_url(
            origin_type="channel",
            chat_id=-1001234567890,
            username="",
            message_id=42,
        )
        self.assertEqual((url, kind), ("https://t.me/c/1234567890/42", "private"))

    def test_no_message_id_is_unavailable(self):
        self.assertEqual(
            derive_source_url(
                origin_type="channel", chat_id=-1, username="x", message_id=None
            ),
            ("", "unavailable"),
        )


class TelegramParseTests(TestCase):
    def test_forward_origin_is_captured(self):
        parsed = parse_update(telegram_update())
        self.assertTrue(parsed.is_forwarded)
        self.assertTrue(parsed.forward_origin_present)
        self.assertEqual(parsed.origin_chat_username, "supplier")
        self.assertEqual(parsed.origin_message_id, 99)
        self.assertEqual(parsed.source_url_kind, "public")
        self.assertEqual(len(parsed.media), 1)
        self.assertEqual(parsed.media[0]["kind"], MediaKind.ORIGINAL_PHOTO)

    def test_legacy_forward_fields_still_work(self):
        update = telegram_update()
        message = update["message"]
        message.pop("forward_origin")
        message["forward_from_chat"] = {
            "id": -1001234567890,
            "username": "legacy",
            "title": "Legacy",
        }
        message["forward_from_message_id"] = 7
        message["forward_date"] = 1699990000
        parsed = parse_update(update)
        self.assertTrue(parsed.is_forwarded)
        self.assertEqual(parsed.origin_chat_username, "legacy")
        self.assertEqual(parsed.origin_message_id, 7)

    def test_copied_message_has_no_forward_origin(self):
        update = telegram_update()
        update["message"].pop("forward_origin")
        parsed = parse_update(update)
        self.assertFalse(parsed.forward_origin_present)
        self.assertEqual(parsed.source_url_kind, "unavailable")

    def test_album_text_is_deduplicated(self):
        first = parse_update(telegram_update(media_group_id="g1", caption="Set 20 DH"))
        second = parse_update(
            telegram_update(
                update_id=2, message_id=11, media_group_id="g1", caption="Set 20 DH"
            )
        )
        self.assertEqual(combined_text([first, second]), "Set 20 DH")


class IngestTests(ImporterTestBase):
    def test_message_and_job_created_once(self):
        message, created = ingest_update(telegram_update())
        self.assertTrue(created)
        self.assertEqual(message.intake_status, IntakeStatus.RECEIVED)
        self.assertEqual(ImportJob.objects.count(), 1)
        self.assertEqual(ImportLog.objects.count(), 1)

        again, created_again = ingest_update(telegram_update())
        self.assertFalse(created_again)
        self.assertEqual(again.pk, message.pk)
        self.assertEqual(TelegramMessage.objects.count(), 1)
        self.assertEqual(ImportJob.objects.count(), 1)

    def test_channel_is_recorded(self):
        message = self.make_message()
        channel = SupplierChannel.objects.get(telegram_chat_id=-1001234567890)
        self.assertEqual(channel.username, "supplier")
        self.assertEqual(channel.title, "Supplier Channel")
        self.assertEqual(message.source_channel, "Supplier Channel")

    def test_unauthorized_sender_is_ignored(self):
        message, reason = ingest_update(telegram_update(user_id=999))
        self.assertIsNone(message)
        self.assertEqual(reason, "unauthorized")
        self.assertEqual(TelegramMessage.objects.count(), 0)

    def test_group_chat_is_ignored(self):
        message, reason = ingest_update(telegram_update(chat_type="group"))
        self.assertIsNone(message)
        self.assertEqual(reason, "unauthorized")

    def test_album_is_delayed_by_settle_window(self):
        with override_settings(IMPORT_ALBUM_SETTLE_SECONDS=5):
            message = self.make_message(media_group_id="album-1")
        self.assertGreater(message.scheduled_at, timezone.now())


class MessageMergeTests(ImporterTestBase):
    DETAILS = "Bracelet OR AG\n🔥 50 درهم فقط"

    @patch("apps.importer.services.notifications.send_message")
    @patch("apps.importer.services.media.download_file")
    def test_description_after_photos_merges_into_the_draft(self, download, _notify):
        from .services.pipeline import process_message
        from .services.telegram_client import DownloadedFile

        download.return_value = DownloadedFile(
            data=make_image(), content_type="image/jpeg", file_path="p.jpg"
        )
        media = self.make_message(caption="")
        process_message(media)
        self.assertEqual(ImportedProduct.objects.count(), 1)

        text_message, created = ingest_update(
            text_update(message_id=11, text=self.DETAILS)
        )
        self.assertFalse(created)
        self.assertEqual(ImportedProduct.objects.count(), 1)

        draft = ImportedProduct.objects.get()
        self.assertIn("50 درهم", draft.source_text)
        self.assertEqual(draft.supplier_price, Decimal("50.00"))
        text_message.refresh_from_db()
        self.assertEqual(text_message.intake_status, IntakeStatus.PROCESSED)
        self.assertFalse(
            ImportJob.objects.filter(
                message=text_message, status="pending"
            ).exists()
        )

    @patch("apps.importer.services.notifications.send_message")
    @patch("apps.importer.services.media.download_file")
    def test_description_before_photos_is_absorbed(self, download, _notify):
        from .services.pipeline import process_message
        from .services.telegram_client import DownloadedFile

        download.return_value = DownloadedFile(
            data=make_image(), content_type="image/jpeg", file_path="p.jpg"
        )
        text_message, created = ingest_update(
            text_update(message_id=9, text=self.DETAILS)
        )
        self.assertTrue(created)

        media = self.make_message(message_id=10, caption="")
        process_message(media)

        self.assertEqual(ImportedProduct.objects.count(), 1)
        draft = ImportedProduct.objects.get()
        self.assertIn("50 درهم", draft.source_text)
        self.assertEqual(draft.supplier_price, Decimal("50.00"))
        self.assertTrue(draft.photo_assets.exists())
        text_message.refresh_from_db()
        self.assertEqual(text_message.intake_status, IntakeStatus.PROCESSED)

    @patch("apps.importer.services.notifications.send_message")
    @patch("apps.importer.services.media.download_file")
    def test_text_without_photos_stays_its_own_draft(self, download, _notify):
        from .services.pipeline import process_message

        with override_settings(IMPORT_TEXT_SETTLE_SECONDS=0):
            text_message, created = ingest_update(
                text_update(message_id=12, text="Text only 30 درهم")
            )
        self.assertTrue(created)
        process_message(text_message)
        self.assertEqual(ImportedProduct.objects.count(), 1)
        draft = ImportedProduct.objects.get()
        self.assertEqual(draft.source_text, "Text only 30 درهم")

    @patch("apps.importer.services.notifications.send_message")
    @patch("apps.importer.services.media.download_file")
    def test_description_from_another_supplier_does_not_merge(self, download, _notify):
        from .services.pipeline import process_message
        from .services.telegram_client import DownloadedFile

        download.return_value = DownloadedFile(
            data=make_image(), content_type="image/jpeg", file_path="p.jpg"
        )
        media = self.make_message(caption="")
        process_message(media)

        other = text_update(message_id=11, text=self.DETAILS)
        other["message"]["forward_origin"]["chat"]["id"] = -1009999999999
        other["message"]["forward_origin"]["chat"]["username"] = "other-supplier"
        other_message, created = ingest_update(other)
        self.assertTrue(created)
        process_message(other_message)
        self.assertEqual(ImportedProduct.objects.count(), 2)


class ColorDetectionTests(ImporterTestBase):
    PALETTE = {
        (220, 20, 60): "Red",
        (30, 60, 220): "Blue",
        (20, 160, 60): "Green",
        (130, 40, 200): "Purple",
        (240, 90, 180): "Pink",
        (30, 190, 190): "Turquoise",
    }

    def _asset(self, message, color, name="photo.jpg"):
        asset = MediaAsset(
            message=message,
            kind=MediaKind.ORIGINAL_PHOTO,
            content_type="image/jpeg",
        )
        asset.file.save(name, ContentFile(make_color_image(color)), save=True)
        return asset

    def _draft(self, message, **kwargs):
        defaults = {
            "name": "Colour Set",
            "status": ImportStatus.NEEDS_REVIEW,
            "supplier_price": Decimal("35.00"),
            "selling_price": Decimal("55.00"),
            "price_confidence": 1.0,
            "needs_price_confirmation": False,
        }
        defaults.update(kwargs)
        return ImportedProduct.objects.create(message=message, **defaults)

    def _colour_assets(self, message):
        return [
            self._asset(message, color, name=f"colour-{index}.jpg")
            for index, color in enumerate(self.PALETTE)
        ]

    def test_suggest_color_recognises_vivid_stones(self):
        from .services.colors import suggest_color

        message = self.make_message()
        for color, label in self.PALETTE.items():
            asset = self._asset(message, color, name=f"{label}.jpg")
            result = suggest_color(asset)
            self.assertIsNotNone(result, label)
            self.assertEqual(result["label"], label)

    def test_gold_plated_photo_is_not_mistaken_for_a_stone_colour(self):
        from .services.colors import suggest_color

        asset = self._asset(self.make_message(), (212, 175, 55), name="gold.jpg")
        self.assertEqual(suggest_color(asset)["label"], "Gold")

    def test_sync_creates_one_variation_per_colour_with_photo(self):
        from .services.mapping import sync_detected_variations

        message = self.make_message()
        draft = self._draft(message)
        draft.photo_assets.set(self._colour_assets(message))

        variations = sync_detected_variations(draft)

        self.assertEqual(len(variations), len(self.PALETTE))
        self.assertEqual(
            {variation.label for variation in variations}, set(self.PALETTE.values())
        )
        self.assertTrue(all(variation.image_id for variation in variations))
        self.assertTrue(all(variation.auto_detected for variation in variations))
        self.assertTrue(
            all(variation.supplier_price == Decimal("35.00") for variation in variations)
        )

    def test_reviewer_edit_is_never_overwritten(self):
        from .services.mapping import sync_detected_variations

        message = self.make_message()
        draft = self._draft(message)
        draft.photo_assets.set(self._colour_assets(message))
        sync_detected_variations(draft)
        self.assertEqual(draft.variations.count(), len(self.PALETTE))

        edited = draft.variations.first()
        edited.auto_detected = False
        edited.save(update_fields=("auto_detected", "updated_at"))

        self.assertEqual(sync_detected_variations(draft), [])
        self.assertEqual(draft.variations.count(), len(self.PALETTE))

    def test_saving_untouched_rows_keeps_them_refreshable(self):
        from apps.accounts.models import User
        from .forms import VariationFormSet
        from .services.mapping import sync_detected_variations

        staff = User.objects.create_user(
            email="variations@example.com", password="StaffPass123!", is_staff=True
        )
        self.client.force_login(staff)
        message = self.make_message()
        draft = self._draft(message)
        draft.photo_assets.set(self._colour_assets(message))
        sync_detected_variations(draft, replace_auto=True)
        url = reverse("importer:detail", args=[draft.pk])

        def post_rows(overrides):
            formset = VariationFormSet(instance=draft, prefix="variations")
            existing = draft.variations.count()
            data = {
                "action": "variations",
                "variations-TOTAL_FORMS": str(existing),
                "variations-INITIAL_FORMS": str(existing),
                "variations-MIN_NUM_FORMS": "0",
                "variations-MAX_NUM_FORMS": "1000",
            }
            for index, form in enumerate(formset.forms[:existing]):
                for name in form.fields:
                    if name == "id":
                        value = form.instance.pk
                    elif name.endswith("_id"):
                        value = getattr(form.instance, name) or ""
                    elif name == "image":
                        value = form.instance.image_id or ""
                    elif name == "draft":
                        value = draft.pk
                    else:
                        value = form.initial.get(name, "")
                    if value is None:
                        value = ""
                    if name in ("is_active", "price_is_manual"):
                        value = "True" if value else "False"
                    data[f"variations-{index}-{name}"] = str(value)
            data.update(overrides)
            return self.client.post(url, data)

        response = post_rows({})
        self.assertRedirects(response, url)
        self.assertTrue(draft.variations.filter(auto_detected=True).count(), len(self.PALETTE))

        first = VariationFormSet(instance=draft, prefix="variations").forms[0].instance
        response = post_rows({"variations-0-label": "Edited label"})
        self.assertRedirects(response, url)
        first.refresh_from_db()
        self.assertEqual(first.label, "Edited label")
        self.assertFalse(first.auto_detected)
        self.assertEqual(
            draft.variations.filter(auto_detected=True).count(), len(self.PALETTE) - 1
        )

    def test_approved_draft_is_not_touched(self):
        from .services.mapping import sync_detected_variations

        message = self.make_message()
        draft = self._draft(message, approved_at=timezone.now())
        draft.photo_assets.set(self._colour_assets(message))
        self.assertEqual(sync_detected_variations(draft), [])
        self.assertEqual(draft.variations.count(), 0)

    def test_detect_action_creates_auto_variations(self):
        from apps.accounts.models import User

        staff = User.objects.create_user(
            email="colours@example.com", password="StaffPass123!", is_staff=True
        )
        self.client.force_login(staff)
        message = self.make_message()
        draft = self._draft(message)
        draft.photo_assets.set(self._colour_assets(message))

        response = self.client.post(
            reverse("importer:detail", args=[draft.pk]),
            {"action": "detect_colours"},
        )

        self.assertRedirects(response, reverse("importer:detail", args=[draft.pk]))
        self.assertEqual(draft.variations.count(), len(self.PALETTE))

    @patch("apps.importer.services.notifications.send_message")
    @patch("apps.importer.services.media.download_file")
    def test_multi_photo_post_gets_colour_variations_automatically(
        self, download, _notify
    ):
        from .services.pipeline import process_message
        from .services.telegram_client import DownloadedFile

        colors = [(220, 20, 60), (30, 60, 220), (20, 160, 60)]
        payloads = {
            f"file-{10 + index}": make_color_image(color)
            for index, color in enumerate(colors)
        }

        def fake_download(file_id, **kwargs):
            return DownloadedFile(
                data=payloads[file_id],
                content_type="image/jpeg",
                file_path="photo.jpg",
            )

        download.side_effect = fake_download
        messages = [
            self.make_message(
                update_id=index + 1,
                message_id=10 + index,
                media_group_id="colours",
                caption="Colour set 35 درهم",
            )
            for index in range(3)
        ]

        drafts = process_message(messages[0])

        self.assertEqual(len(drafts), 1)
        draft = drafts[0]
        self.assertEqual(draft.photo_assets.count(), 3)
        self.assertEqual(draft.variations.count(), 3)
        self.assertEqual(
            {variation.label for variation in draft.variations.all()},
            {"Red", "Blue", "Green"},
        )


class LensUrlTests(TestCase):
    def test_private_hosts_never_build_lens_links(self):
        from .services.lens import lens_search_url

        for url in (
            "http://127.0.0.1:8000/media/a.jpg",
            "http://localhost/media/a.jpg",
            "http://192.168.1.20/media/a.jpg",
            "http://10.0.0.4/media/a.jpg",
            "http://172.16.0.9/media/a.jpg",
            "http://server.local/media/a.jpg",
            "",
        ):
            self.assertEqual(lens_search_url(url), "", url)

    def test_public_url_builds_the_upload_link(self):
        from .services.lens import lens_search_url

        url = lens_search_url("https://res.cloudinary.com/demo/image/upload/a.jpg")
        self.assertTrue(url.startswith("https://lens.google.com/uploadbyurl?url="))
        self.assertIn("res.cloudinary.com", url)


class PublicHostTests(ImporterTestBase):
    def setUp(self):
        super().setUp()
        self.message = self.make_message()
        self.draft = self.make_draft(self.message)
        self.asset = self.draft.photo_assets.first()

    @patch("apps.importer.services.public_host.requests.post")
    def test_uploads_once_and_caches_the_public_url(self, post):
        from .services.public_host import public_url_for

        post.return_value.status_code = 200
        post.return_value.text = "https://files.catbox.moe/abc.jpg"
        self.assertEqual(
            public_url_for(self.asset), "https://files.catbox.moe/abc.jpg"
        )
        self.asset.refresh_from_db()
        self.assertEqual(self.asset.public_url, "https://files.catbox.moe/abc.jpg")
        self.assertIsNotNone(self.asset.public_url_at)

        # A second click reuses the cached URL and does not upload again.
        self.assertEqual(
            public_url_for(self.asset), "https://files.catbox.moe/abc.jpg"
        )
        self.assertEqual(post.call_count, 1)

    @patch("apps.importer.services.public_host.requests.post")
    def test_rejects_a_host_response_that_is_not_a_url(self, post):
        from .services.public_host import PublicHostError, public_url_for

        post.return_value.status_code = 200
        post.return_value.text = "<html>upload failed</html>"
        with self.assertRaises(PublicHostError):
            public_url_for(self.asset)
        self.asset.refresh_from_db()
        self.assertEqual(self.asset.public_url, "")

    @override_settings(IMPORT_LENS_ALLOW_PUBLIC_UPLOAD=False)
    def test_disabled_public_upload_explains_the_fix(self):
        from .services.public_host import PublicHostError, public_url_for

        with self.assertRaisesMessage(PublicHostError, "CLOUDINARY_URL"):
            public_url_for(self.asset)


class ImageEditTests(ImporterTestBase):
    def setUp(self):
        super().setUp()
        self.message = self.make_message()
        self.draft = self.make_draft(self.message)
        self.asset = self.draft.photo_assets.first()

    def test_edit_creates_a_new_asset_and_keeps_the_original(self):
        from .services.crop import edit_asset

        original_sha = self.asset.sha256
        edited = edit_asset(
            self.draft,
            self.asset,
            x=100,
            y=100,
            width=500,
            height=500,
            rotation=90,
        )
        self.assertNotEqual(edited.pk, self.asset.pk)
        self.assertEqual(edited.kind, MediaKind.CROPPED)
        self.assertEqual(edited.parent_id, self.asset.pk)
        self.assertEqual(edited.crop_box["rotation"], 90)
        self.assertTrue(self.draft.photo_assets.filter(pk=edited.pk).exists())
        self.asset.refresh_from_db()
        self.assertEqual(self.asset.sha256, original_sha)

    def test_edit_can_become_main_and_link_a_variation(self):
        from .services.crop import edit_asset

        variation = self.draft.variations.create(label="Blue")
        edited = edit_asset(
            self.draft, self.asset, make_main=True, variation=variation
        )
        self.draft.refresh_from_db()
        variation.refresh_from_db()
        self.assertEqual(self.draft.main_media_id, edited.pk)
        self.assertEqual(variation.image_id, edited.pk)

    def test_edit_rejects_an_invalid_rotation(self):
        from .services.crop import CropError, edit_asset

        with self.assertRaises(CropError):
            edit_asset(self.draft, self.asset, rotation=45)

    def test_edit_rejects_a_crop_that_falls_outside_the_image(self):
        from .services.crop import CropError, edit_asset

        with self.assertRaisesMessage(CropError, "too small"):
            edit_asset(self.draft, self.asset, x=1000, width=1000)


class TextExtractionTests(ImporterTestBase):
    DETAILS = (
        "✅_اصومبل توليب ديال acier inoxydablle فيه 3 قطع : "
        "كورميط + حلاقة وخاتم🤩😍\n✅ الثمن فقط 35 درهم 😍😍😍"
    )

    def test_arabic_french_caption_is_parsed(self):
        from .services.text_extraction import parse_supplier_text

        extraction = parse_supplier_text(self.DETAILS)
        self.assertIsNotNone(extraction)
        product = extraction["products"][0]
        self.assertEqual(extraction["grouping_type"], "ensemble")
        self.assertEqual(product["name"], "Tulip Stainless Steel 3-Piece Set")
        self.assertEqual(product["material"], "stainless steel")
        self.assertEqual(product["category"], "set")
        self.assertEqual(product["product_type"], "set")
        self.assertEqual(
            [piece["name"] for piece in product["included_pieces"]],
            ["Bracelet", "Earrings", "Ring"],
        )
        self.assertNotIn("درهم", product["description"])
        self.assertNotIn("✅", product["description"])

    def test_single_piece_post_gets_its_category(self):
        from .services.text_extraction import parse_supplier_text

        extraction = parse_supplier_text("Bracelet acier inoxydable 45 درهم")
        product = extraction["products"][0]
        self.assertEqual(extraction["grouping_type"], "individual")
        self.assertEqual(product["category"], "Bracelet")
        self.assertEqual(product["product_type"], "bracelet")
        self.assertEqual(product["material"], "stainless steel")

    def test_price_only_text_is_not_a_product(self):
        from .services.text_extraction import parse_supplier_text

        self.assertIsNone(parse_supplier_text("35 درهم فقط"))

    @patch("apps.importer.services.notifications.send_message")
    @patch("apps.importer.services.media.download_file")
    def test_offline_parser_fills_the_draft_without_a_key(self, download, _notify):
        from .services.pipeline import process_message
        from .services.telegram_client import DownloadedFile

        download.return_value = DownloadedFile(
            data=make_image(), content_type="image/jpeg", file_path="p.jpg"
        )
        message = self.make_message(caption=self.DETAILS)
        drafts = process_message(message)

        self.assertEqual(len(drafts), 1)
        draft = drafts[0]
        self.assertEqual(draft.name, "Tulip Stainless Steel 3-Piece Set")
        self.assertEqual(draft.category.name, "Sets")
        self.assertEqual(draft.material.name, "Stainless Steel")
        self.assertEqual(draft.pieces.count(), 3)
        self.assertEqual(draft.supplier_price, Decimal("35.00"))
        self.assertEqual(draft.selling_price, Decimal("55.00"))
        self.assertNotIn("درهم", draft.description)

    @patch("apps.importer.services.notifications.send_message")
    @patch("apps.importer.services.media.download_file")
    def test_merged_details_fill_blank_fields_without_ai(self, download, _notify):
        from .services.pipeline import process_message
        from .services.telegram_client import DownloadedFile

        download.return_value = DownloadedFile(
            data=make_image(), content_type="image/jpeg", file_path="p.jpg"
        )
        media = self.make_message(caption="")
        process_message(media)
        draft = ImportedProduct.objects.get()
        self.assertEqual(draft.name, "")

        ingest_update(text_update(message_id=11, text=self.DETAILS))

        draft.refresh_from_db()
        self.assertEqual(draft.name, "Tulip Stainless Steel 3-Piece Set")
        self.assertEqual(draft.material.name, "Stainless Steel")
        self.assertEqual(draft.pieces.count(), 3)
        self.assertEqual(draft.supplier_price, Decimal("35.00"))

    def test_parse_text_action_fills_an_existing_draft(self):
        from apps.accounts.models import User

        staff = User.objects.create_user(
            email="parse@example.com", password="StaffPass123!", is_staff=True
        )
        self.client.force_login(staff)
        message = self.make_message()
        draft = ImportedProduct.objects.create(
            message=message,
            source_text=self.DETAILS,
            supplier_price=Decimal("35.00"),
            selling_price=Decimal("55.00"),
            needs_price_confirmation=False,
            status=ImportStatus.NEEDS_REVIEW,
        )

        response = self.client.post(
            reverse("importer:detail", args=[draft.pk]),
            {"action": "parse_text"},
        )

        self.assertRedirects(response, reverse("importer:detail", args=[draft.pk]))
        draft.refresh_from_db()
        self.assertEqual(draft.name, "Tulip Stainless Steel 3-Piece Set")
        self.assertEqual(draft.material.name, "Stainless Steel")
        self.assertEqual(draft.pieces.count(), 3)
        self.assertNotIn("درهم", draft.description)


    def test_piece_count_sets_quantities(self):
        from .services.text_extraction import parse_supplier_text

        extraction = parse_supplier_text(
            "طقم 3 قطع: كورميط + حلاقة + خاتم 80 درهم"
        )
        product = extraction["products"][0]
        self.assertEqual(extraction["grouping_type"], "ensemble")
        self.assertEqual(
            [(piece["name"], piece["quantity"]) for piece in product["included_pieces"]],
            [("Bracelet", 1), ("Earrings", 1), ("Ring", 1)],
        )

        single = parse_supplier_text("خاتم 2p 30 درهم")
        self.assertEqual(single["products"][0]["included_pieces"][0]["quantity"], 2)

    def test_colour_after_el_lawn_creates_variations(self):
        from .services.text_extraction import parse_supplier_text

        extraction = parse_supplier_text(
            "سوار ستانلس اللون: أزرق وأخضر 55 درهم"
        )
        product = extraction["products"][0]
        self.assertEqual(
            [variation["label"] for variation in product["variations"]],
            ["Blue", "Green"],
        )
        self.assertIsNone(product["color"])

    def test_ensemble_typo_and_stainless_steel(self):
        from .services.text_extraction import parse_supplier_text

        extraction = parse_supplier_text(
            "اصومبل توليب ديال acier inoxydablle فيه 3 قطع "
            "كورميط + حلاقة وخاتم 35 درهم"
        )
        product = extraction["products"][0]
        self.assertEqual(extraction["grouping_type"], "ensemble")
        self.assertEqual(product["material"], "stainless steel")
        self.assertEqual(product["category"], "set")
        self.assertIn("Stainless Steel", product["name"])
        self.assertIn("3-Piece", product["name"])

    def test_names_are_never_bare_material_or_set(self):
        from .services.text_extraction import parse_supplier_text

        for text, expected in (
            ("براسلي ستانلس 25 درهم", "Bracelet"),
            ("سنسلة فضة 925 120 درهم", "Necklace"),
            ("طقم خراطيش ذهبي 3 قطع 80 درهم", "3-Piece"),
        ):
            product = parse_supplier_text(text)["products"][0]
            self.assertIn(expected, product["name"], text)
            self.assertNotEqual(product["name"].lower(), "set")

    def test_merge_guard_blocks_a_different_price(self):
        from .services.merging import should_merge_text

        message = self.make_message()
        draft = ImportedProduct.objects.create(
            message=message,
            source_text="طقم 35 درهم",
            supplier_price=Decimal("35.00"),
            status=ImportStatus.NEEDS_REVIEW,
        )
        allowed, reason = should_merge_text(draft, "باك XUPING 45 درهم")
        self.assertFalse(allowed)
        self.assertIn("45", reason)

        allowed, _ = should_merge_text(draft, "نفس الطقم 35 درهم")
        self.assertTrue(allowed)

        allowed, _ = should_merge_text(draft, "تفاصيل إضافية بدون ثمن")
        self.assertTrue(allowed)

    def test_combine_fills_missing_colour_from_offline(self):
        from .services.extraction_compare import combine_extractions
        from .services.text_extraction import parse_supplier_text

        ai = {
            "grouping_type": "individual",
            "products": [
                {
                    "name": "Gold Plated Necklace",
                    "category": "Necklace",
                    "description": "A necklace.",
                    "material": None,
                    "finish": "gold plated",
                    "color": None,
                    "product_type": "necklace",
                    "included_pieces": [],
                    "supplier_price": {"amount": 120, "confidence": 0.9},
                    "confidence": {},
                    "variations": [],
                }
            ],
            "notes": "",
        }
        offline = parse_supplier_text("سنسلة مطلي بالذهب اللون: أزرق 120 درهم")
        combined = combine_extractions(ai, offline)
        product = combined["products"][0]
        self.assertEqual(product["name"], "Gold Plated Necklace")
        self.assertEqual(product["color"], "blue")
        self.assertIn("offline", combined["notes"])

    def test_offline_keeps_the_price_phrase(self):
        from .services.text_extraction import parse_supplier_text

        product = parse_supplier_text("خاتم فضة 35 درهم")["products"][0]
        self.assertIn("35", product["supplier_price"]["raw"])
        self.assertIn("درهم", product["supplier_price"]["raw"])

    def test_offline_splits_a_multi_product_caption(self):
        from .services.text_extraction import parse_supplier_text_products

        result = parse_supplier_text_products(
            "✅ خاتم فضة اللون: أزرق 35 درهم\n"
            "✅ سوار ستانلس 45 درهم\n"
            "✅ عقد مطلي بالذهب 60 درهم"
        )
        self.assertIsNotNone(result)
        self.assertEqual(result["grouping_type"], "collection")
        self.assertEqual(len(result["products"]), 3)
        raws = " ".join(
            product["supplier_price"]["raw"] for product in result["products"]
        )
        for amount in ("35", "45", "60"):
            self.assertIn(amount, raws)

    def test_offline_splits_plain_lines_with_prices(self):
        from .services.text_extraction import parse_supplier_text_products

        result = parse_supplier_text_products(
            "خاتم فضة 35 درهم\nسوار ستانلس 45 درهم"
        )
        self.assertIsNotNone(result)
        self.assertEqual(len(result["products"]), 2)

    def test_single_product_caption_is_not_split(self):
        from .services.text_extraction import parse_supplier_text_products

        self.assertIsNone(
            parse_supplier_text_products("خاتم فضة 35 درهم")
        )
        self.assertIsNone(
            parse_supplier_text_products(
                "طقم 3 قطع: كورميط + حلاقة + خاتم 80 درهم"
            )
        )

    def test_combine_prefers_a_multi_product_offline_split(self):
        from .services.extraction_compare import combine_extractions
        from .services.text_extraction import parse_supplier_text_products

        ai = {
            "grouping_type": "individual",
            "products": [
                {
                    "name": "Mixed Jewellery",
                    "supplier_price": {"amount": None, "confidence": 0.2},
                    "confidence": {},
                }
            ],
            "notes": "",
        }
        offline = parse_supplier_text_products(
            "✅ خاتم فضة 35 درهم\n✅ سوار ستانلس 45 درهم"
        )
        combined = combine_extractions(ai, offline)
        self.assertEqual(combined["grouping_type"], "collection")
        self.assertEqual(len(combined["products"]), 2)
        self.assertIn("Offline parser split", combined["notes"])


class MediaStorageTests(ImporterTestBase):
    @patch("apps.importer.services.media.download_file")
    def test_original_photo_is_hashed_and_stored(self, download):
        from .services.telegram_client import DownloadedFile

        download.return_value = DownloadedFile(
            data=make_image(), content_type="image/jpeg", file_path="p.jpg"
        )
        message = self.make_message()
        from .services.media import store_message_media

        assets = store_message_media(message)
        self.assertEqual(len(assets), 1)
        asset = assets[0]
        self.assertEqual(asset.kind, MediaKind.ORIGINAL_PHOTO)
        self.assertEqual(len(asset.sha256), 64)
        self.assertTrue(asset.dhash)
        self.assertEqual((asset.width, asset.height), (160, 120))
        self.assertTrue(asset.is_image)

    @patch("apps.importer.services.media.download_file")
    def test_repeated_storage_does_not_duplicate(self, download):
        from .services.telegram_client import DownloadedFile
        from .services.media import store_message_media

        download.return_value = DownloadedFile(
            data=make_image(), content_type="image/jpeg", file_path="p.jpg"
        )
        message = self.make_message()
        store_message_media(message)
        store_message_media(message)
        self.assertEqual(MediaAsset.objects.count(), 1)

    def test_near_identical_photos_are_deduped_for_ai(self):
        from .services.media import dedupe_assets

        first = MediaAsset(dhash="0f0f0f0f0f0f0f0f")
        copy = MediaAsset(dhash="0f0f0f0f0f0f0f0f")
        other = MediaAsset(dhash="ffff0000ffff0000")
        self.assertEqual(len(dedupe_assets([first, copy, other])), 2)
        self.assertEqual(dedupe_assets([first])[0], first)

    @patch("apps.importer.services.media.download_file")
    def test_oversized_file_is_skipped_without_download(self, download):
        from .services.media import store_message_media

        update = telegram_update()
        update["message"]["photo"][0]["file_size"] = 500 * 1024 * 1024
        message, created = ingest_update(update)
        self.assertTrue(created)
        with override_settings(IMPORT_MAX_MEDIA_MB=20):
            assets = store_message_media(message)
        self.assertEqual(assets, [])
        download.assert_not_called()
        self.assertTrue(
            message.logs.filter(level="warning", stage="download").exists()
        )


class MappingTests(ImporterTestBase):
    def _originals(self, message, count=1):
        assets = []
        for index in range(count):
            asset = MediaAsset(
                message=message,
                kind=MediaKind.ORIGINAL_PHOTO,
                original_filename=f"{index}.jpg",
                content_type="image/jpeg",
                size=100,
                sha256=f"{index:064d}",
                dhash="0f0f0f0f0f0f0f0f",
                width=100,
                height=100,
                position=index,
            )
            asset.file.save(
                f"{index}.jpg", ContentFile(make_image()), save=False
            )
            asset.save()
            assets.append(asset)
        return assets

    def _product(self, **overrides):
        product = {
            "name": "Gold Bracelet",
            "category": "Bracelet",
            "description": "A bracelet",
            "material": "stainless steel",
            "finish": "gold plated",
            "color": "gold-tone",
            "product_type": "bracelet",
            "included_pieces": [],
            "supplier_price": {"amount": 10, "confidence": 0.95, "raw": "10 DH"},
            "confidence": {
                "name": 0.9,
                "category": 0.9,
                "material": 0.9,
                "finish": 0.9,
                "color": 0.9,
                "product_type": 0.9,
            },
            "variations": [],
            "photo_indexes": [0],
        }
        product.update(overrides)
        return product

    def test_material_finish_and_color_stay_separate(self):
        message = self.make_message()
        originals = self._originals(message)
        drafts = build_drafts(
            message,
            {"grouping_type": "individual", "products": [self._product()]},
            originals,
            source_text="Bracelet 10 DH",
        )
        self.assertEqual(len(drafts), 1)
        draft = drafts[0]
        self.assertEqual(draft.material.name, "Stainless Steel")
        self.assertEqual(draft.finish.name, "Gold plated")
        self.assertEqual(draft.color.name, "Gold")
        self.assertEqual(draft.product_type, "bracelet")
        self.assertEqual(draft.status, ImportStatus.NEEDS_REVIEW)
        self.assertEqual(draft.selling_price, Decimal("30.00"))

    def test_unknown_details_are_not_invented(self):
        message = self.make_message()
        originals = self._originals(message)
        product = self._product(
            material=None,
            finish=None,
            color=None,
            supplier_price={"amount": None, "confidence": 0.0, "raw": ""},
        )
        product["confidence"] = {}
        drafts = build_drafts(
            message,
            {"grouping_type": "individual", "products": [product]},
            originals,
        )
        draft = drafts[0]
        self.assertIsNone(draft.material)
        self.assertIsNone(draft.finish)
        self.assertIsNone(draft.color)
        self.assertIsNone(draft.supplier_price)
        self.assertIsNone(draft.selling_price)
        self.assertEqual(draft.status, ImportStatus.MISSING_PRICE)
        self.assertIn("supplier_price", draft.missing_fields)

    def test_variations_keep_per_variation_prices(self):
        message = self.make_message()
        originals = self._originals(message)
        product = self._product(
            variations=[
                {
                    "label": "Gold",
                    "color": "gold",
                    "supplier_price": {
                        "amount": 10,
                        "confidence": 0.95,
                        "raw": "10 DH",
                    },
                    "confidence": 0.9,
                },
                {
                    "label": "Silver",
                    "color": "silver",
                    "supplier_price": {
                        "amount": 12,
                        "confidence": 0.95,
                        "raw": "12 DH",
                    },
                    "confidence": 0.9,
                },
            ]
        )
        drafts = build_drafts(
            message,
            {"grouping_type": "variation", "products": [product]},
            originals,
        )
        draft = drafts[0]
        self.assertEqual(draft.variations.count(), 2)
        prices = {
            variation.label: variation.selling_price
            for variation in draft.variations.all()
        }
        self.assertEqual(prices["Gold"], Decimal("30.00"))
        self.assertEqual(prices["Silver"], Decimal("32.00"))

    def test_ensemble_is_one_listing_with_pieces(self):
        message = self.make_message()
        originals = self._originals(message, count=2)
        product = self._product(
            name="Set",
            included_pieces=[
                {"name": "Necklace", "quantity": 1},
                {"name": "Earrings", "quantity": 1},
            ],
        )
        drafts = build_drafts(
            message,
            {"grouping_type": "ensemble", "products": [product, product]},
            originals,
        )
        self.assertEqual(len(drafts), 1)
        draft = drafts[0]
        self.assertEqual(draft.pieces.count(), 2)
        self.assertEqual(draft.grouping_type, "ensemble")
        self.assertEqual(draft.product_type, "set")
        self.assertIn("Necklace", draft.included_pieces)

    def test_collection_creates_separate_drafts(self):
        message = self.make_message()
        originals = self._originals(message, count=2)
        first = self._product(name="Necklace A", photo_indexes=[0])
        second = self._product(name="Bracelet B", photo_indexes=[1])
        drafts = build_drafts(
            message,
            {"grouping_type": "collection", "products": [first, second]},
            originals,
        )
        self.assertEqual(len(drafts), 2)
        self.assertEqual(drafts[0].photo_assets.count(), 1)
        self.assertEqual(drafts[1].photo_assets.count(), 1)
        self.assertNotEqual(
            drafts[0].photo_assets.first().pk, drafts[1].photo_assets.first().pk
        )

    def test_non_collection_keeps_every_original_photo(self):
        message = self.make_message()
        originals = self._originals(message, count=3)
        drafts = build_drafts(
            message,
            {"grouping_type": "individual", "products": [self._product()]},
            originals,
        )
        self.assertEqual(drafts[0].photo_assets.count(), 3)

    def test_canonical_helpers_do_not_mix_fields(self):
        self.assertEqual(canonical_material("inox").name, "Stainless Steel")
        self.assertEqual(canonical_finish("gold plated").name, "Gold plated")
        self.assertEqual(canonical_color("gold-tone").name, "Gold")
        self.assertIsNone(canonical_material("gold"))
        self.assertIsNone(canonical_finish("red"))

    def test_variation_colours_replace_the_single_top_level_colour(self):
        from .services.mapping import compute_missing_fields

        message = self.make_message()
        draft = self.make_draft(message)
        self.assertIn("color", compute_missing_fields(draft))
        draft.variations.create(label="Blue", is_active=True)
        draft.variations.create(label="Green", is_active=True)
        self.assertNotIn("color", compute_missing_fields(draft))


class PublishingTests(ImporterTestBase):
    def test_publish_copies_approved_data_without_supplier_price(self):
        message = self.make_message()
        originals = [
            MediaAsset(
                message=message,
                kind=MediaKind.ORIGINAL_PHOTO,
                original_filename="p.jpg",
                content_type="image/jpeg",
                size=10,
                sha256="b" * 64,
                dhash="0f0f0f0f0f0f0f0f",
                width=100,
                height=100,
            )
        ]
        originals[0].file.save("p.jpg", ContentFile(make_image()), save=False)
        originals[0].save()

        draft = ImportedProduct.objects.create(
            message=message,
            name="Gold Bracelet",
            category=Category.objects.get_or_create(name="Bracelets")[0],
            material=Material.objects.get_or_create(name="Stainless Steel")[0],
            finish=Finish.objects.get_or_create(name="Gold plated")[0],
            color=Color.objects.get_or_create(name="Gold")[0],
            product_type="bracelet",
            description="Nice",
            supplier_price=Decimal("13.37"),
            price_confidence=1.0,
            selling_price=Decimal("33.37"),
            needs_price_confirmation=False,
            status=ImportStatus.READY,
            approved_at=timezone.now(),
        )
        draft.photo_assets.add(originals[0])
        draft.main_media = originals[0]
        draft.save()

        product = publish_draft(draft)
        self.assertEqual(product.price, Decimal("33.37"))
        self.assertEqual(product.finish.name, "Gold plated")
        draft.refresh_from_db()
        self.assertEqual(draft.status, ImportStatus.PUBLISHED)
        self.assertEqual(draft.published_product_id, product.pk)

        response = self.client.get(product.get_absolute_url())
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b"13.37", response.content)
        self.assertIn(b"33.37", response.content)

    def test_publish_works_without_a_separate_approve_click(self):
        message = self.make_message()
        draft = self.make_draft(message)
        draft.status = ImportStatus.NEEDS_REVIEW
        draft.approved_at = None
        draft.save()
        product = publish_draft(draft)
        self.assertIsNotNone(product.pk)
        draft.refresh_from_db()
        self.assertEqual(draft.status, ImportStatus.PUBLISHED)
        self.assertIsNotNone(draft.approved_at)

    def test_publish_error_lists_every_missing_field(self):
        from .services.publishing import missing_requirements, publish_requirements

        message = self.make_message()
        draft = self.make_draft(message, with_photo=False)
        draft.name = ""
        draft.category = None
        draft.selling_price = None
        draft.needs_price_confirmation = True
        draft.save()
        labels = missing_requirements(draft)
        self.assertIn("Product name", labels)
        self.assertIn("Category", labels)
        self.assertIn("Supplier price confirmed", labels)
        self.assertIn("Selling price", labels)
        self.assertIn("At least one photo", labels)
        self.assertEqual(
            [label for label, ready in publish_requirements(draft) if ready], []
        )
        with self.assertRaises(PublishError) as caught:
            publish_draft(draft)
        for label in labels:
            self.assertIn(label, str(caught.exception))

    def test_publish_requires_confirmed_supplier_price(self):
        message = self.make_message()
        draft = self.make_draft(message)
        draft.needs_price_confirmation = True
        draft.save()
        with self.assertRaises(PublishError):
            publish_draft(draft)

    def test_reject_keeps_draft_and_data(self):
        message = self.make_message()
        draft = self.make_draft(message)
        reject_draft(draft)
        draft.refresh_from_db()
        self.assertTrue(draft.is_rejected)
        self.assertIsNotNone(draft.rejected_at)
        self.assertTrue(ImportedProduct.objects.filter(pk=draft.pk).exists())


class DuplicateTests(ImporterTestBase):
    def test_same_original_message_is_flagged(self):
        from .services.duplicates import check_telegram_identity

        first_message = self.make_message(message_id=20, update_id=20)
        second_message = self.make_message(message_id=21, update_id=21)
        first = ImportedProduct.objects.create(
            message=first_message,
            name="Copy A",
            source_chat_id=-1001234567890,
            source_message_id=99,
            status=ImportStatus.NEEDS_REVIEW,
        )
        second = ImportedProduct.objects.create(
            message=second_message,
            name="Copy B",
            source_chat_id=-1001234567890,
            source_message_id=99,
            status=ImportStatus.NEEDS_REVIEW,
        )
        created = check_telegram_identity(second)
        self.assertEqual(created, 1)
        flag = DuplicateFlag.objects.get(draft=second)
        self.assertEqual(flag.reason, "telegram_identity")
        self.assertEqual(flag.matched_draft_id, first.pk)

    def test_identical_media_is_flagged_not_deleted(self):
        first_message = self.make_message(message_id=10, update_id=1)
        second_message = self.make_message(message_id=11, update_id=2)

        shared_hash = "c" * 64
        assets = []
        for index, message in enumerate((first_message, second_message)):
            asset = MediaAsset(
                message=message,
                kind=MediaKind.ORIGINAL_PHOTO,
                original_filename=f"{index}.jpg",
                content_type="image/jpeg",
                size=10,
                sha256=shared_hash,
                dhash="0f0f0f0f0f0f0f0f",
                width=100,
                height=100,
            )
            asset.file.save(
                f"{index}.jpg", ContentFile(make_image()), save=False
            )
            asset.save()
            assets.append(asset)

        ring_category = Category.objects.get_or_create(name="Rings")[0]
        first = ImportedProduct.objects.create(
            message=first_message,
            name="Ring A",
            category=ring_category,
            status=ImportStatus.NEEDS_REVIEW,
        )
        second = ImportedProduct.objects.create(
            message=second_message,
            name="Ring B",
            category=ring_category,
            status=ImportStatus.NEEDS_REVIEW,
        )
        first.photo_assets.add(assets[0])
        second.photo_assets.add(assets[1])

        created = check_media_duplicates(second)
        self.assertGreaterEqual(created, 1)
        flag = DuplicateFlag.objects.filter(
            draft=second, reason="media_hash"
        ).first()
        self.assertIsNotNone(flag)
        self.assertEqual(flag.matched_draft_id, first.pk)
        self.assertEqual(flag.review_status, DuplicateReview.PENDING)
        # Nothing deleted.
        self.assertEqual(ImportedProduct.objects.count(), 2)


class DashboardViewTests(ImporterTestBase):
    def setUp(self):
        super().setUp()
        self.staff = User.objects.create_user(
            email="staff@example.com", password="StaffPass123!", is_staff=True
        )
        self.customer = User.objects.create_user(
            email="cust2@example.com", password="CustPass123!"
        )
        self.message = self.make_message()
        self.draft = self.make_draft(self.message, name="Visible Bracelet")
        self.missing = ImportedProduct.objects.create(
            message=self.message,
            name="No Price Draft",
            category=Category.objects.get_or_create(name="Rings")[0],
            status=ImportStatus.MISSING_PRICE,
        )

    def test_staff_can_open_list_and_detail(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse("importer:list"))
        self.assertEqual(response.status_code, 200)
        # Approved drafts leave the review queue but stay reachable with show=all.
        self.assertNotContains(response, "Visible Bracelet")
        self.assertContains(response, "No Price Draft")

        everything = self.client.get(reverse("importer:list"), {"show": "all"})
        self.assertContains(everything, "Visible Bracelet")

        detail = self.client.get(reverse("importer:detail", args=[self.draft.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "Visible Bracelet")

    def test_local_photos_link_to_the_lens_redirect_view(self):
        self.client.force_login(self.staff)
        response = self.client.get(
            reverse("importer:detail", args=[self.draft.pk])
        )
        asset = self.draft.photo_assets.first()
        self.assertContains(
            response, reverse("importer:lens_asset", args=[asset.pk])
        )
        # The page never embeds a private uploadbyurl link.
        self.assertNotContains(response, "uploadbyurl")

    def test_lens_view_redirects_to_results_for_a_public_copy(self):
        asset = self.draft.photo_assets.first()
        self.client.force_login(self.staff)
        with patch(
            "apps.importer.views.public_url_for",
            return_value="https://files.catbox.moe/abc.jpg",
        ):
            response = self.client.get(
                reverse("importer:lens_asset", args=[asset.pk])
            )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("https://lens.google.com/uploadbyurl"))

    def test_lens_view_reports_upload_failures(self):
        from .services.public_host import PublicHostError

        asset = self.draft.photo_assets.first()
        self.client.force_login(self.staff)
        with patch(
            "apps.importer.views.public_url_for",
            side_effect=PublicHostError("host down"),
        ):
            response = self.client.get(
                reverse("importer:lens_asset", args=[asset.pk])
            )
        self.assertRedirects(
            response, reverse("importer:detail", args=[self.draft.pk])
        )

    def test_default_list_hides_rejected_and_published(self):
        ImportedProduct.objects.create(
            message=self.message, name="Rejected Draft", is_rejected=True
        )
        ImportedProduct.objects.create(
            message=self.message,
            name="Published Draft",
            status=ImportStatus.PUBLISHED,
        )
        self.client.force_login(self.staff)
        response = self.client.get(reverse("importer:list"))
        self.assertContains(response, "No Price Draft")
        self.assertNotContains(response, "Rejected Draft")
        self.assertNotContains(response, "Published Draft")

    def test_rejected_filter_still_shows_rejected(self):
        ImportedProduct.objects.create(
            message=self.message, name="Rejected Draft", is_rejected=True
        )
        self.client.force_login(self.staff)
        response = self.client.get(reverse("importer:list"), {"status": "rejected"})
        self.assertContains(response, "Rejected Draft")

    def test_delete_action_removes_the_draft_and_returns_to_the_list(self):
        self.client.force_login(self.staff)
        response = self.client.post(
            reverse("importer:detail", args=[self.missing.pk]),
            {"action": "delete", "next": reverse("importer:list")},
        )
        self.assertRedirects(response, reverse("importer:list"))
        self.assertFalse(
            ImportedProduct.objects.filter(pk=self.missing.pk).exists()
        )

    def test_published_draft_cannot_be_deleted(self):
        published = ImportedProduct.objects.create(
            message=self.message,
            name="Live Draft",
            status=ImportStatus.PUBLISHED,
        )
        self.client.force_login(self.staff)
        response = self.client.post(
            reverse("importer:detail", args=[published.pk]),
            {"action": "delete"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(ImportedProduct.objects.filter(pk=published.pk).exists())

    def test_reject_from_the_list_returns_to_the_list(self):
        self.client.force_login(self.staff)
        response = self.client.post(
            reverse("importer:detail", args=[self.missing.pk]),
            {"action": "reject", "next": reverse("importer:list")},
        )
        self.assertRedirects(response, reverse("importer:list"))
        self.missing.refresh_from_db()
        self.assertTrue(self.missing.is_rejected)

    def test_non_staff_is_denied(self):
        self.client.force_login(self.customer)
        self.assertEqual(
            self.client.get(reverse("importer:list")).status_code, 403
        )

    def test_missing_price_filter(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse("importer:list"), {"missing_price": "1"})
        self.assertContains(response, "No Price Draft")
        self.assertNotContains(response, "Visible Bracelet")

    def test_settings_page_saves_margin(self):
        self.client.force_login(self.staff)
        response = self.client.post(
            reverse("importer:settings"),
            {
                "profit_margin": "25",
                "currency": "MAD",
                "default_stock": "10",
                "price_confidence_threshold": "0.6",
                "max_media_mb": "20",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            ImporterSettings.load().profit_margin, Decimal("25.00")
        )


class PipelineTests(ImporterTestBase):
    def _extraction(self):
        return {
            "grouping_type": "individual",
            "products": [
                {
                    "name": "Gold Bracelet",
                    "category": "Bracelet",
                    "description": "Nice bracelet",
                    "material": "stainless steel",
                    "finish": "gold plated",
                    "color": "gold-tone",
                    "product_type": "bracelet",
                    "included_pieces": [],
                    "supplier_price": {
                        "amount": 10,
                        "confidence": 0.95,
                        "raw": "10 DH",
                    },
                    "confidence": {"material": 0.9, "finish": 0.9, "color": 0.9},
                    "variations": [],
                    "photo_indexes": [0],
                }
            ],
            "notes": "",
        }

    @patch("apps.importer.services.notifications.send_message")
    @patch("apps.importer.services.pipeline.extract")
    @patch("apps.importer.services.media.download_file")
    def test_run_due_jobs_processes_message_once(
        self, download, extract, send_message
    ):
        from .services.jobs import run_due_jobs
        from .services.telegram_client import DownloadedFile

        download.return_value = DownloadedFile(
            data=make_image(), content_type="image/jpeg", file_path="p.jpg"
        )
        extract.return_value = self._extraction()
        self.make_message()

        with override_settings(GEMINI_API_KEY="test-key"):
            results = run_due_jobs(limit=5)

        self.assertEqual(len(results), 1)
        job, ok, drafts = results[0]
        self.assertTrue(ok)
        self.assertEqual(len(drafts), 1)
        job.refresh_from_db()
        self.assertEqual(job.status, "success")

        message = TelegramMessage.objects.get()
        self.assertEqual(message.intake_status, IntakeStatus.PROCESSED)
        draft = drafts[0]
        self.assertEqual(draft.selling_price, Decimal("30.00"))
        self.assertTrue(send_message.called)

    @patch("apps.importer.services.notifications.send_message")
    def test_empty_message_fails_and_schedules_retry(self, send_message):
        from .services.jobs import run_due_jobs

        update = telegram_update()
        update["message"].pop("photo")
        update["message"]["caption"] = ""
        update["message"]["text"] = ""
        message, created = ingest_update(update)
        self.assertTrue(created)

        results = run_due_jobs(limit=5)
        self.assertEqual(len(results), 1)
        job, ok, drafts = results[0]
        self.assertFalse(ok)
        self.assertEqual(drafts, [])
        job.refresh_from_db()
        self.assertEqual(job.status, "retry")
        message.refresh_from_db()
        self.assertEqual(message.intake_status, IntakeStatus.RECEIVED)
        self.assertTrue(
            message.logs.filter(level="error", stage="process").exists()
        )
        self.assertTrue(send_message.called)

    @patch("apps.importer.services.notifications.send_message")
    @patch("apps.importer.services.pipeline.extract")
    @patch("apps.importer.services.media.download_file")
    def test_rerunning_a_processed_message_does_not_duplicate(
        self, download, extract, send_message
    ):
        from .services.pipeline import process_message
        from .services.telegram_client import DownloadedFile

        download.return_value = DownloadedFile(
            data=make_image(), content_type="image/jpeg", file_path="p.jpg"
        )
        extract.return_value = self._extraction()
        message = self.make_message()

        with override_settings(GEMINI_API_KEY="test-key"):
            first = process_message(message)
            message.refresh_from_db()
            second = process_message(message)

        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 1)
        self.assertEqual(ImportedProduct.objects.count(), 1)


class WebhookTests(ImporterTestBase):
    def test_wrong_secret_is_forbidden(self):
        with override_settings(TELEGRAM_WEBHOOK_SECRET="correct"):
            response = self.client.post(
                "/telegram/webhook/wrong/",
                data="{}",
                content_type="application/json",
            )
        self.assertEqual(response.status_code, 403)


class TelegramPollCommandTests(ImporterTestBase):
    @override_settings(TELEGRAM_BOT_TOKEN="")
    def test_check_requires_a_token(self):
        with self.assertRaises(CommandError):
            call_command("telegram_poll", "--check")

    @override_settings(TELEGRAM_BOT_TOKEN="123:abc!")
    def test_check_rejects_a_malformed_token(self):
        with self.assertRaisesMessage(CommandError, "malformed"):
            call_command("telegram_poll", "--check")

    @override_settings(TELEGRAM_BOT_TOKEN="123:abc:def")
    def test_check_rejects_extra_colons(self):
        with self.assertRaisesMessage(CommandError, "exactly one"):
            call_command("telegram_poll", "--check")

    @override_settings(TELEGRAM_BOT_TOKEN="123:abc")
    @patch("apps.importer.management.commands.telegram_poll.get_me")
    def test_check_reports_the_connected_bot(self, get_me):
        get_me.return_value = {"username": "maira_bot", "first_name": "Maira"}
        out = StringIO()
        call_command("telegram_poll", "--check", stdout=out)
        self.assertIn("@maira_bot", out.getvalue())
        get_me.assert_called_once()

    @override_settings(TELEGRAM_BOT_TOKEN="123:abc")
    @patch("apps.importer.management.commands.telegram_poll.get_me")
    def test_check_surfaces_telegram_errors(self, get_me):
        from .services.telegram_client import TelegramError

        get_me.side_effect = TelegramError("Unauthorized")
        with self.assertRaises(CommandError):
            call_command("telegram_poll", "--check")

    @override_settings(TELEGRAM_BOT_TOKEN="123:abc")
    @patch("apps.importer.management.commands.telegram_poll.run_due_jobs", return_value=[])
    @patch("apps.importer.management.commands.telegram_poll.get_updates", return_value=[])
    @patch("apps.importer.management.commands.telegram_poll.delete_webhook")
    @patch("apps.importer.management.commands.telegram_poll.get_me")
    def test_polling_removes_any_active_webhook_first(
        self, get_me, delete_webhook, get_updates, run_due_jobs
    ):
        get_me.return_value = {"username": "maira_bot"}
        out = StringIO()
        call_command("telegram_poll", "--once", "--timeout", "1", stdout=out)
        delete_webhook.assert_called_once()
        get_updates.assert_called_once()

    @override_settings(TELEGRAM_BOT_TOKEN="123:abc")
    @patch("apps.importer.management.commands.telegram_poll.run_due_jobs", return_value=[])
    @patch("apps.importer.management.commands.telegram_poll.get_updates")
    @patch("apps.importer.management.commands.telegram_poll.delete_webhook")
    @patch("apps.importer.management.commands.telegram_poll.get_me")
    def test_webhook_conflict_clears_the_webhook_and_retries(
        self, get_me, delete_webhook, get_updates, run_due_jobs
    ):
        from .services.telegram_client import TelegramError

        get_me.return_value = {"username": "maira_bot"}
        get_updates.side_effect = [
            TelegramError(
                "Telegram API getUpdates error: Conflict: can't use getUpdates "
                "method while webhook is active"
            ),
            [],
        ]
        call_command("telegram_poll", "--once", "--timeout", "1")
        # Once at startup, once when the conflict is detected.
        self.assertEqual(delete_webhook.call_count, 2)
        self.assertEqual(get_updates.call_count, 2)


class TelegramClientTests(TestCase):
    @override_settings(TELEGRAM_BOT_TOKEN="123:abc")
    @patch("apps.importer.services.telegram_client.requests.post")
    def test_get_updates_sends_timeout_only_in_the_body(self, post):
        post.return_value.json.return_value = {"ok": True, "result": []}
        self.assertEqual(get_updates(timeout=5), [])
        kwargs = post.call_args.kwargs
        # HTTP request timeout, not the Telegram long-poll value.
        self.assertEqual(kwargs["timeout"], 20)
        self.assertEqual(kwargs["json"]["timeout"], 5)
        self.assertEqual(kwargs["json"]["limit"], 100)


class CloudinaryMigrationCommandTests(TestCase):
    def setUp(self):
        self.media_root = tempfile.mkdtemp(prefix="cloudinary-migration-")
        self.addCleanup(shutil.rmtree, self.media_root, True)
        override = override_settings(
            MEDIA_ROOT=self.media_root,
            CLOUDINARY_URL="cloudinary://key:secret@demo",
        )
        override.enable()
        self.addCleanup(override.disable)

    def _upload(self, name):
        return SimpleUploadedFile(name, b"fake-image-bytes", content_type="image/jpeg")

    def test_migrates_every_storefront_image_field(self):
        from apps.packages.models import Package
        from apps.products.models import ProductImage
        from apps.reviews.models import Review

        category = Category.objects.create(name="Rings", image=self._upload("cat.jpg"))
        product = Product.objects.create(
            name="Ring", category=category, price=100, quantity=5,
            main_image=self._upload("main.jpg"),
        )
        gallery = ProductImage.objects.create(product=product, image=self._upload("gallery.jpg"))
        package = Package.objects.create(name="Set", image=self._upload("pack.jpg"))
        reviewer = User.objects.create_user(email="reviewer@example.com", password="x")
        review = Review.objects.create(
            product=product, user=reviewer, rating=5, comment="Nice",
            image=self._upload("review.jpg"),
        )
        asset = MediaAsset.objects.create(
            kind=MediaKind.ORIGINAL_PHOTO, file=self._upload("original.jpg")
        )

        with patch(
            "apps.importer.storage.CloudinaryStorage.upload_path",
            side_effect=lambda name, path: f"image/cloud-{name.replace('/', '-')}",
        ) as upload:
            out = StringIO()
            call_command("upload_media_to_cloudinary", stdout=out)

        self.assertEqual(upload.call_count, 6)
        self.assertIn("uploaded=6", out.getvalue())
        for obj, field in (
            (category, "image"),
            (product, "main_image"),
            (gallery, "image"),
            (package, "image"),
            (review, "image"),
            (asset, "file"),
        ):
            obj.refresh_from_db()
            self.assertTrue(
                getattr(obj, field).name.startswith("image/cloud-"),
                f"{obj._meta.label}.{field} was not migrated",
            )

        # Running again skips rows that already hold Cloudinary tokens.
        with patch(
            "apps.importer.storage.CloudinaryStorage.upload_path"
        ) as upload_again:
            out = StringIO()
            call_command("upload_media_to_cloudinary", stdout=out)
        upload_again.assert_not_called()
        self.assertIn("uploaded=0", out.getvalue())

    def test_dry_run_changes_nothing(self):
        from apps.reviews.models import Review

        category = Category.objects.create(name="Rings")
        product = Product.objects.create(
            name="Ring", category=category, price=100, quantity=5,
            main_image=self._upload("dry.jpg"),
        )
        with patch("apps.importer.storage.CloudinaryStorage.upload_path") as upload:
            out = StringIO()
            call_command("upload_media_to_cloudinary", "--dry-run", stdout=out)
        upload.assert_not_called()
        product.refresh_from_db()
        self.assertTrue(product.main_image.name.startswith("products/"))
        self.assertIn("would upload [Product]", out.getvalue())
