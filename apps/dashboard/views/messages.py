"""Messages centre: every product conversation between customers and the store, with the product beside the chat.

Who sees what:
- Super Admin and staff with marketplace.view_conversation: every conversation.
- Staff who answer customers (marketplace.answer_buyers): every conversation.
- Anyone a conversation is assigned to: that conversation.
Replying, resolving and assigning need marketplace.answer_buyers (or being the assignee, for replies).
"""
from datetime import timedelta

from django.contrib import messages as flash
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, F, Q
from django.db.models.functions import TruncDate, TruncMonth
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.catalog.models import Product
from apps.marketplace.forms import MessageForm
from apps.marketplace.models import Conversation, Message, MessageNotification, answering_staff
from apps.marketplace.trade import form_error, mark_seen, number, present, updates, wants_json

from ..access import staff
from ..audit import audit
from ..common import page

FILTERS = [("all", "All"), ("unread", "Unread"), ("read", "Read"), ("pending", "Awaiting reply"),
           ("replied", "Replied"), ("resolved", "Resolved"), ("mine", "Assigned to me")]


def sees_all(user):
    return user.is_superuser or user.has_perm("marketplace.view_conversation")


def answers(user):
    return user.is_superuser or user.has_perm("marketplace.answer_buyers")


def visible(user):
    if sees_all(user):
        return Conversation.objects.all()
    if answers(user):
        return Conversation.objects.all()
    return Conversation.objects.filter(assigned_to=user)


def unread_q():
    """Buyer messages newer than the last time staff opened the conversation."""
    return Q(messages__from_buyer=True, messages__deleted_at=None) & (
        Q(staff_seen_at__isnull=True) | Q(messages__created_at__gt=F("staff_seen_at")))


def waiting_count(user):
    """Open conversations where the buyer is waiting, for the sidebar badge and notifications."""
    if not (sees_all(user) or answers(user)):
        return 0
    # Shown on every dashboard page, so it is cached briefly; saving any conversation starts a new count.
    from django.core.cache import cache
    from apps.marketplace.models import WAITING_VERSION_KEY
    key = f"dash:waiting:{user.pk}:{cache.get(WAITING_VERSION_KEY, 0)}"
    count = cache.get(key)
    if count is None:
        count = visible(user).filter(status=Conversation.Status.OPEN, last_from_buyer=True).count()
        cache.set(key, count, 30)
    return count


def stats(found):
    day = timezone.now() - timedelta(days=1)
    return {
        "total": found.count(),
        "unread": Message.objects.filter(conversation__in=found, from_buyer=True, deleted_at=None).filter(
            Q(conversation__staff_seen_at__isnull=True) | Q(created_at__gt=F("conversation__staff_seen_at"))).count(),
        "new": found.filter(first_response_at__isnull=True, status=Conversation.Status.OPEN).count(),
        "waiting": found.filter(status=Conversation.Status.OPEN, last_from_buyer=True).count(),
        "active": found.filter(updated_at__gte=day).count(),
    }


def check_access(request):
    user = request.user
    if not (sees_all(user) or answers(user) or Conversation.objects.filter(assigned_to=user).exists()):
        raise PermissionDenied


