import logging
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from apps.orders.models import Order
from apps.orders.services import OrderError, add_event, change_status

from . import gateways
from .gateways import CourierError
from .models import CourierSettlement, Shipment

log = logging.getLogger(__name__)
BOOKABLE = [Order.Status.CONFIRMED, Order.Status.PROCESSING, Order.Status.PACKED]


def amount_to_collect(order):
    """Cash the courier must collect: nothing if the order was paid online."""
    return Decimal(0) if order.payment_status == Order.PaymentStatus.PAID else order.total


def book(order, courier, options, user, mark_shipped=True):
    if order.status not in BOOKABLE:
        raise CourierError("Only confirmed, prepared or packed orders can be sent to a courier.")
    if order.shipments.exclude(status__in=[Shipment.Status.CANCELLED, Shipment.Status.RETURNED]).exists():
        raise CourierError("This order already has a parcel booked.")
    gateway = gateways.get_gateway(courier)
    if not gateway.is_configured:
        raise CourierError(f"{gateway.name} is not set up yet: add {', '.join(gateway.missing)} to the .env file.")
    cod = amount_to_collect(order)
    result = gateway.book(order, cod, options)  # the network call happens outside any database lock
    charge = _money(result.charge) if result.charge not in (None, "") else _money(options.get("charge"))
    with transaction.atomic():
        shipment = Shipment.objects.create(
            order=order, courier=courier, consignment_id=result.consignment_id, tracking_code=result.tracking_code,
            courier_status=result.courier_status, cod_amount=cod, charge=charge, booked_by=user)
        add_event(order, f"Parcel booked with {gateway.name}"
                  + (f", tracking {shipment.tracking_code}" if shipment.tracking_code else ""), user, public=False)
        if mark_shipped:
            try:
                change_status(order, Order.Status.SHIPPED, user)
            except OrderError as exc:  # someone changed the order a moment ago; the booking still stands
                add_event(order, f"Booked, but not marked shipped: {exc}", user, public=False)
    return shipment


def _money(value):
    try:
        return max(Decimal(str(value or 0)), Decimal(0)).quantize(Decimal("0.01"))
    except InvalidOperation:
        return Decimal(0)


def sync(shipment):
    """Ask the courier about one parcel and move the order on when it was delivered."""
    gateway = gateways.get_gateway(shipment.courier)
    if shipment.courier == "manual" or not gateway.is_configured or not shipment.consignment_id:
        return False
    words, meaning = gateway.status(shipment)
    with transaction.atomic():
        shipment = Shipment.objects.select_for_update().select_related("order").get(pk=shipment.pk)
        shipment.courier_status, shipment.synced_at = words[:80], timezone.now()
        status_for = {"delivered": Shipment.Status.DELIVERED, "returning": Shipment.Status.RETURNING,
                      "returned": Shipment.Status.RETURNED, "cancelled": Shipment.Status.CANCELLED,
                      "in_transit": Shipment.Status.IN_TRANSIT}
        new = status_for.get(meaning)
        changed = new and new != shipment.status
        if changed:
            shipment.status = new
        shipment.save()
        order = shipment.order
        if changed and new == Shipment.Status.DELIVERED and order.status == Order.Status.SHIPPED:
            change_status(order, Order.Status.DELIVERED, text=f"Delivered ({gateway.name})")
        elif changed and new in (Shipment.Status.RETURNING, Shipment.Status.RETURNED, Shipment.Status.CANCELLED):
            add_event(order, f"{gateway.name} reports: {words}. Check the parcel and mark the order returned "
                             "when it is back.", public=False)
    return bool(changed)


def sync_open(limit=200):
    """Background job: refresh parcels that are still moving."""
    updated = failed = 0
    for shipment in Shipment.objects.filter(status__in=[Shipment.Status.BOOKED, Shipment.Status.IN_TRANSIT,
                                                        Shipment.Status.RETURNING]).exclude(courier="manual")[:limit]:
        try:
            updated += sync(shipment)
        except (CourierError, OrderError) as exc:
            failed += 1
            log.warning("Could not check %s: %s", shipment, exc)
    return f"{updated} parcel(s) changed, {failed} could not be checked"


def unsettled(courier):
    """Delivered cash-on-delivery parcels the courier has not paid us for yet."""
    return Shipment.objects.filter(courier=courier, settlement=None, status=Shipment.Status.DELIVERED).select_related(
        "order")


@transaction.atomic
def settle(courier, shipment_ids, amount_received, received_on, reference, note, user):
    shipments = list(unsettled(courier).select_for_update().filter(pk__in=shipment_ids))
    if not shipments:
        raise CourierError("Choose the delivered parcels this payment covers.")
    settlement = CourierSettlement.objects.create(
        courier=courier, amount_received=amount_received, received_on=received_on, reference=reference[:80],
        note=note[:250], created_by=user)
    Shipment.objects.filter(pk__in=[s.pk for s in shipments]).update(settlement=settlement)
    for s in shipments:
        add_event(s.order, f"Courier payment recorded ({settlement.reference or settlement.received_on})", user,
                  public=False)
    return settlement
