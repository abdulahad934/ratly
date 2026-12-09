"""Measure dashboard speed on a large, made-up data set.

Never touches the shop's real database: it refuses to run unless SQLITE_PATH (or POSTGRES_DB) names a
separate, throw-away database. Example (Windows):
    set SQLITE_PATH=C:\\temp\\bench.sqlite3
    .venv\\Scripts\\python manage.py migrate
    .venv\\Scripts\\python manage.py benchmark --orders 20000
"""
import random
import statistics
import time
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

PAGES = ["/dashboard/", "/dashboard/panel/charts/?range=30", "/dashboard/panel/charts/?range=365", "/dashboard/orders/",
         "/dashboard/orders/?q=01712", "/dashboard/orders/?status=open&sort=-total", "/dashboard/products/",
         "/dashboard/products/?stock=low", "/dashboard/inventory/", "/dashboard/customers/",
         "/dashboard/customers/?segment=vip", "/dashboard/reports/?report=sales",
         "/dashboard/reports/?report=products", "/dashboard/reports/?report=pnl", "/dashboard/search/?q=Bench",
         "/dashboard/notifications/"]


class Command(BaseCommand):
    help = "Fill a separate database with test data and time the dashboard pages."

    def add_arguments(self, parser):
        parser.add_argument("--products", type=int, default=2000)
        parser.add_argument("--customers", type=int, default=5000)
        parser.add_argument("--orders", type=int, default=20000)
        parser.add_argument("--runs", type=int, default=5)
        parser.add_argument("--skip-data", action="store_true", help="Reuse data from an earlier run.")

    def handle(self, *args, **opts):
        name = str(settings.DATABASES["default"]["NAME"])
        if Path(name).resolve() == (settings.BASE_DIR / "db.sqlite3").resolve():
            raise CommandError("Refusing to run on the shop database. Set SQLITE_PATH to a throw-away file first.")
        settings.ALLOWED_HOSTS = list(settings.ALLOWED_HOSTS) + ["testserver"]
        if not opts["skip_data"]:
            started = time.perf_counter()
            self.fill(opts["products"], opts["customers"], opts["orders"])
            self.stdout.write(f"Data created in {time.perf_counter() - started:.1f} s")
        from apps.accounts.models import User
        from apps.catalog.models import Product
        from apps.orders.models import Order
        self.stdout.write(f"Database: {connection.vendor}, {Product.objects.count()} products, "
                          f"{User.objects.filter(is_staff=False).count()} customers, {Order.objects.count()} orders")
        admin, _ = User.objects.get_or_create(email="bench-admin@example.test",
                                              defaults={"is_staff": True, "is_superuser": True})
        client = Client()
        client.force_login(admin)
        self.stdout.write(f"{'page':48} {'median ms':>10} {'slowest':>8} {'queries':>8}")
        for url in PAGES:
            times, queries = [], 0
            for n in range(opts["runs"]):
                cache.clear()  # measure the uncached work every time
                with CaptureQueriesContext(connection) as ctx:
                    t = time.perf_counter()
                    response = client.get(url)
                    times.append((time.perf_counter() - t) * 1000)
                if response.status_code != 200:
                    raise CommandError(f"{url} answered {response.status_code}")
                queries = len(ctx)
            self.stdout.write(f"{url:48} {statistics.median(times):10.0f} {max(times):8.0f} {queries:8d}")

    @transaction.atomic
    def fill(self, n_products, n_customers, n_orders):
        from apps.accounts.models import CustomerProfile, User
        from apps.catalog.models import Category, Color, Inventory, Product, ProductVariant, Size
        from apps.orders.models import Order, OrderItem
        from apps.stock.services import reconcile_all
        rng = random.Random(7)
        category = Category.objects.filter(parent__isnull=False).first() or Category.objects.create(
            name="Bench", slug="bench")
        sizes = list(Size.objects.all()[:4]) or [Size.objects.create(name="M")]
        color = Color.objects.first() or Color.objects.create(name="Black", hex_code="#000000")
        products = Product.objects.bulk_create([Product(
            name=f"Bench item {i}", slug=f"bench-item-{i}", sku=f"BENCH-{i:05d}", category=category,
            price=Decimal(rng.randrange(500, 9000)), cost_price=Decimal(rng.randrange(200, 400)) if i % 5 else None)
            for i in range(n_products)], batch_size=500)
        variants = ProductVariant.objects.bulk_create([ProductVariant(product=p, size=s, color=color)
                                                       for p in products for s in sizes], batch_size=1000)
        Inventory.objects.bulk_create([Inventory(variant=v, quantity=rng.randrange(0, 40)) for v in variants],
                                      batch_size=1000, ignore_conflicts=True)
        users = User.objects.bulk_create([User(email=f"bench{i}@example.test", first_name="Bench", last_name=str(i),
                                               password="!") for i in range(n_customers)], batch_size=1000)
        CustomerProfile.objects.bulk_create([CustomerProfile(user=u, phone=f"0171{i:07d}") for i, u in enumerate(users)],
                                            batch_size=1000, ignore_conflicts=True)
        now = timezone.now()
        statuses = ["pending", "confirmed", "processing", "packed", "shipped", "delivered", "delivered", "delivered",
                    "cancelled", "returned"]
        orders, lines = [], []
        for i in range(n_orders):
            v = rng.choice(variants)
            qty = rng.randrange(1, 4)
            price = v.product.price
            orders.append(Order(
                number=f"BN-{i:07d}", user=rng.choice(users) if i % 3 else None, full_name=f"Bench Customer {i}",
                phone=f"0171{rng.randrange(10**7):07d}", address="House 1", area="Gulshan", district="Dhaka",
                status=rng.choice(statuses), payment_method=rng.choice(["cod", "cod", "bkash", "nagad"]),
                payment_status="paid" if i % 2 else "unpaid", subtotal=price * qty, delivery_charge=Decimal(80),
                total=price * qty + 80))
            lines.append((v, qty, price))
        orders = Order.objects.bulk_create(orders, batch_size=1000)
        OrderItem.objects.bulk_create([OrderItem(order=o, product=v.product, variant=v, name=v.product.name, sku=v.sku,
                                                 unit_price=price, unit_cost=v.product.cost_price, quantity=qty)
                                       for o, (v, qty, price) in zip(orders, lines)], batch_size=1000)
        for i, o in enumerate(orders):  # spread over the past year
            o.created_at = now - timedelta(minutes=rng.randrange(0, 365 * 24 * 60))
        Order.objects.bulk_update(orders, ["created_at"], batch_size=1000)
        reconcile_all()
