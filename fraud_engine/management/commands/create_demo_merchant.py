import uuid
from django.core.management.base import BaseCommand
from django.contrib.auth.models import User
from fraud_engine.models import Merchant


DEMO_API_KEY = uuid.UUID('a1b2c3d4-e5f6-7890-abcd-ef1234567890')


class Command(BaseCommand):
    help = 'Create or update the Riskora demo merchant account for the live interactive demo'

    def handle(self, *args, **options):
        username = 'riskora_demo'
        email = 'demo@riskora.io'

        user, user_created = User.objects.get_or_create(
            username=username,
            defaults={
                'email': email,
                'is_staff': False,
                'is_superuser': False,
            },
        )
        if user_created:
            user.set_password('demo_account_not_for_login')
            user.save()
            self.stdout.write(f'Created user: {username}')
        else:
            self.stdout.write(f'User {username} already exists')

        merchant, merchant_created = Merchant.objects.get_or_create(
            user=user,
            defaults={
                'name': 'Riskora Demo Account',
                'business_category': 'general_retail',
                'api_key': DEMO_API_KEY,
                'is_active': True,
            },
        )
        if merchant_created:
            self.stdout.write(self.style.SUCCESS(
                f'Demo merchant created.\n'
                f'  Name: {merchant.name}\n'
                f'  API Key: {merchant.api_key}'
            ))
        else:
            if merchant.api_key != DEMO_API_KEY:
                merchant.api_key = DEMO_API_KEY
                merchant.save(update_fields=['api_key'])
            merchant.name = 'Riskora Demo Account'
            merchant.is_active = True
            merchant.save(update_fields=['name', 'is_active'])
            self.stdout.write(self.style.SUCCESS(
                f'Demo merchant already exists, updated.\n'
                f'  Name: {merchant.name}\n'
                f'  API Key: {merchant.api_key}'
            ))
