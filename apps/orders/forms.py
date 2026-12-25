"""Forms for the orders app: checkout shipping + payment details."""
from django import forms

from apps.core.phone import normalize_phone, validate_phone
from apps.core.translation import translate

from .models import PaymentMethod


class CheckoutForm(forms.Form):
    """Shipping address, contact details and payment method (mobile-optimized)."""

    full_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(
            attrs={
                "class": "form-control qm-input",
                "placeholder": "Full name",
                "autocomplete": "name",
            }
        ),
    )
    phone = forms.CharField(
        max_length=20,
        validators=[validate_phone],
        widget=forms.TextInput(
            attrs={
                "class": "form-control qm-input qm-phone-input",
                "placeholder": "06 12 34 56 78",
                "inputmode": "tel",
                "autocomplete": "tel",
                "dir": "ltr",
            }
        ),
    )
    city = forms.CharField(
        max_length=100,
        widget=forms.TextInput(
            attrs={
                "class": "form-control qm-input",
                "placeholder": "Casablanca, Rabat, Marrakech...",
                "autocomplete": "address-level2",
            }
        ),
    )
    address = forms.CharField(
        max_length=255,
        widget=forms.TextInput(
            attrs={
                "class": "form-control qm-input",
                "placeholder": "Street, building, apartment",
                "autocomplete": "street-address",
            }
        ),
    )
    postal_code = forms.CharField(
        max_length=10,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control qm-input",
                "placeholder": "Optional",
                "inputmode": "numeric",
            }
        ),
    )
    payment_method = forms.ChoiceField(
        choices=[(PaymentMethod.CASH_ON_DELIVERY.value, PaymentMethod.CASH_ON_DELIVERY.label)],
        initial=PaymentMethod.CASH_ON_DELIVERY,
        widget=forms.RadioSelect,
    )
    notes = forms.CharField(
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": "form-control qm-input",
                "rows": 2,
                "placeholder": "Optional delivery instructions.",
            }
        ),
    )

    def clean_phone(self):
        phone = normalize_phone(self.cleaned_data.get("phone"))
        validate_phone(phone)
        return phone

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        labels = {
            "full_name": "Full name",
            "phone": "Phone",
            "city": "City",
            "address": "Delivery address",
            "postal_code": "Postal code",
            "payment_method": "Payment Method",
            "notes": "Order notes",
        }
        for name, label in labels.items():
            self.fields[name].label = translate(label)
        self.fields["payment_method"].choices = [
            (value, translate(label)) for value, label in self.fields["payment_method"].choices
        ]
