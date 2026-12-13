"""Staging models for the Telegram jewellery importer.

Nothing in this app is rendered on the public storefront. Supplier prices,
original Telegram metadata and uncertain AI extraction stay here until a
reviewer explicitly publishes a draft, at which point a normal
``apps.products.Product`` is created from the approved data.
"""
from decimal import Decimal
from pathlib import Path
import uuid

from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel
from apps.products.models import (
    Category,
    Color,
    Finish,
    Material,
    Product,
    Size,
)


class ImportStatus(models.TextChoices):
    """The exact processing states requested by the shop owner."""

    RECEIVED = "received", "Received"
    PROCESSING = "processing", "Processing"
    NEEDS_REVIEW = "needs_review", "Needs review"
    MISSING_PRICE = "missing_supplier_price", "Missing supplier price"
    READY = "ready_to_publish", "Ready to publish"
    PUBLISHED = "published", "Published"
    FAILED = "failed", "Failed"


class IntakeStatus(models.TextChoices):
    RECEIVED = "received", "Received"
    PROCESSING = "processing", "Processing"
    PROCESSED = "processed", "Processed"
    FAILED = "failed", "Failed"


class JobStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    RUNNING = "running", "Running"
    SUCCESS = "success", "Success"
    RETRY = "retry", "Retry scheduled"
    FAILED = "failed", "Failed"
    CANCELLED = "cancelled", "Cancelled"


class GroupingType(models.TextChoices):
    INDIVIDUAL = "individual", "Individual product"
    VARIATION = "variation", "Product variations"
    ENSEMBLE = "ensemble", "Ensemble / set"
    COLLECTION = "collection", "Collection (separate products)"


class MediaKind(models.TextChoices):
    ORIGINAL_PHOTO = "original_photo", "Original supplier photo"
    ORIGINAL_VIDEO = "original_video", "Original supplier video"
    VIDEO_THUMBNAIL = "video_thumbnail", "Video thumbnail"
    CROPPED = "cropped", "Cropped product image"
    ENSEMBLE_PIECE = "ensemble_piece", "Ensemble piece image"
    EXTERNAL_SELECTED = "external_selected", "Selected external image"


class RightsStatus(models.TextChoices):
    UNKNOWN = "unknown", "Unknown / not checked"
    PERMITTED = "permitted", "Usage rights confirmed"
    REJECTED = "rejected", "Not permitted"


class ExternalResultType(models.TextChoices):
    IMAGE = "image", "Direct image"
    PAGE = "page", "Source page"


class DuplicateReason(models.TextChoices):
    TELEGRAM_IDENTITY = "telegram_identity", "Same Telegram message"
    MEDIA_HASH = "media_hash", "Identical media"
    PERCEPTUAL_HASH = "perceptual_hash", "Visually similar media"
    PRODUCT_SIMILARITY = "product_similarity", "Similar product data"


class DuplicateReview(models.TextChoices):
    PENDING = "pending", "Pending review"
    CONFIRMED = "confirmed", "Confirmed duplicate"
    DISMISSED = "dismissed", "Not a duplicate"


def import_media_upload_to(instance, filename):
    """Immutable, collision-free media path.

    TikTok-style supplier channels often reuse filenames, so a UUID is always
    used. Existing files are never overwritten.
    """
    suffix = Path(filename or "").suffix.lower()[:12]
    if instance.draft_id:
        owner = f"draft-{instance.draft_id}"
    elif instance.message_id:
        owner = f"message-{instance.message_id}"
    else:
        owner = "unassigned"
    return f"imports/{owner}/{uuid.uuid4().hex}{suffix}"


