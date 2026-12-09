from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator

from apps.catalog.models import Category, Color, Product, Size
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
                  "seo_description"]
        widgets = {"description": forms.Textarea(attrs={"rows": 5}), "details": forms.Textarea(attrs={"rows": 3}),
                   "seo_description": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = Category.objects.select_related("parent").order_by(
            "parent__order", "order", "name")
        if self.instance.pk:
            self.fields["sizes"].initial = self.instance.sizes
            self.fields["colors"].initial = self.instance.colors

    def clean(self):
        data = super().clean()
        if len(data.get("sizes") or []) * len(data.get("colors") or []) > 200:
            raise ValidationError("Too many size and colour combinations.")
        return data


class DateRangeForm(forms.Form):
    start = forms.DateField(required=False)
    end = forms.DateField(required=False)
