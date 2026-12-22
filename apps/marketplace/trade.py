"""Customers contacting the store: chat and product inquiries, quotation requests (RFQ) and sample requests.

Every view finds objects through the signed-in person's own records, so nobody can open someone else's
conversation, request or quote by changing a number in the address. Staff with marketplace.answer_buyers answer
for the store; they see the store side of these pages under ?box=selling.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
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

from .forms import ContactForm, MessageForm, MessageText, QuoteForm, RFQForm, SampleForm, SampleUpdateForm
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
    live = Message.objects.filter(deleted_at=None)
    count = live.filter(conversation__buyer=user, from_buyer=False).filter(unseen("buyer_seen_at")).count()
    if answers_for_store(user):
        count += live.filter(from_buyer=True).exclude(conversation__buyer=user).filter(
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


def convos(request, box):
    """(box, term, page) for the conversation list, which also stands beside an open chat."""
    if box == "selling" and answers_for_store(request.user):
        found = Conversation.objects.exclude(buyer=request.user)
        unread = Count("messages", filter=Q(messages__from_buyer=True, messages__deleted_at=None) & (
            Q(seller_seen_at__isnull=True) | Q(messages__created_at__gt=F("seller_seen_at"))))
    else:
        box, found = "buying", Conversation.objects.filter(buyer=request.user)
        unread = Count("messages", filter=Q(messages__from_buyer=False, messages__deleted_at=None) & (
            Q(buyer_seen_at__isnull=True) | Q(messages__created_at__gt=F("buyer_seen_at"))))
    term = (request.GET.get("q") or "").strip()[:80]
    if term:
        found = found.filter(Q(product_name__icontains=term) | Q(subject__icontains=term)
                             | Q(buyer_name__icontains=term))
    found = found.select_related("product", "buyer").annotate(unread=unread).order_by(
        "-updated_at", "-id")  # counting drops the model's own order
    page = Paginator(found, 30).get_page(request.GET.get("page"))
    for c in page:  # at most 30 per page
        c.last = c.messages.order_by("-created_at", "-id").first()
    return box, term, page


@login_required
def inbox(request):
    box, term, page = convos(request, request.GET.get("box", "buying"))
    context = tab_context(request, "messages", page=page, box=box, term=term)
    if "list" in request.GET:  # the list refreshing itself
        context["current_id"] = int(request.GET["list"]) if request.GET["list"].isdigit() else None
        return render(request, "marketplace/_convos.html", context)
    return render(request, "marketplace/inbox.html", context)


def conversation_for(user, pk, as_staff=False):
    """(conversation, side) for someone allowed in it; side is "buyer" or "staff". 404 otherwise. The dashboard asks
    as staff, which matters only for a staff member who also wrote to the store as a customer."""
    conversation = get_object_or_404(Conversation.objects.select_related("product", "buyer"), pk=pk)
    if conversation.buyer_id == user.pk and not as_staff:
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


def present(conversation, chat, user, side):
    """What the message template needs to know, the same for customers and staff."""
    replying = can_reply(user, conversation, side)
    for m in chat:
        m.mine = m.from_buyer if side == "buyer" else not m.from_buyer and m.by_staff
        m.own = m.sender_id == user.pk and m.mine
        m.can_change = m.own and replying and not m.deleted_at
        m.read = conversation.seen_by_other_side(m)
    return chat


def see_new(conversation, user, side):
    """Mark the other side's messages seen, only when there are any (a quiet chat writes nothing)."""
    seen = getattr(conversation, SEEN_FIELD[side])
    waiting = conversation.messages.filter(from_buyer=side == "staff", **({"created_at__gt": seen} if seen else {}))
    if waiting.exists() or MessageNotification.objects.filter(
            user=user, conversation=conversation, read_at__isnull=True).exists():
        mark_seen(conversation, user, SEEN_FIELD[side])


def updates(request, conversation, side, after, since):
    """Everything an open chat needs to catch up: messages newer than `after`, older ones edited or deleted after
    revision `since`, read receipts, the status and the reader's unread count."""
    conversation.refresh_from_db()
    revision = conversation.revision  # taken first: a change made meanwhile is sent again next time, never missed
    see_new(conversation, request.user, side)
    new = list(conversation.messages.filter(pk__gt=after).select_related("sender"))
    changed = [] if since is None else list(conversation.messages.filter(
        pk__lte=after, revision__gt=since).select_related("sender"))

    def html(chat):
        return render_to_string("marketplace/_messages.html", {
            "chat": present(conversation, chat, request.user, side), "conversation": conversation}, request)

    return {"html": html(new), "last": new[-1].pk if new else after, "revision": revision,
            "changed": [{"id": m.pk, "html": html([m])} for m in changed],
            "status": conversation.status, "status_label": conversation.get_status_display(),
            "unread": unread_count(request.user),
            "read_upto": [m.pk for m in conversation.messages.filter(from_buyer=side == "buyer")
                          if conversation.seen_by_other_side(m)][-1:]}


def number(request, name, default=0):
    value = request.GET.get(name) or request.POST.get(name) or ""
    return int(value) if value.isdigit() and len(value) < 16 else default


