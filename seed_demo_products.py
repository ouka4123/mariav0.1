"""Seed the storefront with example jewellery products using local images.

Idempotent: re-running updates the same demo records instead of duplicating.
"""
import os
import shutil
from pathlib import Path

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
import django
django.setup()

from django.conf import settings
from django.utils.text import slugify

from apps.products.models import Brand, Category, Material, Product

BASE = Path(settings.BASE_DIR)
SRC = BASE / "static" / "img"
MEDIA = Path(settings.MEDIA_ROOT)
PRODUCT_MEDIA = MEDIA / "products"
PRODUCT_MEDIA.mkdir(parents=True, exist_ok=True)

# Copy the source photos once and reuse them across demo products.
COPIES = {
    "bracelet-gold.jpeg": "bracelets_categories.jpeg",
    "earrings-pearl.jpeg": "earrings_categories.jpeg",
    "necklace-gold.jpeg": "necklace_categoriess.jpeg",
    "watch-gold.jpeg": "packages_gift_box.jpeg",
}
for dest_name, src_name in COPIES.items():
    dest = PRODUCT_MEDIA / dest_name
    if not dest.exists():
        shutil.copyfile(SRC / src_name, dest)

brand, _ = Brand.objects.get_or_create(name="Maira Signature")
materials = {}
for name in ["Gold Plated", "Stainless Steel", "Sterling Silver"]:
    materials[name], _ = Material.objects.get_or_create(name=name)

category_specs = [
    ("Bracelets", "bracelet-gold.jpeg"),
    ("Earrings", "earrings-pearl.jpeg"),
    ("Necklaces", "necklace-gold.jpeg"),
    ("Watches", "watch-gold.jpeg"),
]
categories = {}
for name, image in category_specs:
    cat, _ = Category.objects.update_or_create(
        slug=slugify(name),
        defaults={"name": name, "image": f"products/{image}"},
    )
    categories[name] = cat

products = [
    {
        "name": "Gold-Plated Cuban Chain Bracelet",
        "category": "Bracelets",
        "image": "bracelet-gold.jpeg",
        "price": "249.00",
        "discount_price": "199.00",
        "quantity": 24,
        "material": "Gold Plated",
        "flags": dict(gold_plated=True, waterproof=True, featured=True, best_seller=True),
        "short": "Water-resistant curb chain with a warm gold finish.",
        "description": "A polished curb-link bracelet plated in warm gold. Tarnish-resistant, water-friendly and perfect for stacking or wearing solo every day.",
    },
    {
        "name": "Stainless Steel Tennis Bracelet",
        "category": "Bracelets",
        "image": "bracelet-gold.jpeg",
        "price": "299.00",
        "quantity": 18,
        "material": "Stainless Steel",
        "flags": dict(stainless_steel=True, waterproof=True, is_new=True),
        "short": "Clean silver-tone links that stay bright.",
        "description": "A classic tennis bracelet in durable stainless steel. The secure clasp and waterproof finish make it an effortless everyday piece.",
    },
    {
        "name": "Pearl Drop Earrings",
        "category": "Earrings",
        "image": "earrings-pearl.jpeg",
        "price": "189.00",
        "discount_price": "149.00",
        "quantity": 30,
        "material": "Gold Plated",
        "flags": dict(gold_plated=True, is_new=True, featured=True),
        "short": "Soft pearl drops with a delicate gold setting.",
        "description": "Feminine pearl drop earrings framed in gold-plated metal. Lightweight enough for all-day wear and elegant enough for evenings out.",
    },
    {
        "name": "Crystal Hoop Earrings",
        "category": "Earrings",
        "image": "earrings-pearl.jpeg",
        "price": "159.00",
        "discount_price": "129.00",
        "quantity": 22,
        "material": "Gold Plated",
        "flags": dict(gold_plated=True, best_seller=True),
        "short": "Sparkling hoops for an instant lift.",
        "description": "Gold-plated hoops set with light-catching crystals. A versatile pair that moves easily from daytime errands to dinner.",
    },
    {
        "name": "Layered Gold Necklace",
        "category": "Necklaces",
        "image": "necklace-gold.jpeg",
        "price": "329.00",
        "discount_price": "279.00",
        "quantity": 15,
        "material": "Gold Plated",
        "flags": dict(gold_plated=True, waterproof=True, featured=True),
        "short": "Three fine chains, one effortless look.",
        "description": "A pre-layered necklace with three delicate gold-plated chains. Designed to sit beautifully together without tangling.",
    },
    {
        "name": "Sterling Silver Pendant Necklace",
        "category": "Necklaces",
        "image": "necklace-gold.jpeg",
        "price": "399.00",
        "discount_price": "349.00",
        "quantity": 12,
        "material": "Sterling Silver",
        "flags": dict(stainless_steel=True, is_new=True, best_seller=True),
        "short": "A minimal pendant in cool silver tones.",
        "description": "A fine sterling silver chain with a small polished pendant. Understated, durable and made to layer with your favourite pieces.",
    },
    {
        "name": "Champagne Stone Bracelet",
        "category": "Bracelets",
        "image": "bracelet-gold.jpeg",
        "price": "219.00",
        "discount_price": "179.00",
        "quantity": 20,
        "material": "Gold Plated",
        "flags": dict(gold_plated=True, is_new=True),
        "short": "Champagne-tone stones on a slim gold band.",
        "description": "A slim gold-plated bracelet set with champagne-coloured stones. The perfect subtle sparkle for everyday styling.",
    },
    {
        "name": "Minimal Gold Hoops",
        "category": "Earrings",
        "image": "earrings-pearl.jpeg",
        "price": "139.00",
        "quantity": 26,
        "material": "Gold Plated",
        "flags": dict(gold_plated=True, best_seller=True, waterproof=True),
        "short": "Everyday hoops with a polished finish.",
        "description": "Small gold-plated hoops with a smooth, high-shine finish. Water-friendly and comfortable enough to keep on all day.",
    },
    {
        "name": "Gold-Tone Classic Watch",
        "category": "Watches",
        "image": "watch-gold.jpeg",
        "price": "549.00",
        "discount_price": "479.00",
        "quantity": 8,
        "material": "Gold Plated",
        "flags": dict(gold_plated=True, featured=True, is_new=True),
        "short": "A warm gold-tone dial for every day.",
        "description": "A classic round watch with a warm gold-tone case and bracelet strap. An easy, polished finish for daytime and evening looks.",
    },
    {
        "name": "Slim Silver Watch",
        "category": "Watches",
        "image": "watch-gold.jpeg",
        "price": "499.00",
        "quantity": 6,
        "material": "Stainless Steel",
        "flags": dict(stainless_steel=True, best_seller=True, waterproof=True),
        "short": "Clean silver tones with a slim profile.",
        "description": "A slim stainless-steel watch with a minimal dial. Water-resistant and lightweight, it slips easily under a cuff or wears solo.",
    },
]

