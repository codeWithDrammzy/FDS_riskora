import json
import hmac
import hashlib
import logging

import requests as http_requests
from django.utils import timezone
from django.conf import settings
from datetime import timedelta
from decimal import Decimal

from .models import Transaction, FraudFlag, Notification, PushSubscription, Feedback

logger = logging.getLogger(__name__)


def _send_push(merchant, title, body, url='/dashboard/'):
    try:
        from pywebpush import webpush, WebPushException
        subscriptions = PushSubscription.objects.filter(merchant=merchant)
        payload = {'title': title, 'body': body, 'url': url}
        vapid_private = settings.VAPID_PRIVATE_KEY
        vapid_claims = {'sub': settings.VAPID_CLAIM_EMAIL}
        for sub in subscriptions:
            try:
                webpush(
                    subscription_info={'endpoint': sub.endpoint, 'keys': {'p256dh': sub.p256dh_key, 'auth': sub.auth_key}},
                    data=json.dumps(payload),
                    vapid_private_key=vapid_private,
                    vapid_claims=vapid_claims,
                )
            except WebPushException as e:
                logger.warning(f"Push failed for {merchant.name}: {e}")
                sub.delete()
    except Exception as e:
        logger.warning(f"Push send error for {merchant.name}: {e}")


def _send_webhook(merchant, payload):
    """
    Send a signed JSON payload to the merchant's webhook_url via HTTP POST.
    Failures are logged but never propagate to the caller — webhook delivery
    must not break the /check-transaction/ API response.
    """
    if not merchant.webhook_url:
        return

    body = json.dumps(payload, default=str)
    signature = hmac.new(
        merchant.webhook_secret.encode('utf-8'),
        body.encode('utf-8'),
        hashlib.sha256
    ).hexdigest()

    # --- How merchants verify this signature on their end ---
    # 1. Read the raw request body (do NOT parse JSON first — byte-for-byte
    #    content matters for HMAC).
    # 2. Compute HMAC-SHA256 of the raw body using their webhook_secret
    #    (the same secret shown on their Riskora dashboard).
    # 3. Compare the result to the X-Riskora-Signature header value using
    #    hmac.compare_digest() to prevent timing attacks.
    #    Example (Python):
    #      expected = hmac.new(SECRET.encode(), raw_body.encode(), hashlib.sha256).hexdigest()
    #      if hmac.compare_digest(expected, request.headers['X-Riskora-Signature']):
    #          # authentic
    #    The webhook_secret is shown on the dashboard — share it with no one else.

    try:
        http_requests.post(
            merchant.webhook_url,
            data=body,
            headers={
                'Content-Type': 'application/json',
                'X-Riskora-Signature': signature,
            },
            timeout=5,
        )
    except Exception as e:
        logger.warning(f"Webhook delivery failed for {merchant.name} ({merchant.webhook_url}): {e}")


def check_velocity(transaction):
    """
    Flags if the same buyer has made 3+ transactions
    (including this one) within the last 5 minutes.
    """
    time_window = transaction.created_at - timedelta(minutes=5)

    recent_count = Transaction.objects.filter(
        merchant=transaction.merchant,
        buyer_id=transaction.buyer_id,
        created_at__gte=time_window,
        created_at__lte=transaction.created_at
    ).count()

    triggered = recent_count >= 3
    return triggered, recent_count


def check_ip_consistency(transaction):
    """
    Flags (does NOT block) if the buyer has prior transaction history
    but this transaction comes from a completely new IP AND a new device
    — the combination is what matters, not IP alone.
    """
    past_transactions = Transaction.objects.filter(
        merchant=transaction.merchant,
        buyer_id=transaction.buyer_id,
        created_at__lt=transaction.created_at
    )

    if past_transactions.count() == 0:
        return False, "no_history"

    known = set(past_transactions.values_list('ip_address', 'device_fingerprint'))

    ip_is_new = (transaction.ip_address,) not in known
    device_is_new = (transaction.device_fingerprint,) not in known

    triggered = ip_is_new and device_is_new
    return triggered, {"ip_is_new": ip_is_new, "device_is_new": device_is_new}

