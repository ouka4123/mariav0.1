"""Order services: turning a cart or quick-order product into an Order.

``place_order`` snapshots the cart's state into an Order + OrderItems,
decrements stock, and clears the cart.
``place_quick_order`` creates a single-item express Order directly without
clearing the user's existing cart.
``set_order_status`` is the single place where an order's status changes:
cancelling restores stock exactly once, and a cancelled order whose stock was
restored can never be un-cancelled.
"""
from decimal import Decimal

from django.db import transaction

from apps.cart.services import (
    available_stock,
    cart_totals,
    compute_shipping,
    get_cart_items,
    validate_item,
)
from apps.core.translation import translate
from apps.products.models import Product, ProductVariant

from .models import Order, OrderItem, OrderStatus
from .notifications import notify_new_order


def _schedule_new_order_alert(order):
    """Alert staff after the surrounding transaction actually commits."""
    transaction.on_commit(lambda order_id=order.pk: notify_new_order(order_id))


@transaction.atomic
def place_order(
    user,
    cart,
    *,
    full_name,
    phone,
    address,
    city,
    postal_code="",
    payment_method,
    notes="",
):
    """Create an Order from ``cart`` and empty the cart.

    ``user`` may be None for guest Quick Order orders.
    Raises ValueError when the cart is empty or an item exceeds the
    available stock. Returns the newly created Order.
    """
    items = get_cart_items(cart)
    if not items:
        raise ValueError(translate("Your cart is empty."))

    for item in items:
        stock = available_stock(item.product, item.variant)
        if stock is not None:
            if stock <= 0:
                raise ValueError(f"'{item.product.name}' {translate('is out of stock.')}")
            if item.quantity > stock:
                raise ValueError(
                    f"{translate('Not enough stock for')} '{item.product.name}' "
                    f"({stock} {translate('available')})."
                )

    totals = cart_totals(cart, items)

    order = Order.objects.create(
        user=user if (user and user.is_authenticated) else None,
        full_name=full_name,
        phone=phone,
        address=address,
        city=city,
        postal_code=postal_code,
        payment_method=payment_method,
        subtotal=totals["subtotal"],
        discount=totals["coupon_discount"],
        shipping=totals["shipping"],
        total=totals["total"],
        coupon=cart.coupon if totals["coupon_valid"] else None,
        coupon_code=cart.coupon.code if totals["coupon_valid"] else "",
        notes=notes,
    )

    for item in items:
        OrderItem.objects.create(
            order=order,
            product=item.product,
            variant=item.variant,
            product_name=item.product.name,
            sku=item.product.sku,
            variant_label=str(item.variant) if item.variant_id else "",
            unit_price=item.unit_price,
            quantity=item.quantity,
        )
        _decrement_stock(item.product_id, item.variant_id, item.quantity)

    cart.items.all().delete()
    cart.coupon = None
    cart.save(update_fields=("coupon", "updated_at"))
    _schedule_new_order_alert(order)
    return order


@transaction.atomic
def place_quick_order(
    user,
    product,
    *,
    variant=None,
    quantity=1,
    full_name,
    phone,
    address,
    city,
    postal_code="",
    payment_method,
    notes="",
    quick_token="",
):
    """Create an express single-product Order directly (Quick Order)."""
    quantity = max(int(quantity), 1)
    ok, error = validate_item(product, variant)
    if not ok:
        raise ValueError(error)

    stock = available_stock(product, variant)
    if stock is not None and quantity > stock:
        raise ValueError(
            f"{translate('Not enough stock for')} '{product.name}' "
            f"({stock} {translate('available')})."
        )

    unit_price = variant.price if variant else product.current_price
    subtotal = (unit_price or Decimal("0")) * quantity
    shipping = compute_shipping(subtotal)
    total = subtotal + shipping

    order = Order.objects.create(
        user=user if (user and user.is_authenticated) else None,
        full_name=full_name,
        phone=phone,
        address=address,
        city=city,
        postal_code=postal_code,
        payment_method=payment_method,
        subtotal=subtotal,
        discount=Decimal("0"),
        shipping=shipping,
        total=total,
        notes=notes,
        quick_token=quick_token or None,
    )

    OrderItem.objects.create(
        order=order,
        product=product,
        variant=variant,
        product_name=product.name,
        sku=product.sku,
        variant_label=str(variant) if variant else "",
        unit_price=unit_price,
        quantity=quantity,
    )
    _decrement_stock(product.pk, variant.pk if variant else None, quantity)
    _schedule_new_order_alert(order)
    return order


@transaction.atomic
def set_order_status(order, new_status):
    """Change an order's status, keeping stock consistent.

    Cancelling restores the purchased quantities exactly once (tracked by
    ``Order.stock_restored``). An order whose stock was restored cannot be
    moved back out of ``cancelled``; doing so raises ``ValueError``.
    """
    if new_status not in OrderStatus.values:
        raise ValueError(translate("Invalid order status."))

    order_id = order.pk if isinstance(order, Order) else order
    locked = Order.objects.select_for_update().get(pk=order_id)
    if locked.status == new_status:
        return locked

    if new_status == OrderStatus.CANCELLED:
        if not locked.stock_restored:
            _restore_stock(locked)
            locked.stock_restored = True
        locked.status = new_status
        locked.save(update_fields=("status", "stock_restored", "updated_at"))
        return locked

    if locked.stock_restored:
        raise ValueError(
            translate(
                "This order was cancelled and its stock was restored, "
                "so it cannot be reactivated."
            )
        )
    locked.status = new_status
    locked.save(update_fields=("status", "updated_at"))
    return locked


def cancel_order(order):
    """Cancel an order and restore its stock (idempotent)."""
    return set_order_status(order, OrderStatus.CANCELLED)


def _restore_stock(order):
    """Put every item's quantity back, locking the stock rows first."""
    for item in order.items.all():
        if item.variant_id:
            variant = ProductVariant.objects.select_for_update().get(pk=item.variant_id)
            variant.stock += item.quantity
            variant.save(update_fields=("stock", "updated_at"))
        elif item.product_id:
            product = Product.objects.select_for_update().get(pk=item.product_id)
            product.quantity += item.quantity
            product.save(update_fields=("quantity", "updated_at"))


def _decrement_stock(product_id, variant_id, quantity):
    """Reduce available stock by the purchased quantity with row-level locking."""
    if variant_id:
        variant = ProductVariant.objects.select_for_update().get(pk=variant_id)
        if variant.stock < quantity:
            raise ValueError(
                f"{translate('Not enough stock for')} variant '{variant}' "
                f"({variant.stock} {translate('left')})."
            )
        variant.stock = max(variant.stock - quantity, 0)
        variant.save(update_fields=("stock", "updated_at"))
    else:
        product = Product.objects.select_for_update().get(pk=product_id)
        if product.quantity < quantity:
            raise ValueError(
                f"{translate('Not enough stock for')} '{product.name}' "
                f"({product.quantity} {translate('left')})."
            )
        product.quantity = max(product.quantity - quantity, 0)
        product.save(update_fields=("quantity", "updated_at"))