created = 0
updated = 0
for spec in products:
    flags = spec.pop("flags")
    slug = slugify(spec["name"])
    defaults = {
        "name": spec["name"],
        "category": categories[spec["category"]],
        "description": spec["description"],
        "short_description": spec["short"],
        "price": spec["price"],
        "discount_price": spec.get("discount_price"),
        "quantity": spec["quantity"],
        "main_image": f"products/{spec['image']}",
        "material": materials[spec["material"]],
        "brand": brand,
        "is_active": True,
        **flags,
    }
    obj, was_created = Product.objects.update_or_create(slug=slug, defaults=defaults)
    created += int(was_created)
    updated += int(not was_created)

print(f"SEEDED products: {created} created, {updated} updated")
print("TOTAL products:", Product.objects.count())

# --- Packages ------------------------------------------------------------
from apps.packages.models import Package  # noqa: E402

PACKAGE_MEDIA = MEDIA / "packages"
PACKAGE_MEDIA.mkdir(parents=True, exist_ok=True)
PACKAGE_COPIES = {
    "gift-box.jpeg": "packages_gift_box.jpeg",
    "gift-box-2.jpeg": "packages_gift_box_2.jpeg",
}
for dest_name, src_name in PACKAGE_COPIES.items():
    dest = PACKAGE_MEDIA / dest_name
    if not dest.exists():
        shutil.copyfile(SRC / src_name, dest)

package_specs = [
    {
        "name": "The Everyday Gold Set",
        "image": "gift-box.jpeg",
        "discount_percentage": 15,
        "description": "Our three most-loved gold-plated pieces — a chain bracelet, layered necklace and everyday hoops — bundled for effortless daily styling.",
        "products": [
            "gold-plated-cuban-chain-bracelet",
            "layered-gold-necklace",
            "minimal-gold-hoops",
        ],
    },
    {
        "name": "Pearl & Silver Edit",
        "image": "gift-box-2.jpeg",
        "discount_percentage": 12,
        "description": "Cool silver tones meet soft pearls: a tennis bracelet, pendant necklace and pearl drop earrings for a polished, modern finish.",
        "products": [
            "stainless-steel-tennis-bracelet",
            "sterling-silver-pendant-necklace",
            "pearl-drop-earrings",
        ],
    },
    {
        "name": "Evening Sparkle Box",
        "image": "gift-box.jpeg",
        "discount_percentage": 18,
        "description": "Crystal hoops, champagne stones and a gold chain — a ready-to-gift trio made for dinners, celebrations and everything in between.",
        "products": [
            "crystal-hoop-earrings",
            "champagne-stone-bracelet",
            "gold-plated-cuban-chain-bracelet",
        ],
    },
]

pack_created = 0
pack_updated = 0
for spec in package_specs:
    slug = slugify(spec["name"])
    obj, was_created = Package.objects.update_or_create(
        slug=slug,
        defaults={
            "name": spec["name"],
            "description": spec["description"],
            "discount_percentage": spec["discount_percentage"],
            "image": f"packages/{spec['image']}",
            "is_active": True,
        },
    )
    obj.products.set(Product.objects.filter(slug__in=spec["products"]))
    pack_created += int(was_created)
    pack_updated += int(not was_created)

print(f"SEEDED packages: {pack_created} created, {pack_updated} updated")
print("TOTAL packages:", Package.objects.count())

for p in Product.objects.order_by("category__name", "name"):
    print(f"- {p.category.name}: {p.name} — {p.current_price} MAD")
