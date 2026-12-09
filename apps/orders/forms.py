from django import forms
from django.core.exceptions import ValidationError

from apps.accounts.models import DISTRICT_CHOICES, normalise_phone
from apps.payments.gateways import payment_methods

from .models import Order


class CheckoutForm(forms.ModelForm):
    district = forms.ChoiceField(choices=DISTRICT_CHOICES, initial="Dhaka")
    save_address = forms.BooleanField(required=False, label="Save this address to my account")
    # What the customer saw; the order is refused if the real price differs.
    expected_goods = forms.DecimalField(widget=forms.HiddenInput)

    class Meta:
        model = Order
        fields = ["full_name", "phone", "email", "address", "area", "district", "postcode", "note", "payment_method"]
        widgets = {
            "full_name": forms.TextInput(attrs={"autocomplete": "name"}),
            "phone": forms.TextInput(attrs={"type": "tel", "autocomplete": "tel", "placeholder": "01XXXXXXXXX"}),
            "email": forms.EmailInput(attrs={"autocomplete": "email"}),
            "address": forms.TextInput(attrs={"autocomplete": "street-address",
                                              "placeholder": "House, road, block or village"}),
            "postcode": forms.TextInput(attrs={"autocomplete": "postal-code"}),
            "note": forms.TextInput(attrs={"placeholder": "Landmark or delivery instructions"}),
        }
        labels = {"email": "Email (for your order confirmation)"}

    def clean_phone(self):
        return normalise_phone(self.cleaned_data["phone"])

    def clean_payment_method(self):
        code = self.cleaned_data["payment_method"]
        if not any(m["code"] == code and m["available"] for m in payment_methods()):
            raise ValidationError("This payment method is not available yet.")
        return code

    def order_details(self):
        return {k: self.cleaned_data[k] for k in self.Meta.fields}


class TrackForm(forms.Form):
    number = forms.CharField(label="Order number", max_length=30,
                             widget=forms.TextInput(attrs={"placeholder": "e.g. FS-260101-ABC234"}))
    phone = forms.CharField(label="Mobile number", max_length=20, widget=forms.TextInput(
        attrs={"type": "tel", "placeholder": "The number used for the order"}))

    def clean_number(self):
        return self.cleaned_data["number"].strip().upper()

    def clean_phone(self):
        return normalise_phone(self.cleaned_data["phone"])
