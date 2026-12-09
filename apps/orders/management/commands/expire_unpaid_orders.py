from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.core.site import site
from apps.orders.models import Order
from apps.orders.services import OrderError, change_status
from apps.payments.services import reconcile


class Command(BaseCommand):
    help = "Cancel unpaid bKash/Nagad orders and release their stock. Schedule every 10 minutes."

    def handle(self, *args, **options):
        limit = timezone.now() - timedelta(minutes=site()["UNPAID_ORDER_MINUTES"])
        stale = Order.objects.filter(status=Order.Status.AWAITING_PAYMENT, created_at__lt=limit)
        cancelled = 0
        for order in stale:
            # Never cancel while a recent attempt may still be completing.
            if order.payments.filter(created_at__gt=timezone.now() - timedelta(minutes=20)).exists():
                continue
            try:
                reconcile(order)
                change_status(order, Order.Status.CANCELLED, text="Cancelled: payment was not completed in time")
                cancelled += 1
            except OrderError as exc:
                self.stderr.write(f"{order.number}: {exc}")
        self.stdout.write(f"Cancelled {cancelled} unpaid order(s).")
