"""Tests for the core app: abstract models, template tags, error handlers."""
from urllib.parse import parse_qs, urlparse

from django.test import RequestFactory, TestCase

from apps.core.templatetags.core_tags import active_nav, multiply, status_badge_class
from apps.core.whatsapp import build_whatsapp_url, normalize_whatsapp_number


class PhoneValidationTests(TestCase):
    def test_normalize_phone_strips_formatting(self):
        from apps.core.phone import normalize_phone

        self.assertEqual(normalize_phone("06 12-34-56-78"), "0612345678")
        self.assertEqual(normalize_phone("00212 6 12 34 56 78"), "+212612345678")
        self.assertEqual(normalize_phone("(212) 612.345.678"), "212612345678")

    def test_valid_moroccan_and_international_numbers(self):
        from apps.core.phone import is_valid_phone

        valid = [
            "0612345678",
            "06 12-34-56-78",
            "0708054974",
            "+212612345678",
            "+212 6 12 34 56 78",
            "00212612345678",
            "+33612345678",
            "12345678",
            "+123456789012345",
        ]
        for number in valid:
            with self.subTest(number=number):
                self.assertTrue(is_valid_phone(number))

    def test_rejects_junk_and_out_of_range_numbers(self):
        from apps.core.phone import is_valid_phone

        invalid = ["", "abc", "1234", "1234567", "+1234567890123456", "06123456789a", "00"]
        for number in invalid:
            with self.subTest(number=number):
                self.assertFalse(is_valid_phone(number))

    def test_validate_phone_raises_validation_error(self):
        from django.core.exceptions import ValidationError

        from apps.core.phone import validate_phone

        validate_phone("06 12 34 56 78")
        with self.assertRaises(ValidationError):
            validate_phone("abc")


class WhatsAppNumberTests(TestCase):
    """The shared number normaliser and URL builder used by every surface."""

    def test_normalize_strips_leading_double_zero(self):
        self.assertEqual(
            normalize_whatsapp_number("00212612345678"), "212612345678"
        )

    def test_normalize_digit_bounds(self):
        cases = {
            "1234567": "",  # 7 digits — too short
            "12345678": "12345678",  # 8 digits — kept
            "123456789012345": "123456789012345",  # 15 digits — kept
            "1234567890123456": "",  # 16 digits — too long
        }
        for number, expected in cases.items():
            with self.subTest(number=number):
                self.assertEqual(normalize_whatsapp_number(number), expected)

    def test_normalize_placeholder_is_unusable(self):
        self.assertEqual(normalize_whatsapp_number("212600000000"), "")

    def test_normalize_local_moroccan_number(self):
        self.assertEqual(normalize_whatsapp_number("0708054974"), "212708054974")
        self.assertEqual(normalize_whatsapp_number("06 12 34 56 78"), "212612345678")

    def test_build_whatsapp_url_encodes_and_round_trips(self):
        message = "Or & Perle #1 + 'Z'? / fine"
        url = build_whatsapp_url("+212 6 12-34-56-78", message)
        raw_text = url.split("?text=", 1)[1]
        for char in ("&", "#", "+", "?"):
            with self.subTest(char=char):
                self.assertNotIn(char, raw_text)
        self.assertEqual(parse_qs(urlparse(url).query)["text"][0], message)


class CoreModelTests(TestCase):
    """TimeStampedModel is abstract and provides timestamps."""

    def test_time_stamped_model_is_abstract(self):
        from django.db.models.base import ModelBase

        from apps.core.models import TimeStampedModel

        self.assertIsInstance(TimeStampedModel, ModelBase)
        self.assertTrue(TimeStampedModel._meta.abstract)

    def test_time_stamped_model_fields_exist(self):
        from apps.core.models import TimeStampedModel

        fields = TimeStampedModel._meta.fields
        field_names = {f.name for f in fields}
        self.assertIn("created_at", field_names)
        self.assertIn("updated_at", field_names)


class TemplateTagTests(TestCase):
    def test_multiply(self):
        self.assertEqual(multiply(10, 3), 30)
        self.assertEqual(multiply("bad", 3), 0)

    def test_status_badge_class_mapping(self):
        self.assertEqual(status_badge_class("pending"), "bg-warning text-dark")
        self.assertEqual(status_badge_class("delivered"), "bg-success")
        self.assertEqual(status_badge_class("unknown"), "bg-secondary")

    def test_active_nav_returns_active_for_current_page(self):
        from django.template import Context
        from django.urls import resolve

        request = RequestFactory().get("/")
        request.resolver_match = resolve("/")
        context = Context({"request": request})
        self.assertEqual(active_nav(context, "index"), "active")

    def test_active_nav_empty_without_match(self):
        from django.template import Context
        from django.urls import resolve

        request = RequestFactory().get("/")
        request.resolver_match = resolve("/")
        context = Context({"request": request})
        self.assertEqual(active_nav(context, "nonexistent"), "")


class ErrorHandlerTests(TestCase):
    def test_handler404_renders_error_template(self):
        response = self.client.get("/missing/")
        self.assertEqual(response.status_code, 404)
        self.assertTemplateUsed(response, "errors/404.html")
        self.assertContains(response, "Shop jewelry", status_code=404)

    def test_handler500_returns_500_with_error_template(self):
        from apps.core.views import handler500

        response = handler500(self.client.get("/").wsgi_request)
        self.assertEqual(response.status_code, 500)
        self.assertContains(response, "Something went wrong", status_code=500)
