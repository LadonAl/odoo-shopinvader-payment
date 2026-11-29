# Copyright 2024 ACSONE SA (https://acsone.eu).
# License LGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from fastapi import status
from requests import Response

from odoo.addons.shopinvader_api_cart.tests.common import CommonSaleCart
from odoo.addons.shopinvader_api_payment.routers.utils import Payable

from ..routers import cart_payment_router


class TestPaymentCart(CommonSaleCart):
    def test_get_current_cart_payable_info(self):
        so = self.env["sale.order"]._create_empty_cart(
            self.default_fastapi_authenticated_partner.id
        )
        with self._create_test_client(router=cart_payment_router) as test_client:
            response: Response = test_client.get("/current/payable")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        res = response.json()
        decoded_payable = Payable.decode(self.env, res["payable"])
        self.assertEqual(decoded_payable.payable_model, "sale.order")
        self.assertEqual(decoded_payable.payable_id, so.id)
        self.assertEqual(res["payable_reference"], so.name)
        self.assertEqual(res["amount"], so.amount_total)

    def test_get_cart_via_uuid_payable_info(self):
        so = self.env["sale.order"]._create_empty_cart(
            self.default_fastapi_authenticated_partner.id
        )
        with self._create_test_client(router=cart_payment_router) as test_client:
            response: Response = test_client.get(f"/{so.uuid}/payable")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        res = response.json()
        decoded_payable = Payable.decode(self.env, res["payable"])
        self.assertEqual(decoded_payable.payable_model, "sale.order")
        self.assertEqual(decoded_payable.payable_id, so.id)
        self.assertEqual(res["payable_reference"], so.name)
        self.assertEqual(res["amount"], so.amount_total)

    def test_get_cart_payable_no_cart(self):
        with self._create_test_client(router=cart_payment_router) as test_client:
            response: Response = test_client.get("/current/payable")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_get_other_partner_cart_payable_info(self):
        """The payable of a cart is only given to the partner owning it.

        The payment routes are public and accept any signed payable: the route
        giving the payable is what binds a cart to its partner. Asking for the
        uuid of the cart of another partner gives the payable of the caller's
        own current cart (``_find_open_cart``) or nothing, never the other cart.
        """
        other_partner = self.env["res.partner"].create({"name": "Other Customer"})
        other_cart = self.env["sale.order"]._create_empty_cart(other_partner.id)
        with self._create_test_client(router=cart_payment_router) as test_client:
            response: Response = test_client.get(f"/{other_cart.uuid}/payable")
            self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
            own_cart = self.env["sale.order"]._create_empty_cart(
                self.default_fastapi_authenticated_partner.id
            )
            response = test_client.get(f"/{other_cart.uuid}/payable")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        decoded_payable = Payable.decode(self.env, response.json()["payable"])
        self.assertEqual(decoded_payable.payable_id, own_cart.id)
        self.assertNotEqual(decoded_payable.payable_id, other_cart.id)
