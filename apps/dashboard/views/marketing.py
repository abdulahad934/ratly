from django import forms
from django.contrib import messages
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.catalog.models import Category, Product
from apps.marketing import services
from apps.marketing.models import Campaign, Promotion

from ..access import staff
from ..audit import audit
from ..common import badge, link, page, records, select
from ..filters import get
from ..jobs import enqueue


def date_time():
    return forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")


class PromotionForm(forms.ModelForm):
    class Meta:
        model = Promotion
        fields = ["name", "is_flash", "kind", "value", "starts_at", "ends_at", "categories", "products"]
        widgets = {"starts_at": date_time(), "ends_at": date_time(), "categories": forms.CheckboxSelectMultiple,
                   "products": forms.SelectMultiple(attrs={"size": 12})}
        help_texts = {"products": "Hold Ctrl (or Cmd) to choose several."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["categories"].queryset = Category.objects.select_related("parent").order_by(
            "parent__order", "order", "name")
        self.fields["products"].queryset = Product.objects.filter(status=Product.Status.ACTIVE).order_by("name")

    def clean(self):
        data = super().clean()
        if not data.get("categories") and not data.get("products"):
            raise forms.ValidationError("Choose categories or products for the sale.")
        return data


@staff("marketing.view_promotion")
def promotions(request):
    status = get(request.GET, "status")
    found = Promotion.objects.annotate(applied=Count("items")).order_by("-starts_at", "-id")
    if status in Promotion.Status.values:
        found = found.filter(status=status)
    return records(
        request, active="promotions", title="Sales and flash sales", queryset=found,
        columns=[("Name", None, ""), ("Discount", None, ""), ("Starts", None, ""), ("Ends", None, ""),
                 ("Status", None, ""), ("Products", None, "r")],
        row=lambda p: [link(("⚡ " if p.is_flash else "") + p.name, reverse("dashboard:promotion", args=[p.pk])),
                       f"{p.value:g}%" if p.kind == "percent" else f"৳{p.value:,.0f} off", p.starts_at, p.ends_at,
                       badge(p.status, p.get_status_display()), p.applied],
        filters=[select("status", "Status", Promotion.Status.choices, status)],
        actions=[{"label": "New sale", "url": reverse("dashboard:promotion_new"), "icon": "plus"}]
        if request.user.has_perm("marketing.add_promotion") else [],
        intro="A sale sets the discount price of its products when it starts (checked every minute) and puts the "
              "old prices back when it ends. Products that are already cheaper are left alone.")


@staff("marketing.view_promotion")
def promotion(request, pk=None):
    promo = get_object_or_404(Promotion, pk=pk) if pk else None
    editable = promo is None or promo.status == Promotion.Status.SCHEDULED
    perm = "marketing.change_promotion" if promo else "marketing.add_promotion"
    form = PromotionForm(request.POST or None, instance=promo)
    if not editable:
        for f in form.fields.values():
            f.disabled = True
    if request.method == "POST" and editable and request.user.has_perm(perm) and form.is_valid():
        promo = form.save(commit=False)
        promo.created_by = promo.created_by or request.user
        promo.save()
        form.save_m2m()
        audit(request, "promotion_save", f"Saved sale {promo.name}", promo)
        if promo.starts_at <= timezone.now() < promo.ends_at:
            count = services.start(promo)
            messages.success(request, f"Sale started on {count} product(s).")
        else:
            messages.success(request, "Sale scheduled.")
        return redirect("dashboard:promotion", promo.pk)
    items = promo.items.select_related("product")[:200] if promo else []
    return page(request, "dashboard/promotion.html", "promotions", promo.name if promo else "New sale", {
        "form": form, "promo": promo, "editable": editable and request.user.has_perm(perm), "items": items},
        [("Sales", reverse("dashboard:promotions")), (promo.name if promo else "New", None)])


@require_POST
@staff("marketing.change_promotion")
def promotion_stop(request, pk):
    promo = get_object_or_404(Promotion, pk=pk)
    restored = services.stop(promo, cancelled=promo.status == Promotion.Status.SCHEDULED)
    audit(request, "promotion_stop", f"Stopped sale {promo.name}", promo)
    messages.success(request, f"Sale stopped. {restored} price(s) put back.")
    return redirect("dashboard:promotion", pk)


class CampaignForm(forms.ModelForm):
    class Meta:
        model = Campaign
        fields = ["name", "audience", "group", "subject", "body", "utm_campaign"]
        widgets = {"body": forms.Textarea(attrs={"rows": 12})}


@staff("marketing.view_campaign")
def campaigns(request):
    return records(
        request, active="campaigns", title="Email campaigns", queryset=Campaign.objects.all(),
        columns=[("Name", None, ""), ("Audience", None, ""), ("Status", None, ""), ("Recipients", None, "r"),
                 ("Sent", None, "r"), ("Failed", None, "r"), ("Created", None, "")],
        row=lambda c: [link(c.name, reverse("dashboard:campaign", args=[c.pk])), c.get_audience_display(),
                       badge(c.status, c.get_status_display()), c.recipients, c.sent_count, c.failed_count,
                       c.created_at],
        actions=[{"label": "New campaign", "url": reverse("dashboard:campaign_new"), "icon": "plus"}]
        if request.user.has_perm("marketing.add_campaign") else [],
        intro="Emails go only to newsletter subscribers (and, for customer audiences, customers who subscribed). "
              "Each email has an unsubscribe link. Sending happens in the background in small batches.")


@staff("marketing.view_campaign")
def campaign(request, pk=None):
    item = get_object_or_404(Campaign, pk=pk) if pk else None
    editable = item is None or item.status == Campaign.Status.DRAFT
    perm = "marketing.change_campaign" if item else "marketing.add_campaign"
    form = CampaignForm(request.POST or None, instance=item)
    if not editable:
        for f in form.fields.values():
            f.disabled = True
    if request.method == "POST" and editable and request.user.has_perm(perm):
        if request.POST.get("action") == "send" and item:
            item.status = Campaign.Status.QUEUED
            item.save(update_fields=["status"])
            enqueue("campaign", {"id": item.pk}, request.user)
            audit(request, "campaign_send", f"Queued campaign {item.name}", item)
            messages.success(request, "Sending has started. Refresh this page to follow it.")
            return redirect("dashboard:campaign", item.pk)
        if form.is_valid():
            item = form.save(commit=False)
            item.created_by = item.created_by or request.user
            item.save()
            audit(request, "campaign_save", f"Saved campaign {item.name}", item)
            messages.success(request, "Saved as a draft. Check it, then press Send.")
            return redirect("dashboard:campaign", item.pk)
    recipients = len(services.audience_emails(item)) if item and editable else None
    return page(request, "dashboard/campaign.html", "campaigns", item.name if item else "New campaign", {
        "form": form, "item": item, "editable": editable and request.user.has_perm(perm), "recipients": recipients},
        [("Email campaigns", reverse("dashboard:campaigns")), (item.name if item else "New", None)])
