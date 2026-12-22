"""Customer forms: messages, quotation requests and sample requests, and the store's answers."""
from django import forms
from django.core.validators import FileExtensionValidator, MaxValueValidator
from django.utils import timezone

from .models import (ATTACHMENT_MAX_MB, ATTACHMENT_TYPES, Quote, QuotationRequest, SampleRequest,
                     validate_attachment)


class MessageText(forms.CharField):
    """The text exactly as typed, in any language. Browsers send line breaks as two characters; one is kept, so the
    length limit is the same here as in the page."""
    def to_python(self, value):
        return super().to_python(value).replace("\r\n", "\n")


class MessageForm(forms.Form):
    body = MessageText(label="Message", max_length=2000, required=False, widget=forms.Textarea(attrs={"rows": 3}))
    attachment = forms.FileField(
        label="Attach a photo or PDF", required=False,
        validators=[FileExtensionValidator(ATTACHMENT_TYPES), validate_attachment],
        widget=forms.ClearableFileInput(attrs={"accept": ".jpg,.jpeg,.png,.webp,.pdf"}),
        help_text=f"JPG, PNG, WebP or PDF, up to {ATTACHMENT_MAX_MB} MB. Only the people in this conversation can open it.")

    def clean(self):
        data = super().clean()
        if not (data.get("body") or "").strip() and not data.get("attachment"):
            raise forms.ValidationError("Write a message or attach a file.")
        return data


class ContactForm(MessageForm):
    quantity = forms.IntegerField(label="Quantity you need", required=False, min_value=1, max_value=10_000_000)

    def __init__(self, *args, inquiry=False, **kwargs):
        super().__init__(*args, **kwargs)
        if not inquiry:
            del self.fields["quantity"]
        self.fields["body"].widget.attrs["rows"] = 6 if inquiry else 3


class RFQForm(forms.ModelForm):
    unit = forms.ChoiceField(choices=[])

    class Meta:
        model = QuotationRequest
        fields = ["title", "details", "quantity", "unit", "target_price", "deliver_to", "needed_by"]
        widgets = {"details": forms.Textarea(attrs={"rows": 6}), "needed_by": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from apps.catalog.models import Product
        self.fields["unit"].choices = Product.Unit.choices

    def clean_needed_by(self):
        day = self.cleaned_data.get("needed_by")
        if day and day < timezone.localdate():
            raise forms.ValidationError("The date cannot be in the past.")
        return day


class QuoteForm(forms.ModelForm):
    class Meta:
        model = Quote
        fields = ["unit_price", "lead_time_days", "valid_until", "note"]
        widgets = {"note": forms.Textarea(attrs={"rows": 4}), "valid_until": forms.DateInput(attrs={"type": "date"})}

    def clean_valid_until(self):
        day = self.cleaned_data.get("valid_until")
        if day and day < timezone.localdate():
            raise forms.ValidationError("The date cannot be in the past.")
        return day


class SampleForm(forms.ModelForm):
    variant = forms.ModelChoiceField(queryset=None, required=False, label="Option", empty_label=None)

    class Meta:
        model = SampleRequest
        fields = ["variant", "quantity", "phone", "address", "note"]
        widgets = {"note": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, product, **kwargs):
        super().__init__(*args, **kwargs)
        variants = product.variants.all()
        self.fields["variant"].queryset = variants
        self.fields["variant"].label_from_instance = lambda v: v.label or "Standard"
        if len(variants) < 2:
            del self.fields["variant"]
        self.fields["quantity"].validators.append(MaxValueValidator(product.sample_max_quantity))
        self.fields["quantity"].widget.attrs.update(min=1, max=product.sample_max_quantity)
        self.fields["quantity"].help_text = f"Up to {product.sample_max_quantity}."
        self.fields["quantity"].initial = 1


class SampleUpdateForm(forms.Form):
    status = forms.ChoiceField(label="New status")
    seller_note = forms.CharField(label="Message to the buyer", max_length=1000, required=False,
                                  widget=forms.Textarea(attrs={"rows": 3}),
                                  help_text="For example the total with shipping and how to pay, or a tracking number.")

    def __init__(self, *args, sample, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["status"].choices = sample.next_statuses
        self.fields["seller_note"].initial = sample.seller_note

    def clean(self):
        data = super().clean()
        if data.get("status") == SampleRequest.Status.DECLINED and not (data.get("seller_note") or "").strip():
            raise forms.ValidationError("Tell the buyer why the request was declined.")
        return data