@staff()
def centre(request):
    check_access(request)
    user = request.user
    base = visible(user)
    found = base.select_related("buyer", "product", "assigned_to").annotate(
        unread=Count("messages", filter=unread_q())).order_by("-updated_at", "-id")
    state = request.GET.get("state", "all")
    if state == "unread":
        found = found.filter(unread__gt=0)
    elif state == "read":
        found = found.filter(unread=0)
    elif state == "pending":
        found = found.filter(status=Conversation.Status.OPEN, last_from_buyer=True)
    elif state == "replied":
        found = found.filter(status=Conversation.Status.OPEN, last_from_buyer=False)
    elif state == "resolved":
        found = found.filter(status=Conversation.Status.RESOLVED)
    elif state == "mine":
        found = found.filter(assigned_to=user)
    else:
        state = "all"
    term = (request.GET.get("q") or "").strip()[:80]
    if term:
        found = found.filter(Q(buyer_name__icontains=term) | Q(buyer_email__icontains=term)
                             | Q(product_name__icontains=term) | Q(product_sku__icontains=term)
                             | Q(subject__icontains=term))
    listing = Paginator(found, 25).get_page(request.GET.get("page"))
    for c in listing:
        c.last = c.messages.order_by("-created_at", "-id").first()
    query = request.GET.copy()
    query.pop("c", None)
    query.pop("list", None)
    if "list" in request.GET:  # the list and the numbers above it refreshing themselves
        return render(request, "dashboard/_message_list.html", {
            "listing": listing, "state": state, "term": term, "stats": stats(base), "query": query.urlencode(),
            "current_id": number(request, "list", None), "waiting": waiting_count(user)})

    current, chat, form, tiers, product, product_text = None, [], None, [], None, ""
    if pk := request.GET.get("c"):
        current = get_object_or_404(base.select_related("buyer", "product", "assigned_to"),
                                    pk=pk if str(pk).isdigit() else 0)
        mark_seen(current, user, "staff_seen_at")
        chat = present(current, list(current.messages.select_related("sender")), user, "staff")
        for c in listing:
            if c.pk == current.pk:
                c.unread = 0  # it is open now
        form = MessageForm()
        product = current.product and Product.objects.prefetch_related("price_tiers", "images").filter(
            pk=current.product_id).first()
        tiers = product.tier_rows if product else []
        product_text = product_summary(request, current, product, tiers)
    return page(request, "dashboard/messages.html", "messages", "Messages", {
        "listing": listing, "state": state, "term": term, "filters": FILTERS, "stats": stats(base),
        "current": current, "current_id": current and current.pk, "chat": chat, "form": form,
        "orders": current.buyer.orders.only("pk", "number", "created_at", "status", "total")[:4]
        if current and user.has_perm("orders.view_order") else None,
        "product": product, "tiers": tiers, "product_text": product_text,
        "can_reply": current is not None and (answers(user) or current.assigned_to_id == user.pk),
        "can_manage": answers(user), "staff_list": answering_staff().order_by("first_name", "email"),
        "query": query.urlencode(), "last_id": chat[-1].pk if chat else 0,
        "can_view_customer": user.has_perm("accounts.view_user")},
        [("Messages", None)])


def product_summary(request, conversation, product, tiers):
    """Text for the "Product details" button: what the buyer needs to know, from the live product."""
    if not conversation.product_name:
        return ""
    lines = [product.name if product else conversation.product_name]
    price = product.current_price if product else conversation.product_price
    if price is not None:
        lines.append(f"Price: BDT {price:,.2f} per {product.get_unit_display() if product else 'piece'}")
    if len(tiers) > 1:
        lines.append("Wholesale: " + "; ".join(f"{label}: BDT {p:,.2f}" for label, p in tiers))
    moq = product.moq if product else conversation.product_moq
    if moq:
        lines.append(f"Minimum order: {moq}")
    if product:
        lines.append(f"In stock: {product.stock}")
        lines.append(request.build_absolute_uri(product.get_absolute_url()))
    return "\n".join(lines)


def conversation_or_404(request, pk):
    check_access(request)
    return get_object_or_404(visible(request.user), pk=pk)


def back(conversation, request):
    return redirect(f"{reverse('dashboard:messages')}?{request.POST.get('query', '')}&c={conversation.pk}".replace("?&", "?"))


@require_POST
@staff()
def reply(request, pk):
    conversation = conversation_or_404(request, pk)
    if not (answers(request.user) or conversation.assigned_to_id == request.user.pk):
        raise PermissionDenied
    form = MessageForm(request.POST, request.FILES)
    if form.is_valid():
        conversation.add_message(request.user, form.cleaned_data["body"], from_buyer=False, by_staff=True,
                                 attachment=form.cleaned_data.get("attachment"))
        if wants_json(request):
            return JsonResponse({"ok": True, **updates(request, conversation, "staff", number(request, "after"),
                                                       number(request, "since", None))})
        flash.success(request, "Reply sent. The buyer sees it under My account → Messages.")
    elif wants_json(request):
        return JsonResponse({"ok": False, "message": form_error(form)}, status=400)
    else:
        flash.error(request, form_error(form))
    return back(conversation, request)


