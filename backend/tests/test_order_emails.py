"""The text a customer reads in the order emails."""

from datetime import datetime

import pytest

from app.features.orders.model import Order, OrderItem
from app.features.users.model import User
from app.integrations.email import render_email_template
from app.jobs.emails import (
    send_order_confirmation_email,
    send_payment_received_email,
    send_welcome_email,
)
from tests.factories import make_product


class RenderingSender:
    async def send(self, subject, recipient, template_name, context):
        self.html = await render_email_template(template_name, context)


def _order(db_session, **fields) -> Order:
    user = User(
        username="mai",
        email="mai@example.com",
        password_hash="unused",
        role="customer",
        first_name="Mai",
    )
    product = make_product(db_session, name="Áo sơ mi")
    variant = product.variants[0]
    values = {
        "total_amount": 100000,
        "currency": "VND",
        "status": "pending",
        "payment_method": "stripe",
        "expires_at": datetime(2026, 12, 22, 20, 0),  # UTC, as the database stores it
        **fields,
    }
    db_session.add(user)
    db_session.flush()
    order = Order(
        user_id=user.id,
        customer_name="Mai",
        customer_phone="0912345678",
        shipping_address="Hà Nội",
        items=[
            OrderItem(
                product_id=product.id,
                product_name=product.name,
                variant_id=variant.id,
                sku=variant.sku,
                size=variant.size,
                color_name=variant.color_name,
                unit_price=values["total_amount"],
                quantity=1,
                subtotal=values["total_amount"],
            )
        ],
        **values,
    )
    db_session.add(order)
    db_session.commit()
    return order


async def _confirmation(db_session, order) -> str:
    sender = RenderingSender()
    await send_order_confirmation_email(db_session, order.id, sender)
    return sender.html


async def _receipt(db_session, order) -> str:
    sender = RenderingSender()
    await send_payment_received_email(db_session, order.id, sender)
    return sender.html


@pytest.mark.anyio
async def test_unpaid_card_order_says_until_when_and_where_to_pay(db_session):
    html = await _confirmation(db_session, _order(db_session))

    assert "pay by card before <strong>23/12/2026 03:00</strong> (Vietnam time)" in html
    # The email arrives after the shopper may have closed the payment page.
    assert "<strong>My orders</strong> and choose <strong>Pay now</strong>" in html
    assert "when your order arrives" not in html


@pytest.mark.anyio
async def test_cod_order_is_not_asked_to_pay_before_a_deadline(db_session):
    order = _order(
        db_session, payment_method="cod", status="confirmed", expires_at=None
    )
    html = await _confirmation(db_session, order)

    assert "pay <strong>100.000 ₫</strong> when your order arrives" in html
    assert "expires" not in html
    assert "N/A" not in html


@pytest.mark.anyio
async def test_order_paid_before_the_email_goes_out_is_not_asked_to_pay(db_session):
    html = await _confirmation(db_session, _order(db_session, status="paid"))

    assert "<strong>Paid</strong>" in html
    assert "expires" not in html


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("status", "label"),
    [
        ("pending", "Awaiting Payment"),
        ("confirmed", "COD Confirmed"),
        ("paid", "Paid"),
        ("shipped", "Shipped"),
        ("delivered", "Delivered"),
        ("cancelled", "Cancelled"),
        ("expired", "Expired"),
    ],
)
async def test_status_is_written_as_on_the_order_page(db_session, status, label):
    html = await _confirmation(db_session, _order(db_session, status=status))

    assert f"<strong>{label}</strong>" in html
    assert status not in html


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("amount", "currency", "text"),
    [(1250000, "VND", "1.250.000 ₫"), ("1234.5", "USD", "1,234.50 USD")],
)
async def test_money_is_written_the_usual_way(db_session, amount, currency, text):
    order = _order(
        db_session,
        total_amount=amount,
        currency=currency,
        payment_method="cod",
        status="paid",
    )

    assert text in await _confirmation(db_session, order)
    assert text in await _receipt(db_session, order)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("status", "delivery"),
    [
        ("paid", "Your order is being prepared"),
        ("shipped", "Your order is on its way"),
        ("delivered", "Your order has been delivered"),
    ],
)
async def test_receipt_describes_where_the_order_is(db_session, status, delivery):
    # A COD payment is usually recorded after the parcel has been handed over.
    order = _order(db_session, payment_method="cod", status=status)
    html = await _receipt(db_session, order)

    assert html.count("Your order ") == 1
    assert delivery in html


@pytest.mark.anyio
async def test_every_email_carries_the_shop_name(db_session):
    order = _order(db_session)
    welcome = RenderingSender()
    await send_welcome_email(db_session, order.user_id, welcome)

    for html in (
        await _confirmation(db_session, order),
        await _receipt(db_session, order),
        welcome.html,
    ):
        assert "TrueLook" in html
        assert "LuxeStore" not in html
