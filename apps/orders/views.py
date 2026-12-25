"""Order views: Quick Order checkout (guest + logged-in), quick-buy, and confirmation."""
import re
import secrets
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.db import IntegrityError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from apps.accounts.models import Profile
from apps.cart.services import (
    cart_count,
    cart_totals,
    compute_shipping,
    get_cart_items,
    get_or_create_cart,
    resolve_variant,
)
from apps.products.models import Product
from apps.accounts import throttle
from apps.core.whatsapp import normalize_whatsapp_number
from apps.core.translation import translate

from .forms import CheckoutForm
from .models import Order
from .services import place_order, place_quick_order

GUEST_ORDERS_SESSION_KEY = "guest_order_ids"
QUICK_ORDER_TOKENS_SESSION_KEY = "quick_order_tokens"
MAX_REMEMBERED_QUICK_TOKENS = 20
# Matches the tokens we issue (secrets.token_urlsafe(24) -> 32 URL-safe chars).
QUICK_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


def _clean_quick_token(raw):
    """Return a usable idempotency token, or "" for junk/oversized input."""
    token = (raw or "").strip()
    return token if QUICK_TOKEN_RE.match(token) else ""


def _quick_token_map(request):
    tokens = request.session.get(QUICK_ORDER_TOKENS_SESSION_KEY, {})
    return dict(tokens) if isinstance(tokens, dict) else {}


def _issue_quick_token(request):
    """Create and remember a fresh one-time token for the quick-order form."""
    token = secrets.token_urlsafe(24)
    tokens = _quick_token_map(request)
    tokens[token] = None
    while len(tokens) > MAX_REMEMBERED_QUICK_TOKENS:
        tokens.pop(next(iter(tokens)))
    request.session[QUICK_ORDER_TOKENS_SESSION_KEY] = tokens
    return token


def _reused_quick_order(request, token):
    """Return the order already created for ``token``, if any."""
    if not token:
        return None
    order_id = _quick_token_map(request).get(token)
    if order_id:
        existing = Order.objects.filter(pk=order_id).first()
        if existing is not None:
            return existing
    return Order.objects.filter(quick_token=token).first()


def _remember_quick_order(request, token, order):
    if not token:
        return
    tokens = _quick_token_map(request)
    tokens[token] = order.pk
    request.session[QUICK_ORDER_TOKENS_SESSION_KEY] = tokens


def _remember_guest_order(request, order):
    """Allow an unauthenticated buyer to view their own confirmation page."""
    if not request.user.is_authenticated:
        ids = list(request.session.get(GUEST_ORDERS_SESSION_KEY, []))
        if order.pk not in ids:
            ids.append(order.pk)
        request.session[GUEST_ORDERS_SESSION_KEY] = ids[-20:]


def _initial_from_profile(user):
    """Pre-fill checkout from the signed-in user's saved profile, if any."""
    if not user or not user.is_authenticated:
        return {}
    profile = Profile.objects.filter(user=user).first()
    if not profile:
        return {"full_name": user.get_full_name()}
    return {
        "full_name": user.get_full_name() or "",
        "phone": profile.phone,
        "address": profile.address,
        "city": profile.city,
        "postal_code": profile.postal_code,
    }


def checkout(request):
    """Collect shipping details and place a Quick Order from the current cart."""
    cart = get_or_create_cart(request)
    items = get_cart_items(cart)
    if not items:
        messages.error(request, translate("Your cart is empty — add a product first."))
        return redirect("cart:index")

    totals = cart_totals(cart, items)

    if request.method == "POST":
        form = CheckoutForm(request.POST)
        if form.is_valid():
            try:
                order = place_order(
                    request.user,
                    cart,
                    **form.cleaned_data,
                )
            except ValueError as exc:
                messages.error(request, str(exc))
                return redirect("cart:index")
            _remember_guest_order(request, order)
            messages.success(request, translate("Quick order confirmed! Thank you."))
            # Show the branded confirmation page first. WhatsApp is an
            # optional button there — redirecting off-site lost the order
            # number and the confirmation screen entirely.
            return redirect(order.get_absolute_url())
    else:
        form = CheckoutForm(initial=_initial_from_profile(request.user))

    context = {
        "form": form,
        "cart": cart,
        "items": items,
        "cart_count": cart_count(cart),
        **totals,
    }
    return render(request, "orders/checkout.html", context)


