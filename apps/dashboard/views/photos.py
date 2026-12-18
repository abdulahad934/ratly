"""Product photo manager: upload, order (drag and drop), main photo, views, descriptions, replace and remove.

It saves only the photos, never the product's other details, and shows the shop's product card slider as a
preview at desktop and phone width.
"""
from django import forms
from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.clickjacking import xframe_options_sameorigin

from apps.catalog.models import Product, ProductImage
from apps.marketplace.selectors import with_sold

from ..access import staff
from ..audit import audit
from ..common import page
from ..forms import MultipleImageField

MAX_PHOTOS = 20
VIEW_ORDER = [value for value, _ in ProductImage.View.choices]


class PhotoForm(forms.ModelForm):
    class Meta:
        model = ProductImage
        fields = ["image", "alt_text", "view", "order"]
        widgets = {"image": forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
                   "order": forms.HiddenInput(attrs={"data-order": ""})}
        labels = {"image": "Replace photo", "alt_text": "Description (alt text)"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["image"].required = False  # empty = keep the current photo
        self.fields["alt_text"].widget.attrs["placeholder"] = "What the photo shows, for screen readers"


Photos = forms.modelformset_factory(ProductImage, form=PhotoForm, extra=0, can_delete=True)


class UploadForm(forms.Form):
    new_images = MultipleImageField(required=False, label="Add photos",
                                    help_text="JPG, PNG or WebP, up to 8 MB each. Large photos are kept up to "
                                              "2400 pixels and shown sharp on every screen.")


def renumber(product, first=None, by_view=False):
    """Orders 0, 1, 2... The chosen main photo first; optionally sorted by view (main, front, side...)."""
    photos = list(product.images.order_by("order", "id"))
    if by_view:
        photos.sort(key=lambda p: VIEW_ORDER.index(p.view) if p.view in VIEW_ORDER else len(VIEW_ORDER))
    if first is not None:
        photos.sort(key=lambda p: p.pk != first)
    for n, photo in enumerate(photos):
        if photo.order != n:
            ProductImage.objects.filter(pk=photo.pk).update(order=n)


@staff("catalog.change_product")
def product_photos(request, pk):
    product = get_object_or_404(Product, pk=pk)
    queryset = product.images.order_by("order", "id")
    formset = Photos(request.POST or None, request.FILES or None, queryset=queryset, prefix="photos")
    upload = UploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and formset.is_valid() and upload.is_valid():
        new = upload.cleaned_data["new_images"]
        kept = len(queryset) - len(formset.deleted_forms)
        if kept + len(new) > MAX_PHOTOS:
            messages.error(request, f"A product can have up to {MAX_PHOTOS} photos.")
        else:
            with transaction.atomic():
                replaced = sum(1 for f in formset.forms if "image" in f.changed_data and f not in formset.deleted_forms)
                formset.save()
                last = max((p.order for p in product.images.all()), default=-1)
                for n, image in enumerate(new, 1):
                    ProductImage.objects.create(product=product, image=image, alt_text=product.name, order=last + n)
                main = request.POST.get("primary", "")
                renumber(product, first=int(main) if main.isdecimal() else None, by_view="arrange" in request.POST)
            audit(request, "product_photos", f"Changed the photos of {product.name}", product, {
                "photos": (str(len(queryset)), str(product.images.count())),
                "added, replaced, removed": ("", f"{len(new)}, {replaced}, {len(formset.deleted_forms)}")})
            messages.success(request, "Photos saved. The product card shows them straight away.")
            return redirect("dashboard:product_photos", pk)
    title = f"Photos of {product.name}"
    return page(request, "dashboard/product_photos.html", "products", title, {
        "product": product, "formset": formset, "upload": upload, "max_photos": MAX_PHOTOS},
        [("Products", reverse("dashboard:products")), (product.name, reverse("dashboard:product", args=[pk])),
         ("Photos", None)])


@xframe_options_sameorigin
@staff("catalog.view_product")
def card_preview(request, pk):
    """The shop's product card, exactly as visitors see it (also for drafts), for the photo manager's preview."""
    product = get_object_or_404(with_sold(Product.objects.for_cards()), pk=pk)
    response = render(request, "dashboard/card_preview.html", {"product": product})
    # This one page may be shown inside the dashboard (same site only); every other page refuses frames.
    response["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
        "font-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'self'")
    return response
