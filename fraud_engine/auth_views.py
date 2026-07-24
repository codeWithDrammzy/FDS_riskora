import os
import json
import logging

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, logout, authenticate
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.paginator import Paginator
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.conf import settings
from django.utils import timezone

from .models import Merchant, Transaction, FraudFlag, Notification, PushSubscription, Feedback

logger = logging.getLogger(__name__)


def vapid_public_key(request):
    return HttpResponse(settings.VAPID_PUBLIC_KEY, content_type='text/plain')


def service_worker(request):
    sw_path = os.path.join(settings.BASE_DIR, 'fraud_engine', 'static', 'sw.js')
    with open(sw_path, 'r') as f:
        return HttpResponse(f.read(), content_type='application/javascript')


def signup(request):
    if request.method == 'POST':
        business_name = request.POST.get('business_name', '').strip()
        business_category = request.POST.get('business_category', '')
        email = request.POST.get('email', '').strip()
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')
        password_confirm = request.POST.get('password_confirm', '')

        errors = []

        # Validation
        if not business_name:
            errors.append('Business name is required.')
        if business_category not in dict(Merchant.BUSINESS_CATEGORY_CHOICES):
            errors.append('Please select a valid business category.')
        if not email:
            errors.append('Email is required.')
        if not username:
            errors.append('Username is required.')
        elif User.objects.filter(username=username).exists():
            errors.append('Username is already taken.')
        if User.objects.filter(email=email).exists():
            errors.append('A user with this email already exists.')
        if not password:
            errors.append('Password is required.')
        elif len(password) < 6:
            errors.append('Password must be at least 6 characters.')
        if password != password_confirm:
            errors.append('Passwords do not match.')

        if errors:
            for error in errors:
                messages.error(request, error)
            return render(request, 'fraud_engine/signup.html', {
                'business_name': business_name,
                'business_category': business_category,
                'email': email,
                'username': username,
                'categories': Merchant.BUSINESS_CATEGORY_CHOICES,
            })

        # Create user
        user = User.objects.create_user(
            username=username,
            email=email,
            password=password,
        )

        # Create merchant (save() auto-sets high_value_amount_threshold from category)
        merchant = Merchant(
            user=user,
            name=business_name,
            business_category=business_category,
        )
        merchant.save()

        # Log the user in immediately
        auth_user = authenticate(request, username=username, password=password)
        if auth_user is not None:
            login(request, auth_user)

        messages.success(request, 'Account created successfully! Here is your API key.')
        return redirect('dashboard')

    # GET request
    return render(request, 'fraud_engine/signup.html', {
        'categories': Merchant.BUSINESS_CATEGORY_CHOICES,
    })


def _merchant_required(request):
    """Return (merchant, None) if the user has a linked Merchant, else
    (None, HttpResponse) with an appropriate redirect already prepared."""
    if hasattr(request.user, 'merchant'):
        return request.user.merchant, None
    if request.user.is_superuser or request.user.is_staff:
        return None, redirect('/admin/')
    logout(request)
    messages.error(request, 'This account isn\'t linked to a merchant. Please sign up or contact support.')
    return None, redirect('login')


def login_view(request):
    if request.user.is_authenticated:
        if hasattr(request.user, 'merchant'):
            return redirect('dashboard')
        if request.user.is_superuser or request.user.is_staff:
            return redirect('/admin/')
        logout(request)
        messages.error(request, 'This account isn\'t linked to a merchant. Please sign up or contact support.')
        return redirect('login')

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')

        if not username or not password:
            messages.error(request, 'Please enter both username and password.')
            return render(request, 'fraud_engine/login.html')

        user = authenticate(request, username=username, password=password)
        if user is not None:
            login(request, user)
            if hasattr(user, 'merchant'):
                messages.success(request, f'Welcome back, {user.merchant.name}!')
                return redirect('dashboard')
            if user.is_superuser or user.is_staff:
                return redirect('/admin/')
            logout(request)
            messages.error(request, 'This account isn\'t linked to a merchant. Please sign up or contact support.')
            return redirect('login')
        else:
            messages.error(request, 'Invalid username or password.')
            return render(request, 'fraud_engine/login.html')

    return render(request, 'fraud_engine/login.html')


def logout_view(request):
    logout(request)
    messages.success(request, 'You have been logged out.')
    return redirect('login')


@login_required
def dashboard(request):
    merchant, redirect_resp = _merchant_required(request)
    if redirect_resp:
        return redirect_resp
    transactions_qs = Transaction.objects.filter(merchant=merchant)
    fraud_flags_qs = FraudFlag.objects.filter(transaction__merchant=merchant)

    total_transactions = transactions_qs.count()
    approved_count = fraud_flags_qs.filter(status='approved').count()
    pending_count = fraud_flags_qs.filter(status='pending_review').count()
    blocked_count = fraud_flags_qs.filter(status='blocked').count()
    feedback_count = Feedback.objects.filter(merchant=merchant).exclude(outcome='unresolved').count()

    recent_transactions = transactions_qs.select_related('fraud_flag').order_by('-created_at')[:10]
    unread_count = Notification.objects.filter(merchant=merchant, is_read=False).count()

    return render(request, 'fraud_engine/dashboard.html', {
        'merchant': merchant,
        'total_transactions': total_transactions,
        'approved_count': approved_count,
        'pending_count': pending_count,
        'blocked_count': blocked_count,
        'feedback_count': feedback_count,
        'recent_transactions': recent_transactions,
        'unread_count': unread_count,
        'api_url': request.build_absolute_uri('/check-transaction/'),
    })


