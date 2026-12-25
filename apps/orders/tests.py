"""Tests for the orders app: model, checkout flow and guest blocking."""
import re
from decimal import Decimal
from unittest.mock import patch

from django.core import mail
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.cart.models import Cart, Coupon
from apps.cart.services import add_item, get_or_create_cart
from apps.products.models import Brand, Category, Material, Product

from .models import Order, OrderItem, OrderStatus, PaymentMethod
from .services import cancel_order, place_order, place_quick_order, set_order_status


class OrderTestMixin:
    """Shared setup: user, category/brand/material and a plain product."""

    def setUp(self):
        self.user = User.objects.create_user(
            email="cust@example.com", password="TestPass123!"
        )
        self.category = Category.objects.create(name="Bracelets")
        self.brand = Brand.objects.create(name="Maira Signature")
        self.material = Material.objects.create(name="Gold Plated")
        self.product = self._make_product("Bracelet", price=100, quantity=10)
        self.client.login(email="cust@example.com", password="TestPass123!")

    def _make_product(self, name, price, quantity=10):
        return Product.objects.create(
            name=name,
            category=self.category,
            brand=self.brand,
            material=self.material,
            price=price,
            quantity=quantity,
        )

    def _cart(self):
        from django.contrib.auth.models import AnonymousUser
        from django.test import RequestFactory

        factory = RequestFactory()
        request = factory.get("/")
        request.session = self.client.session
        request.user = self.user
        return get_or_create_cart(request)

    def _add(self, product, quantity=1):
        add_item(self._cart(), product, quantity=quantity)

    def _checkout_data(self, **overrides):
        data = {
            "full_name": "Jane Customer",
            "phone": "0612345678",
            "address": "12 Rue des Fleurs",
            "city": "Casablanca",
            "postal_code": "20000",
            "payment_method": PaymentMethod.CASH_ON_DELIVERY,
            "notes": "",
        }
        data.update(overrides)
        return data


class OrderModelTests(OrderTestMixin, TestCase):
    def test_order_number_generated(self):
        order = Order.objects.create(
            user=self.user,
            full_name="Jane",
            phone="0612345678",
            address="Addr",
            city="Casablanca",
            payment_method=PaymentMethod.CASH_ON_DELIVERY,
            subtotal=Decimal("100.00"),
            total=Decimal("130.00"),
        )
        self.assertTrue(order.order_number.startswith("MB-2026-"))
        self.assertTrue(order.order_number.endswith("000001"))

    def test_order_number_sequential(self):
        Order.objects.create(
            user=self.user, full_name="A", phone="1", address="X", city="C",
            payment_method=PaymentMethod.CASH_ON_DELIVERY,
            subtotal=Decimal("0"), total=Decimal("0"),
        )
        second = Order.objects.create(
            user=self.user, full_name="B", phone="2", address="Y", city="C",
            payment_method=PaymentMethod.CASH_ON_DELIVERY,
            subtotal=Decimal("0"), total=Decimal("0"),
        )
        self.assertEqual(second.order_number[-6:], "000002")

    def test_whatsapp_link_contains_summary(self):
        order = Order.objects.create(
            user=self.user, full_name="Jane", phone="0612345678", address="X",
            city="Casablanca", payment_method=PaymentMethod.CASH_ON_DELIVERY,
            subtotal=Decimal("100.00"), total=Decimal("130.00"),
        )
        OrderItem.objects.create(
            order=order, product=self.product,
            product_name=self.product.name, sku=self.product.sku,
            unit_price=Decimal("100.00"), quantity=1,
        )
        link = order.whatsapp_link()
        self.assertTrue(link.startswith("https://wa.me/"))
        self.assertIn(order.order_number, link)
        self.assertIn("Total", link)

    def test_order_status_choices(self):
        statuses = [choice[0] for choice in OrderStatus.choices]
        self.assertEqual(
            statuses, ["pending", "processing", "delivered", "cancelled"]
        )


