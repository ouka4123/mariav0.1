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
- **Telegram supplier importer** — forward supplier posts to **@maria_importbot**, get AI-assisted product drafts in `/dashboard/imports/`, review them and publish in one click.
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
| Telegram bot | Telegram Bot API — long polling (default) or webhook |
| AI extraction | Google Gemini Flash (optional; offline Arabic/French parser first) |
| Media storage | Cloudinary (optional; local filesystem in development) |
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

## Telegram supplier bot

Forward a supplier's Telegram post and get a reviewable product draft on the storefront. The bot reads photos and Arabic/French captions, enriches them into a product (price, variations, colour, material, finish, pieces) and waits for your approval — nothing is published automatically.
<img width="1918" height="920" alt="Screenshot 2026-12-13 051022" src="https://github.com/user-attachments/assets/2542d893-b272-4913-a02b-420471738dee" />


**Bot:** [@maria_importbot](https://t.me/maria_importbot) · **Dashboard:** `/dashboard/imports/` (staff only)

### What it is

- **Supplier → catalogue pipeline.** You forward photos and/or a caption to the bot; it becomes a draft in the review dashboard, not a live product.
- **Offline first.** A built-in Arabic/French parser handles most captions at zero cost. Google Gemini is only called when the parser is unsure or the post needs photo reading.
- **Everything editable.** Photos, cover image, title, category, material, finish, colour, variations, ensemble pieces and price can be fixed in the dashboard before publishing.
- **Safe by default.** Only Telegram IDs listed in `TELEGRAM_OWNER_USER_IDS` are accepted, supplier prices stay internal, and Auto-publish is off unless you enable it.
- **Optional infrastructure.** Works with local disk storage; Cloudinary and Gemini are opt-in upgrades.

### How it works

```mermaid
flowchart LR
    A["Supplier post in Telegram"] --> B["telegram_poll"]
    B --> C["Message + media stored"]
    C --> D{"Offline parser confident?"}
    D -- yes --> E["Product draft"]
    D -- no --> F["Gemini extraction"]
    F --> E
    E --> G["Review dashboard"]
    G --> H["Published product"]
```

1. **Forward the post** — photos first then the caption, or the caption first then photos. Albums are grouped as one post; a follow-up message is merged into the newest draft from the same chat.
2. **The poller picks it up** — `telegram_poll` long-polls Telegram, stores the message/media and queues an import job.
3. **Extraction** — the offline parser reads price, pieces, material, colour and set/ensemble hints; Gemini fills the gaps when needed. Duplicate photos are hashed and skipped.
4. **Draft with a checklist** — the dashboard shows every missing field at once and blocks publishing until they are fixed.
5. **Approve & publish** — one click creates the real `Product` with images and variants. Auto-publish can skip the click for clean, price-confirmed drafts.

### Requirements

- A bot token from [@BotFather](https://t.me/BotFather) (`/mybots` → your bot → API Token).
- Your numeric Telegram id from [@userinfobot](https://t.me/userinfobot) so the bot only accepts your posts.
- A staff account to open the dashboard:

```bash
python manage.py createsuperuser
```

- Optional: a Gemini API key from [aistudio.google.com](https://aistudio.google.com/apikey), and a `CLOUDINARY_URL` if you want media stored off the local disk.

### Run it

**Windows — one click:**

```cmd
run_bot.bat
```

It checks the configuration, applies migrations, verifies the token with Telegram, starts the site on `http://127.0.0.1:8000`, launches the poller in the same window (showing `queue N · to review N` every ~15 seconds) and opens `/dashboard/imports/`. Stop it with `Ctrl+C`. See `README_TO_RUN_BOT.md` for the short setup guide.

**Manual:**

```bash
python manage.py migrate
python manage.py telegram_poll --check   # verify the token
python manage.py telegram_poll           # start long-polling
python manage.py import_worker           # optional: process queued jobs
python manage.py gemini_check            # optional: verify the AI key
python manage.py upload_media_to_cloudinary  # optional backfill
```

Webhook mode (production, behind a public HTTPS domain):

```bash
python manage.py telegram_set_webhook https://yourdomain.com
```

The webhook route is `/telegram/webhook/<TELEGRAM_WEBHOOK_SECRET>/`.

### Configuration (`.env`)

| Variable | Default | Purpose |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | — | Token from @BotFather. Empty means the bot is disabled |
| `TELEGRAM_OWNER_USER_IDS` | — | Comma-separated Telegram user ids allowed to feed the bot |
| `TELEGRAM_OWNER_CHAT_ID` | — | Optional private chat id for owner notifications |
| `TELEGRAM_MODE` | `polling` | `polling` or `webhook` |
| `TELEGRAM_WEBHOOK_SECRET` | — | Required in webhook mode; also part of the URL |
| `GEMINI_API_KEY` | — | Optional; enables AI extraction |
| `GEMINI_MODEL` | `gemini-3.5-flash` | Model used to read photos and captions |
| `GEMINI_TEXT_MODEL` | `gemini-3.5-flash-lite` | Cheaper model tried first for text-only posts |
| `CLOUDINARY_URL` | — | Optional; keeps imported media on Cloudinary |
| `SITE_BASE_URL` | `http://127.0.0.1:8000` | Public base URL used in links and notifications |
| `IMPORT_PROFIT_MARGIN` | `20` | MAD added to every confirmed supplier price |
| `IMPORT_DEFAULT_STOCK` | `10` | Stock assigned when a draft is published |
| `IMPORT_MAX_MEDIA_MB` | `20` | Per-file media size limit |
| `IMPORT_PRICE_CONFIDENCE` | `0.6` | Below this confidence the supplier price stays unconfirmed |
| `IMPORT_AI_SKIP_TEXT` | `true` | Skip Gemini when the offline parser already understood the caption |

Values are read once at startup — restart the poller after editing `.env`.

### Reviewing drafts

Open `http://127.0.0.1:8000/dashboard/imports/`:

- Status chips and filters: to review, received, processing, needs review, missing price, ready, published, failed, rejected.
- **Before publishing** lists every missing field; Publish stays blocked until they are fixed.
- Per draft: photo editor and cover selection, **Re-run AI extraction**, **Parse caption text**, variation swatches, ensemble pieces, delete.
- **Approve & publish** publishes in one click; a separate Approve click is optional. **Auto-publish** lives in the importer settings.

### Token-saving defaults

- Text-only captions that the offline parser understood skip Gemini entirely.
- Photos are sent to the model at 768 px and near-identical copies are skipped.
- Identical caption + photos reuse the previous extraction for 24 hours.
- Text-only posts try the cheaper `gemini-3.5-flash-lite` model first.

### Troubleshooting

- `Ignored Telegram update from unauthorized chat/user …` — add your id to `TELEGRAM_OWNER_USER_IDS` and restart.
- Token rejected — copy the API Token again from @BotFather; it must look like `digits:letters_and_numbers`.
- Post created an empty or mixed draft — delete it and re-forward in the documented order (photos then caption, one product at a time).
- Dashboard asks for a login — the importer is staff-only; use `createsuperuser` or mark the account as staff.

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
│   ├── importer/       # Telegram bot, AI extraction, review dashboard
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
│   ├── css/importer.css # Telegram import dashboard styles
│   ├── img/            # Brand, category, package and discount imagery
│   └── js/             # Cart, filters, carousels, WhatsApp button
├── templates/          # Global templates including admin overrides
├── README_TO_RUN_BOT.md # Short Telegram bot setup guide
├── run_bot.bat         # Windows launcher: storefront + Telegram poller
├── seed_demo_products.py
└── .env.example        # Environment variable reference
```

---

## Checks and tests

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
python manage.py test apps.importer   # bot pipeline, parsing, colour detection, publishing
```

The suite covers accounts, cart, coupons, checkout, orders, packages, products, reviews, wishlist, dashboard and homepage sections (including the discounts carousel), plus **99 tests for the Telegram importer**.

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
