"""Staff-only Telegram import dashboard and the optional Telegram webhook."""
from datetime import datetime, time
from functools import wraps
import json
import secrets

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.products.models import Category, Finish, Material

from .forms import (
    EnsemblePieceFormSet,
    ImageEditForm,
    ProductEditForm,
    SettingsForm,
    VariationFormSet,
    recalculate_formset,
)
from .models import (
    DuplicateFlag,
    DuplicateReview,
    ImportedProduct,
    ImporterSettings,
    ImportStatus,
    MediaAsset,
    MediaKind,
    SupplierChannel,
)
from .services.ai_extractor import AIExtractionError, is_configured
from .services.crop import CropError, edit_asset
from .services import learning
from .services.ingest import ingest_update
from .services.jobs import retry_message, run_due_jobs
from .services.text_extraction import parse_supplier_text
from .services.lens import (
    absolute_media_url,
    is_public_url,
    lens_search_url,
)
from .services.public_host import PublicHostError, public_url_for
from .services.mapping import (
    compute_missing_fields,
    fill_blank_fields,
    reextract_draft,
    refresh_status,
    sync_detected_variations,
)
from .services.notifications import notify_published
from .services.pricing import recalculate_draft, recalculate_variation
from .services.publishing import (
    PublishError,
    missing_requirements,
    publish_draft,
    publish_requirements,
    reject_draft,
    restore_draft,
)

PAGE_SIZE = 24


def staff_required(view):
    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_staff:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return wrapper