class CheckoutViewTests(OrderTestMixin, TestCase):
    def test_guest_can_place_quick_order_from_cart(self):
        self.client.logout()
        self.client.post(
            reverse("cart:add"),
            {"product_id": self.product.id, "quantity": 1},
        )
        get_resp = self.client.get(reverse("orders:checkout"))
        self.assertEqual(get_resp.status_code, 200)
        post_resp = self.client.post(
            reverse("orders:checkout"), self._checkout_data()
        )
        order = Order.objects.get()
        self.assertRedirects(post_resp, order.get_absolute_url())
        self.assertIsNone(order.user)
        # Guest session can view their own confirmation page.
        confirm_resp = self.client.get(order.get_absolute_url())
        self.assertEqual(confirm_resp.status_code, 200)

    def test_quick_buy_places_order_and_decrements_stock(self):
        self.client.logout()
        response = self.client.post(
            reverse("orders:quick_buy", args=[self.product.id]),
            self._checkout_data(quantity=2),
        )
        order = Order.objects.get()
        self.assertRedirects(response, order.get_absolute_url())
        self.assertEqual(order.items.get().quantity, 2)
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity, 8)

    def test_checkout_with_empty_cart_redirects(self):
        response = self.client.get(reverse("orders:checkout"))
        self.assertRedirects(response, reverse("cart:index"))

    def test_checkout_page_renders_form_and_summary(self):
        self._add(self.product, quantity=2)
        response = self.client.get(reverse("orders:checkout"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Shipping details")
        self.assertContains(response, self.product.name)
        self.assertContains(response, "200.00")
        self.assertNotContains(response, "Bank Transfer")

    def test_checkout_summary_shows_applied_coupon(self):
        coupon = Coupon.objects.create(code="SAVE10", discount_percentage=10)
        self._add(self.product, quantity=5)
        cart = self._cart()
        cart.coupon = coupon
        cart.save()
        response = self.client.get(reverse("orders:checkout"))
        self.assertContains(response, "SAVE10")
        self.assertContains(response, "50.00")

    def test_quick_buy_variant_product_requires_selection(self):
        from apps.products.models import Color, Size

        color = Color.objects.create(name="Gold")
        size = Size.objects.create(name="M")
        product = self._make_product("Varied", price=50, quantity=0)
        product.variants.create(color=color, size=size, stock=3)
        response = self.client.get(
            reverse("orders:quick_buy", args=[product.id])
        )
        self.assertRedirects(response, product.get_absolute_url())
        self.assertFalse(Order.objects.exists())

    def test_checkout_prefills_from_profile(self):
        from apps.accounts.models import Profile

        Profile.objects.create(
            user=self.user,
            phone="0600000000",
            address="Rue X",
            city="Rabat",
            postal_code="10000",
        )
        self._add(self.product)
        response = self.client.get(reverse("orders:checkout"))
        self.assertContains(response, "0600000000")
        self.assertContains(response, "Rabat")

    def test_place_order_creates_order_and_clears_cart(self):
        self._add(self.product, quantity=2)
        response = self.client.post(
            reverse("orders:checkout"), self._checkout_data()
        )
        order = Order.objects.get()
        self.assertRedirects(response, order.get_absolute_url())
        self.assertEqual(order.user, self.user)
        self.assertEqual(order.total, Decimal("230.00"))  # 200 + 30 shipping
        self.assertEqual(order.items.count(), 1)
        self.assertEqual(order.items.get().quantity, 2)
        self.assertFalse(self._cart().items.exists())

    def test_place_order_snapshots_product(self):
        self._add(self.product, quantity=1)
        self.client.post(reverse("orders:checkout"), self._checkout_data())
        item = OrderItem.objects.get()
        self.assertEqual(item.product_name, self.product.name)
        self.assertEqual(item.sku, self.product.sku)
        self.assertEqual(item.unit_price, Decimal("100.00"))

    def test_place_order_decrements_stock(self):
        self._add(self.product, quantity=3)
        self.client.post(reverse("orders:checkout"), self._checkout_data())
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity, 7)

    def test_place_order_records_coupon(self):
        coupon = Coupon.objects.create(code="SAVE10", discount_percentage=10)
        self._add(self.product, quantity=5)  # subtotal 500
        cart = self._cart()
        cart.coupon = coupon
        cart.save()
        self.client.post(reverse("orders:checkout"), self._checkout_data())
        order = Order.objects.get()
        self.assertEqual(order.coupon, coupon)
        self.assertEqual(order.coupon_code, "SAVE10")
        self.assertEqual(order.discount, Decimal("50.00"))
        self.assertEqual(order.total, Decimal("450.00"))  # free shipping > 400

    def test_insufficient_stock_blocks_order(self):
        self._add(self.product, quantity=10)
        # Reduce stock below the cart quantity after adding.
        Product.objects.filter(pk=self.product.pk).update(quantity=3)
        response = self.client.post(
            reverse("orders:checkout"), self._checkout_data()
        )
        self.assertRedirects(response, reverse("cart:index"))
        self.assertFalse(Order.objects.exists())

    def test_bank_transfer_is_not_offered(self):
        self._add(self.product, quantity=1)
        response = self.client.post(
            reverse("orders:checkout"),
            self._checkout_data(
                payment_method=PaymentMethod.BANK_TRANSFER
            ),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Order.objects.exists())

    def test_confirmation_shows_order_number_and_whatsapp(self):
        self._add(self.product, quantity=1)
        self.client.post(reverse("orders:checkout"), self._checkout_data())
        order = Order.objects.get()
        response = self.client.get(order.get_absolute_url())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, order.order_number)
        self.assertContains(response, "https://wa.me/")

    def test_confirmation_requires_login_and_ownership(self):
        order = Order.objects.create(
            user=self.user, full_name="Jane", phone="1", address="X", city="C",
            payment_method=PaymentMethod.CASH_ON_DELIVERY,
            subtotal=Decimal("0"), total=Decimal("0"),
        )
        other = User.objects.create_user(
            email="other@example.com", password="OtherPass123!"
        )
        self.client.logout()
        self.client.login(email="other@example.com", password="OtherPass123!")
        response = self.client.get(order.get_absolute_url())
        self.assertEqual(response.status_code, 404)


