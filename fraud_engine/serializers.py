from rest_framework import serializers
from .models import Transaction


class TransactionCheckSerializer(serializers.Serializer):
    external_reference = serializers.CharField(max_length=255)
    buyer_id = serializers.CharField(max_length=255)
    buyer_email = serializers.EmailField(required=False, allow_blank=True)

    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    currency = serializers.CharField(max_length=10, default='NGN')

    ip_address = serializers.IPAddressField(required=False, allow_null=True)
    device_fingerprint = serializers.CharField(max_length=255, required=False, allow_blank=True)

    buyer_account_age_days = serializers.IntegerField(default=0)
    buyer_past_orders_count = serializers.IntegerField(default=0)

    status = serializers.ChoiceField(choices=['pending', 'success', 'failed'], default='success')

    payment_email = serializers.EmailField(required=False, allow_blank=True)
    payment_name = serializers.CharField(max_length=255, required=False, allow_blank=True)