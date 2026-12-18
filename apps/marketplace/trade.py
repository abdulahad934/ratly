"""Customers contacting the store: chat and product inquiries, quotation requests (RFQ) and sample requests.

Every view finds objects through the signed-in person's own records, so nobody can open someone else's
conversation, request or quote by changing a number in the address. Staff with marketplace.answer_buyers answer
for the store; they see the store side of these pages under ?box=selling.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Min, Q
from django.http import FileResponse, Http404, JsonResponse
from django.template.loader import render_to_string
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.catalog.models import Product
from apps.core.ratelimit import ratelimit

from .forms import ContactForm, MessageForm, QuoteForm, RFQForm, SampleForm, SampleUpdateForm
from .models import (Conversation, Message, MessageNotification, QuotationRequest, Quote, SampleRequest,
                     answers_for_store)


def tab_context(request, tab, **extra):
    return {"tab": tab, "selling": answers_for_store(request.user), **extra}


def unseen(field):
    """Q for messages newer than the conversation's `field` time (or never seen)."""
    return Q(**{f"conversation__{field}__isnull": True}) | Q(created_at__gt=F(f"conversation__{field}"))


def unread_count(user):
    """Messages waiting for this person: replies to them as a customer, and customers' messages for store staff."""
    if not user.is_authenticated:
        return 0
    count = Message.objects.filter(conversation__buyer=user, from_buyer=False).filter(unseen("buyer_seen_at")).count()
    if answers_for_store(user):
        count += Message.objects.filter(from_buyer=True).exclude(conversation__buyer=user).filter(
            unseen("seller_seen_at")).count()
    return count


def mark_seen(conversation, user, side):
    now = timezone.now()
    fields = {side: now}
    if side == "staff_seen_at":  # staff read for the store
        fields["seller_seen_at"] = now
    Conversation.objects.filter(pk=conversation.pk).update(**fields)
    for name, value in fields.items():
        setattr(conversation, name, value)
    MessageNotification.objects.filter(user=user, conversation=conversation, read_at__isnull=True).update(read_at=now)


# ---------------------------------------------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------------------------------------------

def open_conversation(buyer, product):
    """The buyer's open conversation about this product, if any (one per product keeps the history together)."""
    return Conversation.objects.filter(buyer=buyer, product=product, status=Conversation.Status.OPEN).first()


@login_required
@ratelimit("contact", 20, 3600)
def contact(request, slug):
    """Chat now, Contact us and product inquiries all arrive here. They open the customer's open conversation
    about this product, or start one with the product's details copied in."""
    product = get_object_or_404(Product.objects.visible(), slug=slug)
    inquiry = (request.POST.get("kind") or request.GET.get("kind")) == "inquiry"
    existing = open_conversation(request.user, product)
    if existing and request.method == "GET" and not inquiry:
        return redirect(existing)
    form = ContactForm(request.POST or None, request.FILES or None, inquiry=inquiry, initial={"body": (
        f"Hello, I am interested in {product.name}. Please send me your best price for my quantity, the "
        "delivery time and the shipping cost.") if inquiry else ""})
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        with transaction.atomic():
            conversation = existing or Conversation(
                buyer=request.user, product=product,
                kind=Conversation.Kind.INQUIRY if inquiry else Conversation.Kind.CHAT,
                subject=f"{'Inquiry' if inquiry else 'Chat'}: {product.name}"[:150])
            if existing is None:
                conversation.snapshot(request.user, product)
                conversation.save()
            if data.get("quantity"):
                conversation.quantity = data["quantity"]
                conversation.save(update_fields=["quantity"])
            body = data["body"]
            if data.get("quantity"):
                body = f"Quantity: {data['quantity']:,} {product.get_unit_display()}s\n\n{body}"
            conversation.add_message(request.user, body, from_buyer=True, attachment=data.get("attachment"))
        messages.success(request, "Your message was sent. The reply will appear here and under My account → Messages.")
        return redirect(conversation)
    return render(request, "marketplace/contact.html", tab_context(
        request, "messages", form=form, product=product, inquiry=inquiry, existing=existing))


