from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from apps.catalog.models import Product
from apps.core.ratelimit import ratelimit
from apps.orders.services import totals

from .models import CartItem
from .services import (MAX_PER_ITEM, cart_count, cart_items, get_cart, get_variant, missing_size, set_quantity,
                       toggle_wishlist, wishlist_ids)


def wants_json(request):
    return request.headers.get("X-Requested-With") == "fetch"


def go_back(request, default="cart:detail"):
    url = request.POST.get("next", "")
    if url_has_allowed_host_and_scheme(url, {request.get_host()}, request.is_secure()):
        return redirect(url)
    return redirect(default)


def cart_context(request):
    from apps.marketing.services import catch_up
    catch_up()  # the bag shows the price checkout will charge
    items = cart_items(get_cart(request))
    return {"items": items, "max_per_item": MAX_PER_ITEM,
            "prices": totals(items, request.session.get("coupon", ""), "Dhaka", request.user)}


def sign_in_for_cart():
    """Where a guest goes after Add to Cart: Log In, then back to the cart page."""
    return f"{reverse('accounts:login')}?{urlencode({'next': reverse('cart:detail')})}"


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
    if missing_size(variant):
        return cart_response(request, False, "Please choose a size.")
    quantity = max(1, min(number(request.POST.get("quantity"), 1), variant.product.max_quantity))
    cart, token = get_cart(request, create=True), request.POST.get("add_token", "")[:40]
    if token and already_added(request, cart, variant, token):
        saved, problem = 1, ""  # the same press sent twice (a retry, or Back and press again): nothing is added
    else:
        saved, problem = set_quantity(cart, variant, quantity, add=True)
        if token and saved:
            request.session["cart_adds"] = [*request.session.get("cart_adds", []), token][-20:]
    if request.POST.get("buy_now") and saved and not request.user.is_authenticated:
        # Buy Now by a guest: the item is kept in the bag; Log In or Sign Up, then on to checkout with it.
        from apps.orders.views import sign_in_for_checkout
        if problem:
            messages.info(request, problem)
        if wants_json(request):
            return JsonResponse({"ok": True, "message": problem, "count": cart_count(request),
                                 "redirect": sign_in_for_checkout()})
        return redirect(sign_in_for_checkout())
    if request.POST.get("buy_now") and saved:
        if problem:
            messages.info(request, problem)
        if wants_json(request):
            return JsonResponse({"ok": True, "message": "", "count": cart_count(request),
                                 "checkout": reverse("orders:checkout")})
        return redirect("orders:checkout")  # checkout checks the MOQ and stock again before taking the order
    if saved and not request.user.is_authenticated:
        # The item is safe in the guest cart. Sign in next; signing in moves it into the account (services.merge_...).
        if problem:
            messages.info(request, problem)
        if wants_json(request):
            return JsonResponse({"ok": True, "message": problem, "count": cart_count(request),
                                 "redirect": sign_in_for_cart()})
        return redirect(sign_in_for_cart())
    return cart_response(request, bool(saved), problem or f"{variant.product.name} was added to your bag.")


def already_added(request, cart, variant, token):
    """True when this browser's earlier add with the same one-time token is still in the cart."""
    return token in request.session.get("cart_adds", []) and cart.items.filter(variant=variant).exists()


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
