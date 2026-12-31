# Payment configuration

- Receiving bank: VietinBank (`ICB`, BIN `970415`). The account number and
  beneficiary name belong in files Git ignores, never in the examples. Containers
  read the `VIETQR_*` values from the root `.env`; an API started outside Docker
  reads `backend/.env`.
- Prices are in VND. The admin form offers no other currency, and VietQR accepts
  no other.
- A VietQR order expires after 30 minutes (`ORDER_EXPIRE_MINUTES=30`). The API and
  the worker both need the setting; Compose passes it to both.
- COD is available too. Shipping is free: the total contains merchandise only.

After changing the root `.env`, run `docker compose up -d`. It recreates the
containers whose settings changed; `docker compose restart` keeps the old values.
`arq_worker` and Redis must be running for orders to expire and release their
stock.

## The QR image needs no API key

The code is a real VietQR. The page loads it from VietQR.io's
[Quick Link](https://www.vietqr.io/danh-sach-api/link-tao-ma-nhanh/), which needs
no account. Read on 2026-12-23:

- Limit: 10 codes per 10 seconds per IP address. For official projects the page
  asks you to create your own template.
- Do not add the API that takes `x-client-id` and `x-api-key` (`/v2/generate`).
  It returns the same code, reports nothing about received money, and
  [stops on 2027-01-01](https://www.vietqr.io/thong-bao-cap-nhat).
- The same notice plans to end PNG and JPEG images during the following year and
  recommends SVG. No date is given. `backend/app/integrations/vietqr.py` asks for
  PNG, and so does the "Save QR image" button.

For a demo without real money, see [DEMO_PAYMENTS.md](DEMO_PAYMENTS.md).

## Automatic confirmation: connection still required

The application currently generates a VietQR image and accepts its own payment
webhook contract. It does not yet have a SePay or Casso adapter. Bank details and
a webhook secret alone do not activate automatic bank notifications.

Recommended next integration: SePay. The account owner must first create an
account at https://my.sepay.vn and connect VietinBank using the provider's flow:
https://docs.sepay.vn/ket-noi-vietinbank.html

Enter identity details and complete bank verification only in the official
connection flow. Do not put banking passwords, identity documents or OTPs in
repository files or chat.

The official VietinBank personal-account guide requires transfer descriptions
to start with `SEVQR`. Before enabling this provider, implement and verify:

1. QR memos compatible with `SEVQR`, retaining unambiguous order matching.
2. A provider-specific adapter for incoming transfer events, including its
   authentication scheme, receiving account, direction, amount and transaction ID.
3. Compatibility with duplicate, mismatched and late-payment reconciliation.
4. A public HTTPS webhook address reachable by the provider.
5. A real small incoming transfer proving that exactly the matching order is paid.

SePay's native JSON and authentication are different from the existing
`POST /api/v1/orders/vietqr-webhook` contract (`X-Webhook-Secret`,
`transaction_id`, `amount`, `content`). Do not connect native SePay events
directly to that endpoint without an adapter.

Webhook documentation: https://docs.sepay.vn/tich-hop-webhooks.html

Facts for that adapter, read from SePay's documentation on 2026-12-23:

- Fields: `id` (use it to drop duplicates), `transferType` (`in` or `out`),
  `transferAmount`, `content`, `accountNumber`, `transactionDate` (Vietnam time
  without an offset).
- Authentication: `Authorization: Apikey ...`, or the recommended HMAC signature
  in `X-SePay-Signature`.
- It expects 200 or 201 with `{"success": true}` within 30 seconds and otherwise
  retries, 8 attempts in all.
- A test mode sends fake transfers. The free plan covers 50 incoming transfers a
  month.

Until that integration is completed and verified, payment confirmation remains
manual through the admin order status action. Do not advertise automatic
confirmation as active.
