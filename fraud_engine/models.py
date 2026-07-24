from django.db import models
from django.contrib.auth.models import User
import uuid

# this is the merchant model 
class Merchant(models.Model):
    BUSINESS_CATEGORY_CHOICES = [
        ('general_retail', 'General Retail'),
        ('high_value_goods', 'High-Value Goods'),
        ('digital_services', 'Digital Services'),
        ('food_grocery', 'Food & Groceries'),
    ]

    CATEGORY_THRESHOLD_MAP = {
        'general_retail': 15000.00,
        'high_value_goods': 1000000.00,
        'digital_services': 20000.00,
        'food_grocery': 8000.00,
    }

    user = models.OneToOneField(User, on_delete=models.CASCADE, null=True, blank=True)
    name = models.CharField(max_length=255)
    api_key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    business_category = models.CharField(
        max_length=50,
        choices=BUSINESS_CATEGORY_CHOICES,
        default='general_retail',
    )

    # New fields: per-merchant fraud thresholds
    new_account_age_threshold_days = models.IntegerField(default=1)
    high_value_amount_threshold = models.DecimalField(max_digits=12, decimal_places=2, default=15000.00)

    # Webhook fields
    webhook_url = models.URLField(max_length=500, blank=True, null=True)
    webhook_secret = models.CharField(max_length=36, default=uuid.uuid4, editable=False)

    def save(self, *args, **kwargs):
        if self._state.adding and self.business_category in self.CATEGORY_THRESHOLD_MAP:
            self.high_value_amount_threshold = self.CATEGORY_THRESHOLD_MAP[self.business_category]
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Transaction(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('success', 'Success'),
        ('failed', 'Failed'),
    ]

    merchant = models.ForeignKey(Merchant, on_delete=models.CASCADE, related_name='transactions')
    external_reference = models.CharField(max_length=255, help_text="Merchant's own order/transaction ID")

    buyer_id = models.CharField(max_length=255, help_text="Merchant's internal user ID for the buyer")
    buyer_email = models.EmailField(blank=True, null=True)

    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=10, default='NGN')

    ip_address = models.GenericIPAddressField(blank=True, null=True)
    device_fingerprint = models.CharField(max_length=255, blank=True, null=True)

    buyer_account_age_days = models.IntegerField(default=0)
    buyer_past_orders_count = models.IntegerField(default=0)

    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.external_reference} - {self.merchant.name} - {self.amount}"


class FraudFlag(models.Model):
    STATUS_CHOICES = [
        ('approved', 'Approved'),
        ('pending_review', 'Pending Review'),
        ('blocked', 'Blocked'),
    ]

    transaction = models.OneToOneField(Transaction, on_delete=models.CASCADE, related_name='fraud_flag')
    risk_score = models.IntegerField(default=0)
    reasons = models.JSONField(default=list, help_text="List of rule names that were triggered")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='approved')
    reviewed_by = models.CharField(max_length=255, blank=True, null=True, help_text="Admin who manually reviewed this, if any")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"FraudFlag for {self.transaction.external_reference} - Score: {self.risk_score}"


# NOTE: Email alerts are deferred — push notifications are the primary alert channel for now.
# Webhooks and email remain future/deferred work.

class Notification(models.Model):
    merchant = models.ForeignKey(Merchant, on_delete=models.CASCADE, related_name='notifications')
    transaction = models.ForeignKey(Transaction, on_delete=models.CASCADE, related_name='notifications')
    message = models.TextField()
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Notification for {self.merchant.name}: {self.message[:50]}"


class PushSubscription(models.Model):
    merchant = models.ForeignKey(Merchant, on_delete=models.CASCADE, related_name='push_subscriptions')
    endpoint = models.TextField()
    p256dh_key = models.TextField()
    auth_key = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"PushSubscription for {self.merchant.name} ({self.endpoint[:60]}...)"


# This Feedback model is the foundation for a future ML training dataset.
# Each row links a transaction's features (amount, velocity, IP, device,
# account age, etc.) to a merchant-confirmed true outcome, forming a
# labeled dataset for supervised fraud classification.
# Rules-first-then-ML roadmap: start with deterministic rules, collect
# merchant feedback as ground-truth labels, then train an ML model on
# the (transaction features -> confirmed_fraud | false_positive) pairs.

class Feedback(models.Model):
    OUTCOME_CHOICES = [
        ('confirmed_fraud', 'Confirmed Fraud'),
        ('false_positive', 'False Positive'),
        ('unresolved', 'Unresolved'),
    ]

    transaction = models.OneToOneField(Transaction, on_delete=models.CASCADE, related_name='feedback')
    merchant = models.ForeignKey(Merchant, on_delete=models.CASCADE, related_name='feedbacks')
    outcome = models.CharField(max_length=20, choices=OUTCOME_CHOICES, default='unresolved')
    notes = models.TextField(blank=True, default='')
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Feedback for {self.transaction.external_reference} - {self.outcome}"