class OrderAdminTests(OrderTestMixin, TestCase):
    """Admin change pages must render, incl. the empty inline row."""

    def setUp(self):
        super().setUp()
        self.superuser = User.objects.create_superuser(
            email="admin@maira.ma", password="AdminPass123!"
        )
        self.client.force_login(self.superuser)

    def _admin_order_data(self, order, status):
        return {
            "user": order.user_id or "",
            "status": status,
            "payment_method": order.payment_method,
            "full_name": order.full_name,
            "phone": order.phone,
            "address": order.address,
            "city": order.city,
            "postal_code": order.postal_code,
            "coupon_code": order.coupon_code,
            "notes": order.notes,
            "items-TOTAL_FORMS": "0",
            "items-INITIAL_FORMS": "0",
            "items-MIN_NUM_FORMS": "0",
            "items-MAX_NUM_FORMS": "1000",
            "_save": "Save",
        }

    def test_admin_cancel_restores_stock_and_blocks_uncancel(self):
        order = Order.objects.create(
            user=self.user,
            full_name="Jane",
            phone="0612345678",
            address="X",
            city="Casablanca",
            payment_method=PaymentMethod.CASH_ON_DELIVERY,
            subtotal=Decimal("200.00"),
            total=Decimal("230.00"),
        )
        OrderItem.objects.create(
            order=order,
            product=self.product,
            product_name=self.product.name,
            sku=self.product.sku,
            unit_price=Decimal("100.00"),
            quantity=2,
        )
        Product.objects.filter(pk=self.product.pk).update(quantity=8)
        url = f"/admin/orders/order/{order.pk}/change/"

        response = self.client.post(
            url, self._admin_order_data(order, OrderStatus.CANCELLED)
        )
        self.assertEqual(response.status_code, 302)
        order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(order.status, OrderStatus.CANCELLED)
        self.assertTrue(order.stock_restored)
        self.assertEqual(self.product.quantity, 10)

        # Trying to move it back must be refused and keep the stock intact.
        response = self.client.post(
            url, self._admin_order_data(order, OrderStatus.PROCESSING), follow=True
        )
        self.assertEqual(response.status_code, 200)
        order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(order.status, OrderStatus.CANCELLED)
        self.assertEqual(self.product.quantity, 10)

    def test_order_change_page_renders(self):
        order = Order.objects.create(
            user=self.superuser,
            full_name="A",
            phone="1",
            address="X",
            city="C",
            payment_method=PaymentMethod.CASH_ON_DELIVERY,
            subtotal=Decimal("100.00"),
            total=Decimal("130.00"),
        )
        OrderItem.objects.create(
            order=order, product=None, product_name="Bracelet",
            sku="MB-BRACELET", unit_price=Decimal("100.00"), quantity=1,
        )
        response = self.client.get(
            f"/admin/orders/order/{order.pk}/change/"
        )
        self.assertEqual(response.status_code, 200)

    def test_orderitem_admin_page_renders(self):
        response = self.client.get("/admin/orders/orderitem/")
        self.assertEqual(response.status_code, 200)


