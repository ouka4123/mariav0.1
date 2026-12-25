"""Order models: Order and OrderItem.

Orders snapshot the cart at checkout time — product name, SKU, variant label
and unit price are copied onto OrderItem so the record stays accurate even
if the catalogue changes later. Cash on Delivery is the only payment method
offered at checkout; the Bank Transfer choice remains in the model for legacy
or manually-created orders.
"""
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, models, transaction
from django.urls import reverse
from django.utils.translation import get_language

from apps.core.models import TimeStampedModel
from apps.core.translation import translate
from apps.core.whatsapp import build_whatsapp_url
from apps.products.models import Product, ProductVariant


class OrderStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    PROCESSING = "processing", "Processing"
    DELIVERED = "delivered", "Delivered"
    CANCELLED = "cancelled", "Cancelled"


class PaymentMethod(models.TextChoices):
    CASH_ON_DELIVERY = "cod", "Cash on Delivery"
    BANK_TRANSFER = "bank_transfer", "Bank Transfer"


class Order(TimeStampedModel):
    """A customer's order, placed at checkout."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="orders",
        null=True,
        blank=True,
    )
    order_number = models.CharField(max_length=20, unique=True, editable=False)

    status = models.CharField(
        max_length=20,
        choices=OrderStatus.choices,
        default=OrderStatus.PENDING,
    )
    payment_method = models.CharField(
        max_length=20,
        choices=PaymentMethod.choices,
    )

    # Shipping details (snapshot of the checkout form).
    full_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=20)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    postal_code = models.CharField(max_length=10, blank=True)
    notes = models.TextField(blank=True)

    # Money (snapshot of the totals computed at checkout).
    subtotal = models.DecimalField(max_digits=10, decimal_places=2)
    discount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    shipping = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    total = models.DecimalField(max_digits=10, decimal_places=2)
    # Set once when a cancellation puts the purchased quantities back on the
    # shelf. While true, the order can never be moved out of "cancelled".
    stock_restored = models.BooleanField(default=False, editable=False)
    # One-time idempotency key for the Quick Order (quick-buy) form so a
    # repeated POST returns the original order instead of creating a second.
    quick_token = models.CharField(
        max_length=64, unique=True, null=True, blank=True, editable=False
    )
    coupon = models.ForeignKey(
        "cart.Coupon",
        on_delete=models.SET_NULL,
        related_name="orders",
        null=True,
        blank=True,
    )
    coupon_code = models.CharField(max_length=20, blank=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self):
        return f"Order {self.order_number}"

    def save(self, *args, **kwargs):
        if self.order_number:
            return super().save(*args, **kwargs)
        # Two orders placed at the same moment can compute the same sequence
        # number. Retry on the unique constraint instead of returning a 500.
        last_error = None
        for _attempt in range(5):
            self.order_number = generate_order_number()
            try:
                with transaction.atomic():
                    return super().save(*args, **kwargs)
            except IntegrityError as exc:
                # A duplicate quick_token means another submit won the race;
                # do not burn retries on a token that will never become unique.
                if self.quick_token and Order.objects.filter(
                    quick_token=self.quick_token
                ).exists():
                    raise
                last_error = exc
                self.pk = None
                self.order_number = ""
        raise last_error

    def get_absolute_url(self):
        return reverse("orders:confirmation", kwargs={"pk": self.pk})

    @property
    def item_count(self):
        return sum(self.items.values_list("quantity", flat=True))

    def whatsapp_text(self, language=None):
        language = language or get_language() or "en"
        if language.startswith("ar"):
            lines = [
                f"مرحباً ميرا للمجوهرات، أؤكد طلبي رقم {self.order_number}:",
                "",
            ]
            subtotal_label = "المجموع الفرعي"
            discount_label = "الخصم"
            coupon_label = "القسيمة"
            shipping_label = "التوصيل"
            total_label = "الإجمالي"
            payment_label = "طريقة الدفع"
            delivery_label = "التوصيل إلى"
            phone_label = "الهاتف"
        else:
            lines = [
                f"Hello Maira Bijouterie, I confirm my order {self.order_number}:",
                "",
            ]
            subtotal_label = "Subtotal"
            discount_label = "Discount"
            coupon_label = "Coupon"
            shipping_label = "Shipping"
            total_label = "Total"
            payment_label = "Payment"
            delivery_label = "Deliver to"
            phone_label = "Phone"

        for item in self.items.all():
            label = item.product_name
            if item.variant_label:
                label += f" ({item.variant_label})"
            lines.append(f"- {item.quantity} × {label} = {item.line_total:.2f} MAD")
        lines.extend(
            [
                "",
                f"{subtotal_label}: {self.subtotal:.2f} MAD",
                f"{coupon_label} ({self.coupon_code}): -{self.discount:.2f} MAD"
                if self.coupon_code
                else f"{discount_label}: -{self.discount:.2f} MAD",
                f"{shipping_label}: {self.shipping:.2f} MAD",
                f"{total_label}: {self.total:.2f} MAD",
                f"{payment_label}: {self.get_payment_method_display()}",
                "",
                f"{delivery_label} {self.full_name}, {self.address}, {self.city} {self.postal_code}",
                f"{phone_label}: {self.phone}",
            ]
        )
        return "\n".join(lines)

    def customer_whatsapp_link(self):
        """Chat with the buyer, used by the seller dashboard."""
        message = translate(
            "Hello {name}, this is Maira Bijouterie about your order {number} ({total} MAD)."
        ).format(name=self.full_name, number=self.order_number, total=f"{self.total:.2f}")
        return build_whatsapp_url(self.phone, message)

    def whatsapp_link(self, language=None):
        """Click-to-chat link for this order (empty when the number is unusable)."""
        return build_whatsapp_url(
            settings.WHATSAPP_NUMBER, self.whatsapp_text(language=language)
        )


class OrderItem(TimeStampedModel):
    """A single line from the cart, snapshotted at order time."""

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="items",
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.SET_NULL,
        related_name="order_items",
        null=True,
    )
    variant = models.ForeignKey(
        ProductVariant,
        on_delete=models.SET_NULL,
        related_name="order_items",
        null=True,
        blank=True,
    )
    # Snapshot fields.
    product_name = models.CharField(max_length=200)
    sku = models.CharField(max_length=50, blank=True)
    variant_label = models.CharField(max_length=200, blank=True)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ("id",)

    def __str__(self):
        return f"{self.quantity} × {self.product_name}"

    @property
    def line_total(self):
        # unit_price is only None on unsaved (empty) admin inline rows.
        return (self.unit_price or Decimal("0")) * self.quantity


def generate_order_number():
    """Return the next sequential order number for the current year.

    Format: MB-<YYYY>-<six-digit sequence>, e.g. MB-2026-000042.
    """
    from django.utils import timezone

    prefix = f"MB-{timezone.now():%Y}-"
    last = (
        Order.objects.filter(order_number__startswith=prefix)
        .order_by("-order_number")
        .first()
    )
    sequence = 1
    if last:
        try:
            seq_part = last.order_number.rsplit("-", 1)[-1]
            sequence = int(seq_part) + 1
        except (ValueError, IndexError):
            sequence = 1

    candidate = f"{prefix}{sequence:06d}"
    while Order.objects.filter(order_number=candidate).exists():
        sequence += 1
        candidate = f"{prefix}{sequence:06d}"
    return candidate