def _date_param(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _next_url(request):
    """Return a safe in-app URL supplied by a list action, or an empty string."""
    candidate = (request.POST.get("next") or "").strip()
    if not candidate:
        return ""
    if url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return ""


def _filtered_drafts(request):
    queryset = (
        ImportedProduct.objects.select_related(
            "category",
            "material",
            "finish",
            "color",
            "channel",
            "main_media",
            "published_product",
        )
        .prefetch_related(
            "photo_assets",
            "variations",
            "pieces",
            "duplicate_flags",
        )
    )
    params = request.GET
    query = params.get("q", "").strip()
    if query:
        queryset = queryset.filter(
            Q(name__icontains=query)
            | Q(source_text__icontains=query)
            | Q(source_chat_title__icontains=query)
            | Q(source_chat_username__icontains=query)
            | Q(source_url__icontains=query)
        )

    status = params.get("status", "")
    if status == "rejected":
        queryset = queryset.filter(is_rejected=True)
    elif status in ImportStatus.values:
        queryset = queryset.filter(status=status, is_rejected=False)
    elif params.get("show") != "all":
        # Default workspace: only drafts that still need a decision.
        queryset = queryset.exclude(
            Q(is_rejected=True)
            | Q(approved_at__isnull=False)
            | Q(status=ImportStatus.PUBLISHED)
        )

    category = params.get("category", "")
    if category:
        queryset = queryset.filter(category__slug=category)
    material = params.get("material", "")
    if material:
        queryset = queryset.filter(material__slug=material)
    finish = params.get("finish", "")
    if finish:
        queryset = queryset.filter(finish__slug=finish)
    supplier = params.get("supplier", "")
    if supplier:
        queryset = queryset.filter(channel_id=supplier)
    if params.get("missing_price"):
        queryset = queryset.filter(
            Q(supplier_price__isnull=True)
            | Q(selling_price__isnull=True)
            | Q(needs_price_confirmation=True)
        )
    date_from = _date_param(params.get("date_from", ""))
    if date_from:
        queryset = queryset.filter(created_at__date__gte=date_from)
    date_to = _date_param(params.get("date_to", ""))
    if date_to:
        queryset = queryset.filter(created_at__date__lte=date_to)
    return queryset, params


@staff_required
def product_list(request):
    queryset, params = _filtered_drafts(request)
    paginator = Paginator(queryset, PAGE_SIZE)
    page = paginator.get_page(params.get("page"))
    status_counts = {
        row["status"]: row["count"]
        for row in ImportedProduct.objects.values("status").annotate(
            count=Count("id")
        )
    }
    status_chips = [
        {
            "value": value,
            "label": label,
            "count": status_counts.get(value, 0),
            "active": params.get("status") == value,
        }
        for value, label in ImportStatus.choices
    ]
    status_chips.append(
        {
            "value": "rejected",
            "label": "Rejected",
            "count": ImportedProduct.objects.filter(is_rejected=True).count(),
            "active": params.get("status") == "rejected",
        }
    )
    context = {
        "page_obj": page,
        "drafts": page.object_list,
        "total": paginator.count,
        "statuses": ImportStatus.choices,
        "status_counts": status_counts,
        "status_chips": status_chips,
        "categories": Category.objects.all(),
        "materials": Material.objects.all(),
        "finishes": Finish.objects.all(),
        "channels": SupplierChannel.objects.all(),
        "currency": ImporterSettings.load().currency,
        "filters": {
            "q": params.get("q", ""),
            "status": params.get("status", ""),
            "category": params.get("category", ""),
            "material": params.get("material", ""),
            "finish": params.get("finish", ""),
            "supplier": params.get("supplier", ""),
            "missing_price": params.get("missing_price", ""),
            "date_from": params.get("date_from", ""),
            "date_to": params.get("date_to", ""),
        },
        "qs": _querystring_without_page(params),
    }
    return render(request, "importer/list.html", context)


def _querystring_without_page(params):
    query = params.copy()
    query.pop("page", None)
    return query.urlencode()


def _public_base_url(request):
    """Base URL Google can fetch, falling back to the local request host."""
    request_base = request.build_absolute_uri("/")
    if is_public_url(request_base):
        return request_base
    configured = str(getattr(settings, "SITE_BASE_URL", "") or "").strip()
    if configured and is_public_url(configured):
        return configured.rstrip("/") + "/"
    return request_base


def _detail_forms(request, draft, overrides=None):
    overrides = overrides or {}
    photo_kinds = (
        MediaKind.ORIGINAL_PHOTO,
        MediaKind.CROPPED,
        MediaKind.ENSEMBLE_PIECE,
    )
    photos = draft.photo_assets.filter(kind__in=photo_kinds)

    piece_formset = overrides.get(
        "piece_formset", EnsemblePieceFormSet(instance=draft, prefix="pieces")
    )
    for form in piece_formset.forms:
        form.fields["image"].queryset = photos
    piece_formset.empty_form.fields["image"].queryset = photos

    variation_formset = overrides.get(
        "variation_formset",
        VariationFormSet(instance=draft, prefix="variations"),
    )
    for form in variation_formset.forms:
        form.fields["image"].queryset = photos
    variation_formset.empty_form.fields["image"].queryset = photos

    assets = list(draft.photo_assets.all())
    base_url = _public_base_url(request)
    asset_rows = [
        {
            "asset": asset,
            "url": absolute_media_url(asset, base_url),
        }
        for asset in assets
        if asset.is_image
    ]
    message_media = list(draft.message.media_assets.all())
    source_url = draft.source_url or draft.message.source_url
    context = {
        "draft": draft,
        "form": overrides.get("form", ProductEditForm(instance=draft, prefix="product")),
        "variation_formset": variation_formset,
        "piece_formset": piece_formset,
        "edit_form": overrides.get("edit_form", ImageEditForm(draft=draft)),
        "asset_rows": asset_rows,
        "message_media": message_media,
        "duplicates": draft.duplicate_flags.select_related(
            "matched_draft", "matched_product"
        ),
        "logs": draft.logs.all()[:30],
        "source_url": source_url,
        "source_url_kind": draft.source_url_kind or "unavailable",
        "source_channel": draft.source_chat_title
        or (f"@{draft.source_chat_username}" if draft.source_chat_username else ""),
        "source_message_id": draft.source_message_id,
        "source_message_date": draft.source_message_date,
        "message": draft.message,
        "is_copy": draft.message.is_copy_without_origin,
        "lens_public_upload": bool(
            getattr(settings, "IMPORT_LENS_ALLOW_PUBLIC_UPLOAD", True)
        ),
        "cloudinary_enabled": bool(getattr(settings, "CLOUDINARY_URL", "")),
        "ai_configured": is_configured(),
        "ai_model": getattr(settings, "GEMINI_MODEL", ""),
        "variation_colours": [
            variation.label or (variation.color.name if variation.color else "")
            for variation in draft.variations.filter(is_active=True)
        ],
        "status_choices": ImportStatus.choices,
        "published_product": draft.published_product,
        "settings_obj": ImporterSettings.load(),
        "publish_checklist": publish_requirements(draft),
        "publish_missing": missing_requirements(draft),
    }
    return context


@staff_required
def product_detail(request, pk):
    draft = get_object_or_404(
        ImportedProduct.objects.select_related(
            "message", "category", "material", "finish", "color", "channel",
            "published_product", "main_media",
        ),
        pk=pk,
    )
    if request.method == "POST":
        return _handle_action(request, draft)
    return render(request, "importer/detail.html", _detail_forms(request, draft))


@staff_required
def lens_asset(request, pk):
    """Open a real Lens result page for one photo.

    Local URLs cannot be fetched by Google, so the first click uploads a public
    copy (cached on the asset) and then redirects to the Lens results page.
    """
    asset = get_object_or_404(MediaAsset, pk=pk)
    try:
        public_url = public_url_for(asset)
    except PublicHostError as exc:
        messages.error(request, f"Google Lens could not be opened: {exc}")
        draft = asset.draft or asset.drafts.first()
        if draft is not None:
            return redirect("importer:detail", pk=draft.pk)
        return redirect("importer:list")
    return redirect(lens_search_url(public_url))


def _handle_action(request, draft):
    action = request.POST.get("action", "")
    settings_obj = ImporterSettings.load()

    if action == "edit":
        before = learning.snapshot(draft)
        form = ProductEditForm(request.POST, instance=draft, prefix="product")
        if form.is_valid():
            form.save()
            learning.record(draft, before)
            messages.success(request, "Product details saved.")
            return redirect("importer:detail", pk=draft.pk)
        return render(
            request,
            "importer/detail.html",
            _detail_forms(request, draft, {"form": form}),
        )

    if action == "variations":
        formset = VariationFormSet(
            request.POST, instance=draft, prefix="variations"
        )
        if formset.is_valid():
            formset.save()
            # Only a row the reviewer actually changed becomes manual, so
            # untouched auto-detected rows can still be refreshed by
            # "Detect colours" later.
            for form in formset.forms:
                variation = form.instance
                if (
                    variation.pk
                    and not form.cleaned_data.get("DELETE")
                    and form.has_changed()
                    and variation.auto_detected
                ):
                    variation.auto_detected = False
                    variation.save(update_fields=("auto_detected", "updated_at"))
            for form in formset.forms:
                if form.instance.pk and not form.cleaned_data.get("DELETE"):
                    variation = form.instance
                    if variation.supplier_price is not None:
                        variation.price_confidence = 1.0
                    if not variation.price_is_manual:
                        recalculate_variation(
                            variation,
                            margin=settings_obj.profit_margin,
                            threshold=settings_obj.price_confidence_threshold,
                        )
                    variation.save()
            draft.missing_fields = compute_missing_fields(draft)
            refresh_status(draft)
            draft.save()
            messages.success(request, "Variations saved.")
            return redirect("importer:detail", pk=draft.pk)
        return render(
            request,
            "importer/detail.html",
            _detail_forms(request, draft, {"variation_formset": formset}),
        )

    if action == "pieces":
        formset = EnsemblePieceFormSet(
            request.POST, instance=draft, prefix="pieces"
        )
        if formset.is_valid():
            formset.save()
            draft.included_pieces = "\n".join(
                f"{piece.quantity} × {piece.name}"
                if piece.quantity != 1
                else piece.name
                for piece in draft.pieces.all()
            )
            draft.save(update_fields=("included_pieces", "updated_at"))
            messages.success(request, "Included pieces saved.")
            return redirect("importer:detail", pk=draft.pk)
        return render(
            request,
            "importer/detail.html",
            _detail_forms(request, draft, {"piece_formset": formset}),
        )

    if action == "set_main":
        asset = draft.photo_assets.filter(pk=request.POST.get("asset_id")).first()
        if asset:
            draft.main_media = asset
            draft.save(update_fields=("main_media", "updated_at"))
            messages.success(request, "Primary photo updated.")
        return redirect("importer:detail", pk=draft.pk)

    if action == "detach_asset":
        asset = draft.photo_assets.filter(pk=request.POST.get("asset_id")).first()
        if asset:
            draft.photo_assets.remove(asset)
            if draft.main_media_id == asset.pk:
                replacement = draft.photo_assets.first()
                draft.main_media = replacement
                draft.save(update_fields=("main_media", "updated_at"))
            messages.info(request, "Photo removed from this draft (file preserved).")
        return redirect("importer:detail", pk=draft.pk)

    if action == "edit_image":
        form = ImageEditForm(request.POST, draft=draft)
        if not form.is_valid():
            messages.error(request, "Check the image edit values.")
            return redirect("importer:detail", pk=draft.pk)
        source = draft.photo_assets.filter(
            pk=form.cleaned_data["asset_id"]
        ).first()
        if source is None or not source.is_image:
            messages.error(request, "That image does not belong to this draft.")
            return redirect("importer:detail", pk=draft.pk)
        try:
            edited = edit_asset(
                draft,
                source,
                x=form.cleaned_data["x"],
                y=form.cleaned_data["y"],
                width=form.cleaned_data["width"],
                height=form.cleaned_data["height"],
                rotation=form.cleaned_data["rotation"],
                make_main=form.cleaned_data.get("make_main", False),
                variation=form.cleaned_data.get("variation"),
            )
            messages.success(
                request,
                f"Edited image #{edited.pk} added to the gallery.",
            )
        except CropError as exc:
            messages.error(request, str(exc))
        return redirect("importer:detail", pk=draft.pk)

    if action == "approve":
        if draft.is_rejected:
            messages.error(request, "Rejected drafts cannot be approved.")
        else:
            approve_needs = [
                label
                for label in ("Product name", "Category", "Supplier price confirmed")
                if label in missing_requirements(draft)
            ]
            if approve_needs:
                messages.error(
                    request, "Approve needs: " + ", ".join(approve_needs) + "."
                )
            else:
                draft.approved_at = timezone.now()
                draft.missing_fields = compute_missing_fields(draft)
                refresh_status(draft)
                draft.save()
                remaining = missing_requirements(draft)
                if remaining:
                    messages.warning(
                        request,
                        "Approved, but publishing still needs: "
                        + ", ".join(remaining)
                        + ".",
                    )
                else:
                    messages.success(
                        request, "Draft approved and ready to publish."
                    )
                next_url = _next_url(request)
                if next_url and not remaining:
                    return redirect(next_url)
        return redirect("importer:detail", pk=draft.pk)

    if action == "publish":
        try:
            product = publish_draft(draft, user=request.user)
            notify_published(draft, product)
            messages.success(request, f"Published '{product.name}'.")
            return redirect(product.get_absolute_url())
        except PublishError as exc:
            messages.error(request, str(exc))
        except Exception as exc:  # storage/provider failures must stay reviewable
            messages.error(request, f"Publishing failed: {exc}")
        return redirect("importer:detail", pk=draft.pk)

    if action == "reject":
        try:
            reject_draft(draft)
            messages.info(request, "Draft rejected. Nothing was deleted.")
            next_url = _next_url(request)
            if next_url:
                return redirect(next_url)
        except PublishError as exc:
            messages.error(request, str(exc))
        return redirect("importer:detail", pk=draft.pk)

    if action == "delete":
        if draft.published_product_id or draft.status == ImportStatus.PUBLISHED:
            messages.error(
                request,
                "Published drafts cannot be deleted. Remove the live product "
                "from the staff dashboard instead.",
            )
            return redirect("importer:detail", pk=draft.pk)
        draft_pk = draft.pk
        draft.delete()
        messages.success(request, f"Draft #{draft_pk} deleted.")
        return redirect(_next_url(request) or "importer:list")

    if action == "restore":
        restore_draft(draft)
        messages.success(request, "Draft restored for review.")
        return redirect("importer:detail", pk=draft.pk)

    if action == "retry":
        ok, message = retry_message(draft.message)
        (messages.success if ok else messages.error)(request, message)
        return redirect("importer:detail", pk=draft.pk)

    if action == "detect_colours":
        try:
            detected = sync_detected_variations(draft, replace_auto=True)
        except Exception as exc:
            messages.error(request, f"Colour detection failed: {exc}")
        else:
            if detected:
                messages.success(
                    request,
                    f"{len(detected)} colour variation(s) suggested. "
                    "Review the labels and prices before publishing.",
                )
            elif draft.variations.exclude(auto_detected=True).exists():
                messages.info(
                    request,
                    "Variations already exist; manual rows are never overwritten.",
                )
            else:
                messages.info(
                    request,
                    "No distinct colours were detected in these photos.",
                )
        return redirect("importer:detail", pk=draft.pk)

    if action == "parse_text":
        extraction = parse_supplier_text(draft.source_text)
        if not extraction:
            messages.info(request, "No product details were found in the caption text.")
        else:
            changed = fill_blank_fields(draft, extraction)
            draft.missing_fields = compute_missing_fields(draft)
            refresh_status(draft)
            draft.save()
            if changed:
                messages.success(
                    request,
                    "Caption parsed offline; empty fields were filled.",
                )
            else:
                messages.info(
                    request, "The caption had nothing new to add to this draft."
                )
        return redirect("importer:detail", pk=draft.pk)

    if action == "retry_ai":
        try:
            reextract_draft(draft)
            messages.success(request, "AI extraction refreshed.")
        except AIExtractionError as exc:
            messages.error(request, f"AI extraction failed: {exc}")
        except ValueError as exc:
            messages.error(request, str(exc))
        return redirect("importer:detail", pk=draft.pk)

    if action == "recalc_price":
        draft.price_is_manual = False
        recalculate_draft(draft)
        draft.missing_fields = compute_missing_fields(draft)
        refresh_status(draft)
        draft.save()
        messages.success(request, "Selling price recalculated from the margin.")
        return redirect("importer:detail", pk=draft.pk)

    if action == "duplicate_review":
        flag = get_object_or_404(
            DuplicateFlag, pk=request.POST.get("flag_id"), draft=draft
        )
        review = request.POST.get("review_status")
        if review in DuplicateReview.values:
            flag.review_status = review
            flag.save(update_fields=("review_status", "updated_at"))
            messages.success(request, "Duplicate flag updated.")
        return redirect("importer:detail", pk=draft.pk)

    messages.error(request, "Unknown action.")
    return redirect("importer:detail", pk=draft.pk)


@staff_required
def settings_view(request):
    settings_obj = ImporterSettings.load()
    if request.method == "POST":
        form = SettingsForm(request.POST, instance=settings_obj)
        if form.is_valid():
            form.save()
            margin = settings_obj.profit_margin
            threshold = settings_obj.price_confidence_threshold
            for draft in ImportedProduct.objects.exclude(
                status=ImportStatus.PUBLISHED
            ).exclude(is_rejected=True):
                if not draft.price_is_manual:
                    recalculate_draft(draft, margin=margin, threshold=threshold)
                for variation in draft.variations.all():
                    if not variation.price_is_manual:
                        recalculate_variation(
                            variation, margin=margin, threshold=threshold
                        )
                        variation.save()
                draft.missing_fields = compute_missing_fields(draft)
                refresh_status(draft)
                draft.save()
            messages.success(request, "Importer settings saved.")
            return redirect("importer:settings")
    else:
        form = SettingsForm(instance=settings_obj)
    return render(request, "importer/settings.html", {"form": form})


@staff_required
@require_POST
def recalculate_all(request):
    settings_obj = ImporterSettings.load()
    count = 0
    for draft in ImportedProduct.objects.exclude(
        status=ImportStatus.PUBLISHED
    ).exclude(is_rejected=True):
        draft.price_is_manual = False
        recalculate_draft(
            draft,
            margin=settings_obj.profit_margin,
            threshold=settings_obj.price_confidence_threshold,
        )
        draft.missing_fields = compute_missing_fields(draft)
        refresh_status(draft)
        draft.save()
        count += 1
    messages.success(request, f"Recalculated {count} draft(s).")
    return redirect("importer:settings")


@csrf_exempt
@require_POST
def telegram_webhook(request, secret):
    expected = settings.TELEGRAM_WEBHOOK_SECRET
    header = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if (
        not expected
        or not secrets.compare_digest(str(secret), str(expected))
        or not secrets.compare_digest(str(header), str(expected))
    ):
        return HttpResponseForbidden("Invalid webhook secret.")
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return HttpResponseBadRequest("Invalid JSON.")
    message, created = ingest_update(payload)
    if created and getattr(settings, "IMPORT_WEBHOOK_SYNC", True):
        run_due_jobs(limit=3)
    return JsonResponse({"ok": True, "queued": bool(created)})
