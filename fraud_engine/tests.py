from decimal import Decimal

from django.test import TestCase, Client
from django.contrib.auth.models import User
from django.urls import reverse

from fraud_engine.models import Merchant, Transaction, FraudFlag, Feedback
from fraud_engine.rules import check_cross_merchant_fraud_history, score_transaction


class LandingPageTests(TestCase):
    """Verify the new landing page at '/' and docs at '/docs/'."""

    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(
            username='testuser', password='testpass123'
        )
        self.merchant = Merchant.objects.create(
            user=self.user,
            name='Test Shop',
            business_category='general_retail',
        )

    def test_root_shows_landing_page(self):
        resp = self.client.get('/')
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, 'fraud_engine/landing.html')
        self.assertContains(resp, 'Fraud detection for online sellers')

    def test_root_landing_has_signup_cta(self):
        resp = self.client.get('/')
        self.assertContains(resp, 'Sign Up Free')
        self.assertContains(resp, reverse('signup'))

    def test_root_landing_has_docs_link(self):
        resp = self.client.get('/')
        self.assertContains(resp, reverse('docs'))

    def test_root_landing_has_impact_stats(self):
        resp = self.client.get('/')
        self.assertContains(resp, 'NGN 340,000+')
        self.assertContains(resp, '5 rules')
        self.assertContains(resp, 'Example results based on internal testing')

    def test_root_landing_has_how_it_works(self):
        resp = self.client.get('/')
        self.assertContains(resp, 'How Riskora Works With Your Store')
        self.assertContains(resp, 'flowAnimation')

    def test_docs_page_shows_docs_content(self):
        resp = self.client.get('/docs/')
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, 'fraud_engine/docs.html')
        self.assertContains(resp, 'How Riskora Protects Your Store')

    def test_docs_page_no_how_it_works_section(self):
        resp = self.client.get('/docs/')
        self.assertNotContains(resp, 'How Riskora Works With Your Store')

    def test_logged_in_user_root_redirects_to_dashboard(self):
        self.client.login(username='testuser', password='testpass123')
        resp = self.client.get('/')
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse('dashboard'), resp.url)

    def test_logged_in_user_docs_still_works(self):
        self.client.login(username='testuser', password='testpass123')
        resp = self.client.get('/docs/')
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, 'fraud_engine/docs.html')

    def test_logged_in_user_dashboard_unchanged(self):
        self.client.login(username='testuser', password='testpass123')
        resp = self.client.get('/dashboard/')
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, 'fraud_engine/dashboard.html')

    def test_logged_in_user_root_does_not_render_landing(self):
        self.client.login(username='testuser', password='testpass123')
        resp = self.client.get('/')
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse('dashboard'), resp.url)

    def test_landing_url_name_exists(self):
        self.assertEqual(reverse('landing'), '/')

    def test_docs_url_name_exists(self):
        self.assertEqual(reverse('docs'), '/docs/')


