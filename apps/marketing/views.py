from django.shortcuts import render

from apps.core.models import NewsletterSubscriber

from .services import email_from_token


def unsubscribe(request, token):
    """One click from an email removes the address (a GET is fine: it only ever removes)."""
    email = email_from_token(token)
    if email:
        NewsletterSubscriber.objects.filter(email__iexact=email).delete()
    return render(request, "core/unsubscribed.html", {"ok": bool(email)})
