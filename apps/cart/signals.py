from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver

from .services import merge_guest_data


@receiver(user_logged_in)
def merge_on_login(sender, request, user, **kwargs):
    if request is not None and hasattr(request, "session"):
        merge_guest_data(request, user)
