import logging
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core import signing
from django.core.mail import EmailMessage, get_connection
from django.db import transaction
from django.db.models import Count, Exists, F, OuterRef, Q, Sum
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.cart.models import Cart
from apps.catalog.models import Product
from apps.core.models import NewsletterSubscriber
from apps.core.site import site

from .models import Campaign, Promotion, PromotionItem

log = logging.getLogger(__name__)
P = Promotion.Status


# --- Scheduled and flash sales ---

def sale_price(product, promotion):
    off = product.price * promotion.value / 100 if promotion.kind == Promotion.Kind.PERCENT else promotion.value
    return (product.price - off).quantize(Decimal("1"), ROUND_HALF_UP)


def target_products(promotion):
    """The products a sale covers, worked out when it starts: the chosen products and categories, every New Arrival,
    or every published product."""
    if promotion.scope == Promotion.Scope.NEW:
        return Product.objects.filter(status=Product.Status.ACTIVE, is_new_arrival=True)
    if promotion.scope == Promotion.Scope.ALL:
        return Product.objects.filter(status=Product.Status.ACTIVE)
    categories = list(promotion.categories.values_list("pk", flat=True))
    query = Q(pk__in=promotion.products.values("pk"))
    if categories:
        query |= Q(category__in=categories) | Q(category__parent__in=categories)
    return Product.objects.filter(query).distinct()


@transaction.atomic
def start(promotion):
    promotion = Promotion.objects.select_for_update().get(pk=promotion.pk)
    if promotion.status != P.SCHEDULED:
        return 0
    busy = set(PromotionItem.objects.filter(promotion__status=P.RUNNING).values_list("product_id", flat=True))
    applied = 0
    for product in target_products(promotion).select_for_update():
        price = sale_price(product, promotion)
        if product.pk in busy or price < 1 or (product.discount_price is not None and product.discount_price <= price):
            continue  # another sale runs, the price would be nonsense, or the product is already cheaper
        PromotionItem.objects.create(promotion=promotion, product=product, previous_discount=product.discount_price,
                                     applied_price=price)
        Product.objects.filter(pk=product.pk).update(discount_price=price, updated_at=timezone.now())
        applied += 1
    promotion.status = P.RUNNING
    promotion.save(update_fields=["status"])
    return applied


@transaction.atomic
def stop(promotion, cancelled=False):
    promotion = Promotion.objects.select_for_update().get(pk=promotion.pk)
    if promotion.status not in (P.RUNNING, P.SCHEDULED):
        return 0
    restored = 0
    for item in promotion.items.select_related("product"):
        # Leave the price alone if staff changed it by hand during the sale.
        if item.product.discount_price == item.applied_price:
            Product.objects.filter(pk=item.product_id).update(discount_price=item.previous_discount,
                                                               updated_at=timezone.now())
            restored += 1
    promotion.status = P.CANCELLED if cancelled else P.ENDED
    promotion.save(update_fields=["status"])
    return restored


def catch_up():
    """Ends the sales whose end time has passed and starts the ones whose start time has come: (ended, started).

    The background job does this every minute; pages that show or charge a price call it too, so a sale is never
    late to start or charged after it has ended when the job is not running (as with the local runserver). Ending
    comes first, so a product leaving one sale is free for the next. Two small queries when nothing is due."""
    now = timezone.now()
    ended = 0
    for promotion in Promotion.objects.filter(status__in=[P.RUNNING, P.SCHEDULED], ends_at__lte=now):
        stop(promotion)
        ended += 1
    started = 0
    for promotion in Promotion.objects.filter(status=P.SCHEDULED, starts_at__lte=now, ends_at__gt=now):
        start(promotion)
        started += 1
    return ended, started


def run_schedule():
    """Background job, every minute: start and end sales on time."""
    ended, started = catch_up()
    return f"{started} sale(s) started, {ended} ended"


# --- Email campaigns ---

def unsubscribe_link(email):
    token = signing.dumps(email.lower(), salt="unsubscribe")
    return settings.SITE_URL + reverse("marketing:unsubscribe", args=[token])


def email_from_token(token):
    try:
        return signing.loads(token, salt="unsubscribe", max_age=60 * 60 * 24 * 365)
    except signing.BadSignature:
        return None