@login_required
def settings_page(request):
    merchant, redirect_resp = _merchant_required(request)
    if redirect_resp:
        return redirect_resp
    unread_count = Notification.objects.filter(merchant=merchant, is_read=False).count()
    return render(request, 'fraud_engine/settings.html', {
        'merchant': merchant,
        'unread_count': unread_count,
        'vapid_public_key': settings.VAPID_PUBLIC_KEY,
    })


@login_required
def transactions_list(request):
    merchant, redirect_resp = _merchant_required(request)
    if redirect_resp:
        return redirect_resp
    base_qs = Transaction.objects.filter(merchant=merchant).select_related('fraud_flag')

    verdict = request.GET.get('verdict')
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')

    if verdict:
        base_qs = base_qs.filter(fraud_flag__status=verdict)
    if date_from:
        base_qs = base_qs.filter(created_at__gte=date_from)
    if date_to:
        base_qs = base_qs.filter(created_at__lte=date_to)

    base_qs = base_qs.order_by('-created_at')

    paginator = Paginator(base_qs, 20)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)
    unread_count = Notification.objects.filter(merchant=merchant, is_read=False).count()

    return render(request, 'fraud_engine/transactions.html', {
        'page_obj': page_obj,
        'merchant': merchant,
        'unread_count': unread_count,
    })


@login_required
def transaction_detail(request, transaction_id):
    merchant, redirect_resp = _merchant_required(request)
    if redirect_resp:
        return redirect_resp
    transaction = get_object_or_404(Transaction, id=transaction_id, merchant=merchant)
    fraud_flag = get_object_or_404(FraudFlag, transaction=transaction)
    unread_count = Notification.objects.filter(merchant=merchant, is_read=False).count()

    try:
        feedback = Feedback.objects.get(transaction=transaction)
    except Feedback.DoesNotExist:
        feedback = None

    return render(request, 'fraud_engine/transaction_detail.html', {
        'transaction': transaction,
        'fraud_flag': fraud_flag,
        'feedback': feedback,
        'merchant': merchant,
        'unread_count': unread_count,
    })


@csrf_exempt
@require_POST
@login_required
def push_subscribe(request):
    merchant, redirect_resp = _merchant_required(request)
    if redirect_resp:
        return redirect_resp
    try:
        body = json.loads(request.body)
        endpoint = body.get('endpoint')
        p256dh = body.get('keys', {}).get('p256dh')
        auth = body.get('keys', {}).get('auth')
        if not all([endpoint, p256dh, auth]):
            return JsonResponse({'error': 'Missing subscription keys'}, status=400)
        PushSubscription.objects.update_or_create(
            merchant=merchant,
            endpoint=endpoint,
            defaults={'p256dh_key': p256dh, 'auth_key': auth},
        )
        return JsonResponse({'status': 'ok'})
    except Exception as e:
        logger.exception("Push subscription failed")
        return JsonResponse({'error': str(e)}, status=500)


@login_required
def notifications_list(request):
    merchant, redirect_resp = _merchant_required(request)
    if redirect_resp:
        return redirect_resp
    notifications = Notification.objects.filter(merchant=merchant)[:50]
    unread_count = Notification.objects.filter(merchant=merchant, is_read=False).count()

    if request.method == 'POST':
        Notification.objects.filter(merchant=merchant, is_read=False).update(is_read=True)
        return redirect('notifications')

    return render(request, 'fraud_engine/notifications.html', {
        'notifications': notifications,
        'unread_count': unread_count,
        'merchant': merchant,
    })


@login_required
def notification_mark_read(request, notification_id):
    merchant, redirect_resp = _merchant_required(request)
    if redirect_resp:
        return redirect_resp
    notif = get_object_or_404(Notification, id=notification_id, merchant=merchant)
    notif.is_read = True
    notif.save(update_fields=['is_read'])
    return redirect('notifications')


@login_required
def webhook_config(request):
    merchant, redirect_resp = _merchant_required(request)
    if redirect_resp:
        return redirect_resp
    if request.method == 'POST':
        webhook_url = request.POST.get('webhook_url', '').strip() or None
        merchant.webhook_url = webhook_url
        merchant.save(update_fields=['webhook_url'])
        messages.success(request, 'Webhook settings saved.')
    return redirect('dashboard')


@login_required
def submit_feedback(request, transaction_id):
    merchant, redirect_resp = _merchant_required(request)
    if redirect_resp:
        return redirect_resp
    transaction = get_object_or_404(Transaction, id=transaction_id, merchant=merchant)

    if request.method != 'POST':
        return redirect('transaction_detail', transaction_id=transaction_id)

    outcome = request.POST.get('outcome')
    notes = request.POST.get('notes', '').strip()

    if outcome not in ('confirmed_fraud', 'false_positive'):
        messages.error(request, 'Invalid outcome value.')
        return redirect('transaction_detail', transaction_id=transaction_id)

    Feedback.objects.update_or_create(
        transaction=transaction,
        defaults={
            'merchant': merchant,
            'outcome': outcome,
            'notes': notes,
            'resolved_at': timezone.now(),
        }
    )

    label = 'Confirmed Fraud' if outcome == 'confirmed_fraud' else 'False Positive'
    messages.success(request, f'Transaction marked as {label}.')
    return redirect('transaction_detail', transaction_id=transaction_id)
