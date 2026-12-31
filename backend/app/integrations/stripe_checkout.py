"""The only place that talks to Stripe.

A card order has one Checkout Session: a payment page that Stripe hosts, so card numbers
never reach the shop. Every call that creates something carries an idempotency key made
from the order, so asking again after a lost answer cannot open a second page or return
the money twice.
"""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import stripe
from fastapi import Request

from app.core.config import Settings
from app.core.errors import ApplicationError, ConflictError, ServiceUnavailableError

logger = logging.getLogger(__name__)

# Connect, read. The library tries a lost call once more, so a shopper waits twice this at most.
_TIMEOUT_SECONDS = (4, 10)
# Otherwise the library writes a machine id to disk and sends it along with every call.
stripe.enable_telemetry = False
# Below a warning, the library logs every order it sends and any key that Stripe refuses.
logging.getLogger("stripe").setLevel(logging.WARNING)


class PaymentUnavailable(ServiceUnavailableError):
    """Stripe gave no usable answer, or no key is configured. Nothing is known to have changed."""

    code = "card_payment_unavailable"

    def __init__(
        self,
        message: str = "Card payment is not available right now. Please try again in a few minutes.",
    ) -> None:
        super().__init__(message)


class RefundRefused(ConflictError):
    code = "refund_refused"


class InvalidWebhook(ApplicationError):
    code = "invalid_webhook"


@dataclass(frozen=True)
class SessionRequest:
    """Stripe refuses a repeated key with different details: build this from stored values only."""

    order_code: str
    title: str
    description: str
    amount: int
    expires_at: datetime
    return_url: str


@dataclass(frozen=True)
class CheckoutSession:
    id: str
    status: str | None  # open, complete or expired
    paid: bool
    url: str | None  # only while open
    amount: int | None
    currency: str | None
    order_code: str | None


class PaymentGateway(Protocol):
    @property
    def enabled(self) -> bool: ...

    def create_session(self, request: SessionRequest) -> CheckoutSession: ...

    def get_session(self, session_id: str) -> CheckoutSession | None: ...

    def close_session(self, session_id: str) -> CheckoutSession | None: ...

    def refund(self, session_id: str, order_code: str) -> None: ...

    def completed_session_id(
        self, payload: bytes, signature: str | None
    ) -> str | None: ...


class StripeGateway:
    def __init__(
        self, settings: Settings, http_client: stripe.HTTPClient | None = None
    ) -> None:
        self._webhook_secret = settings.stripe_webhook_secret
        self._client = (
            stripe.StripeClient(
                settings.stripe_secret_key,
                max_network_retries=1,
                http_client=http_client
                or stripe.RequestsClient(timeout=_TIMEOUT_SECONDS),
            )
            if settings.stripe_secret_key
            else None
        )

    @property
    def enabled(self) -> bool:
        return self._client is not None

    def create_session(self, request: SessionRequest) -> CheckoutSession:
        with self._stripe() as client:
            return _read(
                client.v1.checkout.sessions.create(
                    params={
                        "mode": "payment",
                        "allowed_payment_method_types": ["card"],
                        # The shopper sees and pays the price in đồng, as in the shop.
                        "adaptive_pricing": {"enabled": False},
                        "locale": "en",
                        # Else the page is headed with the name of the Stripe account.
                        "branding_settings": {"display_name": "TrueLook"},
                        "client_reference_id": request.order_code,
                        "expires_at": int(request.expires_at.timestamp()),
                        "line_items": [
                            {
                                "quantity": 1,
                                "price_data": {
                                    # No smaller unit: 500000 is 500.000 ₫.
                                    "currency": "vnd",
                                    "unit_amount": request.amount,
                                    "product_data": {
                                        "name": request.title,
                                        "description": request.description,
                                    },
                                },
                            }
                        ],
                        "payment_intent_data": {"description": request.title},
                        "success_url": request.return_url,
                        "cancel_url": request.return_url,
                    },
                    options={"idempotency_key": f"checkout-{request.order_code}"},
                )
            )

    def get_session(self, session_id: str) -> CheckoutSession | None:
        """None when Stripe does not know the session, as after changing to another sandbox."""
        with self._stripe() as client:
            try:
                return _read(client.v1.checkout.sessions.retrieve(session_id))
            except stripe.InvalidRequestError as exc:
                if exc.code == "resource_missing":
                    return None
                raise

    def close_session(self, session_id: str) -> CheckoutSession | None:
        """Close the payment page. None means that nobody can pay on it any more.

        Otherwise the session as it is: paid, or with a payment on its way.
        """
        with self._stripe() as client:
            try:
                client.v1.checkout.sessions.expire(session_id)
                return None
            except stripe.InvalidRequestError as exc:
                if exc.code == "resource_missing":
                    return None
        # Stripe closes only an open page. Ask what became of this one.
        session = self.get_session(session_id)
        return None if session is None or session.status == "expired" else session

    def refund(self, session_id: str, order_code: str) -> None:
        """Return the whole payment. Safe to repeat."""
        with self._stripe() as client:
            try:
                session = client.v1.checkout.sessions.retrieve(
                    session_id, params={"expand": ["payment_intent.latest_charge"]}
                )
                payment = session.payment_intent
                # Someone may have refunded it in the Stripe Dashboard. Stripe also repeats the
                # answer to a key for a day, so a refund it once refused is found only here.
                if payment.latest_charge.refunded:
                    return
                refund = client.v1.refunds.create(
                    params={"payment_intent": payment.id},
                    options={"idempotency_key": f"refund-{order_code}"},
                )
            except stripe.InvalidRequestError as exc:
                _log(exc)
                raise _refund_refused() from None
        if refund.status not in ("succeeded", "pending"):
            logger.warning("Stripe refund %s is %s", refund.id, refund.status)
            raise _refund_refused()

    def completed_session_id(self, payload: bytes, signature: str | None) -> str | None:
        """The session Stripe says is finished; None for any other event."""
        if not self._webhook_secret:
            raise PaymentUnavailable("The Stripe webhook is not configured")
        try:
            event = stripe.Webhook.construct_event(
                payload, signature, self._webhook_secret
            )
        except (ValueError, stripe.SignatureVerificationError):
            # The library's message can quote the end of the secret.
            raise InvalidWebhook("This call is not signed by Stripe") from None
        if event.type != "checkout.session.completed":
            return None
        return event.data.object.id

    @contextmanager
    def _stripe(self) -> Iterator[stripe.StripeClient]:
        if self._client is None:
            raise PaymentUnavailable()
        try:
            yield self._client
        except stripe.StripeError as exc:
            _log(exc)
            raise PaymentUnavailable() from None


def _read(session: stripe.checkout.Session) -> CheckoutSession:
    return CheckoutSession(
        id=session.id,
        status=session.status,
        paid=session.payment_status == "paid",
        url=session.url,
        amount=session.amount_total,
        currency=session.currency,
        order_code=session.client_reference_id,
    )


def _log(exc: stripe.StripeError) -> None:
    # Never its message: Stripe repeats a refused API key there.
    logger.warning(
        "Stripe call failed: %s status=%s code=%s request=%s",
        type(exc).__name__,
        exc.http_status,
        exc.code,
        exc.request_id,
    )


def _refund_refused() -> RefundRefused:
    return RefundRefused(
        "Stripe did not refund this payment. Check it in the Stripe Dashboard, "
        "then cancel the order again."
    )


def get_payment_gateway(request: Request) -> PaymentGateway:
    return request.app.state.payment_gateway
