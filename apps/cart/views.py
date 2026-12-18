from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from apps.catalog.models import Product
from apps.core.ratelimit import ratelimit
from apps.orders.services import totals

from .models import CartItem
from .services import (MAX_PER_ITEM, cart_count, cart_items, get_cart, get_variant, set_quantity, toggle_wishlist,
                       wishlist_ids)


def wants_json(request):
    return request.headers.get("X-Requested-With") == "fetch"


def go_back(request, default="cart:detail"):
    url = request.POST.get("next", "")
    if url_has_allowed_host_and_scheme(url, {request.get_host()}, request.is_secure()):
        return redirect(url)
    return redirect(default)


def cart_context(request):
    items = cart_items(get_cart(request))
    return {"items": items, "max_per_item": MAX_PER_ITEM,
            "prices": totals(items, request.session.get("coupon", ""), "Dhaka", request.user)}


def cart_response(request, ok, message=""):
    """JSON for JavaScript, or a normal redirect when JavaScript is off."""
    if not wants_json(request):
        if message:
            (messages.success if ok else messages.error)(request, message)
        return redirect("cart:detail")
    context = cart_context(request)
    return JsonResponse({
        "ok": ok, "message": message, "count": cart_count(request),
        "drawer": render_to_string("cart/_drawer.html", context, request),
        "page": render_to_string("cart/_contents.html", context, request),
    })


@never_cache
def detail(request):
    return render(request, "cart/detail.html", cart_context(request))


@never_cache
def drawer(request):
    return render(request, "cart/_drawer.html", cart_context(request))


def number(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


@require_POST
def add(request):
    variant = get_variant(number(request.POST.get("variant"), 0))
    if variant is None:
        return cart_response(request, False, "Please choose an available option.")
    quantity = max(1, min(number(request.POST.get("quantity"), 1), variant.product.max_quantity))
    saved, problem = set_quantity(get_cart(request, create=True), variant, quantity, add=True)
    if request.POST.get("buy_now") and saved and not wants_json(request):
        if problem:
            messages.info(request, problem)
        return redirect("orders:checkout")  # checkout checks the MOQ and stock again before taking the order
    return cart_response(request, bool(saved), problem or f"{variant.product.name} was added to your bag.")


@require_POST
def update(request, item_id):
    item = get_object_or_404(CartItem, pk=item_id, cart=get_cart(request))
    quantity = max(0, min(number(request.POST.get("quantity"), item.quantity), item.variant.product.max_quantity))
    if quantity == 0:
        item.delete()
        return cart_response(request, True, "Item removed.")
    _, problem = set_quantity(item.cart, get_variant(item.variant_id), quantity)
    return cart_response(request, not problem, problem)


@require_POST
@ratelimit("coupon", 20, 600)
def coupon(request):
    if "remove" in request.POST:
        request.session.pop("coupon", None)
        return cart_response(request, True, "Coupon removed.")
    code = request.POST.get("code", "").strip()[:30]
    if not code:
        return cart_response(request, False, "Enter a coupon code.")
    problem = totals(cart_items(get_cart(request)), code, "Dhaka", request.user)["coupon_problem"]
    if problem:
        return cart_response(request, False, problem)
    request.session["coupon"] = code
    return cart_response(request, True, "Coupon applied.")


@never_cache
def wishlist(request):
    products = Product.objects.visible().for_cards().filter(pk__in=wishlist_ids(request))
    return render(request, "cart/wishlist.html", {"products": products})


@require_POST
def wishlist_toggle(request, product_id):
    saved = toggle_wishlist(request, get_object_or_404(Product.objects.visible(), pk=product_id))
    message = "Saved to your wishlist." if saved else "Removed from your wishlist."
    if wants_json(request):
        return JsonResponse({"saved": saved, "message": message, "count": len(wishlist_ids(request))})
    messages.success(request, message)
    return go_back(request, "cart:wishlist")
