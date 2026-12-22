"""Customers' quotation and sample requests, answered from the dashboard.

The rules are the storefront's own (apps/marketplace/trade.py): only roles with marketplace.answer_buyers, never
one's own request, one store quote per request, and only the allowed next step of a sample."""
from django.contrib import messages
from django.db.models import Count, Exists, OuterRef, Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse

from apps.core.ratelimit import ratelimit
from apps.marketplace.forms import QuoteForm, SampleUpdateForm
from apps.marketplace.models import Conversation, QuotationRequest, Quote, SampleRequest
from apps.marketplace.trade import send_quote, store_rfqs, update_sample

from ..access import staff
from ..audit import audit
from ..common import badge, link, page, records, search, tabs_for
from ..filters import get

ANSWER = "marketplace.answer_buyers"


def buyer_name(user):
    return user.get_full_name() or user.label


def messages_url(request, user):
    """The customer's conversations in the Messages centre, if they have any and this person may open them."""
    if not user.email or not request.user.has_perm("marketplace.view_conversation"):
        return ""
    return f"{reverse('dashboard:messages')}?q={user.email}" if Conversation.objects.filter(buyer=user).exists() else ""


def find_buyer(term):
    return Q(buyer__email__icontains=term) | Q(buyer__first_name__icontains=term) | Q(buyer__last_name__icontains=term)


@staff(ANSWER)
def quotations(request):
    found = store_rfqs(request.user).annotate(quoted=Exists(Quote.objects.filter(rfq=OuterRef("pk"), from_name="")))
    is_open = Q(status=QuotationRequest.Status.OPEN)
    groups = {"new": is_open & Q(quoted=False), "quoted": is_open & Q(quoted=True), "closed": ~is_open}
    counts = found.aggregate(**{f"n_{key}": Count("pk", filter=q) for key, q in groups.items()})
    if term := get(request.GET, "q"):
        found = found.filter(Q(title__icontains=term) | Q(product__name__icontains=term) | find_buyer(term))
    state = request.GET.get("state", "new")
    found = found.filter(groups.get(state, groups["new"])).select_related("buyer", "product").order_by("-created_at", "-pk")
    return records(
        request, active="quotations", title="Quotation requests", queryset=found, dock=True,
        tabs=tabs_for(request.GET, "state", [("new", "New", counts["n_new"]), ("quoted", "Quoted", counts["n_quoted"]),
                                             ("closed", "Closed", counts["n_closed"])], "new"),
        filters=[search(term, "Search product or customer")],
        columns=[("Request", None, ""), ("Customer", None, ""), ("Quantity", None, "r"), ("Received", None, ""),
                 ("Status", None, "")],
        row=lambda r: [link(r.title, reverse("dashboard:quotation", args=[r.pk]), panel=True,
                            sub=r.product.name if r.product and r.product.name != r.title else
                            "" if r.product else "General request"),
                       buyer_name(r.buyer), f"{r.quantity:,} {r.unit}{'' if r.quantity == 1 else 's'}", r.created_at,
                       badge("closed", "Closed") if r.status != "open" else badge("quoted", "Quoted") if r.quoted
                       else badge("new", "New")],
        empty={"new": "No new quotation requests. Customers send them from a product page or their account.",
               "quoted": "No quotes are waiting for an answer.", "closed": "No closed requests yet."}.get(state, ""))


