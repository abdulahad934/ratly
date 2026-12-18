"""Public marketplace pages that are not about one product: the 'Recommended for you' grid."""
from django.shortcuts import render


def grid(request):
    """Next page of the homepage 'Recommended for you' grid (Load more), or a full page without JavaScript."""
    from .selectors import grid_page
    page = grid_page(request.GET.get("page"))
    if request.headers.get("X-Requested-With") == "fetch":
        return render(request, "marketplace/_grid_page.html", {"grid": page})
    return render(request, "marketplace/grid.html", {"grid": page})