def check_new_account_high_value(transaction):
    """
    Flags if the account is very new (per this merchant's own definition)
    AND the transaction amount is unusually high (per this merchant's own threshold).
    """
    merchant = transaction.merchant

    is_new_account = transaction.buyer_account_age_days <= merchant.new_account_age_threshold_days
    is_high_value = transaction.amount >= merchant.high_value_amount_threshold

    triggered = is_new_account and is_high_value
    return triggered, {
        "account_age_days": transaction.buyer_account_age_days,
        "amount": float(transaction.amount),
        "merchant_threshold": float(merchant.high_value_amount_threshold)
    }

def check_payment_identity_mismatch(transaction, payment_email=None, payment_name=None):
    """
    Flags if the payment email provided by the payment processor (e.g. Flutterwave)
    doesn't match the buyer's registered account email.
    This is a soft signal — legitimate cases (gifting, family purchases) can trigger it too.
    """
    if not payment_email:
        return False, "no_payment_email_provided"

    account_email = (transaction.buyer_email or "").strip().lower()
    payment_email_clean = payment_email.strip().lower()

    mismatch = account_email != "" and account_email != payment_email_clean

    return mismatch, {
        "account_email": account_email,
        "payment_email": payment_email_clean
    }


def check_cross_merchant_fraud_history(transaction):
    """
    Flags if this buyer has CONFIRMED fraud history at OTHER merchants on Riskora.

    This rule is uniquely enabled by Riskora's multi-tenant architecture:
    no single merchant could ever see this on their own. We match on buyer_id
    OR buyer_email because the same real person may use different buyer_ids
    across merchants, but a shared email is a stronger identity signal (e.g.
    someone might reuse an email but invent different user IDs per site).

    CRITICAL PRIVACY RULES:
    - ONLY Feedback records with outcome='confirmed_fraud' are considered.
      A merchant's own blocked/pending_review verdicts are opinions, not
      facts, and must NEVER be shared or used to affect another merchant.
      false_positive feedback must NEVER propagate — it only closes the
      loop locally for that merchant.
    - Feedback from the SAME merchant as the current transaction is
      EXCLUDED. That buyer's local history is already covered by existing
      rules (velocity, buyer_past_orders_count, etc.). This rule is
      specifically about cross-merchant signal.
    - Merchant identities are NEVER exposed. The detail field reports a
      count ("N other merchant(s)") but never names, IDs, or any
      identifying information about which other merchants were involved.
    """
    buyer_email = (transaction.buyer_email or "").strip().lower()
    buyer_id = transaction.buyer_id

    # Build a query for confirmed_fraud feedback from OTHER merchants,
    # matching on either buyer_id or buyer_email.
    from django.db.models import Q
    q = Q(outcome='confirmed_fraud') & ~Q(merchant=transaction.merchant)
    if buyer_email:
        q &= (Q(transaction__buyer_email__iexact=buyer_email) | Q(transaction__buyer_id=buyer_id))
    else:
        q &= Q(transaction__buyer_id=buyer_id)

    # Use distinct on merchant to count unique merchants, not total
    # feedback records. A single merchant could have multiple confirmed
    # fraud transactions for the same buyer — we count it as one source.
    matching_feedback = Feedback.objects.filter(q).exclude(
        merchant=transaction.merchant
    ).values('merchant_id').distinct()

    other_merchant_count = matching_feedback.count()

    if other_merchant_count > 0:
        return True, {
            "other_merchant_count": other_merchant_count,
            "detail": (
                f"This buyer has confirmed fraud history with "
                f"{other_merchant_count} other merchant(s) on Riskora"
            ),
        }

    return False, {
        "other_merchant_count": 0,
        "detail": "No confirmed cross-merchant fraud history",
    }


def score_transaction(transaction, payment_email=None, payment_name=None):
    """
    Runs a transaction through all fraud rules, combines the results into
    a weighted risk score, and returns the score along with the specific
    reasons that contributed to it.
    """
    reasons = []
    score = 0

    velocity_triggered, velocity_detail = check_velocity(transaction)
    if velocity_triggered:
        score += 30
        reasons.append({"rule": "velocity", "detail": velocity_detail, "points": 30})

    ip_triggered, ip_detail = check_ip_consistency(transaction)
    if ip_triggered:
        score += 40
        reasons.append({"rule": "ip_device_mismatch", "detail": ip_detail, "points": 40})

    new_account_triggered, new_account_detail = check_new_account_high_value(transaction)
    if new_account_triggered:
        score += 25
        reasons.append({"rule": "new_account_high_value", "detail": new_account_detail, "points": 25})

    identity_triggered, identity_detail = check_payment_identity_mismatch(
        transaction, payment_email=payment_email, payment_name=payment_name
    )
    if identity_triggered:
        score += 20
        reasons.append({"rule": "payment_identity_mismatch", "detail": identity_detail, "points": 20})

    cross_merchant_triggered, cross_merchant_detail = check_cross_merchant_fraud_history(transaction)
    if cross_merchant_triggered:
        score += 35
        reasons.append({"rule": "cross_merchant_fraud_history", "detail": cross_merchant_detail, "points": 35})

    if score >= 60:
        verdict = "blocked"
    elif score >= 30:
        verdict = "pending_review"
    else:
        verdict = "approved"

    return score, verdict, reasons


