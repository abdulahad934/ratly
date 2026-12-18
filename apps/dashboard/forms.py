from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator

from apps.catalog.models import (Category, Color, PriceTier, Product, ProductCertificate, ProductImage, ProductSpec,
                                 ProductVariant, ShippingOption, Size, clean_attributes)
from apps.core.fields import validate_image


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleImageField(forms.ImageField):
    widget = MultipleFileInput

    def clean(self, data, initial=None):
        files = data if isinstance(data, (list, tuple)) else [data] if data else []
        check = FileExtensionValidator(["jpg", "jpeg", "png", "webp"])
        cleaned = []
        for f in files:
            check(f)
            validate_image(f)  # reads the format before Django's own full check
            cleaned.append(super().clean(f))
        return cleaned


class ProductForm(forms.ModelForm):
    sizes = forms.ModelMultipleChoiceField(Size.objects.all(), required=False, widget=forms.CheckboxSelectMultiple)
    colors = forms.ModelMultipleChoiceField(Color.objects.all(), required=False, label="Colours",
                                            widget=forms.CheckboxSelectMultiple)
    new_stock = forms.IntegerField(
        min_value=0, max_value=100000, initial=0, label="Starting stock for each new option",
        help_text="Used only for size/colour combinations that do not exist yet.")
    new_images = MultipleImageField(required=False, label="Add photos",
                                    help_text="Choose one or more JPG, PNG or WebP photos. Portrait 3:4 looks best.")

    class Meta:
        model = Product
        fields = ["name", "sku", "barcode", "category", "price", "discount_price", "cost_price", "status",
                  "description", "details", "is_featured", "is_new_arrival", "is_bestseller", "seo_title",
                  "seo_description", "moq", "unit", "dropshipping", "buyer_protection",
                  "sample_price", "sample_max_quantity", "ships_from", "ships_from_city", "dispatch_days", "video"]
        widgets = {"description": forms.Textarea(attrs={"rows": 5}), "details": forms.Textarea(attrs={"rows": 3}),
                   "seo_description": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = Category.objects.select_related("parent").order_by(
            "parent__order", "order", "name")
        # Older forms, imports and scripts that do not send the wholesale fields keep a retail product.
        self.fields["moq"].required = False
        self.fields["unit"].required = False
        self.fields["sample_max_quantity"].required = False
        if self.instance.pk:
            self.fields["sizes"].initial = self.instance.sizes
            self.fields["colors"].initial = self.instance.colors

    def clean_moq(self):
        """Not sent or left empty: keep the saved value (1 for a new product)."""
        return self.cleaned_data.get("moq") or (self.instance.moq if self.instance.pk else 1)

    def clean_sample_max_quantity(self):
        return self.cleaned_data.get("sample_max_quantity") or (
            self.instance.sample_max_quantity if self.instance.pk else 2)

    def clean_unit(self):
        return self.cleaned_data.get("unit") or (self.instance.unit if self.instance.pk else Product.Unit.PIECE)

    def clean(self):
        data = super().clean()
        if len(data.get("sizes") or []) * len(data.get("colors") or []) > 200:
            raise ValidationError("Too many size and colour combinations.")
        return data


class BaseTiers(forms.BaseInlineFormSet):
    """Wholesale tiers: each starts above the MOQ and is cheaper than the price before it."""

    def clean(self):
        super().clean()
        if any(self.errors):
            return
        product = self.instance
        rows = sorted(((f.cleaned_data["min_quantity"], f.cleaned_data["price"]) for f in self.forms
                       if f.cleaned_data and not f.cleaned_data.get("DELETE")
                       and f.cleaned_data.get("min_quantity") and f.cleaned_data.get("price") is not None))
        quantities = [q for q, _ in rows]
        if len(quantities) != len(set(quantities)):
            raise ValidationError("Each tier needs a different quantity.")
        moq, price = self.moq, self.base_price
        for quantity, tier_price in rows:
            if quantity <= moq:
                raise ValidationError(f"Tier quantities must be more than the minimum order quantity ({moq}).")
            if price is not None and tier_price >= price:
                raise ValidationError(f"The price for {quantity}+ must be lower than the price before it ({price}).")
            price = tier_price
        self.rows = rows
        return product


Tiers = forms.inlineformset_factory(Product, PriceTier, fields=["min_quantity", "price"], formset=BaseTiers,
                                    extra=3, can_delete=True, max_num=8, validate_max=True)


# Specifications, certifications and shipping options, edited as tables on the product form.
Specs = forms.inlineformset_factory(Product, ProductSpec, fields=["group", "name", "value", "order"], extra=3,
                                    can_delete=True, max_num=80, validate_max=True)
Certificates = forms.inlineformset_factory(
    Product, ProductCertificate, fields=["name", "number", "issued_by", "document", "is_checked"], extra=1,
    can_delete=True, max_num=20, validate_max=True)
Shipping = forms.inlineformset_factory(Product, ShippingOption, fields=["method", "days_min", "days_max", "cost", "note"],
                                       extra=1, can_delete=True, max_num=10, validate_max=True)


class VariantForm(forms.ModelForm):
    """One purchasable option. Other options are typed as "Storage: 128 GB; Model: Pro"."""
    other = forms.CharField(label="Other options", required=False, max_length=300,
                            help_text="e.g. Storage: 128 GB; Model: Pro; Package: Gift box")
    stock = forms.IntegerField(min_value=0, max_value=1_000_000, required=False)
    old_stock = forms.IntegerField(required=False, widget=forms.HiddenInput)

    class Meta:
        model = ProductVariant
        fields = ["color", "size", "own_sku", "price_adjustment", "image", "barcode"]

    def __init__(self, *args, product, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["image"].queryset = product.images.all()
        self.fields["image"].label_from_instance = lambda i: f"Photo {i.order + 1}" + (f" ({i.alt_text})" if i.alt_text else "")
        self.fields["color"].empty_label = "—"
        self.fields["size"].empty_label = "—"
        self.fields["image"].empty_label = "—"
        self.fields["price_adjustment"].required = False
        if self.instance.pk:
            self.fields["other"].initial = "; ".join(f"{n}: {v}" for n, v in clean_attributes(self.instance.attributes))
            self.fields["stock"].initial = self.fields["old_stock"].initial = self.instance.stock
        else:
            self.fields["stock"].initial = 0

    def clean_price_adjustment(self):
        from decimal import Decimal
        value = self.cleaned_data.get("price_adjustment")
        return Decimal("0") if value is None else value

    def clean_other(self):
        pairs = []
        for part in (self.cleaned_data.get("other") or "").split(";"):
            if not part.strip():
                continue
            name, sep, value = part.partition(":")
            if not sep or not name.strip() or not value.strip():
                raise ValidationError(f"Write each option as Name: value (\"{part.strip()}\").")
            pairs.append([name.strip(), value.strip()])
        cleaned = clean_attributes(pairs)
        if len(cleaned) != len(pairs):
            raise ValidationError("Use each option name once, at most 6, and put colour and size in their own columns.")
        return cleaned

    def key(self):
        data = self.cleaned_data
        other = " / ".join(f"{n}: {v}" for n, v in data.get("other") or []).lower()
        return (data.get("color"), data.get("size"), other)


class BaseVariants(forms.BaseModelFormSet):
    def __init__(self, *args, product, **kwargs):
        self.product = product
        super().__init__(*args, **kwargs)

    def get_form_kwargs(self, index):
        return {**super().get_form_kwargs(index), "product": self.product}

    @property
    def empty_form(self):
        form = self.form(auto_id=self.auto_id, prefix=self.add_prefix("__prefix__"), empty_permitted=True,
                         use_required_attribute=False, product=self.product, renderer=self.renderer)
        self.add_fields(form, None)
        return form

    def clean(self):
        super().clean()
        if any(self.errors):
            return
        keys = [f.key() for f in self.forms if f.cleaned_data and not f.cleaned_data.get("DELETE")
                and (f.instance.pk or f.has_changed())]
        if len(keys) != len(set(keys)):
            raise ValidationError("Two options have the same colour, size and other options.")
        if not keys:
            raise ValidationError("A product needs at least one option to be sold.")


Variants = forms.modelformset_factory(ProductVariant, form=VariantForm, formset=BaseVariants, extra=3,
                                      can_delete=True, max_num=300, validate_max=True)


class DateRangeForm(forms.Form):
    start = forms.DateField(required=False)
    end = forms.DateField(required=False)
