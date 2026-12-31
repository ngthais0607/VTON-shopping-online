"""Exercise only a disposable seeded local shop. Creates demo orders."""

import json
import secrets
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]


def main():
    values = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8-sig").splitlines():
        if line.strip() and not line.lstrip().startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip("\"'")
    base = values.get("NEXT_PUBLIC_API_BASE_URL", "http://localhost:8000")
    assert base.startswith(("http://localhost:", "http://127.0.0.1:")), (
        "Local demo only"
    )
    base = (
        base.replace("http://localhost:", "http://127.0.0.1:").rstrip("/") + "/api/v1"
    )

    def call(path, data=None, token=None, method=None, headers=None):
        hdr = {"Content-Type": "application/json", **(headers or {})}
        if token:
            hdr["Authorization"] = "Bearer " + token
        request = Request(
            base + path,
            data=json.dumps(data).encode() if data is not None else None,
            headers=hdr,
            method=method or ("POST" if data is not None else "GET"),
        )
        with urlopen(request, timeout=30) as response:
            body = response.read()
            return json.loads(body) if body else None

    customer = call(
        "/users/login",
        {
            "identifier": "user@example.com",
            "password": values["SEED_CUSTOMER_PASSWORD"],
        },
    )["access_token"]
    admin = call(
        "/users/login",
        {"identifier": "admin@example.com", "password": values["SEED_ADMIN_PASSWORD"]},
    )["access_token"]
    catalog = call("/products?limit=100")
    assert catalog["total"] == 12
    assert all(p["available_stock"] > 0 for p in catalog["items"])
    categories = call("/categories?limit=100")
    assert not {c["slug"] for c in categories["items"]} & {
        "giay",
        "phu-kien",
        "tui-xach",
    }
    product = call("/products/by-slug/ao-thun-cotton-compact-basic")
    variant = next(
        v for v in product["variants"] if v["is_active"] and v["available_stock"] > 5
    )
    initial_stock = variant["available_stock"]
    image = product["images"][0]["url"]
    with urlopen(image, timeout=20) as response:
        assert response.status == 200 and response.read().startswith(b"<svg")

    def checkout(method, key=None):
        return call(
            "/orders/checkout-cart",
            {
                "items": [{"variant_id": variant["id"], "quantity": 1}],
                "customer_name": "Demo Verification",
                "customer_phone": "0912345678",
                "shipping_address": "72 Le Thanh Ton, Quan 1, TP Ho Chi Minh",
                "payment_method": method,
            },
            customer,
            headers={"Idempotency-Key": key} if key else None,
        )

    def stock():
        detail = call("/products/by-slug/ao-thun-cotton-compact-basic")
        return next(
            v["available_stock"] for v in detail["variants"] if v["id"] == variant["id"]
        )

    cod = checkout("cod")["orders"][0]
    assert cod["status"] == "confirmed" and stock() == initial_stock - 1
    call(f"/orders/{cod['id']}/cancel", {}, customer)
    assert stock() == initial_stock
    fulfillment = checkout("cod")["orders"][0]
    for status in ("shipped", "delivered", "paid"):
        updated = call(
            f"/orders/{fulfillment['id']}/status", {"status": status}, admin, "PUT"
        )
        assert updated["status"] == status

    # Opens and closes one payment page in the Stripe sandbox. Nothing is paid.
    key = secrets.token_hex(16)
    before_card = stock()
    card, again = checkout("stripe", key), checkout("stripe", key)
    card_id = card["orders"][0]["id"]
    assert card["checkout_url"].startswith("https://checkout.stripe.com/")
    assert again["orders"][0]["id"] == card_id
    assert again["checkout_url"] == card["checkout_url"]
    assert stock() == before_card - 1
    try:
        call("/orders/stripe-webhook", {"type": "checkout.session.completed"})
    except HTTPError as error:
        # 503: STRIPE_WEBHOOK_SECRET is empty, so every call is refused.
        assert error.code in (400, 503)
        unsigned_webhook = error.code
    else:
        raise AssertionError("Webhook accepted a call that Stripe did not sign")
    call(f"/orders/{card_id}/cancel", {}, customer)
    assert stock() == before_card
    call("/dashboard/metrics", token=admin)
    print(
        json.dumps(
            {
                "catalog": 12,
                "image": "MinIO reachable",
                "cod_cancel_stock_restored": True,
                "cod_fulfillment": "shipped -> delivered -> paid",
                "card": "one order and one payment page for a repeated checkout; cancelled",
                "unsigned_webhook": unsigned_webhook,
                "created_order_ids": [cod["id"], fulfillment["id"], card_id],
            }
        )
    )


if __name__ == "__main__":
    main()
