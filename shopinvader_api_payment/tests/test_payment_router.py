# Copyright 2024 ACSONE SA (https://acsone.eu).
# License LGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import jwt
from fastapi import status
from requests import Response

from odoo.exceptions import ValidationError

from ..routers import payment_router
from ..routers.payment import payment_helper
from ..routers.utils import Payable
from .common import TestPaymentCommon


class TestPaymentCart(TestPaymentCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        cls.init_provider()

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

    def test_get_payment_methods(self):
        with self._create_test_client(router=payment_router) as test_client:
            response: Response = test_client.get(
                f"/payment/methods?payable={self.encoded_payable}"
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        res = response.json()
        self.assertEqual(res["payable"], self.encoded_payable)
        self.assertEqual(res["payable_reference"], self.payable_rec.name)
        self.assertEqual(res["amount"], self.payable_rec.amount)
        self.assertEqual(
            res["amount_formatted"],
            self.payable_rec.currency_id.format(self.payable_rec.amount),
        )
        providers = res["providers"]
        self.assertEqual(len(providers), 2)
        self.assertEqual(providers[0]["id"], self.demo_method_2.id)
        self.assertEqual(providers[1]["id"], self.demo_method_1.id)

        brands = providers[0]["payment_icons"]
        self.assertEqual(len(brands), 3)
        brand_names = {brand["name"] for brand in brands}
        self.assertIn(self.demo_2_brand_1.name, brand_names)
        self.assertIn(self.demo_2_brand_2.name, brand_names)
        self.assertIn(self.demo_2_brand_3.name, brand_names)

    def test_create_payment_transaction_from_method_id(self):
        """
        Create payment transaction having chosen demo provider
        """
        data = {
            "payable": self.encoded_payable,
            "flow": "redirect",
            "method_id": self.demo_method_1.id,
            "frontend_redirect_url": "www.rtbf.be",
        }
        with self._create_test_client(router=payment_router) as test_client:
            response: Response = test_client.post("/payment/transactions", json=data)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.text)
        res = response.json()
        self.assertEqual(res["provider_id"], self.demo_provider.id)
        self.assertEqual(res["provider_code"], self.demo_provider.code)
        self.assertEqual(res["reference"], self.payable_rec.name)
        self.assertEqual(res["amount"], self.payable_rec.amount)
        self.assertEqual(res["currency_id"], self.payable_rec.currency_id.id)
        self.assertEqual(res["partner_id"], self.payable_rec.partner_id.id)

        # Ensure a payment transaction was created
        self.assertTrue(
            self.env["payment.transaction"].search(
                [("reference", "=", self.payable_rec.name)]
            )
        )

    def test_create_payment_transaction_from_deprecated_provider_id(self):
        """
        Create payment transaction having chosen demo provider
        """
        data = {
            "payable": self.encoded_payable,
            "flow": "redirect",
            "provider_id": self.demo_method_1.id,
            "frontend_redirect_url": "www.rtbf.be",
        }
        with self._create_test_client(router=payment_router) as test_client:
            response: Response = test_client.post("/payment/transactions", json=data)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.text)
        res = response.json()
        self.assertEqual(res["provider_id"], self.demo_provider.id)
        self.assertEqual(res["provider_code"], self.demo_provider.code)
        self.assertEqual(res["reference"], self.payable_rec.name)
        self.assertEqual(res["amount"], self.payable_rec.amount)
        self.assertEqual(res["currency_id"], self.payable_rec.currency_id.id)
        self.assertEqual(res["partner_id"], self.payable_rec.partner_id.id)

        # Ensure a payment transaction was created
        self.assertTrue(
            self.env["payment.transaction"].search(
                [("reference", "=", self.payable_rec.name)]
            )
        )

        def test_create_payment_transaction_without_method(self):
            """
            Create payment transaction having chosen demo provider
            """
            data = {
                "payable": self.encoded_payable,
                "flow": "redirect",
                "frontend_redirect_url": "www.rtbf.be",
            }
            with self._create_test_client(router=payment_router) as test_client:
                response: Response = test_client.post(
                    "/payment/transactions", json=data
                )
            self.assertEqual(
                response.status_code,
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                response.text,
            )

    def test_get_tx_from_notification_data(self):
        helper = payment_helper(self.env)
        data = {
            "payable": self.encoded_payable,
            "flow": "redirect",
            "method_id": self.demo_method_1.id,
            "frontend_redirect_url": "www.rtbf.be",
        }
        with self._create_test_client(router=payment_router) as test_client:
            response: Response = test_client.post("/payment/transactions", json=data)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.text)
        tx = helper._get_tx_from_notification_data(
            self.demo_provider.code, {"reference": self.payable_rec.name}
        )
        self.assertEqual(tx.reference, self.payable_rec.name)
        with (
            self.assertRaises(ValidationError),
            self.assertLogs(
                "odoo.addons.payment.models.payment_transaction", level="WARNING"
            ),
        ):
            helper._get_tx_from_notification_data(
                self.demo_provider.code, {"reference": "unknown"}
            )

    def test_payable_not_signed_with_database_secret(self):
        """Transactions are created only for payables signed by the database.

        The routes are public and create transactions in sudo mode: the signed
        payable is the only thing binding the amount and the partner.
        """
        payable = Payable.decode(self.env, self.encoded_payable).model_dump()
        payable["amount"] = 0.01
        forged = jwt.encode(payload=payable, key="x" * 32, algorithm="HS256")
        tx_count = self.env["payment.transaction"].search_count([])
        with self._create_test_client(router=payment_router) as test_client:
            response: Response = test_client.get(f"/payment/methods?payable={forged}")
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
            response = test_client.post(
                "/payment/transactions",
                json={
                    "payable": forged,
                    "flow": "redirect",
                    "method_id": self.demo_method_1.id,
                    "frontend_redirect_url": "www.rtbf.be",
                },
            )
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(
            self.env["payment.transaction"].search_count([]),
            tx_count,
        )
