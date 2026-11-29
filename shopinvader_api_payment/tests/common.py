# Copyright 2024 ACSONE SA (https://acsone.eu).
# License LGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
import random
import string

from odoo.orm.model_classes import add_to_registry
from odoo.tests.common import tagged

from odoo.addons.extendable_fastapi.tests.common import FastAPITransactionCase

from ..routers.payment import payment_router


@tagged("post_install", "-at_install")
class TestPaymentCommon(FastAPITransactionCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()

        partner = cls.env["res.partner"].create(
            {"name": "FastAPI Payment Test Partner"}
        )

        cls.user = cls.env["res.users"].create(
            {
                "name": "Test User",
                "login": "user",
                "group_ids": [(6, 0, [])],
            }
        )

        cls.default_fastapi_running_user = cls.user
        cls.default_fastapi_authenticated_partner = partner.with_user(cls.user)
        cls.default_fastapi_router = payment_router

        from .models import PayableTestModel  # pylint: disable=import-outside-toplevel

        add_to_registry(cls.registry, PayableTestModel)
        cls.registry._setup_models__(cls.env.cr, ["payable.test.model"])
        cls.registry.init_models(
            cls.env.cr, ["payable.test.model"], {"models_to_check": True}
        )
        cls.addClassCleanup(cls.registry.__delitem__, "payable.test.model")

    @classmethod
    def init_provider(cls):
        cls.partner = cls.env["res.partner"].create({"name": "Customer"})

        # Payment methods belong to one provider since 20.0 and the demo provider
        # and the payment methods of `payment` are gone: create them.
        cls.demo_provider = cls.env["payment.provider"].create(
            {"name": "Demo Provider", "code": "none", "is_published": True}
        )

        def create_method(name, code, primary=None):
            return cls.env["payment.method"].create(
                {
                    "name": name,
                    "code": code,
                    "active": True,
                    "provider_id": cls.demo_provider.id,
                    "primary_payment_method_id": primary.id if primary else False,
                }
            )

        cls.demo_method_1 = create_method("PayPal", "paypal")
        cls.demo_method_2 = create_method("Card", "card")

        cls.demo_2_brand_1 = create_method(
            "American Express", "amex", cls.demo_method_2
        )
        cls.demo_2_brand_2 = create_method("Caixa", "caixa", cls.demo_method_2)
        cls.demo_2_brand_3 = create_method(
            "Cartes Bancaires", "cartes_bancaires", cls.demo_method_2
        )

    def _create_payable_record(self, partner):
        return self.env["payable.test.model"].create(
            {
                "name": "".join(random.choices(string.ascii_lowercase, k=15)),
                "amount": random.randint(1, 200),
                "partner_id": partner.id,
            }
        )
