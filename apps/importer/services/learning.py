"""Learn supplier vocabulary from the seller's own corrections.

A word is only trusted after at least ``MIN_EVIDENCE`` separately corrected
drafts agree on it and no correction disagrees. Corrections are stored in
ImportLog, so no extra table or migration is needed.
"""
import re
from collections import defaultdict

from ..models import ImportLog
from .lexicon import normalize

STAGE = "correction"
FIELDS = ("category", "material", "finish")
MIN_EVIDENCE = 2


def words(text):
    return {w for w in re.findall(r"[^\W\d_]{3,}", normalize(text or ""))}


def snapshot(draft):
    return {field: getattr(draft, f"{field}_id") for field in FIELDS}


def record(draft, before):
    """Remember every field the seller changed compared with ``before``."""
    for field, value in snapshot(draft).items():
        if value and value != before.get(field):
            ImportLog.objects.create(
                message=draft.message, draft=draft, stage=STAGE, level="info",
                text=f"Corrected {field}.",
                detail={"field": field, "value": value,
                        "words": sorted(words(draft.source_text))},
            )


def learned_rules():
    """Return {field: {word: value_id}} for words with consistent evidence."""
    latest = {}
    for log in ImportLog.objects.filter(stage=STAGE).order_by("id"):
        latest[(log.draft_id or f"log{log.pk}", log.detail.get("field"))] = log.detail
    seen = defaultdict(list)
    for detail in latest.values():
        for word in detail.get("words", []):
            seen[(detail.get("field"), word)].append(detail.get("value"))
    rules = {field: {} for field in FIELDS}
    for (field, word), values in seen.items():
        if field in rules and len(values) >= MIN_EVIDENCE and len(set(values)) == 1:
            rules[field][word] = values[0]
    return rules


def apply(draft):
    """Fill a new draft using learned words. Returns the fields changed."""
    from apps.products.models import Category, Finish, Material

    models = {"category": Category, "material": Material, "finish": Finish}
    found = words(draft.source_text)
    changed = []
    for field, rules in learned_rules().items():
        values = {rules[w] for w in found if w in rules}
        if len(values) != 1:
            continue  # nothing learned, or the words disagree
        value = values.pop()
        if value != getattr(draft, f"{field}_id") and models[field].objects.filter(pk=value).exists():
            setattr(draft, f"{field}_id", value)
            changed.append(field)
    return changed
