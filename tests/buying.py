"""Test helper: a finished purchase, as the review rules need it."""
from apps.orders.models import Order, OrderItem


def buy(user, product, status="delivered"):
    order = Order.objects.create(user=user, full_name="Rina", phone="+8801712345678", address="1 Road", area="Banani",
                                 district="Dhaka", subtotal=product.price, delivery_charge=0, total=product.price,
                                 status=status)
    OrderItem.objects.create(order=order, product=product, name=product.name, sku=product.sku,
                             unit_price=product.price, quantity=1)
    return order
