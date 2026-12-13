"""Django admin registrations for importer staging data."""
from django.contrib import admin

from .models import (
    DuplicateFlag,
    EnsemblePiece,
    ExternalImageReference,
    ImportedProduct,
    ImporterSettings,
    ImportJob,
    ImportLog,
    MediaAsset,
    SupplierChannel,
    TelegramMessage,
    VariationDraft,
)


@admin.register(ImporterSettings)
class ImporterSettingsAdmin(admin.ModelAdmin):
    list_display = ("profit_margin", "currency", "default_stock", "ai_enabled")


@admin.register(SupplierChannel)
class SupplierChannelAdmin(admin.ModelAdmin):
    list_display = ("title", "username", "telegram_chat_id", "is_private", "last_seen_at")
    search_fields = ("title", "username", "telegram_chat_id")


@admin.register(TelegramMessage)
class TelegramMessageAdmin(admin.ModelAdmin):
    list_display = (
        "message_id",
        "chat_id",
        "origin_chat_title",
        "is_forwarded",
        "intake_status",
        "attempts",
        "created_at",
    )
    list_filter = ("intake_status", "is_forwarded", "source_url_kind")
    search_fields = ("origin_chat_title", "origin_chat_username", "caption", "text")
    readonly_fields = (
        "raw_payload",
        "media",
        "created_at",
        "updated_at",
        "processing_started_at",
        "processed_at",
    )


@admin.register(ImportJob)
class ImportJobAdmin(admin.ModelAdmin):
    list_display = ("id", "message", "stage", "status", "attempts", "scheduled_at")
    list_filter = ("status", "stage")
    readonly_fields = ("created_at", "updated_at", "started_at", "finished_at")


class VariationInline(admin.TabularInline):
    model = VariationDraft
    extra = 0


class PieceInline(admin.TabularInline):
    model = EnsemblePiece
    extra = 0


class DuplicateInline(admin.TabularInline):
    model = DuplicateFlag
    fk_name = "draft"
    extra = 0
    readonly_fields = ("reason", "matched_draft", "matched_product", "score")


@admin.register(ImportedProduct)
class ImportedProductAdmin(admin.ModelAdmin):
    list_display = (
        "display_name",
        "status",
        "grouping_type",
        "supplier_price",
        "selling_price",
        "source_chat_title",
        "created_at",
    )
    list_filter = ("status", "grouping_type", "is_rejected", "category")
    search_fields = ("name", "source_text", "source_chat_title")
    readonly_fields = (
        "ai_raw",
        "ai_confidence",
        "created_at",
        "updated_at",
        "published_at",
    )
    inlines = (VariationInline, PieceInline)


@admin.register(MediaAsset)
class MediaAssetAdmin(admin.ModelAdmin):
    list_display = ("id", "kind", "draft", "width", "height", "size", "sha256", "created_at")
    list_filter = ("kind", "rights_status")
    search_fields = ("sha256", "dhash", "original_filename", "source_url")
    readonly_fields = (
        "sha256",
        "dhash",
        "size",
        "width",
        "height",
        "created_at",
        "updated_at",
    )


@admin.register(ExternalImageReference)
class ExternalImageReferenceAdmin(admin.ModelAdmin):
    list_display = ("id", "draft", "source_site", "result_type", "rights_status", "selected")
    list_filter = ("rights_status", "result_type", "selected")
    search_fields = ("title", "source_url", "image_url")


@admin.register(ImportLog)
class ImportLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "stage", "level", "text", "draft", "message")
    list_filter = ("stage", "level")


@admin.register(DuplicateFlag)
class DuplicateFlagAdmin(admin.ModelAdmin):
    list_display = ("draft", "reason", "matched_draft", "matched_product", "review_status")
    list_filter = ("reason", "review_status")
