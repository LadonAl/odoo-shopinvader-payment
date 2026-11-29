# Copyright Odoo SA (https://odoo.com)
# Copyright 2024 ACSONE SA (https://acsone.eu).
# @author Stéphane Bidoul <stephane.bidoul@acsone.eu>
# License LGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
import logging
from typing import Annotated
from urllib.parse import quote_plus

from fastapi import Depends, HTTPException, Request
from fastapi.responses import RedirectResponse

from odoo.exceptions import ValidationError

from odoo.addons.payment_stripe.controllers.main import (
    StripeController as OdooStripeController,
)
from odoo.addons.shopinvader_api_payment.routers import payment_router
from odoo.addons.shopinvader_api_payment.routers.payment import (
    PaymentHelper,
    payment_helper,
)
from odoo.addons.shopinvader_api_payment.routers.utils import (
    add_query_params_in_url,
    tx_state_to_redirect_status,
)

_logger = logging.getLogger(__name__)


@payment_router.get("/payment/providers/stripe/checkout_return")
def stripe_return_from_checkout(
    request: Request,
    helper: Annotated[PaymentHelper, Depends(payment_helper)],
) -> RedirectResponse:
    """Process the payment data sent by Stripe after redirection from checkout.

    From Odoo payment_stripe /payment/stripe/checkout_return route.
    """
    # convert QueryParam to dict so it is mutable, because
    # _include_payment_intent_in_payment_data wants to mutate it.
    data = dict(request.query_params)

    # Retrieve the tx based on the tx reference included in the return url
    tx_sudo = helper._get_tx_from_notification_data("stripe", data)

    endpoint = (
        f"payment_intents/{data.get('payment_intent')}"  # Fetch the PaymentIntent.
        if tx_sudo.operation != "validation"
        else f"setup_intents/{data.get('setup_intent')}"  # Fetch the SetupIntent.
    )
    recorded = False
    try:
        response_content = tx_sudo._send_api_request(
            "GET",
            endpoint,
            data={"expand[]": "payment_method"},  # Expand all required objects.
        )
    except ValidationError:
        _logger.error("Failed to process the return from Stripe.")
    else:
        if tx_sudo.reference != response_content.get("description"):
            _logger.warning("Received payment data with incorrect reference")
            raise HTTPException(403)
        if tx_sudo.operation != "validation":
            OdooStripeController._include_payment_intent_in_payment_data(
                response_content, data
            )
        else:
            OdooStripeController._include_setup_intent_in_payment_data(
                response_content, data
            )
        # Queue the payment data crafted with Stripe API's objects: they are processed
        # by the cron of payment (not in this request), so the transaction is still
        # not updated when the user is redirected.
        tx_sudo._record(data)
        recorded = True

    # Redirect the user to the status page
    status = "pending" if recorded else tx_state_to_redirect_status(tx_sudo.state)
    tx_reference = data.get("reference", "")
    redirect_url = data.get("redirect_url", "")
    return RedirectResponse(
        url=add_query_params_in_url(
            redirect_url, {"status": status, "reference": quote_plus(tx_reference)}
        ),
        status_code=303,
    )
