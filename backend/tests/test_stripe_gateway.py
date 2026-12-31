"""StripeGateway against a stand-in for the network: what is sent, and how answers are read."""

import json
import logging
import time
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlsplit

import pytest
import stripe

from app.core.config import get_settings
from app.integrations.stripe_checkout import (
    InvalidWebhook,
    PaymentUnavailable,
    RefundRefused,
    SessionRequest,
    StripeGateway,
)

KEY = "sk_test_never_show_this"
SECRET = "whsec_never_show_this"
NO_ANSWER = None


class FakeNetwork(stripe.HTTPClient):
    """Hands out the listed answers in turn; the real library still does the retrying."""

    name = "fake"

    def __init__(self, *answers):
        super().__init__()
        self._answers = list(answers)
        self.sent = []

    def _sleep_time_seconds(self, num_retries):
        return 0

    def request(self, method, url, headers, post_data=None, *, _usage=None):
        parts = urlsplit(url)
        self.sent.append(
            {
                "call": f"{method} {parts.path}",
                "key": headers.get("Idempotency-Key"),
                "form": dict(parse_qsl(post_data or parts.query)),
            }
        )
        answer = self._answers.pop(0)
        if answer is NO_ANSWER:
            raise stripe.APIConnectionError("network down", should_retry=True)
        status, body = answer
        return json.dumps(body), status, {"request-id": "req_1"}


def gateway(*answers, key=KEY, secret=SECRET):
    network = FakeNetwork(*answers)
    settings = get_settings().model_copy(
        update={"stripe_secret_key": key, "stripe_webhook_secret": secret}
    )
    return StripeGateway(settings, http_client=network), network


def session(**overrides):
    return 200, {
        "id": "cs_1",
        "object": "checkout.session",
        "status": "open",
        "payment_status": "unpaid",
        "url": "https://checkout.stripe.test/cs_1",
        "amount_total": 500000,
        "currency": "vnd",
        "client_reference_id": "abc",
        **overrides,
    }


def refusal(status, code=None, kind="invalid_request_error", message="No"):
    return status, {"error": {"type": kind, "code": code, "message": message}}


REQUEST = SessionRequest(
    order_code="abc",
    title="TrueLook order #12",
    description="2 x Polo (M)",
    amount=500000,
    expires_at=datetime(2026, 12, 31, 10, 1, tzinfo=timezone.utc),
    return_url="http://localhost:3000/store/orders/abc",
)


def test_payment_page_charges_the_order_total_in_whole_dong():
    stripe_gateway, network = gateway(session())

    created = stripe_gateway.create_session(REQUEST)

    assert (created.id, created.status, created.paid) == ("cs_1", "open", False)
    assert created.url == "https://checkout.stripe.test/cs_1"
    assert (created.amount, created.currency) == (500000, "vnd")
    assert created.order_code == "abc"
    assert network.sent == [
        {
            "call": "post /v1/checkout/sessions",
            "key": "checkout-abc",
            # Everything Stripe learns about the order: no name, phone, address or email.
            "form": {
                "mode": "payment",
                "allowed_payment_method_types[0]": "card",
                "adaptive_pricing[enabled]": "false",
                "locale": "en",
                "branding_settings[display_name]": "TrueLook",
                "client_reference_id": "abc",
                "expires_at": "1798711260",
                "line_items[0][quantity]": "1",
                "line_items[0][price_data][currency]": "vnd",
                "line_items[0][price_data][unit_amount]": "500000",
                "line_items[0][price_data][product_data][name]": "TrueLook order #12",
                "line_items[0][price_data][product_data][description]": "2 x Polo (M)",
                "payment_intent_data[description]": "TrueLook order #12",
                "success_url": "http://localhost:3000/store/orders/abc",
                "cancel_url": "http://localhost:3000/store/orders/abc",
            },
        }
    ]


