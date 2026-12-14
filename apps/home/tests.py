"""Tests for the home app: homepage sections, newsletter, static pages, sitemap."""
import re
from urllib.parse import parse_qs, urlparse

from django.test import TestCase, override_settings
from django.urls import reverse

from apps.products.models import Brand, Category, Material, Product
from apps.reviews.models import Review
from apps.accounts.models import User

from .models import NewsletterSubscriber


def whatsapp_hrefs(html):
    """Return every raw ``wa.me`` href in a rendered page."""
    return re.findall(r'href="(https://wa\.me/[^"]+)"', html)


class HomeTestMixin:
    def setUp(self):
        self.category = Category.objects.create(name="Necklaces")
        self.brand = Brand.objects.create(name="Maira Signature")
        self.material = Material.objects.create(name="Gold Plated")
        self.product = Product.objects.create(
            name="Pendant",
            category=self.category,
            brand=self.brand,
            material=self.material,
            price=200,
            discount_price=150,
            quantity=5,
            is_new=True,
            best_seller=True,
            featured=True,
        )


class HomepageTests(HomeTestMixin, TestCase):
    def test_index_renders(self):
        response = self.client.get(reverse("home:index"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "QuickMarket")
        self.assertContains(response, "Fast Command")

    @override_settings(WHATSAPP_NUMBER="+212 6 12-34-56-78")
    def test_index_shows_sections(self):
        response = self.client.get(reverse("home:index"))
        self.assertContains(response, "QuickMarket Picks")
        self.assertContains(response, self.category.name)
        self.assertContains(response, 'aria-label="Chat with us on WhatsApp')
        self.assertContains(response, "https://wa.me/")

    @override_settings(WHATSAPP_NUMBER="+212 6 12-34-56-78")
    def test_widget_renders_with_normalized_number(self):
        response = self.client.get(reverse("home:index"))
        self.assertContains(response, "wa.me/212612345678?text=")

    @override_settings(WHATSAPP_NUMBER="212600000000")
    def test_widget_hidden_for_placeholder_number(self):
        response = self.client.get(reverse("home:index"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "wa.me")

    def test_widget_hidden_for_empty_and_invalid_number(self):
        for number in ("", "abc", "123", "00212"):
            with self.subTest(number=number):
                with self.settings(WHATSAPP_NUMBER=number):
                    response = self.client.get(reverse("home:index"))
                    self.assertEqual(response.status_code, 200)
                    self.assertNotContains(response, "wa.me")

    @override_settings(WHATSAPP_NUMBER="+212 6 12-34-56-78")
    def test_widget_link_contract(self):
        response = self.client.get(reverse("home:index"))
        hrefs = whatsapp_hrefs(response.content.decode())
        self.assertEqual(len(hrefs), 1)
        parsed = urlparse(hrefs[0])
        self.assertEqual(parsed.scheme, "https")
        self.assertEqual(parsed.netloc, "wa.me")
        self.assertEqual(parsed.path, "/212612345678")
        self.assertEqual(
            parse_qs(parsed.query)["text"][0],
            "Hello Maira Bijouterie! I have a question about your jewellery.",
        )
        self.assertContains(response, 'target="_blank"')
        self.assertContains(response, "noopener")
        self.assertContains(
            response,
            'aria-label="Chat with us on WhatsApp (opens in a new tab)"',
        )

    def test_footer_no_coming_soon_note(self):
        response = self.client.get(reverse("home:index"))
        self.assertNotContains(response, "Coming Soon")
        self.assertNotContains(response, "WhatsApp Quick Chat")
        self.assertNotContains(response, "qm-whatsapp-soon-note")

    def test_index_shows_discount_carousel(self):
        response = self.client.get(reverse("home:index"))
        self.assertContains(response, "This week")
        self.assertContains(response, "qm-deals-track")
        self.assertContains(response, "qm-deal-price-old")
        self.assertContains(response, "-25%")

    def test_discount_carousel_hidden_when_filtering(self):
        response = self.client.get(
            reverse("home:index"), {"category": self.category.slug}
        )
        self.assertNotContains(response, "qm-deals-track")

    def test_index_filters_by_category_and_query(self):
        response = self.client.get(
            reverse("home:index"),
            {"category": self.category.slug, "q": "Pendant"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.product.name)

    def test_index_links_to_product(self):
        response = self.client.get(reverse("home:index"))
        self.assertContains(response, self.product.get_absolute_url())

    def test_index_renders_empty_catalogue(self):
        Product.objects.all().delete()
        response = self.client.get(reverse("home:index"))
        self.assertEqual(response.status_code, 200)


class NewsletterTests(HomeTestMixin, TestCase):
    def _url(self):
        return reverse("home:newsletter_subscribe")

    def test_valid_subscribe_saves(self):
        response = self.client.post(
            self._url(), {"email": "Nadia@Example.com", "next": "/"}
        )
        self.assertRedirects(response, "/")
        self.assertTrue(
            NewsletterSubscriber.objects.filter(email="Nadia@Example.com").exists()
        )

    def test_duplicate_subscribe_is_gentle(self):
        NewsletterSubscriber.objects.create(email="a@example.com")
        response = self.client.post(
            self._url(), {"email": "a@example.com", "next": "/"}
        )
        self.assertRedirects(response, "/")
        self.assertEqual(NewsletterSubscriber.objects.count(), 1)

    def test_invalid_email_rejected(self):
        response = self.client.post(self._url(), {"email": "not-an-email"})
        self.assertRedirects(response, "/")
        self.assertEqual(NewsletterSubscriber.objects.count(), 0)

    def test_external_next_url_is_ignored(self):
        response = self.client.post(
            self._url(), {"email": "x@example.com", "next": "https://evil.example/"}
        )
        self.assertRedirects(response, "/")


class StaticPageTests(TestCase):
    def test_static_pages_render(self):
        for name in ("about", "contact", "privacy", "terms"):
            with self.subTest(page=name):
                response = self.client.get(reverse(f"home:{name}"))
                self.assertEqual(response.status_code, 200)


class SitemapTests(HomeTestMixin, TestCase):
    def test_sitemap_xml(self):
        response = self.client.get(reverse("home:sitemap"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/xml")
        self.assertContains(response, "<urlset")
        self.assertContains(response, "/products/")
        self.assertContains(response, self.product.get_absolute_url())

    def test_robots_points_to_sitemap(self):
        response = self.client.get(reverse("home:robots"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/plain")
        self.assertContains(response, "Sitemap:")
        self.assertContains(response, "/sitemap.xml")