class ImporterSettings(TimeStampedModel):
    """Single-row configuration editable from the import dashboard."""

    profit_margin = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("20.00"),
        help_text="Amount added to every confirmed supplier price (MAD).",
    )
    currency = models.CharField(max_length=8, default="MAD")
    default_stock = models.PositiveIntegerField(default=10)
    ai_enabled = models.BooleanField(default=True)
    auto_publish = models.BooleanField(
        default=False,
        help_text=(
            "Publish complete, price-confirmed drafts from the bot without a "
            "manual click. Off by default: review stays mandatory."
        ),
    )
    price_confidence_threshold = models.FloatField(
        default=0.6,
        help_text="Below this confidence the supplier price stays unconfirmed.",
    )
    max_media_mb = models.PositiveIntegerField(default=20)

    class Meta:
        verbose_name = "importer settings"
        verbose_name_plural = "importer settings"

    def __str__(self):
        return "Importer settings"

    def save(self, *args, **kwargs):
        # Enforce a singleton row so dashboard settings are deterministic.
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class SupplierChannel(TimeStampedModel):
    """Original Telegram channel inferred from forward metadata."""

    telegram_chat_id = models.BigIntegerField(unique=True)
    username = models.CharField(max_length=150, blank=True)
    title = models.CharField(max_length=255, blank=True)
    is_private = models.BooleanField(default=False)
    last_seen_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ("title", "telegram_chat_id")

    def __str__(self):
        return self.title or self.username or str(self.telegram_chat_id)

    @property
    def handle(self):
        return f"@{self.username}" if self.username else (self.title or "Unknown channel")