def test_lost_answer_is_asked_again_with_the_same_key():
    # Stripe may have opened the page before the line dropped: the key makes it answer with that one.
    stripe_gateway, network = gateway(NO_ANSWER, session())

    assert stripe_gateway.create_session(REQUEST).id == "cs_1"
    assert [sent["key"] for sent in network.sent] == ["checkout-abc", "checkout-abc"]
    assert network.sent[0] == network.sent[1]


def test_no_network_is_reported_as_card_payment_unavailable():
    stripe_gateway, _ = gateway(NO_ANSWER, NO_ANSWER)

    with pytest.raises(PaymentUnavailable) as error:
        stripe_gateway.create_session(REQUEST)

    assert (error.value.status_code, error.value.code) == (
        503,
        "card_payment_unavailable",
    )


def test_refused_key_is_never_shown_or_logged(caplog):
    # Stripe's message repeats the key it refused.
    stripe_gateway, _ = gateway(
        refusal(401, message=f"Invalid API Key provided: {KEY}")
    )

    with (
        caplog.at_level(logging.DEBUG),
        pytest.raises(PaymentUnavailable) as error,
    ):
        stripe_gateway.create_session(REQUEST)

    assert KEY not in error.value.message
    assert KEY not in caplog.text
    assert "AuthenticationError" in caplog.text
    assert "req_1" in caplog.text


def test_reads_the_real_state_of_a_session():
    stripe_gateway, network = gateway(
        session(status="complete", payment_status="paid", url=None)
    )

    found = stripe_gateway.get_session("cs_1")

    assert (found.status, found.paid, found.url) == ("complete", True, None)
    assert network.sent[0]["call"] == "get /v1/checkout/sessions/cs_1"


def test_session_of_another_sandbox_is_none():
    stripe_gateway, _ = gateway(
        refusal(404, "resource_missing"), refusal(404, "resource_missing")
    )

    assert stripe_gateway.get_session("cs_old") is None
    assert stripe_gateway.close_session("cs_old") is None


def test_nobody_can_pay_on_a_closed_page():
    stripe_gateway, network = gateway(session(status="expired", url=None))

    assert stripe_gateway.close_session("cs_1") is None
    assert network.sent[0]["call"] == "post /v1/checkout/sessions/cs_1/expire"


def test_page_that_had_already_closed_by_itself_counts_as_closed():
    stripe_gateway, _ = gateway(refusal(400), session(status="expired", url=None))

    assert stripe_gateway.close_session("cs_1") is None


def test_page_with_a_payment_on_its_way_is_not_reported_as_closed():
    stripe_gateway, _ = gateway(refusal(400), session(status="open"))

    late = stripe_gateway.close_session("cs_1")
    assert late is not None and not late.paid


def test_closing_a_session_already_paid_returns_the_payment():
    # Stripe refuses to close a finished session; the caller must learn that it was paid.
    stripe_gateway, _ = gateway(
        refusal(400), session(status="complete", payment_status="paid")
    )

    assert stripe_gateway.close_session("cs_1").paid


def paid_session(refunded=False):
    charge = {"id": "ch_1", "object": "charge", "refunded": refunded}
    return session(
        status="complete",
        payment_status="paid",
        payment_intent={
            "id": "pi_1",
            "object": "payment_intent",
            "latest_charge": charge,
        },
    )


@pytest.mark.parametrize("status", ["succeeded", "pending"])
def test_refund_has_one_key_per_order(status):
    stripe_gateway, network = gateway(
        paid_session(), (200, {"id": "re_1", "object": "refund", "status": status})
    )

    stripe_gateway.refund("cs_1", "abc")

    assert network.sent[1] == {
        "call": "post /v1/refunds",
        "key": "refund-abc",
        "form": {"payment_intent": "pi_1"},
    }


def test_money_returned_in_the_stripe_dashboard_is_not_returned_twice():
    stripe_gateway, network = gateway(paid_session(refunded=True))

    stripe_gateway.refund("cs_1", "abc")

    assert [sent["call"] for sent in network.sent] == ["get /v1/checkout/sessions/cs_1"]


