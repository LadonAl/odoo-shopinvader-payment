# Copyright 2026 Akretion (http://www.akretion.com).
# @author Florian Mounier <florian.mounier@akretion.com>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from unittest.mock import patch

from fastapi import status
from requests import Response

from odoo.addons.payment import utils as payment_utils
from odoo.addons.shopinvader_api_payment.routers.utils import Payable
from odoo.addons.shopinvader_api_payment.tests.common import TestPaymentCommon

from ..routers.payment_stripe import payment_router


class TestPaymentStripe(TestPaymentCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env["res.partner"].create({"name": "Customer"})

        cls.stripe_provider = cls.env.ref("payment.payment_provider_stripe")
        cls.stripe_provider.write(
            {
                "is_published": True,
                "stripe_secret_key": "dummy_secret_key",
                "stripe_publishable_key": "dummy_publishable_key",
                "stripe_webhook_secret": "dummy_webhook_secret",
            }
        )

        cls.stripe_method_1 = cls.env.ref("payment_stripe.payment_method_paypal")

        cls.stripe_method_2 = cls.env.ref("payment_stripe.payment_method_card")

        cls.stripe_method_1.write({"active": True})
        cls.stripe_method_2.write({"active": True})

    def setUp(self) -> None:
        super().setUp()
        self.payable_rec = self._create_payable_record(self.partner)
        payable = Payable(
            payable_id=self.payable_rec.id,
            payable_model="payable.test.model",
            payable_reference=self.payable_rec.name,
            amount=self.payable_rec.amount,
            currency_id=self.payable_rec.currency_id.id,
            partner_id=self.payable_rec.partner_id.id,
            company_id=self.payable_rec.company_id.id,
        )
        self.encoded_payable = payable.encode(self.env)

    def _run_processing(self):
        """Run the cron that processes the payment data queued by the return route."""
        with self.registry_test_mode():
            self.env(su=True).ref("payment.processing_cron").method_direct_trigger()

    def _amount_and_currency(self, tx):
        return {
            "amount": payment_utils.to_minor_currency_units(tx.amount, tx.currency_id),
            "currency": tx.currency_id.name.lower(),
        }

    def test_stripe_payment_transaction(self):
        data = {
            "payable": self.encoded_payable,
            "flow": "redirect",
            "method_id": self.stripe_method_1.id,
            "frontend_redirect_url": "https://www.example.com",
        }
        payment_method_response = {
            "card": {"last4": "4242"},
            "id": "pm_1KVZSNAlCFm536g8sYB92I1G",
            "type": "card",
        }

        def mock_stripe_stripe_create_intent(self):
            return {"client_secret": "secret"}

        with (
            self._create_test_client(router=payment_router) as test_client,
            patch(
                "odoo.addons.payment.models.payment_provider.PaymentProvider"
                "._send_api_request",
                return_value=payment_method_response,
            ),
            patch.object(
                type(self.env["payment.transaction"]),
                "_stripe_create_intent",
                mock_stripe_stripe_create_intent,
            ),
        ):
            response: Response = test_client.post("/payment/transactions", json=data)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.text)
        res = response.json()
        self.assertEqual(res["provider_id"], self.stripe_provider.id)
        self.assertEqual(res["provider_code"], self.stripe_provider.code)
        self.assertEqual(res["reference"], self.payable_rec.name)
        self.assertEqual(res["amount"], self.payable_rec.amount)
        self.assertEqual(res["currency_id"], self.payable_rec.currency_id.id)
        self.assertEqual(res["partner_id"], self.payable_rec.partner_id.id)
        self.assertIn("stripe/checkout_return", res["return_url"])
        self.assertIn("redirect_url=", res["return_url"])
        self.assertIn("www.example.com", res["return_url"])

        # Ensure a payment transaction was created
        tx = self.env["payment.transaction"].search(
            [("reference", "=", self.payable_rec.name)]
        )
        self.assertTrue(tx)
        self.assertEqual(tx.state, "draft")

        data = {
            "reference": self.payable_rec.name,
            "redirect_url": "https://www.example.com/redirect",
        }
        payment_response = {
            "card": {"last4": "4242"},
            "type": "card",
            "id": "pm_1KVZSNAlCFm536g8sYB92I1G",
            "status": "pending",
            "description": self.payable_rec.name,
            **self._amount_and_currency(tx),
        }

        with (
            self._create_test_client(router=payment_router) as test_client,
            patch(
                "odoo.addons.payment.models.payment_provider.PaymentProvider"
                "._send_api_request",
                return_value=payment_response,
            ),
        ):
            response: Response = test_client.get(
                "/payment/providers/stripe/checkout_return",
                params=data,
                follow_redirects=False,
            )

        self.assertEqual(response.status_code, status.HTTP_303_SEE_OTHER, response.text)
        self.assertIn("www.example.com/redirect", response.headers["Location"])
        # The payment data are queued, not processed in the request
        self.assertIn("status=pending", response.headers["Location"])
        self.assertEqual(tx.state, "draft")
        self.assertEqual(len(tx.payment_data_ids), 1)
        self._run_processing()
        self.assertEqual(tx.state, "pending")

    def test_stripe_checkout_return_wrong_reference(self):
        """A payment intent created for another reference must be refused."""
        data = {
            "payable": self.encoded_payable,
            "flow": "redirect",
            "method_id": self.stripe_method_1.id,
            "frontend_redirect_url": "https://www.example.com",
        }

        def mock_stripe_stripe_create_intent(self):
            return {"client_secret": "secret"}

        with (
            self._create_test_client(router=payment_router) as test_client,
            patch.object(
                type(self.env["payment.transaction"]),
                "_stripe_create_intent",
                mock_stripe_stripe_create_intent,
            ),
        ):
            response: Response = test_client.post("/payment/transactions", json=data)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.text)
        tx = self.env["payment.transaction"].search(
            [("reference", "=", self.payable_rec.name)]
        )
        self.assertEqual(tx.state, "draft")

        payment_response = {
            "card": {"last4": "4242"},
            "type": "card",
            "id": "pm_1KVZSNAlCFm536g8sYB92I1G",
            "status": "succeeded",
            "description": "another reference",
            **self._amount_and_currency(tx),
        }
        with (
            self._create_test_client(router=payment_router) as test_client,
            patch(
                "odoo.addons.payment.models.payment_provider.PaymentProvider"
                "._send_api_request",
                return_value=payment_response,
            ),
            self.assertLogs(
                "odoo.addons.shopinvader_api_payment_provider_stripe"
                ".routers.payment_stripe",
                level="WARNING",
            ),
        ):
            response = test_client.get(
                "/payment/providers/stripe/checkout_return",
                params={
                    "reference": self.payable_rec.name,
                    "redirect_url": "https://www.example.com/redirect",
                },
                follow_redirects=False,
            )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN, response.text)
        self._run_processing()
        self.assertEqual(tx.state, "draft")
        self.assertFalse(tx.payment_data_ids)
