<div align="center">

# Maira Bijouterie

**QuickMarket · an online jewellery store for a Moroccan brand**

Gold-plated, stainless steel and sterling silver pieces, sold through a phone-first storefront<br>with its own desktop layout and a Telegram bot that turns supplier posts into product drafts.

![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![Django 5.1](https://img.shields.io/badge/Django-5.1-092E20?logo=django&logoColor=white)
![Bootstrap 5.3](https://img.shields.io/badge/Bootstrap-5.3-7952B3?logo=bootstrap&logoColor=white)
![Telegram Bot API](https://img.shields.io/badge/Telegram-Bot%20API-26A5E4?logo=telegram&logoColor=white)

[Demo](#demo) · [Features](#features) · [Quick start](#quick-start) · [Telegram bot](#telegram-supplier-bot) · [Deployment](#deployment) · [Roadmap](#roadmap)

</div>

---

## Demo
<p align="center">
<img width="1919" height="1079" alt="Screenshot 2026-12-14 111117" src="https://github.com/user-attachments/assets/64c87b9c-b49e-4128-9803-8d408369a572" />

<img width="362" height="780" alt="Screenshot 2026-12-14 111703" src="https://github.com/user-attachments/assets/3305dba2-6d9a-4e93-8b18-8705f65e289e" />

</p>

To try it on your own machine with example products, follow the [Quick start](#quick-start).

## Features

### Shopping

| Feature | What you get |
|---|---|
| **Home page** | Editorial hero, search, category chips, gift packs, discounts carousel and product grid |
| **Catalogue** | Bracelets, Earrings, Necklaces and Watches, with search, filters (category, material, price, availability), sorting, sale badges and related products |
| **Discounts** | Full-width green silk band with a swipeable carousel showing the discount percentage, new price and struck-through old price |
| **Gift packs** | Curated bundles with combined pricing, included products and a curved coverflow carousel |
| **Cart & wishlist** | Session cart with quantity controls and coupon codes, plus a saved wishlist for registered users |
| **Checkout** | Cash on Delivery or Bank Transfer, Quick Order (one-tap buy now), WhatsApp order confirmation and new-order alerts by email and Telegram |
| **Accounts** | Email sign-up and login, Google sign-in, order history and profile |
| **Reviews** | Star ratings and written reviews from verified buyers |
| **WhatsApp chat** | Floating widget on every page, and **Ask on WhatsApp** on product pages with the name, price and link filled in |

### Running the shop

| Feature | What you get |
|---|---|
| **Staff dashboard** | Key figures, best sellers, low-stock alerts, tappable customer phone/WhatsApp actions and order status updates (cancelling restores stock once and cannot be undone) |
| **Quick product entry** | Add a product in seconds at `/dashboard/quick-product/`, adjust stock or hide items in one tap |
| **Supplier importer** | Forward a supplier post to the bot, review the draft, publish in one click |

The site also has an XML sitemap for pages, products and packages, and clear form errors and notifications.

### Two layouts, one store

| Screen width | Layout |
|---|---|
| Below 992px | Mobile shell: top bar, search, chips, 2-column grid, bottom navigation and sticky cart bar |
| 992px and above | Desktop shell: full-width header and footer, 4-column grid, sticky filters, two-column product page and checkout |

Desktop rules live in `static/css/desktop.css` behind `@media (min-width: 992px)`.

## Built with

| Layer | Technology |
|---|---|
| Backend | Django 5.1 |
| Database | SQLite for development, PostgreSQL for production |
| Frontend | Bootstrap 5.3 and vanilla JavaScript |
| Forms | django-crispy-forms, crispy-bootstrap5 |
| Auth | Custom email-based user model, Google OAuth |
| Files & images | WhiteNoise, Pillow, Cloudinary (optional) |
| Bot & AI | Telegram Bot API, Google Gemini Flash (optional) |
| Deployment | Gunicorn on any Unix host |

## Quick start

You need **Python 3.12 or newer**.

```bash
# Install dependencies
pip install -r requirements.txt

# Create your settings file, then edit it
cp .env.example .env          # Windows: copy .env.example .env

# Set up the database
python manage.py migrate

# Load example products (optional)
python seed_demo_products.py

# Create an admin account
python manage.py createsuperuser

# Start the server
python manage.py runserver
```

| Open | Address |
|---|---|
| Storefront | http://127.0.0.1:8000 |
| Admin panel | http://127.0.0.1:8000/admin |

The seed script adds 10 example products and 3 gift packs. It is safe to run more than once.

### WhatsApp number

Set it in `.env`, in international format with digits only:

```bash
# Moroccan mobile numbers look like 2126XXXXXXXX (12 digits)
WHATSAPP_NUMBER=212612345678
```

Spaces, `+`, dashes and a leading `00` are cleaned up automatically. If the number is empty, shorter than 8 digits, longer than 15, or still the placeholder `212600000000`, the WhatsApp buttons are hidden.

## Telegram supplier bot

Forward a supplier's Telegram post to [@maria_importbot](https://t.me/maria_importbot) and get a product draft to review. The bot reads photos and Arabic or French captions, then fills in price, variations, colour, material, finish and pieces. Drafts wait for your approval unless you turn on Auto-publish.
<img width="1918" height="920" alt="Screenshot 2026-12-13 051022" src="https://github.com/user-attachments/assets/2542d893-b272-4913-a02b-420471738dee" />

```mermaid
flowchart LR
    A["Supplier post"] --> B["telegram_poll"]
    B --> C["Message and media saved"]
    C --> D{"Offline parser confident?"}
    D -- yes --> E["Product draft"]
    D -- no --> F["Gemini extraction"]
    F --> E
    E --> G["Review dashboard"]
    G --> H["Published product"]
```

**Why it works well**

- **Offline first.** A built-in parser handles most captions for free. Gemini is called only when needed.
- **You stay in control.** Every field can be edited before publishing.
- **Private by default.** Only the Telegram IDs you list are accepted, and supplier prices stay internal.

### Set it up

1. Get a bot token from [@BotFather](https://t.me/BotFather) (`/mybots` → your bot → API Token).
2. Get your numeric Telegram ID from [@userinfobot](https://t.me/userinfobot).
3. Add both to `.env` as `TELEGRAM_BOT_TOKEN` and `TELEGRAM_OWNER_USER_IDS`.
4. Create a staff account with `python manage.py createsuperuser`.
5. Optional: add a [Gemini API key](https://aistudio.google.com/apikey) or a `CLOUDINARY_URL`.

### Run it

**Windows, one click:**

```cmd
run_bot.bat
```

This checks your settings, applies migrations, verifies the token, starts the site and the bot, and opens `/dashboard/imports/`. Press `Ctrl+C` to stop. The short guide is in [README_TO_RUN_BOT.md](../README_TO_RUN_BOT.md).

**Manual:**

```bash
python manage.py migrate
python manage.py telegram_poll --check          # verify the token
python manage.py telegram_poll                  # start the bot
python manage.py import_worker                  # optional: process queued jobs
python manage.py gemini_check                   # optional: verify the AI key
python manage.py upload_media_to_cloudinary     # optional: upload existing media
```

**Webhook mode** (production, public HTTPS domain):

```bash
python manage.py telegram_set_webhook https://yourdomain.com
```

The webhook route is `/telegram/webhook/<TELEGRAM_WEBHOOK_SECRET>/`.

### Review and publish

1. **Forward one product at a time.** Photos then caption, or caption then photos. Albums count as one post.
2. **Open** `/dashboard/imports/` (staff only) and filter drafts by status.
3. **Fix what's missing.** The checklist blocks publishing until every required field is filled.
4. **Edit if needed:** photos, cover, variation swatches and set pieces. You can also re-run the AI or the caption parser.
5. **Approve & publish.**

<details>
<summary><b>All bot settings</b></summary>

<br>

| Variable | Default | Purpose |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | none | Token from @BotFather. Empty disables the bot |
| `TELEGRAM_OWNER_USER_IDS` | none | Comma-separated user IDs allowed to send posts |
| `TELEGRAM_OWNER_CHAT_ID` | none | Private chat ID allowed to send importer posts and receive owner notifications |
| `TELEGRAM_MODE` | `polling` | `polling` or `webhook` |
| `TELEGRAM_WEBHOOK_SECRET` | none | Required in webhook mode |
| `GEMINI_API_KEY` | none | Enables AI extraction (optional) |
| `GEMINI_MODEL` | `gemini-3.5-flash` | Reads photos and captions |
| `GEMINI_TEXT_MODEL` | `gemini-3.5-flash-lite` | Cheaper model tried first for text-only posts |
| `CLOUDINARY_URL` | none | Stores imported media on Cloudinary (optional) |
| `SITE_BASE_URL` | `http://127.0.0.1:8000` | Base URL for links and notifications |
| `IMPORT_PROFIT_MARGIN` | `20` | MAD added to each confirmed supplier price |
| `IMPORT_DEFAULT_STOCK` | `10` | Stock given to published drafts |
| `IMPORT_MAX_MEDIA_MB` | `20` | Size limit per file |
| `IMPORT_PRICE_CONFIDENCE` | `0.6` | Below this, the price stays unconfirmed |
| `IMPORT_AI_SKIP_TEXT` | `true` | Skip Gemini when the parser understood the caption |

Restart the bot after editing `.env`.

</details>

<details>
<summary><b>How it saves AI tokens</b></summary>

<br>

- Captions the offline parser understands skip Gemini.
- Photos are sent at 768 px and near-identical copies are skipped.
- Identical caption and photos reuse the last result for 24 hours.
- Text-only posts try the cheaper model first.

</details>

<details>
<summary><b>Troubleshooting</b></summary>

<br>

| Problem | Fix |
|---|---|
| `Ignored Telegram update from unauthorized chat/user` | Add your ID to `TELEGRAM_OWNER_USER_IDS` and restart |
| Token rejected | Copy it again from @BotFather. It looks like `digits:letters_and_numbers` |
| Empty or mixed draft | Delete it and forward again, one product at a time |
| Dashboard asks for login | Use a staff account |

</details>

## Deployment

### Render (free blueprint)

The repo includes `render.yaml` (web service + PostgreSQL, both on Render's free plan). From the Render dashboard choose **New → Blueprint** and pick the repository. Set the `sync: false` secrets in the service's **Environment** tab:

- `WHATSAPP_NUMBER` and `SITE_BASE_URL` (your public URL, e.g. `https://maira-bijouterie.onrender.com`)
- `DJANGO_SUPERUSER_EMAIL` and `DJANGO_SUPERUSER_PASSWORD` — `build.sh` runs `ensure_superuser` after `migrate`, so the admin account is created or promoted automatically (leave both empty to skip)
- `EMAIL_HOST`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL` and `ORDER_NOTIFICATION_EMAILS` for email alerts (without `EMAIL_HOST`, email is printed to the logs instead)
- `TELEGRAM_BOT_TOKEN` and `TELEGRAM_OWNER_CHAT_ID` for Telegram order alerts (optional)

Every successful new order triggers both an email and a Telegram message after the database transaction commits; a failing channel is logged and never blocks checkout.

If you switch on `CLOUDINARY_URL` after launch, migrate existing local files once so old image URLs keep working:

```bash
python manage.py upload_media_to_cloudinary --dry-run   # preview
python manage.py upload_media_to_cloudinary             # upload all storefront + importer images
```

### VPS or custom domain

1. In `.env`, set `DEBUG=False` and a strong `SECRET_KEY`.
2. Set `DATABASE_URL` to your PostgreSQL database.
3. Set `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` to your domain.
4. Set the email, `ORDER_NOTIFICATION_EMAILS` and Telegram alert variables you want for new-order notifications.
5. Run `python manage.py collectstatic`.
6. Serve with Gunicorn behind Nginx, Caddy or Cloudflare Tunnel.

`config/settings/prod.py` already enforces HTTPS, HSTS, secure cookies, MIME-sniff protection and a referrer policy. You need a domain with a valid SSL certificate.

### Windows with Cloudflare

Install `cloudflared` once (it can also be installed by `requirements.txt`):

```powershell
winget install Cloudflare.cloudflared
```

Then start the launcher:

```cmd
run_live.bat
```

## Project layout

```text
mariav0.1/
├── apps/
│   ├── accounts/          # Users, login, profile, Google OAuth
│   ├── cart/              # Session cart and coupons
│   ├── core/              # Shared models and template tags
│   ├── dashboard/         # Customer and staff tools
│   ├── home/              # Homepage, discounts, about, contact, sitemap
│   ├── importer/          # Telegram bot, AI extraction, review dashboard
│   ├── orders/            # Checkout, confirmation, WhatsApp links
│   ├── packages/          # Gift bundles
│   ├── payments/          # COD and bank transfer stub
│   ├── products/          # Catalogue, filters, product pages
│   ├── reviews/           # Ratings and reviews
│   └── wishlist/          # Saved products
├── config/settings/       # base.py, dev.py, prod.py
├── static/                # CSS, images, JavaScript
├── templates/             # Global templates and admin overrides
├── README_TO_RUN_BOT.md   # Short bot setup guide
├── run_bot.bat            # Windows: storefront and bot
├── seed_demo_products.py
└── .env.example
```

## Tests

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
python manage.py test apps.importer    # bot, parsing, colour detection, publishing
```

The suite covers accounts, phone validation, cart, coupons, checkout, Quick Order idempotency, order status/stock restoration, order alerts, packages, products, reviews, wishlist, dashboard, homepage and the Telegram importer + Cloudinary migration.

## Roadmap

- [x] WhatsApp quick chat and product enquiry button
- [ ] Online payments (currently Cash on Delivery and bank transfer only)
- [ ] Move production from SQLite to PostgreSQL
