"""Views for the home app: homepage, static pages, newsletter and sitemap.

The homepage pulls catalogue highlights (collections, flash sale, new
arrivals, best sellers, trending) so the storefront always reflects the
real database. Testimonials, brand story, Instagram grid and benefits are
curated static content in the template (Instagram grid uses product images, not a live API).
"""
from django.contrib import messages
from django.conf import settings
from django.db.models import Avg, F, Q
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from xml.sax.saxutils import escape as xml_escape

from apps.packages.models import Package
from apps.products.models import Category, Product
from apps.core.translation import translate

from .forms import NewsletterForm
from .models import NewsletterSubscriber


def index(request):
    """QuickMarket mobile-primary feed: search, category chips, packs & quick-buy grid."""
    products = (
        Product.objects.filter(is_active=True)
        .select_related("category", "brand", "material")
        .prefetch_related("variants")
    )

    selected_category_slug = request.GET.get("category", "").strip()
    query = request.GET.get("q", "").strip()

    if selected_category_slug:
        products = products.filter(category__slug=selected_category_slug)
    if query:
        products = products.filter(
            Q(name__icontains=query)
            | Q(short_description__icontains=query)
            | Q(category__name__icontains=query)
            | Q(material__name__icontains=query)
        )

    discount_products = []
    if not query and not selected_category_slug:
        discounts = products.filter(
            discount_price__isnull=False, discount_price__lt=F("price")
        )
        discount_products = sorted(
            discounts, key=lambda product: product.discount_percentage, reverse=True
        )[:12]

    products = products.order_by("-featured", "-best_seller", "-created_at")[:24]
    categories = Category.objects.all()
    packages = Package.objects.filter(is_active=True).prefetch_related("products")[:6]

    context = {
        "categories": categories,
        "selected_category_slug": selected_category_slug,
        "query": query,
        "products": products,
        "packages": packages,
        "discount_products": discount_products,
        "newsletter_form": NewsletterForm(),
    }
    return render(request, "home/index.html", context)


def _instagram_images(products, limit=6):
    """Curated static Instagram-style grid from the catalogue imagery."""
    images = []
    for product in products:
        if product.main_image:
            images.append(product)
        if len(images) >= limit:
            break
    return images


@require_POST
def newsletter_subscribe(request):
    """Subscribe an email from the footer form. Handles duplicates gently."""
    form = NewsletterForm(request.POST)
    if form.is_valid():
        email = form.cleaned_data["email"]
        _, created = NewsletterSubscriber.objects.get_or_create(
            email__iexact=email,
            defaults={"email": email},
        )
        if created:
            messages.success(
                request, translate("Welcome! You're subscribed to our newsletter.")
            )
        else:
            messages.info(request, translate("You're already on the list."))
    else:
        for _field, errors in form.errors.items():
            for error in errors:
                messages.error(request, str(error))

    next_url = request.POST.get("next") or ""
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(next_url)
    return redirect("home:index")


def about(request):
    """About page — brand story and values."""
    return render(request, "home/about.html")


def contact(request):
    """Contact page — show the team's contact channels."""
    return render(request, "home/contact.html")


def privacy(request):
    """Privacy policy page."""
    return render(request, "home/privacy.html")


def terms(request):
    """Terms & conditions page."""
    return render(request, "home/terms.html")


def sitemap_xml(request):
    """A lightweight XML sitemap without the sites framework.

    Lists the static pages, categories, every active product and package so
    search engines can crawl the catalogue. URLs are absolute and use the
    configured SITE_BASE_URL instead of a hard-coded domain.
    """
    base = (getattr(settings, "SITE_BASE_URL", "") or "").rstrip("/")
    static_pages = [
        ("", "1.0", "daily"),
        ("products/", "0.9", "daily"),
        ("packages/", "0.9", "weekly"),
        ("about/", "0.5", "monthly"),
        ("contact/", "0.5", "monthly"),
    ]

    urls = []
    for path, priority, freq in static_pages:
        urls.append((f"/{path}", priority, freq))

    for category in Category.objects.all():
        urls.append((category.get_absolute_url(), "0.7", "weekly"))
    for product in Product.objects.filter(is_active=True):
        urls.append((product.get_absolute_url(), "0.8", "weekly"))
    for package in Package.objects.filter(is_active=True):
        urls.append((package.get_absolute_url(), "0.8", "weekly"))

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for loc, priority, freq in urls:
        lines.append("  <url>")
        lines.append(f"    <loc>{xml_escape(base + loc)}</loc>")
        lines.append(f"    <priority>{priority}</priority>")
        lines.append(f"    <changefreq>{freq}</changefreq>")
        lines.append("  </url>")
    lines.append("</urlset>")

    return HttpResponse("\n".join(lines), content_type="application/xml")


def robots_txt(request):
    """Point crawlers at the sitemap and keep private areas out of the index."""
    base = (getattr(settings, "SITE_BASE_URL", "") or "").rstrip("/")
    lines = [
        "User-agent: *",
        "Allow: /",
        "Disallow: /admin/",
        "Disallow: /accounts/",
        "Disallow: /dashboard/",
        "Disallow: /cart/",
        "Disallow: /orders/",
        "",
        f"Sitemap: {base}/sitemap.xml",
    ]
    return HttpResponse("\n".join(lines), content_type="text/plain")