class CrossMerchantFraudHistoryTest(TestCase):
    """Tests for cross-merchant confirmed-fraud history sharing rule."""

    def setUp(self):
        self.merchant_a = Merchant.objects.create(
            name="Merchant A", business_category='general_retail'
        )
        self.merchant_b = Merchant.objects.create(
            name="Merchant B", business_category='general_retail'
        )
        self.merchant_c = Merchant.objects.create(
            name="Merchant C", business_category='general_retail'
        )

        self.txn_a_confirmed = Transaction.objects.create(
            merchant=self.merchant_a,
            external_reference="A-CONFIRMED-001",
            buyer_id="alice-uid",
            buyer_email="alice@example.com",
            amount=Decimal("5000.00"),
            ip_address="1.2.3.4",
            device_fingerprint="fp-alice-a",
        )
        FraudFlag.objects.create(
            transaction=self.txn_a_confirmed,
            risk_score=80,
            reasons=[{"rule": "velocity", "detail": 5, "points": 30}],
            status="blocked",
        )
        Feedback.objects.create(
            transaction=self.txn_a_confirmed,
            merchant=self.merchant_a,
            outcome="confirmed_fraud",
            notes="Chargeback confirmed",
        )

        self.txn_a_false_pos = Transaction.objects.create(
            merchant=self.merchant_a,
            external_reference="A-FALSEPOS-001",
            buyer_id="bob-uid",
            buyer_email="bob@example.com",
            amount=Decimal("2000.00"),
            ip_address="5.6.7.8",
            device_fingerprint="fp-bob-a",
        )
        FraudFlag.objects.create(
            transaction=self.txn_a_false_pos,
            risk_score=70,
            reasons=[{"rule": "ip_device_mismatch", "detail": {"ip_is_new": True, "device_is_new": True}, "points": 40}],
            status="blocked",
        )
        Feedback.objects.create(
            transaction=self.txn_a_false_pos,
            merchant=self.merchant_a,
            outcome="false_positive",
            notes="Legitimate buyer, verified",
        )

        self.txn_b_alice = Transaction.objects.create(
            merchant=self.merchant_b,
            external_reference="B-ALICE-001",
            buyer_id="alice-different-id",
            buyer_email="alice@example.com",
            amount=Decimal("8000.00"),
            ip_address="9.10.11.12",
            device_fingerprint="fp-alice-b",
        )
        self.txn_b_bob = Transaction.objects.create(
            merchant=self.merchant_b,
            external_reference="B-BOB-001",
            buyer_id="bob-uid",
            buyer_email="bob@example.com",
            amount=Decimal("3000.00"),
            ip_address="13.14.15.16",
            device_fingerprint="fp-bob-b",
        )

    def test_confirmed_fraud_triggers_cross_merchant(self):
        triggered, detail = check_cross_merchant_fraud_history(self.txn_b_alice)
        self.assertTrue(triggered)
        self.assertEqual(detail["other_merchant_count"], 1)
        self.assertIn("1 other merchant(s)", detail["detail"])
        self.assertNotIn(self.merchant_a.name, detail["detail"])
        self.assertNotRegex(detail["detail"], r"id[=:]\d+")

    def test_confirmed_fraud_adds_35_points_in_scoring(self):
        score, verdict, reasons = score_transaction(self.txn_b_alice)
        cross_merchant_reasons = [r for r in reasons if r["rule"] == "cross_merchant_fraud_history"]
        self.assertEqual(len(cross_merchant_reasons), 1)
        self.assertEqual(cross_merchant_reasons[0]["points"], 35)

    def test_false_positive_does_not_trigger(self):
        triggered, detail = check_cross_merchant_fraud_history(self.txn_b_bob)
        self.assertFalse(triggered)
        self.assertEqual(detail["other_merchant_count"], 0)
        self.assertIn("No confirmed cross-merchant fraud history", detail["detail"])

    def test_false_positive_not_in_scoring(self):
        score, verdict, reasons = score_transaction(self.txn_b_bob)
        cross_merchant_reasons = [r for r in reasons if r["rule"] == "cross_merchant_fraud_history"]
        self.assertEqual(len(cross_merchant_reasons), 0)

    def test_same_merchant_history_excluded(self):
        txn_a_new = Transaction.objects.create(
            merchant=self.merchant_a,
            external_reference="A-NEW-001",
            buyer_id="alice-uid",
            buyer_email="alice@example.com",
            amount=Decimal("1000.00"),
            ip_address="1.2.3.4",
            device_fingerprint="fp-alice-a",
        )
        triggered, detail = check_cross_merchant_fraud_history(txn_a_new)
        self.assertFalse(triggered)
        self.assertEqual(detail["other_merchant_count"], 0)

    def test_same_merchant_not_double_counted_in_score(self):
        txn_a_new = Transaction.objects.create(
            merchant=self.merchant_a,
            external_reference="A-NEW-002",
            buyer_id="alice-uid",
            buyer_email="alice@example.com",
            amount=Decimal("1000.00"),
            ip_address="1.2.3.4",
            device_fingerprint="fp-alice-a",
        )
        score, verdict, reasons = score_transaction(txn_a_new)
        cross_merchant_reasons = [r for r in reasons if r["rule"] == "cross_merchant_fraud_history"]
        self.assertEqual(len(cross_merchant_reasons), 0)

    def test_multiple_merchants_counted_correctly(self):
        txn_c = Transaction.objects.create(
            merchant=self.merchant_c,
            external_reference="C-ALICE-001",
            buyer_id="alice-yet-another-id",
            buyer_email="alice@example.com",
            amount=Decimal("7000.00"),
            ip_address="20.21.22.23",
            device_fingerprint="fp-alice-c",
        )
        Feedback.objects.create(
            transaction=txn_c,
            merchant=self.merchant_c,
            outcome="confirmed_fraud",
            notes="Stolen card confirmed",
        )
        triggered, detail = check_cross_merchant_fraud_history(self.txn_b_alice)
        self.assertTrue(triggered)
        self.assertEqual(detail["other_merchant_count"], 2)
        self.assertIn("2 other merchant(s)", detail["detail"])
