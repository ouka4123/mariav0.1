"""Verify the Gemini key and model without importing a real post."""
from django.conf import settings
from django.core.management.base import BaseCommand

import requests

from apps.importer.services.ai_extractor import (
    AIExtractionError,
    extract,
    is_configured,
)


class Command(BaseCommand):
    help = "Check GEMINI_API_KEY, list usable models and send one tiny prompt."

    def add_arguments(self, parser):
        parser.add_argument(
            "--list",
            action="store_true",
            dest="list_models",
            help="List every model that supports generateContent.",
        )

    def handle(self, *args, **options):
        if not is_configured():
            self.stderr.write("GEMINI_API_KEY is empty in .env.")
            return

        base = getattr(
            settings,
            "GEMINI_API_BASE",
            "https://generativelanguage.googleapis.com/v1beta",
        ).rstrip("/")
        self.stdout.write(f"Configured model: {settings.GEMINI_MODEL}")

        try:
            response = requests.get(
                f"{base}/models",
                params={"key": settings.GEMINI_API_KEY},
                timeout=30,
            )
        except requests.RequestException as exc:
            self.stderr.write(f"Could not reach the Gemini API: {exc}")
            return
        if response.status_code != 200:
            self.stderr.write(
                f"Model list failed HTTP {response.status_code}: "
                f"{response.text[:300]}"
            )
            return

        models = response.json().get("models", [])
        usable = [
            model.get("name", "").replace("models/", "")
            for model in models
            if "generateContent" in model.get("supportedGenerationMethods", [])
        ]
        if options["list_models"]:
            for name in usable:
                self.stdout.write(f"  - {name}")
        self.stdout.write(f"{len(usable)} models support generateContent.")

        if settings.GEMINI_MODEL not in usable:
            self.stdout.write(
                self.style.WARNING(
                    f"{settings.GEMINI_MODEL} is not in the list; "
                    "the extractor will fall back automatically."
                )
            )

        try:
            result = extract("Test only. Reply with one product named Test.", [])
        except AIExtractionError as exc:
            self.stderr.write(self.style.ERROR(f"Gemini test failed: {exc}"))
            return
        product = (result.get("products") or [{}])[0]
        self.stdout.write(
            self.style.SUCCESS(
                "Gemini OK — "
                f"grouping={result.get('grouping_type')} "
                f"name={product.get('name')!r}"
            )
        )