@require_http_methods(["GET", "POST"])
def quick_buy(request, product_id):
    """1-step Quick Order for a single product without touching the cart."""
    product = get_object_or_404(Product, pk=product_id, is_active=True)

    color_id = request.POST.get("color") or request.GET.get("color") or None
    size_id = request.POST.get("size") or request.GET.get("size") or None
    try:
        quantity = max(int(request.POST.get("quantity") or request.GET.get("quantity") or 1), 1)
    except ValueError:
        quantity = 1

    variant = resolve_variant(product, color_id=color_id, size_id=size_id)
    if product.variant_count() and not variant:
        # Never silently fall back to an arbitrary variant: the customer
        # would receive the wrong colour/size at a price they did not see.
        messages.error(
            request, translate("Please choose a colour and size for this product.")
        )
        return redirect(product.get_absolute_url())

    unit_price = variant.price if variant else product.current_price
    subtotal = (unit_price or Decimal("0")) * quantity
    shipping = compute_shipping(subtotal)
    total = subtotal + shipping

    if request.method == "POST":
        quick_token = _clean_quick_token(request.POST.get("quick_token"))
        # A repeated submit (double click / browser retry) must return the
        # already-created order instead of placing a duplicate.
        existing = _reused_quick_order(request, quick_token)
        if existing is not None:
            _remember_guest_order(request, existing)
            return redirect(existing.get_absolute_url())
        form = CheckoutForm(request.POST)
        if form.is_valid():
            try:
                order = place_quick_order(
                    request.user,
                    product,
                    variant=variant,
                    quantity=quantity,
                    quick_token=quick_token,
                    **form.cleaned_data,
                )
            except ValueError as exc:
                messages.error(request, str(exc))
                return redirect(product.get_absolute_url())
            except IntegrityError:
                # Concurrent submit with the same token won the race; the
                # unique quick_token rolled our transaction back, so return
                # the order that was actually saved.
                existing = (
                    Order.objects.filter(quick_token=quick_token).first()
                    if quick_token
                    else None
                )
                if existing is None:
                    raise
                _remember_quick_order(request, quick_token, existing)
                _remember_guest_order(request, existing)
                return redirect(existing.get_absolute_url())
            if quick_token:
                _remember_quick_order(request, quick_token, order)
            _remember_guest_order(request, order)
            messages.success(request, translate("Quick order placed! Thank you."))
            return redirect(order.get_absolute_url())
    else:
        quick_token = _issue_quick_token(request)
        form = CheckoutForm(initial=_initial_from_profile(request.user))

    context = {
        "form": form,
        "quick_product": product,
        "quick_variant": variant,
        "quick_quantity": quantity,
        "quick_token": quick_token,
        "subtotal": subtotal,
        "shipping": shipping,
        "total": total,
        "coupon_valid": False,
        "coupon_discount": Decimal("0"),
    }
    return render(request, "orders/checkout.html", context)


def confirmation(request, pk):
    """Order confirmation page (owner or guest session) with WhatsApp link."""
    order = get_object_or_404(Order, pk=pk)
    is_owner = request.user.is_authenticated and order.user_id == request.user.pk
    is_guest_owner = pk in request.session.get(GUEST_ORDERS_SESSION_KEY, [])
    if not (is_owner or is_guest_owner):
        raise Http404("Order not found.")

    context = {
        "order": order,
        "whatsapp_url": order.whatsapp_link(),
        "BANK_TRANSFER_DETAILS": settings.BANK_TRANSFER_DETAILS,
    }
    return render(request, "orders/order_confirmation.html", context)


def track(request):
    """Guest order status: needs both the order number and the phone used."""
    number = request.POST.get("order_number", "").strip().upper()[:20]
    phone = request.POST.get("phone", "").strip()[:30]
    context = {"number": number, "phone": phone}
    if request.method == "POST":
        key = f"track:{number}"
        if throttle.is_locked(request, key):
            context["error"] = translate("Too many attempts. Please wait 15 minutes and try again.")
        else:
            order = Order.objects.filter(order_number=number).first()
            wanted = normalize_whatsapp_number(phone)
            if order and wanted and normalize_whatsapp_number(order.phone) == wanted:
                context["order"] = order
            else:
                throttle.record_failure(request, key)
                context["error"] = translate("No order matches these details.")
    return render(request, "orders/track.html", context)
