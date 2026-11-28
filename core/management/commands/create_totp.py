"""Create (or replace) the TOTP device of a break-glass admin and print the otpauth:// URL."""
from django.core.management.base import BaseCommand, CommandError
from django_otp.plugins.otp_totp.models import TOTPDevice

from core.models import User


class Command(BaseCommand):
    help = 'Create a TOTP device for a password (break-glass) admin; add the printed URL to an authenticator app'

    def add_arguments(self, parser):
        parser.add_argument('email')

    def handle(self, email, **opts):
        user = User.objects.filter(email=email.lower(), is_superuser=True).first()
        if user is None:
            raise CommandError('no superuser with that email')
        TOTPDevice.objects.filter(user=user).delete()
        dev = TOTPDevice.objects.create(user=user, name='authenticator', confirmed=True)
        self.stdout.write(dev.config_url)
