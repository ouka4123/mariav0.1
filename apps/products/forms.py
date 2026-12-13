"""Forms for fast mobile product entry by store managers."""
from django import forms

from apps.core.translation import translate

from .models import Category, Material, Product


class QuickProductForm(forms.ModelForm):
    """Streamlined mobile product creation form (auto-generates slug and SKU)."""

    category = forms.ModelChoiceField(
        queryset=Category.objects.all(),
        required=False,
        empty_label="Select category...",
        widget=forms.Select(attrs={"class": "form-select qm-input"}),
    )
    new_category_name = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control qm-input",
                "placeholder": "Or type new category (e.g. Rings)",
            }
        ),
    )

    class Meta:
        model = Product
        fields = (
            "main_image",
            "name",
            "category",
            "price",
            "discount_price",
            "quantity",
            "material",
            "short_description",
            "gold_plated",
            "stainless_steel",
            "waterproof",
            "tarnish_resistant",
            "is_new",
            "best_seller",
            "featured",
        )
        widgets = {
            "main_image": forms.ClearableFileInput(
                attrs={
                    "class": "form-control qm-input",
                    "accept": "image/*",
                }
            ),
            "name": forms.TextInput(
                attrs={
                    "class": "form-control qm-input",
                    "placeholder": "e.g. Gold Clover Bracelet",
                }
            ),
            "price": forms.NumberInput(
                attrs={
                    "class": "form-control qm-input",
                    "placeholder": "149",
                    "step": "0.01",
                    "min": "0",
                    "inputmode": "decimal",
                }
            ),
            "discount_price": forms.NumberInput(
                attrs={
                    "class": "form-control qm-input",
                    "placeholder": "Optional",
                    "step": "0.01",
                    "min": "0",
                    "inputmode": "decimal",
                }
            ),
            "quantity": forms.NumberInput(
                attrs={
                    "class": "form-control qm-input",
                    "min": "0",
                    "inputmode": "numeric",
                }
            ),
            "material": forms.Select(
                attrs={"class": "form-select qm-input"}
            ),
            "short_description": forms.TextInput(
                attrs={
                    "class": "form-control qm-input",
                    "placeholder": "1-line highlight (optional)",
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["quantity"].initial = 10
        self.fields["is_new"].initial = True
        self.fields["material"].queryset = Material.objects.all()
        self.fields["category"].empty_label = translate("Select category...")
        self.fields["material"].empty_label = translate("Optional material...")
        for name, label in {
            "name": "Product Name *",
            "category": "Category *",
            "price": "Price (MAD) *",
            "discount_price": "Promo Price",
            "quantity": "Stock *",
            "material": "Material",
            "short_description": "Short highlight",
        }.items():
            self.fields[name].label = translate(label)

    def clean(self):
        cleaned = super().clean()
        category = cleaned.get("category")
        new_cat = (cleaned.get("new_category_name") or "").strip()
        if not category and not new_cat:
            raise forms.ValidationError(
                translate("Please select a category or enter a new category name.")
            )
        discount = cleaned.get("discount_price")
        price = cleaned.get("price")
        if discount is not None and price is not None and discount >= price:
            self.add_error(
                "discount_price",
                translate("Discount price must be lower than the regular price."),
            )
        return cleaned

    def save(self, commit=True):
        product = super().save(commit=False)
        new_cat = (self.cleaned_data.get("new_category_name") or "").strip()
        if not product.category_id and new_cat:
            category, _ = Category.objects.get_or_create(
                name__iexact=new_cat,
                defaults={"name": new_cat},
            )
            product.category = category
        product.is_active = True
        if commit:
            product.save()
        return product
