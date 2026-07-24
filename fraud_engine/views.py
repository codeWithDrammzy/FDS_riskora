from django.shortcuts import render, redirect
from rest_framework.decorators import api_view, throttle_classes
from rest_framework.response import Response
from rest_framework import status as http_status

from .serializers import TransactionCheckSerializer
from .models import Merchant, Transaction, Feedback
from .rules import evaluate_and_save
from .throttles import MerchantRateThrottle

import logging

logger = logging.getLogger(__name__)

DEMO_API_KEY = 'a1b2c3d4-e5f6-7890-abcd-ef1234567890'


def landing(request):
    if request.user.is_authenticated:
        return redirect('dashboard')
    return render(request, 'fraud_engine/landing.html')


def docs(request):
    context = {}
    if not request.user.is_authenticated:
        try:
            demo_merchant = Merchant.objects.get(api_key=DEMO_API_KEY, is_active=True)
            context['demo_api_key'] = str(demo_merchant.api_key)
        except Merchant.DoesNotExist:
            pass
    return render(request, 'fraud_engine/docs.html', context)


@api_view(['POST'])
@throttle_classes([MerchantRateThrottle])
def check_transaction(request):
    api_key = request.headers.get('X-API-Key')

    if not api_key:
        return Response(
            {"detail": "Missing API key. Include it as the X-API-Key header."},
            status=http_status.HTTP_401_UNAUTHORIZED
        )

    try:
        merchant = Merchant.objects.get(api_key=api_key, is_active=True)
    except Merchant.DoesNotExist:
        return Response(
            {"detail": "Invalid or inactive API key."},
            status=http_status.HTTP_401_UNAUTHORIZED
        )

    serializer = TransactionCheckSerializer(data=request.data)

    if not serializer.is_valid():
        return Response(serializer.errors, status=http_status.HTTP_400_BAD_REQUEST)

    validated = serializer.validated_data

    try:
        transaction = Transaction.objects.create(
            merchant=merchant,
            external_reference=validated['external_reference'],
            buyer_id=validated['buyer_id'],
            buyer_email=validated.get('buyer_email', ''),
            amount=validated['amount'],
            currency=validated.get('currency', 'NGN'),
            ip_address=validated.get('ip_address'),
            device_fingerprint=validated.get('device_fingerprint', ''),
            buyer_account_age_days=validated.get('buyer_account_age_days', 0),
            buyer_past_orders_count=validated.get('buyer_past_orders_count', 0),
            status=validated.get('status', 'success'),
        )

        fraud_flag = evaluate_and_save(
            transaction,
            payment_email=validated.get('payment_email'),
            payment_name=validated.get('payment_name'),
        )

    except Exception as e:
        logger.error(f"Error processing transaction {validated.get('external_reference')}: {e}")
        return Response(
            {"detail": "An unexpected error occurred while processing this transaction."},
            status=http_status.HTTP_500_INTERNAL_SERVER_ERROR
        )

    return Response({
        "external_reference": transaction.external_reference,
        "risk_score": fraud_flag.risk_score,
        "verdict": fraud_flag.status,
        "reasons": fraud_flag.reasons,
    }, status=http_status.HTTP_200_OK)


@api_view(['POST'])
@throttle_classes([MerchantRateThrottle])
def transaction_feedback(request, transaction_id):
    api_key = request.headers.get('X-API-Key')

    if not api_key:
        return Response(
            {"detail": "Missing API key. Include it as the X-API-Key header."},
            status=http_status.HTTP_401_UNAUTHORIZED
        )

    try:
        merchant = Merchant.objects.get(api_key=api_key, is_active=True)
    except Merchant.DoesNotExist:
        return Response(
            {"detail": "Invalid or inactive API key."},
            status=http_status.HTTP_401_UNAUTHORIZED
        )

    try:
        transaction = Transaction.objects.get(id=transaction_id, merchant=merchant)
    except Transaction.DoesNotExist:
        return Response(
            {"detail": "Transaction not found."},
            status=http_status.HTTP_404_NOT_FOUND
        )

    outcome = request.data.get('outcome')
    notes = request.data.get('notes', '')

    if outcome not in ('confirmed_fraud', 'false_positive'):
        return Response(
            {"detail": "outcome must be 'confirmed_fraud' or 'false_positive'."},
            status=http_status.HTTP_400_BAD_REQUEST
        )

    feedback, created = Feedback.objects.update_or_create(
        transaction=transaction,
        defaults={
            'merchant': merchant,
            'outcome': outcome,
            'notes': notes,
            'resolved_at': timezone.now(),
        }
    )

    return Response({
        "status": "ok",
        "outcome": feedback.outcome,
        "notes": feedback.notes,
        "resolved_at": feedback.resolved_at.isoformat(),
        "created": created,
    }, status=http_status.HTTP_200_OK)