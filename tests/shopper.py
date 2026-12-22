"""Checkout needs a signed-in customer (2026-12). Tests that check out call signed_in(client) first."""
import itertools

from apps.accounts.models import User

_numbers = itertools.count(1)


def signed_in(client):
    """Signs this test browser in as its own new customer unless someone is signed in already. The bag it filled as a
    guest moves into the account, as it does for a real shopper."""
    if "_auth_user_id" in client.session:
        return
    user = User.objects.create_user(email=f"shopper{next(_numbers)}@example.com", password="pw-12345-long")
    client.force_login(user)
    return user