def audience_emails(campaign):
    A = Campaign.Audience
    if campaign.audience == A.SUBSCRIBERS:
        return list(NewsletterSubscriber.objects.values_list("email", flat=True))
    customers = User.objects.filter(is_active=True, is_staff=False)
    if campaign.audience == A.VIP:
        from apps.accounts.models import CustomerProfile
        in_vip_group = CustomerProfile.customer_groups.through.objects.filter(
            customerprofile__user=OuterRef("pk"), customergroup__name__iexact="VIP")
        customers = customers.annotate(spent=Sum("orders__total", filter=~Q(orders__status__in=["awaiting_payment", "cancelled", "returned", "refunded"]))).filter(
            Q(spent__gte=site()["VIP_SPEND"]) | Exists(in_vip_group))
    elif campaign.audience == A.GROUP:
        customers = customers.filter(profile__customer_groups=campaign.group_id)
    # Account holders only get campaigns if they also subscribed to the newsletter.
    subscribed = set(NewsletterSubscriber.objects.values_list("email", flat=True))
    return [e for e in customers.values_list("email", flat=True) if e.lower() in subscribed]


def send_campaign(campaign_id, batch=50):
    campaign = Campaign.objects.get(pk=campaign_id)
    if campaign.status not in (Campaign.Status.QUEUED, Campaign.Status.SENDING):
        return "Not waiting to be sent"
    emails = sorted(set(e.lower() for e in audience_emails(campaign)))
    Campaign.objects.filter(pk=campaign.pk).update(status=Campaign.Status.SENDING, recipients=len(emails))
    sent = failed = 0
    connection = get_connection()
    brand = site()["BRAND"]["name"]
    for start_at in range(0, len(emails), batch):
        messages = [EmailMessage(campaign.subject, f"{campaign.body}\n\n--\n{brand}\nUnsubscribe: {unsubscribe_link(e)}",
                                 None, [e], connection=connection,
                                 headers={"List-Unsubscribe": f"<{unsubscribe_link(e)}>"})
                    for e in emails[start_at:start_at + batch]]
        try:
            sent += connection.send_messages(messages) or 0
        except Exception:  # keep going with the next batch
            log.exception("Campaign %s batch failed", campaign.pk)
            failed += len(messages)
        Campaign.objects.filter(pk=campaign.pk).update(sent_count=sent, failed_count=failed)
    Campaign.objects.filter(pk=campaign.pk).update(
        status=Campaign.Status.SENT if sent or not emails else Campaign.Status.FAILED, sent_at=timezone.now())
    return f"{sent} sent, {failed} failed"


def campaign_results(start, end):
    """Orders credited to campaign links (utm_campaign) and coupon codes in the period."""
    from apps.dashboard.reports import sales
    by_link = (sales(start, end).exclude(utm_campaign="").values("utm_source", "utm_campaign")
               .annotate(orders=Count("id"), value=Sum("total")).order_by("-value"))
    by_coupon = (sales(start, end).exclude(coupon_code="").values("coupon_code")
                 .annotate(orders=Count("id"), value=Sum("total"), discount=Sum("discount")).order_by("-value"))
    return list(by_link), list(by_coupon)


# --- Abandoned carts ---

def abandoned_carts(hours=2):
    """Carts with items that have not changed for a while and did not become an order."""
    cutoff = timezone.now() - timedelta(hours=hours)
    return (Cart.objects.annotate(last=F("updated_at"), lines=Count("items"),
                                  value=Sum(F("items__quantity") * F("items__variant__product__price")))
            .filter(lines__gt=0).exclude(items__updated_at__gt=cutoff).select_related("user").order_by("-updated_at"))


def remind(cart):
    """Email a signed-in customer about the items left in their bag (once per cart)."""
    if not cart.user or not cart.user.email or cart.reminded_at:
        return False
    brand = site()["BRAND"]["name"]
    items = cart.items.select_related("variant__product")
    lines = "\n".join(f"- {i.variant.product.name} x {i.quantity}" for i in items)
    EmailMessage(f"{brand}: you left something in your bag",
                 f"Hello,\n\nThese are still waiting for you:\n{lines}\n\nFinish your order: "
                 f"{settings.SITE_URL}{reverse('cart:detail')}\n\n{brand}", None, [cart.user.email]).send()
    Cart.objects.filter(pk=cart.pk).update(reminded_at=timezone.now())
    return True