@staff(ANSWER)
@ratelimit("quote", 30, 3600)
def quotation(request, pk):
    item = get_object_or_404(store_rfqs(request.user).select_related("buyer", "product"), pk=pk)
    quote = item.quotes.filter(from_name="").first()
    form = QuoteForm(request.POST or None, instance=quote)
    if request.method == "POST":
        new = quote is None
        saved, problem = send_quote(item, quote, form, request.user)
        if problem:
            messages.error(request, problem)
        if saved:
            audit(request, "quote_send" if new else "quote_edit",
                  f"{'Sent' if new else 'Changed'} the quote for {item.title}", item)
            messages.success(request, "Quote sent to the customer." if new else "Quote updated.")
            return redirect("dashboard:quotation", pk)
        if quote:
            quote.refresh_from_db()  # the form writes what was typed onto the object before checking it
    can_answer = item.status == QuotationRequest.Status.OPEN and not (quote and quote.accepted)
    return page(request, "dashboard/quotation.html", "quotations", item.title, {
        "item": item, "quote": quote, "form": form if can_answer else None, "buyer_name": buyer_name(item.buyer),
        "messages_url": messages_url(request, item.buyer)},
        [("Quotation requests", reverse("dashboard:quotations")), (item.title, None)])


@staff(ANSWER)
def samples(request):
    everything = SampleRequest.objects.exclude(buyer=request.user)
    groups = {"new": ["requested"], "progress": ["accepted", "shipped"], "complete": ["delivered"],
              "declined": ["declined", "cancelled"]}
    counts = everything.aggregate(**{f"n_{k}": Count("pk", filter=Q(status__in=v)) for k, v in groups.items()})
    found = everything
    if term := get(request.GET, "q"):
        found = found.filter(Q(product_name__icontains=term) | Q(phone__icontains=term) | find_buyer(term))
    state = request.GET.get("state", "new")
    found = found.filter(status__in=groups.get(state, groups["new"])).select_related("buyer").order_by("-created_at", "-pk")
    return records(
        request, active="samples", title="Sample requests", queryset=found, dock=True,
        tabs=tabs_for(request.GET, "state", [
            ("new", "New", counts["n_new"]), ("progress", "In progress", counts["n_progress"]),
            ("complete", "Complete", counts["n_complete"]), ("declined", "Declined", counts["n_declined"])], "new"),
        filters=[search(term, "Search product, customer or phone")],
        columns=[("Product", None, ""), ("Customer", None, ""), ("Quantity", None, "r"), ("Received", None, ""),
                 ("Status", None, "")],
        row=lambda s: [link(s.product_name, reverse("dashboard:sample", args=[s.pk]), panel=True, sub=s.options),
                       buyer_name(s.buyer), s.quantity, s.created_at, badge(s.status, s.get_status_display())],
        empty={"new": "No new sample requests. They come from products that offer samples.",
               "progress": "No samples are being prepared or shipped.", "complete": "No samples delivered yet.",
               "declined": "No declined or cancelled requests."}.get(state, ""))


@staff(ANSWER)
@ratelimit("sample-update", 60, 3600)
def sample(request, pk):
    item = get_object_or_404(SampleRequest.objects.exclude(buyer=request.user).select_related(
        "product", "buyer", "variant"), pk=pk)
    form = SampleUpdateForm(request.POST or None, sample=item) if item.next_statuses else None
    if request.method == "POST":
        if form is None:
            messages.error(request, "This request is finished, so it can no longer be changed.")
            return redirect("dashboard:sample", pk)
        if form.is_valid():
            before = item.get_status_display()
            update_sample(item, form)
            audit(request, "sample_update", f"{item}: {item.get_status_display()}", item,
                  {"status": (before, item.get_status_display())})
            messages.success(request, f"Sample request marked {item.get_status_display().lower()}.")
            return redirect("dashboard:sample", pk)
    reached = {"requested": 1, "accepted": 2, "shipped": 3, "delivered": 4}.get(item.status, 0)
    stock = getattr(getattr(item.variant, "inventory", None), "quantity", None) if item.variant else None
    return page(request, "dashboard/sample.html", "samples", f"Sample of {item.product_name}", {
        "item": item, "form": form, "buyer_name": buyer_name(item.buyer), "stock": stock,
        "steps": [(label, n <= reached) for n, label in enumerate(["Requested", "Accepted", "Shipped", "Delivered"], 1)]
        if reached else [], "messages_url": messages_url(request, item.buyer)},
        [("Sample requests", reverse("dashboard:samples")), (f"Sample of {item.product_name}", None)])
