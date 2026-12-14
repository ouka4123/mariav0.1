"""Wishlist views: index, add, remove and move-to-cart (login required)."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods

from apps.cart.services import add_item, get_or_create_cart
from apps.core.translation import translate
from apps.products.models import Product

from .models import WishlistItem


@login_required
def index(request):
    items = request.user.wishlist_items.select_related(
        "product", "product__category"
    ).all()
    return render(request, "wishlist/wishlist_index.html", {"items": items})


@login_required
@require_http_methods(["POST"])
def add(request, product_id):
    product = get_object_or_404(Product, pk=product_id, is_active=True)
    _, created = WishlistItem.objects.get_or_create(
        user=request.user, product=product
    )
    if created:
        messages.success(request, f"{product.name} {translate('added to your wishlist.')}")
    else:
        messages.info(request, f"{product.name} {translate('is already in your wishlist.')}")
    next_url = request.POST.get("next") or ""
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(next_url)
    return redirect(product.get_absolute_url())


@login_required
@require_http_methods(["POST"])
def remove(request, item_id):
    item = get_object_or_404(WishlistItem, pk=item_id, user=request.user)
    item.delete()
    messages.success(request, translate("Item removed from your wishlist."))
    return redirect("wishlist:index")


@login_required
@require_http_methods(["POST"])
def move_to_cart(request, item_id):
    item = get_object_or_404(WishlistItem, pk=item_id, user=request.user)
    product = item.product
    if not product.is_active:
        messages.error(request, f"{product.name} {translate('is no longer available.')}")
        return redirect("wishlist:index")

    if product.variant_count() > 0:
        messages.info(request, f"{translate('Please select your preferred colour/size for')} {product.name}.")
        return redirect(product.get_absolute_url())

    if not product.in_stock():
        messages.error(request, f"{product.name} {translate('is currently out of stock.')}")
        return redirect("wishlist:index")

    cart = get_or_create_cart(request)
    cart_item = add_item(cart, product)
    if cart_item:
        item.delete()
        messages.success(request, f"{product.name} {translate('moved to your cart.')}")
    else:
        messages.error(request, f"{translate('Could not add')} {product.name} {translate('to cart.')}")
    return redirect("cart:index")
