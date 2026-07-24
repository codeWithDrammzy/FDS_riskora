from django.urls import path
from .views import landing, docs, check_transaction, transaction_feedback
from .auth_views import (
    signup, login_view, logout_view, dashboard, settings_page, transactions_list,
    transaction_detail, service_worker, push_subscribe, notifications_list,
    notification_mark_read, webhook_config, submit_feedback,
)

urlpatterns = [
    path('', landing, name='landing'),
    path('docs/', docs, name='docs'),
    path('check-transaction/', check_transaction, name='check_transaction'),
    path('transactions/<int:transaction_id>/feedback/', transaction_feedback, name='transaction_feedback'),
    path('signup/', signup, name='signup'),
    path('login/', login_view, name='login'),
    path('logout/', logout_view, name='logout'),
    path('dashboard/', dashboard, name='dashboard'),
    path('dashboard/settings/', settings_page, name='settings'),
    path('dashboard/transactions/', transactions_list, name='transactions'),
    path('dashboard/transactions/<int:transaction_id>/', transaction_detail, name='transaction_detail'),
    path('dashboard/transactions/<int:transaction_id>/feedback/', submit_feedback, name='submit_feedback'),
    path('dashboard/notifications/', notifications_list, name='notifications'),
    path('dashboard/notifications/<int:notification_id>/read/', notification_mark_read, name='notification_mark_read'),
    path('push-subscribe/', push_subscribe, name='push_subscribe'),
    path('dashboard/webhook-config/', webhook_config, name='webhook_config'),
    path('sw.js', service_worker, name='service-worker'),
]