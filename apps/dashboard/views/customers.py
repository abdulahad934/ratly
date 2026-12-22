from datetime import timedelta

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Exists, Max, OuterRef, Q, Sum
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.models import CustomerGroup, CustomerNote, CustomerProfile, User
from apps.cart.models import Cart
from apps.core.site import site
from apps.marketing.services import abandoned_carts, remind
from apps.marketplace.models import Conversation

from ..access import staff
from ..audit import audit
from ..common import link, money, muted, page, records
from ..exports import respond
from ..filters import get, paginate, sorted_by
from ..reports import NOT_SALES
from .requests import messages_url

SEGMENTS = [("vip", "VIP"), ("repeat", "Repeat buyers (2+ orders)"), ("new", "One order"), ("none", "No orders yet"),
            ("inactive", "No order in 6 months"), ("blocked", "Blocked"), ("cod_blocked", "No cash on delivery")]


def with_totals(qs):
    sold = ~Q(orders__status__in=NOT_SALES)
    return qs.annotate(order_count=Count("orders", filter=sold), spent=Sum("orders__total", filter=sold),
                       last_order=Max("orders__created_at"))


def segment_filter(qs, segment):
    vip = site()["VIP_SPEND"]
    half_year = timezone.now() - timedelta(days=182)
    return {
        "vip": lambda: qs.filter(Q(spent__gte=vip) | Exists(CustomerProfile.customer_groups.through.objects.filter(
            customerprofile__user=OuterRef("pk"), customergroup__name__iexact="VIP"))),
        "repeat": lambda: qs.filter(order_count__gte=2),
        "new": lambda: qs.filter(order_count=1),
        "none": lambda: qs.filter(order_count=0),
        "inactive": lambda: qs.filter(last_order__lt=half_year),
        "blocked": lambda: qs.filter(is_active=False),
        "cod_blocked": lambda: qs.filter(profile__cod_blocked=True),
    }.get(segment, lambda: qs)()


@staff("accounts.view_user")
def customers(request):
    term, segment, group = get(request.GET, "q"), get(request.GET, "segment"), get(request.GET, "group")
    found = User.objects.filter(is_staff=False).select_related("profile")
    if group.isdecimal():  # before the totals, so the join cannot repeat order rows
        found = found.filter(profile__customer_groups=group)
    found = with_totals(found)
    if term:
        found = found.filter(Q(email__icontains=term) | Q(first_name__icontains=term) | Q(last_name__icontains=term)
                             | Q(profile__phone__icontains=term))
    found = segment_filter(found, segment)
    found, sort = sorted_by(found, request.GET, {"joined": "date_joined", "orders": "order_count", "spent": "spent",
                                                 "last": "last_order"}, ["-date_joined"])
    if fmt := get(request.GET, "export"):
        if not request.user.has_perm("dashboard.export_customers"):
            raise PermissionDenied
        return respond(request, "dataset", "customers", request.GET.dict(), fmt) or redirect("dashboard:downloads")
    vip = site()["VIP_SPEND"]
    listing = paginate(found, request.GET)
    talked = set(Conversation.objects.filter(buyer__in=[c.pk for c in listing]).values_list("buyer_id", flat=True)) \
        if request.user.has_perm("marketplace.view_conversation") else set()
    return page(request, "dashboard/customers.html", "customers", "Customers", {
        "page": listing, "talked": talked, "sort": sort, "segments": SEGMENTS, "vip": vip,
        "groups": CustomerGroup.objects.all(), "params": request.GET,
        "can_export": request.user.has_perm("dashboard.export_customers")}, [("Customers", None)])