class TelegramMessage(TimeStampedModel):
    """One forwarded Telegram message received by the private bot."""

    update_id = models.BigIntegerField(null=True, blank=True, unique=True)
    chat_id = models.BigIntegerField()
    message_id = models.BigIntegerField()
    media_group_id = models.CharField(max_length=100, blank=True, db_index=True)
    sender_user_id = models.BigIntegerField(null=True, blank=True)
    chat_type = models.CharField(max_length=30, blank=True)

    is_forwarded = models.BooleanField(default=False)
    forward_origin_present = models.BooleanField(default=False)
    forward_origin_type = models.CharField(max_length=30, blank=True)
    origin_chat_id = models.BigIntegerField(null=True, blank=True)
    origin_chat_username = models.CharField(max_length=150, blank=True)
    origin_chat_title = models.CharField(max_length=255, blank=True)
    origin_message_id = models.BigIntegerField(null=True, blank=True)
    origin_message_date = models.DateTimeField(null=True, blank=True)
    origin_sender_name = models.CharField(max_length=255, blank=True)

    text = models.TextField(blank=True)
    caption = models.TextField(blank=True)
    media = models.JSONField(
        default=list,
        blank=True,
        help_text="Descriptors for photos, videos and documents in this message.",
    )
    raw_payload = models.JSONField(default=dict, blank=True)

    source_url = models.CharField(max_length=500, blank=True)
    source_url_kind = models.CharField(
        max_length=20,
        blank=True,
        choices=(
            ("public", "Public t.me link"),
            ("private", "Private t.me/c link"),
            ("unavailable", "Unavailable"),
        ),
        default="unavailable",
    )

    intake_status = models.CharField(
        max_length=20,
        choices=IntakeStatus.choices,
        default=IntakeStatus.RECEIVED,
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    error = models.TextField(blank=True)
    scheduled_at = models.DateTimeField(default=timezone.now)
    processing_started_at = models.DateTimeField(null=True, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-message_id",)
        constraints = [
            models.UniqueConstraint(
                fields=("chat_id", "message_id"),
                name="uniq_telegram_chat_message",
            )
        ]
        indexes = [
            models.Index(fields=("intake_status", "scheduled_at")),
        ]

    def __str__(self):
        return f"Telegram message {self.message_id} in chat {self.chat_id}"

    @property
    def display_text(self):
        return (self.caption or self.text or "").strip()

    @property
    def source_channel(self):
        if self.origin_chat_title:
            return self.origin_chat_title
        if self.origin_chat_username:
            return f"@{self.origin_chat_username}"
        return "Source unavailable"

    @property
    def is_copy_without_origin(self):
        """A message posted/copied without Telegram forward metadata."""
        return not self.forward_origin_present


class ImportJob(TimeStampedModel):
    """Durable queue row so processing survives restarts and can be retried."""

    message = models.ForeignKey(
        TelegramMessage,
        on_delete=models.CASCADE,
        related_name="jobs",
    )
    stage = models.CharField(max_length=40, default="process")
    status = models.CharField(
        max_length=20,
        choices=JobStatus.choices,
        default=JobStatus.PENDING,
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    max_attempts = models.PositiveSmallIntegerField(default=3)
    scheduled_at = models.DateTimeField(default=timezone.now)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    payload = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("scheduled_at", "id")
        indexes = [
            models.Index(fields=("status", "scheduled_at")),
        ]

    def __str__(self):
        return f"{self.stage} job for message {self.message_id} ({self.status})"


class ImportedProduct(TimeStampedModel):
    """A reviewed/draft product produced from one Telegram source message."""

    message = models.ForeignKey(
        TelegramMessage,
        on_delete=models.CASCADE,
        related_name="drafts",
    )
    channel = models.ForeignKey(
        SupplierChannel,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="drafts",
    )

    # Product data ---------------------------------------------------------
    name = models.CharField(max_length=200, blank=True)
    category = models.ForeignKey(
        Category,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="import_drafts",
    )
    material = models.ForeignKey(
        Material,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="import_drafts",
    )
    finish = models.ForeignKey(
        Finish,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="import_drafts",
    )
    color = models.ForeignKey(
        Color,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="import_drafts",
    )
    product_type = models.CharField(
        max_length=30,
        choices=(
            ("necklace", "Necklace"),
            ("bracelet", "Bracelet"),
            ("earrings", "Earrings"),
            ("ring", "Ring"),
            ("watch", "Watch"),
            ("set", "Set / ensemble"),
            ("anklet", "Anklet"),
            ("brooch", "Brooch"),
            ("pendant", "Pendant"),
            ("other", "Other"),
        ),
        blank=True,
    )
    description = models.TextField(blank=True)
    short_description = models.CharField(max_length=255, blank=True)
    included_pieces = models.TextField(blank=True)
    grouping_type = models.CharField(
        max_length=20,
        choices=GroupingType.choices,
        default=GroupingType.INDIVIDUAL,
    )

    # Prices (staff-only; never copied to the public Product) --------------
    supplier_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
    )
    supplier_price_raw = models.CharField(max_length=120, blank=True)
    price_confidence = models.FloatField(null=True, blank=True)
    selling_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
    )
    price_margin = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
    )
    price_is_manual = models.BooleanField(
        default=False,
        help_text="A reviewer overrode the automatic supplier + margin price.",
    )
    needs_price_confirmation = models.BooleanField(default=True)

    # Processing state -----------------------------------------------------
    status = models.CharField(
        max_length=30,
        choices=ImportStatus.choices,
        default=ImportStatus.RECEIVED,
    )
    is_rejected = models.BooleanField(default=False)
    approved_at = models.DateTimeField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    rejected_at = models.DateTimeField(null=True, blank=True)
    failure_reason = models.TextField(blank=True)
    needs_crop = models.BooleanField(default=False)

    # AI output ------------------------------------------------------------
    ai_model = models.CharField(max_length=100, blank=True)
    ai_raw = models.JSONField(default=dict, blank=True)
    ai_confidence = models.JSONField(default=dict, blank=True)
    missing_fields = models.JSONField(default=list, blank=True)

    # Source provenance (snapshot, preserved even if Telegram data changes) -
    source_chat_id = models.BigIntegerField(null=True, blank=True)
    source_chat_username = models.CharField(max_length=150, blank=True)
    source_chat_title = models.CharField(max_length=255, blank=True)
    source_message_id = models.BigIntegerField(null=True, blank=True)
    source_message_date = models.DateTimeField(null=True, blank=True)
    source_text = models.TextField(blank=True)
    source_url = models.CharField(max_length=500, blank=True)
    source_url_kind = models.CharField(max_length=20, blank=True, default="unavailable")

    # Media ----------------------------------------------------------------
    photo_assets = models.ManyToManyField(
        "MediaAsset",
        related_name="drafts",
        blank=True,
    )
    main_media = models.ForeignKey(
        "MediaAsset",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="main_for_drafts",
    )

    published_product = models.ForeignKey(
        Product,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="import_drafts",
    )

    class Meta:
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=("status", "-created_at")),
            models.Index(fields=("is_rejected", "status")),
        ]

    def __str__(self):
        return self.display_name

    @property
    def display_name(self):
        return self.name or f"Untitled import #{self.pk or 'new'}"

    @property
    def main_image_url(self):
        asset = self.main_media
        if asset is None:
            asset = self.photo_assets.filter(
                kind__in=(
                    MediaKind.ORIGINAL_PHOTO,
                    MediaKind.VIDEO_THUMBNAIL,
                    MediaKind.CROPPED,
                    MediaKind.ENSEMBLE_PIECE,
                    MediaKind.EXTERNAL_SELECTED,
                )
            ).order_by("position", "id").first()
        return asset.url if asset else ""

    @property
    def variation_count(self):
        return self.variations.count()

    @property
    def piece_count(self):
        return self.pieces.count()

    @property
    def duplicate_count(self):
        return self.duplicate_flags.filter(
            review_status=DuplicateReview.PENDING
        ).count()

    MISSING_FIELD_LABELS = {
        "name": "Product name",
        "category": "Category",
        "material": "Material",
        "finish": "Finish",
        "color": "Colour",
        "product_type": "Product type",
        "supplier_price": "Supplier price",
        "price_confirmation": "Price confirmation",
        "photos": "Photos",
    }

    @property
    def missing_field_labels(self):
        return [
            self.MISSING_FIELD_LABELS.get(field, str(field).replace("_", " ").title())
            for field in (self.missing_fields or [])
        ]

    @property
    def can_publish(self):
        return bool(
            not self.is_rejected
            and self.name
            and self.category_id
            and self.selling_price is not None
            and not self.needs_price_confirmation
        )


