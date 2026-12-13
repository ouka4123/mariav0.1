"""Dashboard forms for editing drafts, variations, pieces and settings."""
from decimal import Decimal

from django import forms
from django.forms import inlineformset_factory

from apps.products.models import Category, Color, Finish, Material, Size

from .models import (
    EnsemblePiece,
    ImportedProduct,
    ImporterSettings,
    MediaAsset,
    MediaKind,
    VariationDraft,
)
from .services.mapping import compute_missing_fields, refresh_status
from .services.pricing import recalculate_draft, recalculate_variation

INPUT = {"class": "form-control qm-input"}
SELECT = {"class": "form-select qm-input"}


class ProductEditForm(forms.ModelForm):
    class Meta:
        model = ImportedProduct
        fields = (
            "name",
            "category",
            "material",
            "finish",
            "color",
            "product_type",
            "description",
            "short_description",
            "included_pieces",
            "supplier_price",
            "selling_price",
            "price_is_manual",
        )
        widgets = {
            "name": forms.TextInput(attrs={**INPUT, "placeholder": "Product name"}),
            "category": forms.Select(attrs=SELECT),
            "material": forms.Select(attrs=SELECT),
            "finish": forms.Select(attrs=SELECT),
            "color": forms.Select(attrs=SELECT),
            "product_type": forms.Select(attrs=SELECT),
            "description": forms.Textarea(attrs={**INPUT, "rows": 4}),
            "short_description": forms.TextInput(attrs=INPUT),
            "included_pieces": forms.Textarea(attrs={**INPUT, "rows": 3}),
            "supplier_price": forms.NumberInput(
                attrs={**INPUT, "step": "0.01", "min": "0", "inputmode": "decimal"}
            ),
            "selling_price": forms.NumberInput(
                attrs={**INPUT, "step": "0.01", "min": "0", "inputmode": "decimal"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._original_supplier_price = self.instance.supplier_price
        self.fields["category"].queryset = Category.objects.all()
        self.fields["material"].queryset = Material.objects.all()
        self.fields["finish"].queryset = Finish.objects.all()
        self.fields["color"].queryset = Color.objects.all()
        for field in (
            "category",
            "material",
            "finish",
            "color",
            "product_type",
        ):
            self.fields[field].required = False
        self.fields["category"].empty_label = "— choose category —"
        self.fields["material"].empty_label = "— material —"
        self.fields["finish"].empty_label = "— finish —"
        self.fields["color"].empty_label = "— colour —"
        if (
            self.instance
            and self.instance.pk
            and self.instance.variations.filter(is_active=True).count() >= 2
        ):
            # A multi-colour product takes its colours from the variation rows;
            # a single top-level colour would contradict them.
            self.fields.pop("color", None)

    def clean(self):
        cleaned = super().clean()
        supplier = cleaned.get("supplier_price")
        selling = cleaned.get("selling_price")
        manual = cleaned.get("price_is_manual")
        if supplier is None and selling is not None:
            self.add_error(
                "selling_price",
                "Leave the selling price empty until a supplier price is confirmed.",
            )
        if supplier is not None and manual and selling is None:
            self.add_error(
                "selling_price",
                "Enter the manual selling price or untick the override.",
            )
        return cleaned

    def save(self, commit=True):
        draft = super().save(commit=False)
        if (
            draft.supplier_price is not None
            and draft.supplier_price != self._original_supplier_price
        ):
            # A price typed by a reviewer is authoritative.
            draft.price_confidence = 1.0
        if not draft.price_is_manual:
            recalculate_draft(draft)
        else:
            draft.price_margin = ImporterSettings.load().profit_margin
            draft.needs_price_confirmation = (
                draft.supplier_price is None
                or (draft.price_confidence or 0)
                < ImporterSettings.load().price_confidence_threshold
            )
        if draft.status != "published":
            draft.approved_at = None
        if commit:
            draft.save()
            draft.missing_fields = compute_missing_fields(draft)
            refresh_status(draft)
            draft.save()
        return draft


class VariationForm(forms.ModelForm):
    class Meta:
        model = VariationDraft
        fields = (
            "label",
            "color",
            "image",
            "size",
            "supplier_price",
            "selling_price",
            "stock",
            "is_active",
            "price_is_manual",
        )
        widgets = {
            "label": forms.TextInput(attrs={**INPUT, "placeholder": "e.g. Gold"}),
            "color": forms.Select(attrs=SELECT),
            "image": forms.Select(attrs=SELECT),
            "size": forms.Select(attrs=SELECT),
            "supplier_price": forms.NumberInput(
                attrs={**INPUT, "step": "0.01", "min": "0"}
            ),
            "selling_price": forms.NumberInput(
                attrs={**INPUT, "step": "0.01", "min": "0"}
            ),
            "stock": forms.NumberInput(attrs={**INPUT, "min": "0"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["color"].queryset = Color.objects.all()
        self.fields["size"].queryset = Size.objects.all()
        self.fields["color"].empty_label = "— colour —"
        self.fields["size"].empty_label = "— size —"
        for field in ("color", "size"):
            self.fields[field].required = False

        draft = self.instance.draft if self.instance.draft_id else None
        photos = MediaAsset.objects.none()
        if draft is not None:
            photos = draft.photo_assets.filter(
                kind__in=(
                    MediaKind.ORIGINAL_PHOTO,
                    MediaKind.CROPPED,
                    MediaKind.ENSEMBLE_PIECE,
                )
            )
        self.fields["image"].queryset = photos
        self.fields["image"].empty_label = "— photo (optional) —"
        self.fields["image"].required = False
        self.fields["image"].widget.attrs.update({"data-variation-photo": "1"})

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("supplier_price") is None and cleaned.get("selling_price"):
            self.add_error(
                "selling_price",
                "A selling price needs a confirmed supplier price.",
            )
        return cleaned


VariationFormSet = inlineformset_factory(
    ImportedProduct,
    VariationDraft,
    form=VariationForm,
    extra=1,
    can_delete=True,
)


class EnsemblePieceForm(forms.ModelForm):
    class Meta:
        model = EnsemblePiece
        fields = ("name", "quantity", "notes", "image")
        widgets = {
            "name": forms.TextInput(attrs=INPUT),
            "quantity": forms.NumberInput(attrs={**INPUT, "min": "1"}),
            "notes": forms.TextInput(attrs=INPUT),
            "image": forms.Select(attrs=SELECT),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["image"].queryset = self.fields["image"].queryset.filter(
            kind__in=(
                MediaKind.ORIGINAL_PHOTO,
                MediaKind.CROPPED,
                MediaKind.ENSEMBLE_PIECE,
            )
        )
        self.fields["image"].empty_label = "— image slot (optional) —"


EnsemblePieceFormSet = inlineformset_factory(
    ImportedProduct,
    EnsemblePiece,
    form=EnsemblePieceForm,
    extra=1,
    can_delete=True,
)


class ImageEditForm(forms.Form):
    """Rotate + crop one draft photo into a new immutable image."""

    asset_id = forms.IntegerField(widget=forms.HiddenInput)
    x = forms.IntegerField(min_value=0, max_value=1000, initial=0)
    y = forms.IntegerField(min_value=0, max_value=1000, initial=0)
    width = forms.IntegerField(min_value=1, max_value=1000, initial=1000)
    height = forms.IntegerField(min_value=1, max_value=1000, initial=1000)
    rotation = forms.ChoiceField(
        choices=((0, "0°"), (90, "90°"), (180, "180°"), (270, "270°")),
        initial=0,
    )
    make_main = forms.BooleanField(required=False)
    variation = forms.ModelChoiceField(
        queryset=None, required=False, empty_label="— not linked —"
    )

    def __init__(self, *args, draft=None, **kwargs):
        super().__init__(*args, **kwargs)
        if draft is not None:
            self.fields["variation"].queryset = draft.variations.all()
        for name in ("x", "y", "width", "height"):
            self.fields[name].widget = forms.HiddenInput()
        self.fields["rotation"].widget.attrs.update({"data-role": "rotation"})
        self.fields["variation"].widget.attrs.update(SELECT)


class SettingsForm(forms.ModelForm):
    class Meta:
        model = ImporterSettings
        fields = (
            "profit_margin",
            "currency",
            "default_stock",
            "ai_enabled",
            "auto_publish",
            "price_confidence_threshold",
            "max_media_mb",
        )
        widgets = {
            "profit_margin": forms.NumberInput(
                attrs={**INPUT, "step": "0.01", "min": "0"}
            ),
            "currency": forms.TextInput(attrs=INPUT),
            "default_stock": forms.NumberInput(attrs={**INPUT, "min": "0"}),
            "price_confidence_threshold": forms.NumberInput(
                attrs={**INPUT, "step": "0.01", "min": "0", "max": "1"}
            ),
            "max_media_mb": forms.NumberInput(attrs={**INPUT, "min": "1"}),
        }

    def clean_profit_margin(self):
        margin = self.cleaned_data.get("profit_margin")
        if margin is not None and margin < 0:
            raise forms.ValidationError("The profit margin cannot be negative.")
        return margin


def recalculate_formset(formset, *, margin, threshold):
    for form in formset.forms:
        if not form.instance.pk or form.cleaned_data.get("DELETE"):
            continue
        variation = form.instance
        if not variation.price_is_manual:
            recalculate_variation(variation, margin=margin, threshold=threshold)
        variation.save()