def wants_json(request):
    return request.headers.get("X-Requested-With") == "fetch"


def form_error(form):
    return " ".join(e for errors in form.errors.values() for e in errors)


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
            if wants_json(request):
                return JsonResponse({"ok": True, **updates(request, conversation, side, number(request, "after"),
                                                           number(request, "since", None))})
            return redirect(conversation)
        if wants_json(request):
            return JsonResponse({"ok": False, "message": form_error(form)}, status=400)
    mark_seen(conversation, request.user, seen_field)
    box, term, page = convos(request, "buying" if as_buyer else "selling")
    chat = present(conversation, list(conversation.messages.select_related("sender")), request.user, side)
    return render(request, "marketplace/thread.html", tab_context(
        request, "messages", conversation=conversation, as_buyer=as_buyer, side=side, form=form, chat=chat,
        replying=replying, last_id=chat[-1].pk if chat else 0, box=box, term=term, page=page,
        current_id=conversation.pk))


@login_required
def thread_updates(request, pk):
    """Polling (every few seconds while a conversation is open), and the answer after sending, editing or deleting."""
    conversation, side = conversation_for(request.user, pk, request.GET.get("side") == "staff")
    return JsonResponse(updates(request, conversation, side, number(request, "after"), number(request, "since", None)))


def own_message(request, pk, message_pk):
    """The message, only for the person who sent it and can still write in this conversation."""
    found = get_object_or_404(Message, pk=message_pk, conversation_id=pk)
    conversation, side = conversation_for(request.user, pk, as_staff=not found.from_buyer)
    if found.sender_id != request.user.pk or not can_reply(request.user, conversation, side):
        raise PermissionDenied
    return conversation, side, found


def record_staff_change(request, side, action, words, conversation):
    if side == "staff":  # like every other change staff make; the text itself is not copied into the log
        from apps.dashboard.audit import audit
        audit(request, action, f"{words} a message to {conversation.buyer_name}", conversation)


@require_POST
@login_required
@ratelimit("message-change", 120, 3600)
def message_edit(request, pk, message_pk):
    conversation, side, message = own_message(request, pk, message_pk)
    text = MessageText(max_length=2000, required=not message.attachment,
                       error_messages={"required": "Write something, or delete the message instead."})
    try:
        body = text.clean(request.POST.get("body", ""))
    except ValidationError as error:
        return JsonResponse({"ok": False, "message": " ".join(error.messages)}, status=400)
    before = message.edited_at
    ok = conversation.edit_message(message, body)
    if ok and message.edited_at != before:
        record_staff_change(request, side, "message_edit", "Edited", conversation)
    data = updates(request, conversation, side, number(request, "after"), number(request, "since", None))
    if not ok:
        return JsonResponse({"ok": False, "gone": True, "message": "This message was already deleted.", **data},
                            status=409)
    return JsonResponse({"ok": True, **data})


@require_POST
@login_required
@ratelimit("message-change", 120, 3600)
def message_delete(request, pk, message_pk):
    conversation, side, message = own_message(request, pk, message_pk)
    if not message.deleted_at:
        conversation.delete_message(message)
        record_staff_change(request, side, "message_delete", "Deleted", conversation)
    return JsonResponse({"ok": True, **updates(request, conversation, side, number(request, "after"),
                                               number(request, "since", None))})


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
    message = get_object_or_404(Message.objects.filter(deleted_at=None).exclude(attachment=""), pk=pk)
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
    found = found.select_related("product").annotate(n=Count("quotes"), best=Min("quotes__unit_price")).order_by(
        "-created_at", "-pk")
    page = Paginator(found, 30).get_page(request.GET.get("page"))
    return render(request, "marketplace/rfqs.html", tab_context(request, "rfq", page=page, box=box))


def send_quote(rfq_, quote, form, user):
    """The store's quote, new or changed (used here and in the dashboard). Returns (saved, what went wrong)."""
    if rfq_.status != QuotationRequest.Status.OPEN:
        return False, "This request is closed."
    if quote and quote.accepted:
        return False, "The buyer has accepted this quote, so it can no longer be changed."
    if not form.is_valid():
        return False, ""
    item = form.save(commit=False)
    item.rfq, item.from_name, item.author = rfq_, "", user
    try:
        with transaction.atomic():
            item.save()
    except IntegrityError:
        return False, "A quote was already sent. Please refresh the page."
    return True, ""


def update_sample(item, form):
    """The next step of a sample request with the message to the buyer. The form offers only the allowed steps."""
    item.status, item.seller_note = form.cleaned_data["status"], form.cleaned_data["seller_note"]
    item.save(update_fields=["status", "seller_note", "updated_at"])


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
        saved, problem = send_quote(request_, quote, form, request.user)
        if problem:
            messages.error(request, problem)
        if saved:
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
            update_sample(item, form)
            messages.success(request, f"Sample request marked {item.get_status_display().lower()}.")
            return redirect("marketplace:sample", pk)
    return render(request, "marketplace/sample.html", tab_context(
        request, "samples", item=item, as_buyer=as_buyer, form=form))