class MediaAsset(TimeStampedModel):
    """Immutable supplier media or a derived crop/selected external image.

    Original Telegram media is stored exactly once on the message. Drafts share
    those records through ``ImportedProduct.photo_assets`` so a collection with
    several products never duplicates or overwrites the original files.
    """

    draft = models.ForeignKey(
        ImportedProduct,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="owned_media",
    )
    message = models.ForeignKey(
        TelegramMessage,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="media_assets",
    )
    kind = models.CharField(max_length=30, choices=MediaKind.choices)
    file = models.FileField(
        upload_to=import_media_upload_to,
        max_length=255,
    )
    original_filename = models.CharField(max_length=255, blank=True)
    content_type = models.CharField(max_length=100, blank=True)
    size = models.PositiveBigIntegerField(default=0)
    sha256 = models.CharField(max_length=64, blank=True, db_index=True)
    dhash = models.CharField(max_length=16, blank=True, db_index=True)
    width = models.PositiveIntegerField(null=True, blank=True)
    height = models.PositiveIntegerField(null=True, blank=True)
    position = models.PositiveIntegerField(default=0)
    telegram_file_unique_id = models.CharField(max_length=120, blank=True)

    parent = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="derivatives",
    )
    crop_box = models.JSONField(default=dict, blank=True)

    source_url = models.CharField(max_length=1000, blank=True)
    source_site = models.CharField(max_length=255, blank=True)
    rights_status = models.CharField(
        max_length=20,
        choices=RightsStatus.choices,
        default=RightsStatus.UNKNOWN,
    )
    # Cache of a publicly reachable copy used only for Google Lens.
    public_url = models.CharField(max_length=1000, blank=True)
    public_url_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("position", "id")
        indexes = [
            models.Index(fields=("kind", "created_at")),
        ]

    def __str__(self):
        return f"{self.get_kind_display()} #{self.pk}"

    @property
    def url(self):
        try:
            return self.file.url if self.file else ""
        except (ValueError, OSError):
            return ""

    @property
    def is_video(self):
        if self.kind == MediaKind.ORIGINAL_VIDEO:
            return True
        return (self.content_type or "").startswith("video/")

    @property
    def is_image(self):
        return not self.is_video and self.kind != MediaKind.ORIGINAL_VIDEO