@login_required
def inbox(request):
    box = request.GET.get("box", "buying")
    if box == "selling" and answers_for_store(request.user):
        found = Conversation.objects.exclude(buyer=request.user)
        unread = Count("messages", filter=Q(messages__from_buyer=True) & (
            Q(seller_seen_at__isnull=True) | Q(messages__created_at__gt=F("seller_seen_at"))))
    else:
        box, found = "buying", Conversation.objects.filter(buyer=request.user)
        unread = Count("messages", filter=Q(messages__from_buyer=False) & (
            Q(buyer_seen_at__isnull=True) | Q(messages__created_at__gt=F("buyer_seen_at"))))
    term = (request.GET.get("q") or "").strip()[:80]
    if term:
        found = found.filter(Q(product_name__icontains=term) | Q(subject__icontains=term)
                             | Q(buyer_name__icontains=term))
    found = found.select_related("product", "buyer").annotate(unread=unread)
    page = Paginator(found, 30).get_page(request.GET.get("page"))
    for c in page:  # at most 30 per page
        c.last = c.messages.order_by("-created_at", "-id").first()
    return render(request, "marketplace/inbox.html", tab_context(request, "messages", page=page, box=box, term=term))


def conversation_for(user, pk):
    """(conversation, side) for someone allowed in it; side is "buyer" or "staff". 404 otherwise."""
    conversation = get_object_or_404(Conversation.objects.select_related("product", "buyer"), pk=pk)
    if conversation.buyer_id == user.pk:
        return conversation, "buyer"
    if user.is_staff and (user.is_superuser or user.has_perm("marketplace.view_conversation")
                          or conversation.assigned_to_id == user.pk or answers_for_store(user)):
        return conversation, "staff"
    raise Http404


SEEN_FIELD = {"buyer": "buyer_seen_at", "staff": "staff_seen_at"}


def can_reply(user, conversation, side):
    if side == "buyer":
        return True
    return answers_for_store(user) or conversation.assigned_to_id == user.pk


@login_required
@ratelimit("message", 60, 3600)
def thread(request, pk):
    conversation, side = conversation_for(request.user, pk)
    as_buyer = side == "buyer"
    seen_field = SEEN_FIELD[side]
    replying = can_reply(request.user, conversation, side)
    form = MessageForm(request.POST or None, request.FILES or None)
    if request.method == "POST":
        if not replying:
            raise PermissionDenied
        if form.is_valid():
            conversation.add_message(request.user, form.cleaned_data["body"], from_buyer=as_buyer,
                                     by_staff=side == "staff", attachment=form.cleaned_data.get("attachment"))
            return redirect(conversation)
    mark_seen(conversation, request.user, seen_field)
    chat = list(conversation.messages.select_related("sender"))
    for m in chat:
        m.mine = m.from_buyer == as_buyer
        m.read = conversation.seen_by_other_side(m)
    return render(request, "marketplace/thread.html", tab_context(
        request, "messages", conversation=conversation, as_buyer=as_buyer, side=side, form=form, chat=chat,
        replying=replying, last_id=chat[-1].pk if chat else 0))


@login_required
def thread_updates(request, pk):
    """Polling (every few seconds while a conversation is open): messages newer than ?after, as HTML."""
    conversation, side = conversation_for(request.user, pk)
    after = int(request.GET.get("after", 0)) if str(request.GET.get("after", "0")).isdigit() else 0
    new = list(conversation.messages.filter(pk__gt=after).select_related("sender"))
    as_buyer = side == "buyer"
    if new:
        mark_seen(conversation, request.user, SEEN_FIELD[side])
    for m in new:
        m.mine = m.from_buyer == as_buyer
        m.read = conversation.seen_by_other_side(m)
    html = render_to_string("marketplace/_messages.html", {"chat": new, "conversation": conversation}, request)
    return JsonResponse({"html": html, "last": new[-1].pk if new else after, "status": conversation.status,
                         "read_upto": [m.pk for m in conversation.messages.filter(from_buyer=as_buyer)
                                       if conversation.seen_by_other_side(m)][-1:]})


@login_required
def counts(request):
    """Polling for badges: unread messages and unread notifications."""
    return JsonResponse({"unread": unread_count(request.user), "notes": MessageNotification.objects.filter(
        user=request.user, read_at__isnull=True).count()})


