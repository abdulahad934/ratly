from django import forms
from django.conf import settings
from django.contrib import messages
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.catalog.models import Category, Product
from apps.core.models import NewsletterSubscriber
from apps.core.site import site
from apps.marketing import services, sms
from apps.marketing.models import Campaign, Promotion, SmsMessage

from ..access import staff
from ..audit import audit
from ..common import badge, link, page, records, tabs_for
from ..filters import get
from ..jobs import enqueue


def date_time():
    return forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")


class PromotionForm(forms.ModelForm):
    class Meta:
        model = Promotion
        fields = ["name", "is_flash", "kind", "value", "starts_at", "ends_at", "scope", "categories", "products"]
        widgets = {"starts_at": date_time(), "ends_at": date_time(), "categories": forms.CheckboxSelectMultiple,
                   "scope": forms.RadioSelect,
                   "products": forms.SelectMultiple(attrs={"size": 12})}
        help_texts = {"products": "Hold Ctrl (or Cmd) to choose several."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["categories"].queryset = Category.objects.select_related("parent").order_by(
            "parent__order", "order", "name")
        self.fields["products"].queryset = Product.objects.filter(status=Product.Status.ACTIVE).order_by("name")

    def clean(self):
        data = super().clean()
        if data.get("scope") != Promotion.Scope.CHOSEN:
            data["categories"], data["products"] = [], []  # New Arrivals and All products need no list
        elif not data.get("categories") and not data.get("products"):
            raise forms.ValidationError("Choose categories or products for the sale, or apply it to New Arrivals "
                                        "or All products.")
        return data


class PopupForm(forms.ModelForm):
    """The homepage Special Offer popup: can be changed while the sale is scheduled or running."""
    class Meta:
        model = Promotion
        fields = ["in_popup", "popup_products"]
        widgets = {"popup_products": forms.CheckboxSelectMultiple}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        promo = self.instance
        if promo.status == Promotion.Status.RUNNING:  # the products this sale really lowered
            choices = Product.objects.filter(pk__in=promo.items.values("product"))
        elif promo.scope == Promotion.Scope.CHOSEN:
            choices = Product.objects.filter(pk__in=promo.products.all()) | Product.objects.filter(
                category__in=promo.categories.all()) | Product.objects.filter(category__parent__in=promo.categories.all())
        else:
            choices = Product.objects.all()
        self.fields["popup_products"].queryset = choices.filter(status=Product.Status.ACTIVE).distinct().order_by("name")

    def clean_popup_products(self):
        chosen = self.cleaned_data["popup_products"]
        if len(chosen) > Promotion.POPUP_LIMIT:
            raise forms.ValidationError(f"Choose up to {Promotion.POPUP_LIMIT} products.")
        return chosen


@require_POST
@staff("marketing.change_promotion")
def promotion_popup(request, pk):
    promo = get_object_or_404(Promotion, pk=pk)
    if promo.status not in (Promotion.Status.SCHEDULED, Promotion.Status.RUNNING):
        messages.error(request, "This sale has finished, so it can no longer appear in the popup.")
        return redirect("dashboard:promotion", pk)
    form = PopupForm(request.POST, instance=promo)
    if form.is_valid():
        form.save()
        audit(request, "promotion_popup", f"Homepage offer popup for sale {promo.name}: "
              f"{'on' if promo.in_popup else 'off'}, {promo.popup_products.count()} product(s)", promo)
        messages.success(request, "Homepage offer popup saved.")
    else:
        messages.error(request, " ".join(e for errors in form.errors.values() for e in errors))
    return redirect("dashboard:promotion", pk)


@staff("marketing.view_promotion")
def promotions(request):
    status = get(request.GET, "status")
    found = Promotion.objects.annotate(applied=Count("items")).order_by("-starts_at", "-id")
    counts = dict(Promotion.objects.order_by().values_list("status").annotate(n=Count("pk")))
    if status in Promotion.Status.values:
        found = found.filter(status=status)
    return records(
        request, active="promotions", title="Promotions", queryset=found,
        columns=[("Name", None, ""), ("Discount", None, ""), ("Starts", None, ""), ("Ends", None, ""),
                 ("Status", None, ""), ("Products", None, "r")],
        row=lambda p: [link(p.name, reverse("dashboard:promotion", args=[p.pk]), panel=True, sub=" · ".join(filter(None, [
                           "Flash sale" if p.is_flash else "", "" if p.scope == Promotion.Scope.CHOSEN else p.get_scope_display()]))),
                       f"{p.value:g}%" if p.kind == "percent" else f"৳{p.value:,.0f} off", p.starts_at, p.ends_at,
                       badge(p.status, p.get_status_display()), p.applied],
        tabs=tabs_for(request.GET, "status", [("", "All", sum(counts.values())), *(
            (value, label, counts.get(value, 0)) for value, label in Promotion.Status.choices)]),
        empty="No sales here yet. A sale lowers prices for a set time and puts them back by itself.",
        actions=[{"label": "New sale", "url": reverse("dashboard:promotion_new"), "icon": "plus", "panel": True}]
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
    popup = PopupForm(instance=promo) if promo and promo.status in (Promotion.Status.SCHEDULED,
                                                                   Promotion.Status.RUNNING) else None
    return page(request, "dashboard/promotion.html", "promotions", promo.name if promo else "New sale", {
        "form": form, "promo": promo, "editable": editable and request.user.has_perm(perm), "items": items,
        "popup": popup, "popup_editable": request.user.has_perm("marketing.change_promotion")},
        [("Sales", reverse("dashboard:promotions")), (promo.name if promo else "New", None)])


@require_POST
@staff("marketing.change_promotion")
def promotion_stop(request, pk):
    promo = get_object_or_404(Promotion, pk=pk)
    restored = services.stop(promo, cancelled=promo.status == Promotion.Status.SCHEDULED)
    audit(request, "promotion_stop", f"Stopped sale {promo.name}", promo)
    messages.success(request, f"Sale stopped. {restored} price(s) put back.")
    return redirect("dashboard:promotion", pk)


@staff("core.view_newslettersubscriber")
def email_sms(request):
    """What the store sends by itself, whether each channel really works, and the latest text messages."""
    sms_ready = sms.is_configured()
    email_ready = not any(word in settings.EMAIL_BACKEND for word in ("console", "locmem", "dummy"))
    chosen = site()["SMS"]
    email = ("ok", "On") if email_ready else ("low", "Waiting for a mail server")

    def text(event, name, when):
        on = chosen.get(event)
        state = ("ok", "On") if on and sms_ready else ("low", "On, but SMS is not connected") if on else ("off", "Off")
        return {"name": name, "channel": "SMS", "when": when, "state": state[0], "label": state[1],
                "text": sms.TEXTS[event].replace("{tracking}", "")}

    automatic = [{"name": name, "channel": "Email", "when": when, "state": email[0], "label": email[1]}
                 for name, when in [("Order confirmation", "A customer places an order"),
                                    ("Password reset", "Someone asks to reset a password"),
                                    ("Bag reminder", "Staff press Send reminder under Abandoned carts")]]
    automatic += [text("placed", "Order received", "A customer places an order"),
                  text("shipped", "Order shipped", "An order is marked shipped"),
                  text("delivered", "Order delivered", "An order is marked delivered"),
                  {"name": "Sign-in code", "channel": "SMS", "when": "Someone signs in with a mobile number",
                   "state": "ok" if sms_ready else "low", "label": "On" if sms_ready else "Hidden until SMS is connected"}]
    return page(request, "dashboard/email_sms.html", "email_sms", "Email and SMS", {
        "subscribers": NewsletterSubscriber.objects.count(), "sms_ready": sms_ready, "email_ready": email_ready,
        "campaigns_sent": Campaign.objects.filter(status=Campaign.Status.SENT).count(), "automatic": automatic,
        "log": SmsMessage.objects.select_related("order")[:20] if request.user.has_perm("orders.view_order") else None},
        [("Email and SMS", None)])


class CampaignForm(forms.ModelForm):
    class Meta:
        model = Campaign
        fields = ["name", "audience", "group", "subject", "body", "utm_campaign"]
        widgets = {"body": forms.Textarea(attrs={"rows": 12})}


@staff("marketing.view_campaign")
def campaigns(request):
    status, found = get(request.GET, "status"), Campaign.objects.all()
    counts = dict(Campaign.objects.order_by().values_list("status").annotate(n=Count("pk")))
    if status in Campaign.Status.values:
        found = found.filter(status=status)
    return records(
        request, active="campaigns", title="Email campaigns", queryset=found,
        tabs=tabs_for(request.GET, "status", [("", "All", sum(counts.values())), *(
            (value, label, counts.get(value, 0)) for value, label in Campaign.Status.choices)]),
        empty="No campaigns here yet. Write one, check it, then send it to your subscribers.",
        columns=[("Name", None, ""), ("Audience", None, ""), ("Status", None, ""), ("Recipients", None, "r"),
                 ("Sent", None, "r"), ("Failed", None, "r"), ("Created", None, "")],
        row=lambda c: [link(c.name, reverse("dashboard:campaign", args=[c.pk]), panel=True, sub=c.subject), c.get_audience_display(),
                       badge(c.status, c.get_status_display()), c.recipients, c.sent_count, c.failed_count,
                       c.created_at],
        actions=[{"label": "New campaign", "url": reverse("dashboard:campaign_new"), "icon": "plus", "panel": True}]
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
