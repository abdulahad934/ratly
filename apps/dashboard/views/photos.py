"""Product photo manager: upload, order (drag and drop), main photo, views, descriptions, replace and remove.

Replace the whole gallery: the new photos are checked and saved first (the first one becomes the main photo), then
every earlier photo of the product is removed. Files that a replaced or removed photo leaves behind are deleted once
nothing else uses them (apps.catalog.media_files).

It saves only the photos, never the product's other details, and shows the shop's product card slider as a
preview at desktop and phone width.
"""
from django import forms
from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.clickjacking import xframe_options_sameorigin

from apps.catalog.media_files import delete_unused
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


REPLACEMENT_MIN_SIDE = 1000  # pixels: a new gallery is sharp on the product page and in the zoom


class UploadForm(forms.Form):
    new_images = MultipleImageField(required=False, label="Add photos",
                                    help_text="JPG, PNG or WebP, up to 8 MB each. Large photos are kept up to "
                                              "2400 pixels and shown sharp on every screen.")
    replace_all = forms.BooleanField(
        required=False, label="Replace the whole gallery with these photos",
        help_text=f"The first new photo becomes the main photo (a three-quarter view of the whole shoe). Every "
                  f"current photo is removed once the new ones are saved. Each new photo needs at least "
                  f"{REPLACEMENT_MIN_SIDE} pixels on its shorter side.")

    def clean(self):
        data = super().clean()
        if data.get("replace_all"):
            new = data.get("new_images") or []
            if not new:
                raise forms.ValidationError("Choose the new photos to replace the gallery with.")
            from PIL import Image
            small = []
            for f in new:
                f.seek(0)
                width, height = Image.open(f).size
                f.seek(0)
                if min(width, height) < REPLACEMENT_MIN_SIDE:
                    small.append(f"{f.name} ({width} x {height})")
            if small:
                raise forms.ValidationError(
                    f"These photos are too small for the new gallery (at least {REPLACEMENT_MIN_SIDE} pixels on "
                    f"the shorter side): {', '.join(small)}. Nothing was changed.")
        return data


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
    if request.method == "POST" and upload.is_valid() and upload.cleaned_data["replace_all"]:
        return replace_gallery(request, product, upload.cleaned_data["new_images"])
    if request.method == "POST" and formset.is_valid() and upload.is_valid():
        new = upload.cleaned_data["new_images"]
        kept = len(queryset) - len(formset.deleted_forms)
        if kept + len(new) > MAX_PHOTOS:
            messages.error(request, f"A product can have up to {MAX_PHOTOS} photos.")
        else:
            before = dict(product.images.values_list("pk", "image"))  # from the database: the forms already hold the new files
            with transaction.atomic():
                replaced = sum(1 for f in formset.forms if "image" in f.changed_data and f not in formset.deleted_forms)
                formset.save()
                last = max((p.order for p in product.images.all()), default=-1)
                for n, image in enumerate(new, 1):
                    ProductImage.objects.create(product=product, image=image, alt_text=product.name, order=last + n)
                main = request.POST.get("primary", "")
                renumber(product, first=int(main) if main.isdecimal() else None, by_view="arrange" in request.POST)
                now = dict(product.images.values_list("pk", "image"))
                left = [name for pk, name in before.items() if now.get(pk) != name]  # removed or replaced
                transaction.on_commit(lambda: delete_unused(left))
            audit(request, "product_photos", f"Changed the photos of {product.name}", product, {
                "photos": (str(len(queryset)), str(product.images.count())),
                "added, replaced, removed": ("", f"{len(new)}, {replaced}, {len(formset.deleted_forms)}")})
            messages.success(request, "Photos saved. The product card shows them straight away.")
            return redirect("dashboard:product_photos", pk)
    title = f"Photos of {product.name}"
    return page(request, "dashboard/product_photos.html", "products", title, {
        "product": product, "formset": formset, "upload": upload, "max_photos": MAX_PHOTOS, "product_tab": "photos"},
        [("Products", reverse("dashboard:products")), (product.name, reverse("dashboard:product", args=[pk])),
         ("Photos", None)])


def replace_gallery(request, product, new):
    """The new photos first (checked by UploadForm), then the old ones go; all or nothing."""
    if len(new) > MAX_PHOTOS:
        messages.error(request, f"A product can have up to {MAX_PHOTOS} photos.")
        return redirect("dashboard:product_photos", product.pk)
    with transaction.atomic():
        old = list(product.images.all())
        for n, image in enumerate(new):
            ProductImage.objects.create(product=product, image=image, alt_text=product.name, order=n,
                                        view=ProductImage.View.MAIN if n == 0 else "")
        names = [photo.image.name for photo in old]
        ProductImage.objects.filter(pk__in=[photo.pk for photo in old]).delete()  # colour links are cleared
        transaction.on_commit(lambda: delete_unused(names))
    audit(request, "product_photos", f"Replaced the photos of {product.name}", product, {
        "photos": (str(len(old)), str(len(new))), "gallery": ("", "replaced")})
    messages.success(request, f"Gallery replaced: {len(new)} new photo{'s' if len(new) != 1 else ''}, "
                              f"{len(old)} earlier photo{'s' if len(old) != 1 else ''} removed. If the product has "
                              f"colours, link each colour to its photo again under Variants & stock.")
    return redirect("dashboard:product_photos", product.pk)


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