class EnsemblePiece(TimeStampedModel):
    """One physical piece included in a single ensemble listing."""

    draft = models.ForeignKey(
        ImportedProduct,
        on_delete=models.CASCADE,
        related_name="pieces",
    )
    name = models.CharField(max_length=200)
    quantity = models.PositiveIntegerField(default=1)
    notes = models.CharField(max_length=255, blank=True)
    image = models.ForeignKey(
        MediaAsset,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="piece_images",
    )
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ("position", "id")

    def __str__(self):
        return f"{self.quantity} × {self.name}"


class VariationDraft(TimeStampedModel):
    """A colour/design variation with its own supplier price."""

    draft = models.ForeignKey(
        ImportedProduct,
        on_delete=models.CASCADE,
        related_name="variations",
    )
    label = models.CharField(max_length=150)
    color = models.ForeignKey(
        Color,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="import_variations",
    )
    size = models.ForeignKey(
        Size,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="import_variations",
    )
    supplier_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
    )
    supplier_price_raw = models.CharField(max_length=120, blank=True)
    price_confidence = models.FloatField(null=True, blank=True)
    selling_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
    )
    needs_price_confirmation = models.BooleanField(default=True)
    price_is_manual = models.BooleanField(default=False)
    stock = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    # True while the row was produced by the offline colour detector. Saving
    # the variations form marks rows as manual so detection never overwrites
    # a reviewer's edits.
    auto_detected = models.BooleanField(default=False)
    image = models.ForeignKey(
        MediaAsset,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="variation_images",
    )
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ("position", "id")

    def __str__(self):
        return self.label or f"Variation #{self.pk}"


class ExternalImageReference(TimeStampedModel):
    """A visually discovered image/page. Never auto-published."""

    draft = models.ForeignKey(
        ImportedProduct,
        on_delete=models.CASCADE,
        related_name="external_images",
    )
    title = models.CharField(max_length=255, blank=True)
    image_url = models.CharField(max_length=1000, blank=True)
    source_url = models.CharField(max_length=1000, blank=True)
    thumbnail_url = models.CharField(max_length=1000, blank=True)
    source_site = models.CharField(max_length=255, blank=True)
    result_type = models.CharField(
        max_length=20,
        choices=ExternalResultType.choices,
        default=ExternalResultType.IMAGE,
    )
    score = models.FloatField(null=True, blank=True)
    rights_status = models.CharField(
        max_length=20,
        choices=RightsStatus.choices,
        default=RightsStatus.UNKNOWN,
    )
    selected = models.BooleanField(default=False)
    imported_asset = models.ForeignKey(
        MediaAsset,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="external_reference",
    )

    class Meta:
        ordering = ("-score", "-created_at")

    def __str__(self):
        return self.title or self.image_url or self.source_url


class DuplicateFlag(TimeStampedModel):
    """Potential duplicate for manual review. Nothing is auto-deleted."""

    draft = models.ForeignKey(
        ImportedProduct,
        on_delete=models.CASCADE,
        related_name="duplicate_flags",
    )
    matched_draft = models.ForeignKey(
        ImportedProduct,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="matched_duplicate_flags",
    )
    matched_product = models.ForeignKey(
        Product,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="import_duplicate_flags",
    )
    reason = models.CharField(max_length=30, choices=DuplicateReason.choices)
    score = models.FloatField(null=True, blank=True)
    details = models.JSONField(default=dict, blank=True)
    review_status = models.CharField(
        max_length=20,
        choices=DuplicateReview.choices,
        default=DuplicateReview.PENDING,
    )

    class Meta:
        ordering = ("-created_at",)

    def __str__(self):
        return f"{self.get_reason_display()} for {self.draft_id}"


class ImportLog(TimeStampedModel):
    """Structured processing log used by the detail view and retries."""

    message = models.ForeignKey(
        TelegramMessage,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="logs",
    )
    draft = models.ForeignKey(
        ImportedProduct,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="logs",
    )
    stage = models.CharField(max_length=40)
    level = models.CharField(
        max_length=10,
        choices=(
            ("debug", "Debug"),
            ("info", "Info"),
            ("warning", "Warning"),
            ("error", "Error"),
        ),
        default="info",
    )
    text = models.TextField()
    detail = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=("stage", "level")),
        ]

    def __str__(self):
        return f"[{self.level}] {self.stage}: {self.text[:60]}"
