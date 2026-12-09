from django.core.management import call_command
from django.core.management.base import BaseCommand

from apps.accounts.models import User


class Command(BaseCommand):
    help = "Create the owner's administrator account, or upgrade an existing customer account."

    def handle(self, *args, **options):
        email = input("Email: ").strip()
        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            call_command("createsuperuser", email=email)
            return
        self.stdout.write("This email already has an account on your shop.")
        if input("Make it an administrator? Type yes: ").strip().lower() != "yes":
            self.stdout.write("Nothing was changed.")
            return
        user.is_staff = user.is_superuser = user.is_active = True
        user.save(update_fields=["is_staff", "is_superuser", "is_active"])
        self.stdout.write("Done. Sign in at /dashboard/login/ with the password you already use.")
