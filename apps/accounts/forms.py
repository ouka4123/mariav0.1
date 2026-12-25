"""Forms for registration, login and profile editing."""
from django import forms
from django.contrib.auth.forms import (
    AuthenticationForm,
    UserCreationForm,
    PasswordChangeForm,
    PasswordResetForm,
    SetPasswordForm,
)

from apps.core.phone import normalize_phone, validate_phone
from apps.core.translation import translate

from .models import Profile, User
from apps.accounts.throttle import is_locked


class UserRegistrationForm(UserCreationForm):
    """Registration form: email + password + optional personal details."""

    email = forms.EmailField(
        widget=forms.EmailInput(attrs={"autofocus": True}),
    )

    class Meta:
        model = User
        fields = ("email", "first_name", "last_name")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, label in {
            "email": "Email",
            "first_name": "First name",
            "last_name": "Last name",
            "password1": "Password",
            "password2": "Confirm password",
        }.items():
            if name in self.fields:
                self.fields[name].label = translate(label)

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("A user with this email already exists.")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        user.email = self.cleaned_data["email"].lower()
        if commit:
            user.save()
        return user


class UserLoginForm(AuthenticationForm):
    """Login form using the custom email-based user model."""

    username = forms.EmailField(
        label="Email",
        widget=forms.EmailInput(attrs={"autofocus": True}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = translate("Email")
        self.fields["password"].label = translate("Password")

    def clean(self):
        email = self.cleaned_data.get("username")
        if email and is_locked(self.request, email):
            raise forms.ValidationError(
                translate("Too many attempts. Please wait 15 minutes and try again.")
            )
        return super().clean()


class UserPasswordChangeForm(PasswordChangeForm):
    """Password change form (default behaviour, custom label styling)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        labels = {
            "old_password": "Current password",
            "new_password1": "New password",
            "new_password2": "Confirm new password",
        }
        for name, label in labels.items():
            self.fields[name].label = translate(label)


class UserPasswordResetForm(PasswordResetForm):
    """Password reset request form."""

    email = forms.EmailField(
        widget=forms.EmailInput(attrs={"autofocus": True}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].label = translate("Email")


class UserSetPasswordForm(SetPasswordForm):
    """Password reset confirmation form."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, label in {
            "new_password1": "New password",
            "new_password2": "Confirm new password",
        }.items():
            self.fields[name].label = translate(label)


class ProfileForm(forms.ModelForm):
    """Combined editable account + contact details."""

    first_name = forms.CharField(required=False)
    last_name = forms.CharField(required=False)

    class Meta:
        model = Profile
        fields = ("phone", "address", "city", "postal_code")
        widgets = {
            "phone": forms.TextInput(
                attrs={
                    "class": "form-control qm-input qm-phone-input",
                    "placeholder": "06 12 34 56 78",
                    "inputmode": "tel",
                    "autocomplete": "tel",
                    "dir": "ltr",
                }
            ),
            "address": forms.Textarea(attrs={"rows": 2}),
        }

    def clean_phone(self):
        # Profile phone is optional; only validate/normalise when supplied.
        phone = normalize_phone(self.cleaned_data.get("phone"))
        if phone:
            validate_phone(phone)
        return phone

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop("user", None)
        super().__init__(*args, **kwargs)
        for name, label in {
            "first_name": "First name",
            "last_name": "Last name",
            "phone": "Phone",
            "address": "Address",
            "city": "City",
            "postal_code": "Postal code",
        }.items():
            if name in self.fields:
                self.fields[name].label = translate(label)
        if self.user:
            self.fields["first_name"].initial = self.user.first_name
            self.fields["last_name"].initial = self.user.last_name

    def save(self, commit=True):
        profile = super().save(commit=False)
        if commit:
            profile.save()
        if self.user:
            self.user.first_name = self.cleaned_data.get("first_name", "")
            self.user.last_name = self.cleaned_data.get("last_name", "")
            self.user.save()
        return profile