@staff("accounts.view_user")
def customer_detail(request, pk):
    customer = get_object_or_404(with_totals(User.objects.all()), pk=pk)  # staff can be shoppers too
    profile, _ = CustomerProfile.objects.get_or_create(user=customer)
    orders = customer.orders.all()[:50]
    return page(request, "dashboard/customer_detail.html", "customers", customer.get_full_name() or customer.label, {
        "customer": customer, "profile": profile, "messages_url": messages_url(request, customer), "orders": orders, "addresses": customer.addresses.all(),
        "notes": CustomerNote.objects.filter(user=customer).select_related("created_by")[:50],
        "groups": CustomerGroup.objects.all(), "member_of": set(profile.customer_groups.values_list("pk", flat=True)),
        "is_vip": (customer.spent or 0) >= site()["VIP_SPEND"],
        "average": (customer.spent / customer.order_count) if customer.order_count else None},
        [("Customers", reverse("dashboard:customers")), (customer.get_full_name() or customer.label, None)])


@require_POST
@staff("accounts.view_user")
def customer_action(request, pk):
    customer = get_object_or_404(User, pk=pk, is_staff=False)
    profile, _ = CustomerProfile.objects.get_or_create(user=customer)
    action = request.POST.get("action")
    user = request.user
    if action == "note" and user.has_perm("accounts.add_customernote"):
        text = request.POST.get("text", "").strip()[:500]
        if text:
            CustomerNote.objects.create(user=customer, text=text, created_by=user)
            audit(request, "customer_note", f"Note on customer {customer.label}", customer)
    elif action == "toggle" and user.has_perm("accounts.change_user"):
        customer.is_active = not customer.is_active
        customer.save(update_fields=["is_active"])
        audit(request, "customer_block", f"{'Unblocked' if customer.is_active else 'Blocked'} {customer.label}", customer)
        messages.success(request, "Account enabled." if customer.is_active else "Account blocked: they cannot sign in.")
    elif action == "cod" and user.has_perm("accounts.change_customerprofile"):
        profile.cod_blocked = not profile.cod_blocked
        profile.save(update_fields=["cod_blocked"])
        audit(request, "customer_cod", f"Cash on delivery {'blocked' if profile.cod_blocked else 'allowed'} for "
                                       f"{customer.label}", customer)
        messages.success(request, "Cash on delivery is now off for this customer." if profile.cod_blocked
                         else "Cash on delivery is allowed again.")
    elif action == "groups" and user.has_perm("accounts.change_customerprofile"):
        chosen = [g for g in request.POST.getlist("groups") if g.isdecimal()]
        profile.customer_groups.set(CustomerGroup.objects.filter(pk__in=chosen))
        audit(request, "customer_groups", f"Groups changed for {customer.label}", customer)
        messages.success(request, "Groups saved.")
    else:
        raise PermissionDenied
    return redirect("dashboard:customer", pk)


@staff("cart.view_cart")
def abandoned(request):
    found = abandoned_carts()
    can_email = request.user.has_perm("marketing.add_campaign")
    since = timezone.now() - timedelta(days=30)
    recovered = Cart.objects.filter(reminded_at__gte=since, user__orders__created_at__gt=since).distinct().count()
    return records(
        request, active="abandoned", title="Abandoned carts",
        empty="No abandoned bags right now.", queryset=found,
        columns=[("Customer", None, ""), ("Items", None, "r"), ("Value", None, "r"), ("Last change", None, ""),
                 ("Reminder", None, "")],
        row=lambda c: [link(c.user.label, reverse("dashboard:customer", args=[c.user_id])) if c.user_id
                       else muted("Guest (no contact details)"), c.lines, money(c.value or 0), c.updated_at,
                       c.reminded_at or ({"post": reverse("dashboard:abandoned_remind", args=[c.pk]),
                                          "label": "Send reminder"} if c.user_id and can_email else "-")],
        intro=f"Bags with items that were left for over 2 hours. Signed-in customers can get one reminder email. "
              f"{recovered} reminded customer(s) ordered in the last 30 days.")


@require_POST
@staff("marketing.add_campaign")
def abandoned_remind(request, pk):
    cart = get_object_or_404(Cart.objects.select_related("user"), pk=pk)
    if remind(cart):
        audit(request, "cart_reminder", f"Sent a bag reminder to {cart.user.email}")
        messages.success(request, "Reminder sent.")
    else:
        messages.error(request, "A reminder was already sent, or this is a guest bag.")
    return redirect("dashboard:abandoned")