@pytest.mark.parametrize(
    "answers",
    [
        [paid_session(), refusal(400)],
        [paid_session(), (200, {"id": "re_1", "object": "refund", "status": "failed"})],
        [refusal(404, "resource_missing")],
    ],
    ids=["refused", "failed", "unknown payment"],
)
def test_refund_that_did_not_happen_is_an_error(answers):
    stripe_gateway, _ = gateway(*answers)

    with pytest.raises(RefundRefused) as error:
        stripe_gateway.refund("cs_1", "abc")

    assert (error.value.status_code, error.value.code) == (409, "refund_refused")


def test_refund_without_an_answer_can_be_tried_again():
    stripe_gateway, _ = gateway(paid_session(), NO_ANSWER, NO_ANSWER)

    with pytest.raises(PaymentUnavailable):
        stripe_gateway.refund("cs_1", "abc")


def event(kind="checkout.session.completed", session_id="cs_1"):
    return json.dumps(
        {
            "id": "evt_1",
            "object": "event",
            "type": kind,
            "data": {"object": {"id": session_id, "object": "checkout.session"}},
        }
    ).encode()


def signed(payload, secret=SECRET, at=None):
    return stripe.WebhookSignature.generate_signature_header(
        payload.decode(), secret, at
    )


def test_signed_call_names_the_finished_session():
    stripe_gateway, _ = gateway()
    payload = event()

    assert stripe_gateway.completed_session_id(payload, signed(payload)) == "cs_1"


def test_other_events_name_no_session():
    stripe_gateway, _ = gateway()
    payload = event(kind="payment_intent.created")

    assert stripe_gateway.completed_session_id(payload, signed(payload)) is None


@pytest.mark.parametrize(
    ("payload", "signature"),
    [
        (event(), signed(event(), secret="whsec_someone_else")),
        (event(session_id="cs_2"), signed(event())),
        (event(), None),
        (event(), "nonsense"),
        (event(), signed(event(), at=int(time.time()) - 3600)),
        (b"{", signed(b"{")),
        (b"\xff", "t=1,v1=00"),
    ],
    ids=["secret", "changed body", "missing", "nonsense", "old", "json", "bytes"],
)
def test_call_not_signed_by_stripe_is_refused(payload, signature):
    stripe_gateway, _ = gateway()

    with pytest.raises(InvalidWebhook) as error:
        stripe_gateway.completed_session_id(payload, signature)

    assert (error.value.status_code, error.value.code) == (400, "invalid_webhook")


def test_refused_signature_does_not_reveal_the_secret():
    # The library's own message quotes the end of the secret when the header asks for it.
    stripe_gateway, _ = gateway()
    header = "t=1,v1=00,secret=whsec_*************zzzz"

    with pytest.raises(InvalidWebhook) as error:
        stripe_gateway.completed_session_id(event(), header)

    assert SECRET[-4:] not in error.value.message


def test_webhook_without_a_configured_secret_is_refused():
    stripe_gateway, _ = gateway(secret="")

    with pytest.raises(PaymentUnavailable):
        stripe_gateway.completed_session_id(event(), signed(event(), secret=" "))


def test_without_a_key_nothing_is_sent():
    stripe_gateway, network = gateway(key="")

    assert stripe_gateway.enabled is False
    for call in (
        lambda: stripe_gateway.create_session(REQUEST),
        lambda: stripe_gateway.get_session("cs_1"),
        lambda: stripe_gateway.close_session("cs_1"),
        lambda: stripe_gateway.refund("cs_1", "abc"),
    ):
        with pytest.raises(PaymentUnavailable):
            call()
    assert network.sent == []


def test_app_builds_the_gateway_from_its_settings():
    from app.main import create_app

    settings = get_settings().model_copy(update={"stripe_secret_key": KEY})

    assert create_app(settings).state.payment_gateway.enabled is True
    assert create_app(get_settings()).state.payment_gateway.enabled is False
