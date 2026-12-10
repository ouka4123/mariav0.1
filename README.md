# Maira Bijouterie — QuickMarket

An online jewellery store for Maira Bijouterie, a Moroccan brand selling gold-plated, stainless steel and sterling silver pieces. Built with Django and a phone-first storefront, plus a dedicated desktop experience.

---

## What it does

- **Two storefront layouts** — the QuickMarket mobile shell below 992px and a separate desktop presentation at 992px and above (`static/css/desktop.css`), including a desktop header/nav, wide grids, a catalog sidebar, a two-column product page, a two-column checkout and a wide staff dashboard.
- **Home page** — editorial hero, search, category chips, curated gift packs, a full-width discounts carousel and the QuickMarket product grid.
- **Discounts carousel** — full-bleed green silk band with a swipeable/arrow-controlled carousel of discounted products, discount percentages, current prices and muted old prices with a red strikethrough.
- **Product catalogue** — browsing, search, category/material/price/availability filters, sorting, sale badges and related products. Categories include Bracelets, Earrings, Necklaces and Watches.
- **Packages** — curated jewellery bundles with combined pricing, included-product lists and a curved coverflow carousel on the package listing.
- **Cart & Wishlist** — session cart with quantity controls and coupon codes, plus a saved wishlist for registered users.
- **Checkout** — Cash on Delivery and Bank Transfer, a mobile-first form, desktop two-column layout and WhatsApp order confirmation.
- **Customer accounts** — email-based registration and login, order history, profile management and Google OAuth support.
- **Reviews** — verified-purchase star ratings and text reviews per product.
- **WhatsApp Quick Chat** — floating chat widget on every page, plus an **Ask on WhatsApp** button on product pages prefilled with the product name, current price and URL.
- **Staff dashboard** — KPI overview, best sellers, low-stock alerts, order management and status updates.
- **Quick Product Entry** — `/dashboard/quick-product/` for adding products in seconds, with 1-tap stock adjustments and active/hidden toggles.
- **Form feedback** — required-field and form errors render in `#ce1010`; notice/info toasts use a soft yellow; errors use a soft red.
- **SEO** — XML sitemap covering static pages, products and packages.

---

## Storefront behaviour

| Width | Layout |
|---|---|
| Below 992px | Mobile QuickMarket shell: top bar, search, chips, 2-column product grid, bottom navigation and sticky cart bar |
| 992px and above | Desktop shell: full-bleed header/footer, desktop search, 4-column product grid, sticky filters, two-column product detail and checkout |

All desktop-only rules live behind `@media (min-width: 992px)` in `static/css/desktop.css`. Home-page desktop content uses a responsive editorial inset that scales up to 144px per side, while the discounts band deliberately breaks out to the full viewport width.

---

## Roadmap

**Done**

- [x] **WhatsApp Quick Chat** — floating WhatsApp widget on every page plus a 1-tap **"Ask on WhatsApp"** enquiry button on product pages, prefilled with the product name, current price and absolute product URL (uses `WHATSAPP_NUMBER` from `.env` / `config/settings/base.py`; stays hidden until a real number is configured)

**To Do Soon**

- [ ] **Online payments** — the payment app is currently a COD/bank-transfer stub.
- [ ] **Production database** — move from SQLite to PostgreSQL for live traffic.

---

## Stack

| Layer | Technology |
|---|---|
| Backend | Django 5.1 |
| Database | SQLite (dev) → PostgreSQL (production) |
| Frontend | Bootstrap 5.3 + vanilla JavaScript |
| Forms | django-crispy-forms + crispy-bootstrap5 |
| Static files | WhiteNoise |
| Images | Pillow |
| Auth | Custom email-based User model + Google OAuth |
| Testing | Django test runner |
| Deployment | Gunicorn + any Unix host |

---

## Getting started

**Requirements:** Python 3.12+

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Run migrations
python manage.py migrate

# 3. Load example catalogue data (optional but recommended for the demo)
python seed_demo_products.py

# 4. Create an admin user
python manage.py createsuperuser

# 5. Start the development server
python manage.py runserver
```

Visit `http://127.0.0.1:8000` for the storefront and `http://127.0.0.1:8000/admin` for the admin panel.

The seed script is idempotent. It creates or updates 10 example products across Bracelets, Earrings, Necklaces and Watches (several with active discounts) and 3 gift packages, reusing images from `static/img/` and copying them into `media/`.

### WhatsApp number

The floating chat widget and the product-page **Ask on WhatsApp** button are driven by one setting, `WHATSAPP_NUMBER`, read from `.env`:

```bash
# International format, digits only — no +, spaces or dashes.
# Moroccan mobile numbers are 2126XXXXXXXX (12 digits).
WHATSAPP_NUMBER=212612345678
```

A `+212 6 12-34-56-78` value works too — non-digits are stripped and a leading `00` is dropped — but digits only is the safe form. If the value is empty, has fewer than 8 or more than 15 digits, or is left at the placeholder `212600000000`, the widget and the product button are omitted from the HTML entirely rather than rendered dead (the product page still shows its Save button).

---

## Project layout

```
mariav0.1/
├── apps/
│   ├── accounts/       # Custom user model, login, register, profile, Google OAuth
│   ├── cart/           # Session cart + coupons
│   ├── core/           # Shared abstract models and template tags
│   ├── dashboard/      # Customer dashboard + staff/admin tools
│   ├── home/           # Homepage, discounts data, about, contact, sitemap
│   ├── orders/         # Checkout, order creation, confirmation and WhatsApp links
│   ├── packages/       # Curated jewellery bundles
│   ├── payments/       # Payment stub (COD + bank transfer)
│   ├── products/       # Catalogue, categories, filters, product detail
│   ├── reviews/        # Star ratings and text reviews
│   └── wishlist/       # Saved products per user
├── config/
│   └── settings/
│       ├── base.py
│       ├── dev.py
│       └── prod.py
├── static/
│   ├── css/base.css    # Shared styles, mobile shell, components
│   ├── css/desktop.css # Desktop-only layout (>= 992px)
│   ├── img/            # Brand, category, package and discount imagery
│   └── js/             # Cart, filters, carousels, WhatsApp button
├── templates/          # Global templates including admin overrides
├── seed_demo_products.py
└── .env.example        # Environment variable reference
```

---

## Checks and tests

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

The suite currently contains 166 tests covering accounts, cart, coupons, checkout, orders, packages, products, reviews, wishlist, dashboard and homepage sections (including the discounts carousel).

---

### On Windows:

1. Install Cloudflare CLI (one-time setup in PowerShell):
   ```powershell
   winget install Cloudflare.cloudflared
   ```

   ...or it is installed automatically with `requirements.txt`.

2. Run the launcher:
   ```cmd
   run_live.bat
   ```

---

## Running in production (Custom Domain / VPS)

1. Set `DEBUG=False` and a strong `SECRET_KEY` in your `.env`
2. Set `DATABASE_URL` to your PostgreSQL connection string
3. Set `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` to your domain
4. Run `python manage.py collectstatic`
5. Serve with Gunicorn behind Nginx, Caddy, or Cloudflare Tunnel

The `prod.py` settings file already has HTTPS enforcement, HSTS, secure cookies, MIME-sniff protection and referrer policy configured. You just need to point it at a real domain with a valid SSL certificate.