class PlaceOrderServiceTests(OrderTestMixin, TestCase):
    def test_place_order_raises_on_empty_cart(self):
        with self.assertRaises(ValueError):
            place_order(
                self.user,
                Cart.objects.create(session_key="x"),
                full_name="A", phone="1", address="X", city="C",
                postal_code="", payment_method=PaymentMethod.CASH_ON_DELIVERY,
            )

    def test_variant_order_decrements_variant_stock(self):
        from apps.products.models import Color, Size

        color = Color.objects.create(name="Gold")
        size = Size.objects.create(name="M")
        product = self._make_product("Varied", price=50, quantity=0)
        variant = product.variants.create(color=color, size=size, stock=4)
        cart = Cart.objects.create(session_key="y")
        add_item(cart, product, variant=variant, quantity=2)
        place_order(
            self.user, cart,
            full_name="A", phone="1", address="X", city="C",
            postal_code="", payment_method=PaymentMethod.CASH_ON_DELIVERY,
        )
        variant.refresh_from_db()
        self.assertEqual(variant.stock, 2)


class CheckoutHardeningTests(OrderTestMixin, TestCase):
    def test_checkout_rejects_invalid_phone(self):
        self._add(self.product, 1)
        response = self.client.post(
            reverse("orders:checkout"), self._checkout_data(phone="abc")
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Enter a valid phone number.")
        self.assertFalse(Order.objects.exists())

    def test_checkout_normalizes_moroccan_phone(self):
        self._add(self.product, 1)
        response = self.client.post(
            reverse("orders:checkout"), self._checkout_data(phone="06 12-34-56-78")
        )
        order = Order.objects.get()
        self.assertRedirects(response, order.get_absolute_url())
        self.assertEqual(order.phone, "0612345678")

    def test_checkout_accepts_international_phone(self):
        self._add(self.product, 1)
        response = self.client.post(
            reverse("orders:checkout"),
            self._checkout_data(phone="+33 6 12 34 56 78"),
        )
        order = Order.objects.get()
        self.assertRedirects(response, order.get_absolute_url())
        self.assertEqual(order.phone, "+33612345678")

    def test_checkout_page_is_marked_and_guards_double_submit(self):
        self._add(self.product, 1)
        response = self.client.get(reverse("orders:checkout"))
        self.assertContains(response, "qm-checkout")
        self.assertContains(response, "data-qm-once")
        self.assertContains(response, 'dir="ltr"')

    def test_quick_buy_token_makes_repeated_post_idempotent(self):
        self.client.logout()
        url = reverse("orders:quick_buy", args=[self.product.id])
        get_response = self.client.get(url)
        self.assertEqual(get_response.status_code, 200)
        match = re.search(
            r'name="quick_token" value="([^"]+)"', get_response.content.decode()
        )
        self.assertIsNotNone(match)
        token = match.group(1)
        data = self._checkout_data(quantity=2, quick_token=token)

        first = self.client.post(url, data)
        order = Order.objects.get()
        self.assertRedirects(first, order.get_absolute_url())
        self.assertEqual(order.quick_token, token)
        self.assertEqual(order.items.get().quantity, 2)
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity, 8)

        # Same browser / same token: return the original order.
        second = self.client.post(url, data)
        self.assertRedirects(second, order.get_absolute_url())
        self.assertEqual(Order.objects.count(), 1)
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity, 8)

        # A brand-new session replaying the same token also returns it
        # (the unique quick_token is the cross-session backstop).
        other_client = self.client_class()
        third = other_client.post(url, data)
        self.assertRedirects(third, order.get_absolute_url())
        self.assertEqual(Order.objects.count(), 1)
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity, 8)

    def test_quick_order_ignores_junk_or_oversized_token(self):
        self.client.logout()
        url = reverse("orders:quick_buy", args=[self.product.id])
        for token in ("x" * 100, "short", "bad token with spaces", "abc<script>"):
            with self.subTest(token=token):
                response = self.client.post(
                    url, self._checkout_data(quick_token=token)
                )
                self.assertEqual(response.status_code, 302)
        self.assertEqual(Order.objects.count(), 4)
        self.assertFalse(Order.objects.exclude(quick_token__isnull=True).exists())

    def test_duplicate_quick_token_rolls_back_order_and_stock(self):
        from django.db import IntegrityError

        token = "dup-token-1234567890"
        existing = Order.objects.create(
            user=self.user,
            full_name="Jane Customer",
            phone="0612345678",
            address="X",
            city="Casablanca",
            payment_method=PaymentMethod.CASH_ON_DELIVERY,
            subtotal=Decimal("100.00"),
            total=Decimal("130.00"),
            quick_token=token,
        )
        with self.assertRaises(IntegrityError):
            place_quick_order(
                self.user,
                self.product,
                full_name="Jane Customer",
                phone="0612345678",
                address="X",
                city="Casablanca",
                payment_method=PaymentMethod.CASH_ON_DELIVERY,
                quick_token=token,
            )
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(Order.objects.get().pk, existing.pk)
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity, 10)

    @patch("apps.orders.notifications.send_message")
    def test_new_order_sends_email_and_telegram_alerts(self, send_message):
        mail.outbox = []
        self._add(self.product, 1)
        with self.settings(
            ORDER_NOTIFICATION_EMAILS=["owner@maira.ma"],
            TELEGRAM_OWNER_CHAT_ID="777",
            TELEGRAM_BOT_TOKEN="test-token",
        ):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(
                    reverse("orders:checkout"), self._checkout_data()
                )
        order = Order.objects.get()
        self.assertRedirects(response, order.get_absolute_url())

        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ["owner@maira.ma"])
        self.assertIn(order.order_number, message.subject)
        self.assertIn("Jane Customer", message.body)
        self.assertIn(order.items.get().product_name, message.body)

        send_message.assert_called_once()
        chat_id, text = send_message.call_args[0]
        self.assertEqual(chat_id, 777)
        self.assertIn(order.order_number, text)
        self.assertIn("Jane Customer", text)

    @patch("apps.orders.notifications.send_message", side_effect=RuntimeError("telegram down"))
    @patch("apps.orders.notifications.send_mail", side_effect=RuntimeError("smtp down"))
    def test_notification_failures_never_break_checkout(self, send_mail, send_message):
        self._add(self.product, 1)
        with self.settings(
            ORDER_NOTIFICATION_EMAILS=["owner@maira.ma"],
            TELEGRAM_OWNER_CHAT_ID="777",
        ):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(
                    reverse("orders:checkout"), self._checkout_data()
                )
        self.assertEqual(Order.objects.count(), 1)
        self.assertRedirects(response, Order.objects.get().get_absolute_url())
        send_mail.assert_called_once()
        send_message.assert_called_once()


