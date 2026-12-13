"""Normalised Arabic/French/English vocabulary for supplier captions.

Suppliers write Moroccan Darija with French brand words and English quality
terms, often without spaces or with typos (``acier inoxydablle``). Every alias
here is matched against normalised text: Arabic letters are unified
(أ/إ/آ → ا, ى → ي, ة → ه), diacritics and tatweel are removed, and Arabic-Indic
digits become ASCII digits. Latin aliases match whole words so ``or`` does not
match inside ``porte``, while a few stems (``inox``) tolerate typos on purpose.
"""
import re

_ARABIC_DIGITS = str.maketrans(
    "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹",
    "01234567890123456789",
)
_TASHKEEL = re.compile(
    "[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640]"
)
_LETTERS = str.maketrans(
    {
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ٱ": "ا",
        "ى": "ي",
        "ئ": "ي",
        "ؤ": "و",
        "ة": "ه",
    }
)
_ARABIC_RANGE = re.compile(r"[\u0600-\u06FF]")


def normalize_arabic(value):
    text = str(value or "")
    text = text.translate(_ARABIC_DIGITS)
    text = _TASHKEEL.sub("", text)
    return text.translate(_LETTERS)


def normalize(value):
    """Lower-case, Arabic-normalised text with collapsed whitespace."""
    text = normalize_arabic(value).lower()
    return re.sub(r"\s+", " ", text).strip()


def has_arabic(value):
    return bool(_ARABIC_RANGE.search(value or ""))


# Canonical English name -> accepted spellings (already lower-case).
PIECES = (
    (
        "Bracelet",
        (
            "bracelet",
            "bracelets",
            "bangle",
            "bangles",
            "gourmette",
            "cuff",
            "براسلي",
            "كورميط",
            "كرميط",
            "سوار",
            "اسوار",
            "اسوره",
            "سواره",
        ),
    ),
    (
        "Earrings",
        (
            "earring",
            "earrings",
            "boucle d'oreille",
            "boucles d'oreilles",
            "boucles",
            "hoop",
            "hoops",
            "stud",
            "studs",
            "حلق",
            "حلقه",
            "حلقات",
            "حلاقة",
            "حلاقي",
            "اقراط",
            "قرط",
        ),
    ),
    (
        "Ring",
        (
            "ring",
            "rings",
            "bague",
            "bagues",
            "خاتم",
            "خواتم",
            "خاتمه",
        ),
    ),
    (
        "Necklace",
        (
            "necklace",
            "necklaces",
            "collier",
            "colliers",
            "choker",
            "سلسلة",
            "سلسله",
            "سنسلة",
            "سنسله",
            "عقد",
            "قلادة",
            "قلاده",
        ),
    ),
    (
        "Anklet",
        (
            "anklet",
            "anklets",
            "bracelet de cheville",
            "خلخال",
            "خلاخل",
        ),
    ),
    (
        "Watch",
        ("watch", "watches", "montre", "ساعة", "ساعه"),
    ),
    (
        "Brooch",
        ("brooch", "broche", "دبوس", "بروش"),
    ),
    (
        "Pendant",
        ("pendant", "pendentif", "تعليقة", "تعليقه", "دلاية", "دلایه"),
    ),
)

SET_WORDS = (
    "ensemble",
    "set",
    "parure",
    "coffret",
    "اصومبل",
    "انسمبل",
    "انسمبول",
    "طقم",
    "باك",
    "pack",
)

MATERIALS = (
    (
        "Stainless Steel",
        (
            "stainless steel",
            "stainless-steel",
            "stanless steel",
            "stanless",
            "acier inoxydable",
            "acier inoxydablle",
            "acier inox",
            "inox",
            "steel",
            "ستانلس",
            "ستاينلس",
            "ستيل",
            "فولاذ",
        ),
    ),
    (
        "Silver",
        (
            "925 silver",
            "sterling silver",
            "silver 925",
            "argent 925",
            "argent",
            "925",
            "فضة",
            "فضه",
        ),
    ),
    ("Alloy", ("zinc alloy", "metal alloy", "alloy", "zamak", "alliage", "زنك", "زاماك")),
    ("Brass", ("brass", "laiton", "نحاس")),
    ("Copper", ("copper", "cuivre")),
    ("Titanium", ("titanium", "titane", "تيتانيوم")),
)

# Tolerance for the very common ``inoxydablle`` / ``stainles`` typos.
MATERIAL_PATTERNS = (
    ("Stainless Steel", re.compile(r"acier\s+inox\w*")),
    ("Stainless Steel", re.compile(r"inox\w*")),
    ("Stainless Steel", re.compile(r"stainl\w*")),
    ("Silver", re.compile(r"argen\w*")),
)

FINISHES = (
    (
        "Rose gold plated",
        ("rose gold plated", "plaqué or rose", "plaque or rose", "مطلي ذهبي وردي"),
    ),
    (
        "Silver plated",
        ("silver plated", "silver-plated", "plaqué argent", "argenture", "مطلي بالفضة"),
    ),
    (
        "Gold plated",
        (
            "gold plated",
            "gold-plated",
            "gold plating",
            "plaqué or",
            "plaque or",
            "doré",
            "dore",
            "مطلي بالذهب",
            "مطليه بالذهب",
            "مطلي ذهبي",
            "مغلف بالذهب",
        ),
    ),
    ("XP gold finish", ("xuping", "xp gold", "xp gold finish")),
)