@login_required
def notifications(request):
    """Notification history: new inquiries, messages and replies."""
    found = MessageNotification.objects.filter(user=request.user).select_related("conversation")
    page = Paginator(found, 40).get_page(request.GET.get("page"))
    html = render(request, "marketplace/notifications.html", tab_context(request, "messages", page=page))
    if request.GET.get("read") != "keep":
        MessageNotification.objects.filter(user=request.user, read_at__isnull=True).update(read_at=timezone.now())
    return html


@login_required
def attachment(request, pk):
    """A message attachment, only for the people in that conversation. Never cached, never sniffed."""
    message = get_object_or_404(Message.objects.exclude(attachment=""), pk=pk)
    conversation_for(request.user, message.conversation_id)
    try:
        handle = message.attachment.open("rb")
    except (FileNotFoundError, OSError):
        raise Http404
    response = FileResponse(handle, as_attachment=not message.is_image, filename=message.attachment_name or None)
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; sandbox"
    return response


# ---------------------------------------------------------------------------------------------------------------
# Quotation requests (RFQ)
# ---------------------------------------------------------------------------------------------------------------

@login_required
@ratelimit("rfq", 10, 3600)
def rfq_new(request):
    product = None
    if slug := request.GET.get("product") or request.POST.get("product"):
        product = get_object_or_404(Product.objects.visible(), slug=slug)
    initial = {"unit": product.unit, "quantity": max(product.moq, 100), "title": product.name} if product else {}
    form = RFQForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        rfq = form.save(commit=False)
        rfq.buyer, rfq.product, rfq.open_to_all = request.user, product, product is None
        rfq.save()
        messages.success(request, "Your request was sent. Our quote will appear here.")
        return redirect(rfq)
    return render(request, "marketplace/rfq_form.html", tab_context(request, "rfq", form=form, product=product))


def store_rfqs(user):
    """Requests staff answer for the store (never their own requests as a customer)."""
    if not answers_for_store(user):
        return QuotationRequest.objects.none()
    return QuotationRequest.objects.exclude(buyer=user)


@login_required
def rfqs(request):
    box = request.GET.get("box", "buying")
    if box == "selling" and answers_for_store(request.user):
        found = store_rfqs(request.user).filter(status=QuotationRequest.Status.OPEN)
    else:
        box, found = "buying", QuotationRequest.objects.filter(buyer=request.user)
    found = found.select_related("product").annotate(n=Count("quotes"), best=Min("quotes__unit_price"))
    page = Paginator(found, 30).get_page(request.GET.get("page"))
    return render(request, "marketplace/rfqs.html", tab_context(request, "rfq", page=page, box=box))


@login_required
@ratelimit("quote", 30, 3600)
def rfq(request, pk):
    request_ = get_object_or_404(QuotationRequest.objects.select_related("product", "buyer"), pk=pk)
    if request_.buyer_id == request.user.pk:
        return render(request, "marketplace/rfq.html", tab_context(
            request, "rfq", rfq=request_, as_buyer=True, quotes=request_.quotes.all()))
    if not store_rfqs(request.user).filter(pk=pk).exists():
        raise Http404
    quote = request_.quotes.filter(from_name="").first()
    form = QuoteForm(request.POST or None, instance=quote)
    if request.method == "POST":
        if request_.status != QuotationRequest.Status.OPEN:
            messages.error(request, "This request is closed.")
        elif quote and quote.accepted:
            messages.error(request, "The buyer has accepted this quote, so it can no longer be changed.")
        elif form.is_valid():
            item = form.save(commit=False)
            item.rfq, item.from_name, item.author = request_, "", request.user
            try:
                item.save()
            except IntegrityError:
                messages.error(request, "A quote was already sent. Please refresh the page.")
                return redirect(request_)
            messages.success(request, "Your quote was sent to the buyer.")
            return redirect(request_)
    return render(request, "marketplace/rfq.html", tab_context(
        request, "rfq", rfq=request_, as_buyer=False, form=form, quote=quote))


@require_POST
@login_required
def rfq_close(request, pk):
    request_ = get_object_or_404(QuotationRequest, pk=pk, buyer=request.user)
    request_.status = QuotationRequest.Status.CLOSED
    request_.save(update_fields=["status"])
    messages.success(request, "The request was closed.")
    return redirect(request_)


