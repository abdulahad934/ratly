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

    def __init__(self, *args, hide_existing=False, **kwargs):
        """hide_existing: do not say on screen that an email is taken (the owner is emailed instead), so the form
        cannot be used to find out who has an account. Used when email confirmation is on."""
        self.hide_existing, self.existing_user = hide_existing, None
        super().__init__(*args, **kwargs)
        self.fields["email"].widget.attrs.update(autocomplete="email", placeholder="you@example.com")
        self.fields["first_name"].widget.attrs.update(autocomplete="given-name")
        self.fields["last_name"].widget.attrs.update(autocomplete="family-name")
        for name in ("password1", "password2"):
            self.fields[name].widget.attrs.update(autocomplete="new-password")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        existing = User.objects.filter(email__iexact=email).first()
        if existing and not self.hide_existing:
            raise ValidationError("An account with this email already exists. Please sign in.")
        self.existing_user = existing
        return email

    def _post_clean(self):
        """With hide_existing and a taken email, nothing will be saved, so the model's own "already exists" checks
        (which would tell the visitor) are skipped; the password rules still apply, so both answers look alike."""
        if not (self.hide_existing and self.existing_user):
            return super()._post_clean()
        from django.contrib.auth import password_validation
        password = self.cleaned_data.get("password2")
        if password:
            probe = User(email=self.cleaned_data.get("email", ""), first_name=self.cleaned_data.get("first_name", ""))
            try:
                password_validation.validate_password(password, probe)
            except ValidationError as exc:
                self.add_error("password2", exc)

    def clean_phone(self):
        return normalise_phone(self.cleaned_data["phone"])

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
