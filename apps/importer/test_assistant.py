from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings

from apps.products.models import Category

from .models import ImportedProduct, TelegramMessage
from .services import learning
from .services.ingest import ingest_update

SEND = "apps.importer.services.assistant.send_message"
ANSWER = "apps.importer.services.assistant.answer_callback"


@override_settings(TELEGRAM_OWNER_USER_IDS=["777"], TELEGRAM_OWNER_CHAT_ID="")
class AssistantTests(TestCase):
    def setUp(self):
        self.message = TelegramMessage.objects.create(chat_id=777, message_id=1)
        self.category = Category.objects.create(name="Anklets")

    def draft(self, **kwargs):
        return ImportedProduct.objects.create(message=self.message, name="Piece", **kwargs)

    def press(self, data, user=777):
        return ingest_update({"update_id": 5, "callback_query": {
            "id": "1", "data": data, "from": {"id": user},
            "message": {"chat": {"id": user, "type": "private"}}}})

    def reply(self, draft, text):
        return ingest_update({"update_id": 6, "message": {
            "message_id": 9, "text": text, "from": {"id": 777},
            "chat": {"id": 777, "type": "private"},
            "reply_to_message": {"from": {"is_bot": True},
                                 "text": f"What is the supplier price for x?\n(draft #{draft.pk})"}}})

    @patch(ANSWER)
    @patch(SEND)
    def test_reject_button(self, send, answer):
        draft = self.draft()
        self.press(f"rej:{draft.pk}")
        draft.refresh_from_db()
        self.assertTrue(draft.is_rejected)

    @patch(ANSWER)
    @patch(SEND)
    def test_stranger_cannot_press(self, send, answer):
        draft = self.draft()
        self.press(f"rej:{draft.pk}", user=999)
        draft.refresh_from_db()
        self.assertFalse(draft.is_rejected)
        send.assert_not_called()

    @patch(ANSWER)
    @patch(SEND)
    def test_publish_incomplete_draft_explains(self, send, answer):
        draft = self.draft()
        self.press(f"pub:{draft.pk}")
        self.assertIn("Not published yet", send.call_args_list[0].args[1])

    @patch(SEND)
    def test_price_reply_sets_price_without_new_import(self, send):
        draft = self.draft()
        self.reply(draft, "٨٠ درهم")
        draft.refresh_from_db()
        self.assertEqual(draft.supplier_price, Decimal("80"))
        self.assertGreater(draft.selling_price, draft.supplier_price)
        self.assertFalse(draft.needs_price_confirmation)
        self.assertEqual(TelegramMessage.objects.count(), 1)

    @patch(SEND)
    def test_nonsense_price_asks_again(self, send):
        draft = self.draft()
        self.reply(draft, "cheap")
        draft.refresh_from_db()
        self.assertIsNone(draft.supplier_price)
        self.assertIn("numbers only", send.call_args.args[1])

    def test_word_is_learned_after_two_agreeing_corrections(self):
        for expected in (False, True):
            draft = self.draft(source_text="khalkhal dore")
            before = learning.snapshot(draft)
            draft.category = self.category
            draft.save()
            learning.record(draft, before)
            new = ImportedProduct(message=self.message, source_text="khalkhal")
            self.assertEqual(bool(learning.apply(new)), expected)
        self.assertEqual(new.category_id, self.category.pk)
