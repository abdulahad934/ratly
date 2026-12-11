from django import forms
from django.contrib.auth.forms import AuthenticationForm, BaseUserCreationForm
from django.core.exceptions import ValidationError

from apps.core.ratelimit import client_ip, hit

from .models import CustomerProfile, ShippingAddress, User, normalise_phone


class LoginForm(AuthenticationForm):
    """Email login that slows down password guessing."""
    remember = forms.BooleanField(label="Remember me", required=False, initial=True)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].widget.attrs.update(autocomplete="email", type="email", placeholder="you@example.com")
        self.fields["password"].widget.attrs.update(autocomplete="current-password")

    def clean(self):
        email = (self.cleaned_data.get("username") or "").strip().lower()
        self.cleaned_data["username"] = email
        ip = client_ip(self.request)
        if hit(f"login:{ip}:{email}", 8, 900) or hit(f"login-ip:{ip}", 60, 900):
            raise ValidationError("Too many sign-in attempts. Please wait 15 minutes and try again.")
        return super().clean()


class RegisterForm(BaseUserCreationForm):
    first_name = forms.CharField(max_length=80)
    last_name = forms.CharField(max_length=80, required=False)
    phone = forms.CharField(label="Mobile number", max_length=20, widget=forms.TextInput(
        attrs={"type": "tel", "placeholder": "01XXXXXXXXX", "autocomplete": "tel"}))

    class Meta:
        model = User
        fields = ["first_name", "last_name", "email", "phone"]

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError("An account with this email already exists. Please sign in.")
        return email

    def clean_phone(self):
        return normalise_phone(self.cleaned_data["phone"])

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].widget.attrs.update(autocomplete="email", placeholder="you@example.com")
        self.fields["first_name"].widget.attrs.update(autocomplete="given-name")
        self.fields["last_name"].widget.attrs.update(autocomplete="family-name")
        for name in ("password1", "password2"):
            if name in self.fields:
                self.fields[name].widget.attrs.update(autocomplete="new-password")

    def save(self, commit=True):
        user = super().save()
        CustomerProfile.objects.create(user=user, phone=self.cleaned_data["phone"])
        return user


class ProfileForm(forms.ModelForm):
    phone = forms.CharField(label="Mobile number", max_length=20)

    class Meta:
        model = User
        fields = ["first_name", "last_name"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        profile = CustomerProfile.objects.filter(user=self.instance).first()
        self.fields["phone"].initial = profile.phone if profile else ""

    def clean_phone(self):
        return normalise_phone(self.cleaned_data["phone"])

    def save(self, commit=True):
        user = super().save()
        CustomerProfile.objects.update_or_create(user=user, defaults={"phone": self.cleaned_data["phone"]})
        return user


class AddressForm(forms.ModelForm):
    class Meta:
        model = ShippingAddress
        exclude = ["user"]

    def clean_phone(self):
        return normalise_phone(self.cleaned_data["phone"])