@require_POST
@login_required
def quote_accept(request, pk):
    """The customer accepts the quote: the request closes and a conversation with the store opens."""
    quote = get_object_or_404(Quote.objects.select_related("rfq"), pk=pk, rfq__buyer=request.user)
    rfq_ = quote.rfq
    if rfq_.status != QuotationRequest.Status.OPEN:
        messages.error(request, "This request is already closed.")
        return redirect(rfq_)
    with transaction.atomic():
        quote.accepted = True
        quote.save(update_fields=["accepted"])
        rfq_.status = QuotationRequest.Status.CLOSED
        rfq_.save(update_fields=["status"])
        conversation = Conversation(
            buyer=request.user, product=rfq_.product, kind=Conversation.Kind.INQUIRY,
            subject=f"Accepted quote: {rfq_.title}"[:150], quantity=rfq_.quantity)
        conversation.snapshot(request.user, rfq_.product)
        conversation.save()
        conversation.add_message(request.user, from_buyer=True, body=(
            f"I accept your quote for \"{rfq_.title}\": {rfq_.quantity:,} {rfq_.unit}s at BDT {quote.unit_price} "
            f"each (BDT {quote.total}), ready in {quote.lead_time_days} days. Please confirm the next steps."))
    messages.success(request, "Quote accepted. We will confirm the next steps in this conversation.")
    return redirect(conversation)


# ---------------------------------------------------------------------------------------------------------------
# Sample requests
# ---------------------------------------------------------------------------------------------------------------

@login_required
@ratelimit("sample", 10, 3600)
def sample_new(request, slug):
    product = get_object_or_404(Product.objects.visible().prefetch_related(
        "variants__color", "variants__size"), slug=slug)
    if not product.offers_samples:
        messages.info(request, "Samples of this product are not available.")
        return redirect(product)
    address = request.user.addresses.first() if hasattr(request.user, "addresses") else None
    initial = {"phone": getattr(request.user, "phone", "") or (address.phone if address else ""),
               "address": f"{address.address}, {address.area}, {address.district}" if address else ""}
    form = SampleForm(request.POST or None, product=product, initial=initial)
    if request.method == "POST" and form.is_valid():
        sample = form.save(commit=False)
        variant = form.cleaned_data.get("variant") or product.single_variant
        sample.buyer, sample.product, sample.variant = request.user, product, variant
        sample.product_name, sample.options = product.name, variant.label if variant else ""
        sample.unit_price = product.sample_price
        sample.save()
        messages.success(request, "Sample request sent. We will confirm the total and how to pay.")
        return redirect("marketplace:samples")
    return render(request, "marketplace/sample_form.html", tab_context(request, "samples", form=form, product=product))


@login_required
def samples(request):
    box = request.GET.get("box", "buying")
    if box == "selling" and answers_for_store(request.user):
        found = SampleRequest.objects.exclude(buyer=request.user).select_related("buyer")
    else:
        box, found = "buying", SampleRequest.objects.filter(buyer=request.user)
    page = Paginator(found.select_related("product"), 30).get_page(request.GET.get("page"))
    return render(request, "marketplace/samples.html", tab_context(request, "samples", page=page, box=box))


@login_required
@ratelimit("sample-update", 60, 3600)
def sample(request, pk):
    item = get_object_or_404(SampleRequest.objects.select_related("product", "buyer"), pk=pk)
    as_buyer = item.buyer_id == request.user.pk
    if not as_buyer and not answers_for_store(request.user):
        raise Http404
    form = None if as_buyer else SampleUpdateForm(request.POST or None, sample=item)
    if request.method == "POST":
        if as_buyer:
            if "cancel" in request.POST and item.status == SampleRequest.Status.REQUESTED:
                item.status = SampleRequest.Status.CANCELLED
                item.save(update_fields=["status", "updated_at"])
                messages.success(request, "Sample request cancelled.")
            return redirect("marketplace:sample", pk)
        if not item.next_statuses:
            raise PermissionDenied
        if form.is_valid():
            item.status, item.seller_note = form.cleaned_data["status"], form.cleaned_data["seller_note"]
            item.save(update_fields=["status", "seller_note", "updated_at"])
            messages.success(request, f"Sample request marked {item.get_status_display().lower()}.")
            return redirect("marketplace:sample", pk)
    return render(request, "marketplace/sample.html", tab_context(
        request, "samples", item=item, as_buyer=as_buyer, form=form))