MIN_TRANSACTIONS_FOR_CALIBRATION = 50
CALIBRATION_PERCENTILE = 0.90
CALIBRATION_CHANGE_THRESHOLD = 0.20


def _percentile(sorted_amounts, percentile):
    if not sorted_amounts:
        return Decimal('0')
    k = (len(sorted_amounts) - 1) * percentile
    f = int(k)
    c = f + 1
    if c >= len(sorted_amounts):
        return sorted_amounts[-1]
    return sorted_amounts[f] + (sorted_amounts[c] - sorted_amounts[f]) * Decimal(str(k - f))


def calibrate_merchant_threshold(merchant):
    transactions = Transaction.objects.filter(
        merchant=merchant,
        status='success',
    ).order_by('amount').values_list('amount', flat=True)

    if len(transactions) < MIN_TRANSACTIONS_FOR_CALIBRATION:
        logger.info(
            f"Calibration skipped for merchant '{merchant.name}' "
            f"(id={merchant.id}): only {len(transactions)} successful transactions, "
            f"need at least {MIN_TRANSACTIONS_FOR_CALIBRATION}"
        )
        return False

    sorted_amounts = list(transactions)
    p90 = _percentile(sorted_amounts, CALIBRATION_PERCENTILE)

    old_threshold = merchant.high_value_amount_threshold
    new_threshold = max(p90, Decimal('1.00'))

    if old_threshold > 0:
        ratio = float(new_threshold) / float(old_threshold)
        if abs(ratio - 1) < CALIBRATION_CHANGE_THRESHOLD:
            logger.info(
                f"Calibration skipped for merchant '{merchant.name}' "
                f"(id={merchant.id}): new threshold {new_threshold:.2f} "
                f"is within 20% of current {old_threshold:.2f} "
                f"(ratio={ratio:.4f})"
            )
            return False

    merchant.high_value_amount_threshold = new_threshold
    merchant.save(update_fields=['high_value_amount_threshold'])

    logger.info(
        f"Calibrated merchant '{merchant.name}' (id={merchant.id}): "
        f"threshold {old_threshold:.2f} -> {new_threshold:.2f} "
        f"based on {len(sorted_amounts)} successful transactions "
        f"(90th percentile)"
    )
    return True


def evaluate_and_save(transaction, payment_email=None, payment_name=None):
    """
    Runs score_transaction() and saves the result as a FraudFlag record
    linked to this transaction. This is the function that turns a
    calculation into an actual stored decision.
    """
    score, verdict, reasons = score_transaction(
        transaction, payment_email=payment_email, payment_name=payment_name
    )

    fraud_flag, created = FraudFlag.objects.update_or_create(
        transaction=transaction,
        defaults={
            "risk_score": score,
            "reasons": reasons,
            "status": verdict,
        }
    )

    if verdict in ('pending_review', 'blocked'):
        verb = 'flagged for review' if verdict == 'pending_review' else 'blocked'
        message = f"Transaction {transaction.external_reference} ({transaction.currency} {transaction.amount}) was {verb}. Score: {score}"
        Notification.objects.create(
            merchant=transaction.merchant,
            transaction=transaction,
            message=message,
        )
        title = "Transaction Blocked" if verdict == 'blocked' else "Transaction Flagged"
        _send_push(transaction.merchant, title, message)

        webhook_payload = {
            'external_reference': transaction.external_reference,
            'risk_score': score,
            'verdict': verdict,
            'reasons': reasons,
            'timestamp': timezone.now().isoformat(),
        }
        _send_webhook(transaction.merchant, webhook_payload)

    return fraud_flag


