from django.core.management.base import BaseCommand
from fraud_engine.models import Merchant
from fraud_engine.rules import calibrate_merchant_threshold


class Command(BaseCommand):
    help = 'Calibrate high_value_amount_threshold for all active merchants based on their transaction history'

    def handle(self, *args, **options):
        merchants = Merchant.objects.filter(is_active=True)
        self.stdout.write(f"Found {merchants.count()} active merchant(s) to check")

        calibrated = 0
        skipped_no_data = 0
        skipped_within_range = 0

        for merchant in merchants:
            result = calibrate_merchant_threshold(merchant)
            if result is True:
                calibrated += 1
            elif result is False:
                skipped_within_range += 1
            else:
                skipped_no_data += 1

        self.stdout.write(self.style.SUCCESS(
            f"Done: {calibrated} calibrated, "
            f"{skipped_no_data} skipped (insufficient data), "
            f"{skipped_within_range} skipped (within 20% range)"
        ))
