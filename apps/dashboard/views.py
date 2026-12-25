"""Dashboard views: customer hub, order history, staff metrics, and manager quick-add."""
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.cart.context_processors import cart_context
from apps.core.translation import translate
from apps.orders.models import Order, OrderStatus
from apps.orders.services import set_order_status
from apps.products.forms import QuickProductForm
from apps.products.models import Product

from .services import staff_metrics


@login_required
def home(request):
    """Customer dashboard hub: summary cards and recent orders."""
    orders = request.user.orders.order_by("-created_at")
    context = {
        "orders": orders[:5],
        "orders_count": orders.count(),
        "pending_count": orders.filter(status=OrderStatus.PENDING).count(),
        "wishlist_count": request.user.wishlist_items.count(),
        **cart_context(request),
    }
    return render(request, "dashboard/dashboard_home.html", context)


@login_required
def orders(request):
    """Customer order history, filterable by status."""
    status = request.GET.get("status", "")
    queryset = request.user.orders.order_by("-created_at")
    if status in OrderStatus.values:
        queryset = queryset.filter(status=status)
    context = {
        "orders": queryset,
        "statuses": OrderStatus.choices,
        "current_status": status,
    }
    return render(request, "dashboard/orders_list.html", context)


@login_required
def order_detail(request, pk):
    """Full detail for one of the customer's own orders."""
    order = get_object_or_404(Order, pk=pk, user=request.user)
    return render(request, "dashboard/order_detail.html", {"order": order})


def staff_required(view):
    """Login-gate, then forbid (403) authenticated users who are not staff."""

    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_staff:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return wrapper


@staff_required
def admin_dashboard(request):
    """Staff-only business metrics overview."""
    context = {
        **staff_metrics(),
        "order_statuses": OrderStatus.choices,
    }
    return render(request, "dashboard/admin_dashboard.html", context)


@staff_required
def quick_product(request):
    """Mobile-first manager screen to add a product in seconds & adjust stock."""
    if request.method == "POST":
        form = QuickProductForm(request.POST, request.FILES)
        if form.is_valid():
            product = form.save()
            messages.success(
                request,
                f"{translate('Published')} '{product.name}' ({product.sku}).",
            )
            if request.POST.get("action") == "view":
                return redirect(product.get_absolute_url())
            return redirect("dashboard:quick_product")
    else:
        form = QuickProductForm()

    query = request.GET.get("q", "").strip()
    recent_products = (
        Product.objects.select_related("category")
        .prefetch_related("variants")
        .order_by("-created_at")
    )
    if query:
        recent_products = recent_products.filter(
            Q(name__icontains=query) | Q(sku__icontains=query)
        )
    recent_products = recent_products[:15]

    return render(
        request,
        "dashboard/quick_product.html",
        {
            "form": form,
            "recent_products": recent_products,
            "query": query,
        },
    )


@staff_required
@require_POST
def quick_stock_update(request, pk):
    """1-tap stock increment/decrement or active toggle from the manager screen."""
    product = get_object_or_404(Product, pk=pk)
    if request.POST.get("toggle_active") == "1":
        product.is_active = not product.is_active
        product.save(update_fields=("is_active", "updated_at"))
        state = "visible" if product.is_active else "hidden"
        messages.info(
            request,
            f"'{product.name}' {translate('is now')} {translate(state)}.",
        )
    else:
        try:
            delta = int(request.POST.get("delta", 0))
        except ValueError:
            delta = 0
        if product.variant_count():
            # Variant products derive their stock from variant rows; editing
            # product.quantity here would silently have no effect.
            messages.warning(
                request,
                translate(
                    "This product uses colour/size variants — update their stock in the admin."
                ),
            )
            return redirect("dashboard:quick_product")
        product.quantity = max(product.quantity + delta, 0)
        product.save(update_fields=("quantity", "updated_at"))
        messages.success(
            request,
            f"{translate('Stock for')} '{product.name}': {product.quantity}.",
        )
    return redirect("dashboard:quick_product")


@staff_required
@require_POST
def quick_order_status(request, pk):
    """Update an order's status directly from the mobile staff dashboard."""
    order = get_object_or_404(Order, pk=pk)
    new_status = request.POST.get("status", "")
    if new_status in OrderStatus.values:
        try:
            updated = set_order_status(order.pk, new_status)
        except ValueError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(
                request,
                f"{order.order_number} {translate('marked')} "
                f"{translate(updated.get_status_display())}.",
            )
    return redirect("dashboard:admin")
