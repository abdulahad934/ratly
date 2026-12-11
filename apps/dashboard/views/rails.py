"""Product rails: homepage campaigns of garments hanging on a clothing rail (Content Management > Product Rails)."""
from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.catalog.models import Product
from apps.core import home_sections
from apps.core.models import ProductRail, RailItem
from apps.core.site import load_settings

from ..access import staff
from ..audit import audit, diff, snapshot
from ..common import page
from ..crud import date_time


class RailForm(forms.ModelForm):
    class Meta:
        model = ProductRail
        fields = ["name", "eyebrow", "title", "subtitle", "button_text", "link", "wall", "background",
                  "background_mobile", "is_active", "starts_at", "ends_at", "order"]
        widgets = {"starts_at": date_time(), "ends_at": date_time()}


class PieceForm(forms.ModelForm):
    class Meta:
        model = RailItem
        fields = ["product", "cutout", "note", "order"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields["product"]
        field.queryset = Product.objects.order_by("name")
        field.label_from_instance = lambda p: f"{p.name} ({p.sku}){'' if p.status == Product.Status.ACTIVE else ' · not on sale'}"


class BasePieces(forms.BaseInlineFormSet):
    def clean(self):
        chosen = [f.cleaned_data.get("product") for f in self.forms
                  if getattr(f, "cleaned_data", None) and not f.cleaned_data.get("DELETE") and f.cleaned_data.get("product")]
        if len(chosen) != len(set(chosen)):  # checked first, so the owner reads this plain message
            raise forms.ValidationError("Each product can hang on a rail only once.")
        super().clean()


Pieces = forms.inlineformset_factory(ProductRail, RailItem, form=PieceForm, formset=BasePieces, extra=3,
                                     can_delete=True, max_num=40, validate_max=True)


def state(rail, now):
    if not rail.is_active:
        return "off", "Switched off"
    if rail.starts_at and rail.starts_at > now:
        return "scheduled", "Scheduled"
    if rail.ends_at and rail.ends_at <= now:
        return "ended", "Ended"
    return "live", "Live"


@staff("core.view_banner")
def rails(request):
    now = timezone.now()
    rows = list(ProductRail.objects.annotate(pieces=Count("items")))
    for r in rows:
        r.state, r.state_label = state(r, now)
    section_on = "rail" in home_sections.enabled(load_settings().home_sections)
    return page(request, "dashboard/rails.html", "rails", "Product Rails", {"rails": rows, "section_on": section_on},
                [("Product Rails", None)])


@staff("core.view_banner")
def rail_edit(request, pk=None):
    rail = get_object_or_404(ProductRail, pk=pk) if pk else None
    if request.method == "POST" and not request.user.has_perm("core.change_banner" if rail else "core.add_banner"):
        raise PermissionDenied
    before = snapshot(rail) if rail else {}
    before_pieces = list(rail.items.values_list("product__name", flat=True)) if rail else []
    form = RailForm(request.POST or None, request.FILES or None, instance=rail)
    pieces = Pieces(request.POST or None, request.FILES or None, instance=rail or ProductRail(), prefix="pieces")
    if request.method == "POST" and form.is_valid() and pieces.is_valid():
        with transaction.atomic():
            saved = form.save()
            pieces.instance = saved
            pieces.save()
        after_pieces = list(saved.items.values_list("product__name", flat=True))
        changes = diff(before, snapshot(saved))
        if before_pieces != after_pieces:
            changes["pieces"] = (", ".join(before_pieces), ", ".join(after_pieces))
        audit(request, "rail_edit" if rail else "rail_add", f"{'Edited' if rail else 'Added'} product rail {saved}",
              saved, changes)
        messages.success(request, "Rail saved. Use Preview to see it as visitors will.")
        if "preview" in request.POST:
            return redirect(f"{reverse('dashboard:rail_edit', args=[saved.pk])}?preview=1")
        return redirect("dashboard:rail_edit", saved.pk)
    title = str(rail) if rail else "New product rail"
    return page(request, "dashboard/rail_form.html", "rails", title, {
        "form": form, "pieces": pieces, "rail": rail, "open_preview": request.GET.get("preview") == "1",
        "can_save": request.user.has_perm("core.change_banner" if rail else "core.add_banner"),
        "can_delete": rail is not None and request.user.has_perm("core.delete_banner")},
        [("Product Rails", reverse("dashboard:rails")), (title, None)])


@require_POST
@staff("core.change_banner")
def rail_action(request, pk):
    """Switch a rail on or off, or move it up or down."""
    rail = get_object_or_404(ProductRail, pk=pk)
    action = request.POST.get("action")
    if action == "toggle":
        rail.is_active = not rail.is_active
        rail.save(update_fields=["is_active", "updated_at"])
        audit(request, "rail_edit", f"{'Switched on' if rail.is_active else 'Switched off'} product rail {rail}", rail,
              {"visible": (not rail.is_active, rail.is_active)})
    elif action in ("up", "down"):
        ordered = list(ProductRail.objects.all())
        i = ordered.index(rail)
        j = i - 1 if action == "up" else i + 1
        if 0 <= j < len(ordered):
            ordered[i], ordered[j] = ordered[j], ordered[i]
            for n, r in enumerate(ordered):
                if r.order != n:
                    ProductRail.objects.filter(pk=r.pk).update(order=n)
            audit(request, "rail_edit", f"Moved product rail {rail} {action}", rail)
    return redirect("dashboard:rails")


@staff("core.delete_banner")
def rail_delete(request, pk):
    rail = get_object_or_404(ProductRail, pk=pk)
    back = reverse("dashboard:rail_edit", args=[pk])
    if request.method == "POST":
        label = str(rail)
        rail.delete()  # removes the rail and its pieces only, never the products
        audit(request, "rail_delete", f"Deleted product rail {label}")
        messages.success(request, "Rail deleted. The products themselves are unchanged.")
        return redirect("dashboard:rails")
    return page(request, "dashboard/confirm_delete.html", "rails", f"Delete {rail}", {
        "object": rail, "cancel": back, "singular": "product rail"},
        [("Product Rails", reverse("dashboard:rails")), (str(rail), back), ("Delete", None)])