class OrderStatusServiceTests(OrderTestMixin, TestCase):
    def _place_cart_order(self, quantity=3):
        self._add(self.product, quantity)
        self.client.post(reverse("orders:checkout"), self._checkout_data())
        return Order.objects.get()

    def test_cancel_restores_stock_once_and_blocks_reactivation(self):
        order = self._place_cart_order(quantity=3)
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity, 7)

        cancelled = set_order_status(order, OrderStatus.CANCELLED)
        self.assertEqual(cancelled.status, OrderStatus.CANCELLED)
        self.assertTrue(cancelled.stock_restored)
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity, 10)

        # Idempotent: a second cancel does not add the stock again.
        cancel_order(order)
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity, 10)

        # Once stock was restored, un-cancelling is blocked.
        with self.assertRaisesMessage(ValueError, "cannot be reactivated"):
            set_order_status(order, OrderStatus.PROCESSING)
        order.refresh_from_db()
        self.assertEqual(order.status, OrderStatus.CANCELLED)

    def test_cancel_restores_variant_stock(self):
        from apps.products.models import Color, Size

        color = Color.objects.create(name="Gold")
        size = Size.objects.create(name="M")
        product = self._make_product("Varied", price=50, quantity=0)
        variant = product.variants.create(color=color, size=size, stock=2)
        order = Order.objects.create(
            user=self.user,
            full_name="Jane",
            phone="0612345678",
            address="X",
            city="Casablanca",
            payment_method=PaymentMethod.CASH_ON_DELIVERY,
            subtotal=Decimal("100.00"),
            total=Decimal("130.00"),
        )
        OrderItem.objects.create(
            order=order,
            product=product,
            variant=variant,
            product_name=product.name,
            sku=product.sku,
            unit_price=Decimal("50.00"),
            quantity=2,
        )
        set_order_status(order, OrderStatus.CANCELLED)
        variant.refresh_from_db()
        self.assertEqual(variant.stock, 4)

    def test_invalid_status_raises(self):
        order = self._place_cart_order(quantity=1)
        with self.assertRaisesMessage(ValueError, "Invalid order status."):
            set_order_status(order, "bogus")
