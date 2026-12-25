import gzip
import tempfile
from decimal import Decimal
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User

from .models import Order


class TrackAndSecurityTests(TestCase):
    def setUp(self):
        self.order = Order.objects.create(
            full_name="Salma", phone="06 12 34 56 78", address="Secret street",
            city="Rabat", payment_method="cod",
            subtotal=Decimal("100"), total=Decimal("130"))

    def track(self, phone):
        return self.client.post(reverse("orders:track"), {
            "order_number": self.order.order_number, "phone": phone})

    def test_right_phone_in_another_format_shows_status(self):
        response = self.track("+212 612345678")
        self.assertEqual(response.context["order"], self.order)
        self.assertNotContains(response, "Secret street")

    def test_wrong_phone_shows_nothing_and_then_locks(self):
        for _ in range(5):
            self.assertNotIn("order", self.track("0600000000").context)
        self.assertNotIn("order", self.track("0612345678").context)

    def test_five_wrong_passwords_lock_the_account(self):
        User.objects.create_user(email="a@b.ma", password="secret123")
        for _ in range(5):
            self.client.post(reverse("accounts:login"), {"username": "a@b.ma", "password": "nope"})
        response = self.client.post(reverse("accounts:login"),
                                    {"username": "a@b.ma", "password": "secret123"})
        self.assertContains(response, "Too many attempts")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_backup_can_be_restored(self):
        with tempfile.TemporaryDirectory() as folder:
            call_command("backup_db", dir=folder, stdout=StringIO())
            backup = next(Path(folder).glob("shop-*.json.gz"))
            self.assertIn("Salma", gzip.open(backup, "rt").read())
            Order.objects.all().delete()
            call_command("loaddata", str(backup), verbosity=0)
        self.assertEqual(Order.objects.get().full_name, "Salma")
