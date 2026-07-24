from django.contrib import admin
from .models import Merchant, Transaction, FraudFlag, Feedback

admin.site.register(Merchant)
admin.site.register(Transaction)
admin.site.register(FraudFlag)
admin.site.register(Feedback)