@require_POST
@staff("marketplace.answer_buyers")
def action(request, pk):
    conversation = conversation_or_404(request, pk)
    what = request.POST.get("action")
    if what == "resolve" and conversation.status == Conversation.Status.OPEN:
        conversation.status, conversation.resolved_at = Conversation.Status.RESOLVED, timezone.now()
        conversation.save(update_fields=["status", "resolved_at"])
        audit(request, "conversation_resolve", f"Resolved conversation with {conversation.buyer_name}", conversation)
        flash.success(request, "Marked resolved. A new message from the buyer opens it again.")
    elif what == "reopen" and conversation.status == Conversation.Status.RESOLVED:
        conversation.status, conversation.resolved_at = Conversation.Status.OPEN, None
        conversation.save(update_fields=["status", "resolved_at"])
        audit(request, "conversation_reopen", f"Reopened conversation with {conversation.buyer_name}", conversation)
        flash.success(request, "Conversation reopened.")
    elif what == "assign":
        pk_ = request.POST.get("staff", "")
        person = answering_staff().filter(pk=pk_).first() if pk_.isdigit() else None
        if pk_ and person is None:
            flash.error(request, "Choose a staff member who can answer buyers.")
            return back(conversation, request)
        conversation.assigned_to = person
        conversation.save(update_fields=["assigned_to"])
        if person and person != request.user:
            MessageNotification.objects.create(
                user=person, conversation=conversation, kind=MessageNotification.Kind.MESSAGE,
                text=f"Assigned to you: {conversation.product_name or conversation.subject}"[:200])
        audit(request, "conversation_assign",
              f"Assigned conversation with {conversation.buyer_name} to {person.email if person else 'nobody'}",
              conversation)
        flash.success(request, f"Assigned to {person.get_full_name() or person.email}." if person else "Unassigned.")
    return back(conversation, request)


def response_hours(found):
    """Average hours from a conversation starting to its first reply, over conversations that have one."""
    pairs = found.filter(first_response_at__isnull=False).values_list("created_at", "first_response_at")
    spans = [(answered - started).total_seconds() for started, answered in pairs if answered >= started]
    return round(sum(spans) / len(spans) / 3600, 1) if spans else None


@staff()
def analytics(request):
    check_access(request)
    found = visible(request.user)
    today = timezone.localdate()
    start_day = today - timedelta(days=13)
    daily = {row["day"]: row["n"] for row in found.filter(created_at__date__gte=start_day).annotate(
        day=TruncDate("created_at")).values("day").annotate(n=Count("pk"))}
    days = [(start_day + timedelta(days=i), daily.get(start_day + timedelta(days=i), 0)) for i in range(14)]
    first_month = (today.replace(day=1) - timedelta(days=330)).replace(day=1)
    monthly = list(found.filter(created_at__date__gte=first_month).annotate(month=TruncMonth("created_at"))
                   .values("month").annotate(n=Count("pk")).order_by("month"))
    peak = max([n for _, n in days] + [1])
    return page(request, "dashboard/message_analytics.html", "messages", "Inquiry analytics", {
        "total": found.count(), "inquiries": found.filter(kind=Conversation.Kind.INQUIRY).count(),
        "today": daily.get(today, 0), "this_month": found.filter(created_at__date__gte=today.replace(day=1)).count(),
        "days": [(d, n, round(n * 100 / peak)) for d, n in days], "monthly": monthly,
        "response_hours": response_hours(found),
        "unanswered": found.filter(first_response_at__isnull=True).count(),
        "waiting": found.filter(status=Conversation.Status.OPEN, last_from_buyer=True).count(),
        "resolved": found.filter(status=Conversation.Status.RESOLVED).count()},
        [("Messages", reverse("dashboard:messages")), ("Analytics", None)])