# Colours that are safe to detect anywhere in the caption.
COLOURS = (
    ("Gold", ("gold", "golden", "gold tone", "gold-tone", "ذهبي", "ذهبية", "ذهبي")),
    ("Silver", ("silver", "silver tone", "silver-tone", "فضي", "فضية")),
    ("Rose Gold", ("rose gold", "or rose", "ذهبي وردي", "روز غولد")),
    ("Black", ("black", "noir", "أسود", "اسود", "سوداء")),
    ("White", ("white", "blanc", "أبيض", "ابيض", "بيضاء")),
    ("Red", ("red", "rouge", "أحمر", "احمر", "حمراء")),
    ("Blue", ("blue", "bleu", "أزرق", "ازرق", "زرقاء", "كحلي", "سماوي")),
    ("Green", ("green", "vert", "أخضر", "اخضر", "خضراء")),
    ("Pink", ("pink", "rose", "وردي", "وردية", "زهري")),
    ("Purple", ("purple", "violet", "بنفسجي", "موف")),
    ("Brown", ("brown", "marron", "بني", "بنية")),
    ("Orange", ("orange", "برتقالي", "برتقالية")),
    ("Grey", ("grey", "gray", "gris", "رمادي", "رمادية")),
    ("Yellow", ("yellow", "jaune", "أصفر", "اصفر", "صفراء")),
    (
        "Multicolor",
        ("multicolor", "multi-color", "multicouleur", "متعدد الألوان", "الوان متعدده", "ميكس"),
    ),
)

# Words that are only trusted right after "اللون / لون / color / couleur".
COLOUR_MARKERS = (
    "اللون",
    "لون",
    "باللون",
    "الوان",
    "ألوان",
    "color",
    "colour",
    "couleur",
    "couleurs",
)

MOTIFS = (
    ("Tulip", ("توليب", "تويليب", "tulipe", "tulip")),
    ("Rose", ("وردة", "ورده", "rose", "rosace")),
    ("Butterfly", ("فراشة", "فراشه", "papillon", "butterfly")),
    ("Star", ("نجمة", "نجمه", "étoile", "etoile", "star")),
    ("Heart", ("قلب", "cœur", "coeur", "heart")),
    ("Crescent", ("هلال", "croissant", "crescent")),
    ("Flower", ("زهرة", "زهره", "fleur", "flower")),
    ("Pearl", ("لؤلؤ", "لؤلؤة", "perle", "pearl")),
    ("Eye", ("عين", "eye")),
    ("Diamond", ("الماس", "الماسة", "diamant", "diamond")),
    ("Crystal", ("كريستال", "cristal", "crystal")),
    ("Zircon", ("زركون", "zircon", "zirconia")),
    ("Moon", ("قمر", "lune", "moon")),
    ("Leaf", ("ورقة", "ورقه", "feuille", "leaf")),
)

BRANDS = (
    ("XUPING", ("xuping", "xu ping", "اكسوبينغ", "اكسوبينق")),
    ("XP", ("xp gold", "xp")),
)

_COUNT = re.compile(
    r"(?P<count>\d{1,2})\s*"
    r"(?:قطع|قطعة|قطعه|قطعتين|pcs?|pieces?|pi[eè]ces?|p(?=\s|$|[,.:]))",
    re.IGNORECASE,
)

_ALIAS_CACHE = {}


def aliases_for(table):
    """Normalise the alias table once (Arabic unification is expensive)."""
    cached = _ALIAS_CACHE.get(id(table))
    if cached is not None:
        return cached
    normalised = []
    for canonical, aliases in table:
        normalised.append(
            (canonical, tuple(normalize(alias) for alias in aliases if alias))
        )
    _ALIAS_CACHE[id(table)] = normalised
    return normalised


def contains_alias(text, alias):
    if not alias:
        return False
    if has_arabic(alias):
        return alias in text
    return (
        re.search(
            rf"(?<![\w]){re.escape(alias)}(?![\w])",
            text,
        )
        is not None
    )


def find_alias(text, table):
    """Return the canonical name for the first alias found in ``text``."""
    for canonical, aliases in aliases_for(table):
        if any(contains_alias(text, alias) for alias in aliases):
            return canonical
    return None


def find_all_aliases(text, table):
    found = []
    for canonical, aliases in aliases_for(table):
        if canonical in found:
            continue
        if any(contains_alias(text, alias) for alias in aliases):
            found.append(canonical)
    return found


def piece_count(text):
    match = _COUNT.search(text)
    if not match:
        return 0
    try:
        return max(0, min(99, int(match.group("count"))))
    except (TypeError, ValueError):
        return 0


def colours_after_marker(text):
    """Extract colours written after ``اللون`` / ``color`` / ``couleur``."""
    pattern = (
        r"(?:"
        + "|".join(re.escape(marker) for marker in COLOUR_MARKERS)
        + r")\s*[:：\-–]?\s*([^\n,،.;|!?]+)"
    )
    colours = []
    for match in re.finditer(pattern, text):
        chunk = match.group(1).strip()
        for canonical in find_all_aliases(chunk, COLOURS):
            if canonical not in colours:
                colours.append(canonical)
    return colours
