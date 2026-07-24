from rest_framework.throttling import SimpleRateThrottle
from .models import Merchant


class MerchantRateThrottle(SimpleRateThrottle):
    scope = 'check_transaction'

    def get_cache_key(self, request, view):
        api_key = request.headers.get('X-API-Key')
        if not api_key:
            return None
        try:
            merchant = Merchant.objects.get(api_key=api_key, is_active=True)
        except Merchant.DoesNotExist:
            return None
        return self.cache_format % {
            'scope': self.scope,
            'ident': f'merchant_{merchant.id}',
        }
