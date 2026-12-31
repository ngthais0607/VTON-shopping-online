# TrueLook (AI-VTON) — E-Commerce Platform & Admin Dashboard

A full-stack clothing shop with a customer storefront, an admin dashboard, a versioned FastAPI API, variant-based inventory, COD and card checkout through Stripe, MinIO product images, and ARQ background jobs.

The current release focuses on a working commerce foundation. Virtual try-on comes in two forms: [2D try-on](docs/VTON_2D.md) on the shopper's photo (FASHN VTON v1.5) and a [3D fit preview](docs/VTON_3D.md) built from body measurements. Card payments run on Stripe's hosted payment page in a Stripe sandbox, so no real money is taken.

## 📑 Table of Contents

- [Architecture Overview](#architecture-overview)
- [Tech Stack](#tech-stack)
- [Key Features](#key-features)
- [Directory Structure](#directory-structure)
- [Prerequisites](#prerequisites)
- [Getting Started & Installation](#getting-started--installation)
- [Configuration](#configuration)
- [Default Seed Accounts](#default-seed-accounts)
- [API Documentation](#api-documentation)
- [Frontend & Session Behavior](#frontend--session-behavior)
- [Testing](#testing)
- [Operations & Backups](#operations--backups)
- [Current Limits & New Modules](#current-limits--new-modules)
- [License](#license)

<a id="architecture-overview"></a>
## 🏛 Architecture Overview

![TrueLook architecture: Next.js storefront and admin, FastAPI, MariaDB, Redis, MinIO, two ARQ workers, the FASHN try-on app, and optional SMTP delivery](docs/assets/architecture.svg)

HTTP routers validate requests, enforce authorization, and delegate to feature services. Services own SQLAlchemy queries and explicit transactions. Order policy lives in a database-independent domain module. Storage, queue, email, and Stripe are integration boundaries; worker jobs call the relevant services.

The backend uses synchronous SQLAlchemy/PyMySQL and MinIO clients. It is not a fully asynchronous I/O stack. Email enqueue after a committed write is best effort; an enqueue failure does not roll back the order. SQL and object storage are not one atomic transaction: failed image metadata writes trigger best-effort object cleanup.

<a id="tech-stack"></a>
## 💻 Tech Stack

| Layer | Technologies |
|---|---|
| Backend | Python, FastAPI, Pydantic, SQLAlchemy, Alembic |
| Database | MariaDB 11.2; SQLite for unit tests |
| Frontend | Next.js 16 App Router, React 19, TypeScript, Tailwind CSS, Radix UI |
| Client data | Axios and SWR |
| Authentication | JWT access tokens, HttpOnly refresh cookies, persistent device sessions |
| Jobs and cache | Redis 7 and ARQ; one worker for email and order expiration, another for 2D try-on |
| Payments | Stripe Checkout in a sandbox; cash on delivery |
| Images | MinIO object storage, Pillow validation, Next.js image optimization |
| Email | aiosmtplib and Jinja2; SMTP or console mode |
| Virtual try-on | FASHN VTON v1.5 through its Gradio app (2D); Three.js with React Three Fiber in the browser (3D) |
| Verification | Pytest, Hypothesis, Ruff, Vitest, Testing Library, Playwright, GitHub Actions |

Dependencies are pinned in backend hash-locked requirements and the frontend pnpm lockfile. Docker builds use Python 3.12 and Node.js 22; pnpm is pinned to 10.33.4. The native Windows Python lockfiles target Python 3.13.

MinIO is built from the official `RELEASE.2024-01-18T22-51-28Z` source, pinned to commit `19387cafab76133c2e7642de4aac8c81b9f4f8c7` in `docker/minio/Dockerfile`. This avoids relying on a Docker Hub release image that clean runners cannot pull. The first build downloads the upstream source and Go modules; the server release, ports, and `/data` volume stay the same. The image includes the upstream license and uses the HTTP readiness endpoint for its health check.

<a id="key-features"></a>
## ✨ Key Features

### Customer storefront

- Browse, search, filter, and paginate clothing by category, gender, brand, size, color, price, and availability.
- View product galleries, descriptions, size charts, variant prices, and customer reviews.
- Choose a color/size before adding a variant to the browser-backed cart. **"Choose options" on a product card opens the product detail page for variant selection.**
- Signed-in shoppers can see a garment on their own photo (2D). Anyone can preview its fit on a 3D mannequin built from four body measurements.
- Check out multiple items as one order, with cash on delivery or a card on Stripe's payment page; server-side pricing and stock checks remain authoritative.
- Leave the payment page and pay later from the order, until its payment deadline.
- View order history, order details, and public tracking with masked personal information.
- Cancel eligible orders: a card order awaiting payment or confirmed COD before shipment, subject to server policy.
- Register with an email (the server creates the username), sign in with either one, edit a profile, change a password, and sign out.

### Admin dashboard

- Manage products, drafts, active variants, categories, customer accounts, and orders.
- Manage a product gallery and primary cover image, including upload, replacement, and deletion.
- Maintain size/color/SKU variants and optional price overrides. Adjust stock by the units added or removed, or by a shelf count; every adjustment needs a reason for the audit.
- See each order's recipient, phone, address, and note, and export the current page of orders to CSV.
- View dashboard metrics, recent orders, and low-stock summaries.
- Update fulfillment/payment states. Cancelling a paid card order refunds it in full through Stripe.

### Commerce integrity

- Inventory belongs to variants; checkout uses `variant_id` and preserves order-item snapshots.
- Database constraints and row locking protect inventory and order transitions.
- A card payment is recorded once, whoever brings the news first: Stripe's signed webhook, the shopper coming back, or the expiry worker. Each of them asks Stripe for the real state before anything is written.
- Money that settles no order (too late, or a wrong amount) is kept for review. The admin pages do not list it yet; use `GET /api/v1/orders/late-payments`.
- API image upload accepts static PNG/JPEG/WebP up to **5 MiB**, **8192 pixels per side**, and **16,000,000 total pixels**. Extension, MIME type, header, file structure, and decoded pixels are checked before storage. Corrupt, truncated, animated, or oversized images are rejected.
- The API refuses any request body over **6 MB** with HTTP 413 and code `request_too_large`.

<a id="directory-structure"></a>
## 📂 Directory Structure

```text
backend/
  alembic/versions/        schema migrations
  app/
    core/                 settings, database, auth, errors, rate limiting, cache
    features/             users, categories, products, orders, dashboard, vton, health
    integrations/         MinIO, Redis queue, SMTP, Stripe, FASHN try-on
    jobs/                 email, order, and try-on tasks
    templates/emails/     HTML notification templates
    main.py               app factory, middleware, routes, startup
    vton_worker.py        ARQ worker for virtual try-on tasks
    worker.py             ARQ tasks and cron configuration
  tests/                  unit/regression and MariaDB integration tests
frontend/
  app/                    storefront, auth, and admin routes
  components/             shared UI components
  hooks/                  data access and selection state
  lib/                    API, sessions, types, and utilities
  tests/                  Vitest component and client tests
  e2e/                    Playwright acceptance scenarios
.github/
  workflows/              CI checks
  scripts/                disposable Compose tests, demo checks, and backup tools
docs/                     running, payment, try-on, size chart, migration, and backup guides
```

<a id="prerequisites"></a>
## 📋 Prerequisites

- Docker Desktop with Linux containers and Docker Compose v2 for the full local stack.
- Internet access for the first image/dependency build.
- Python to run the smoke/backup scripts; use the backend virtual environment for integration tests.
- Node.js 22 and pnpm 10.33.4 when running frontend development or browser tests outside Docker.
- For native backend development: Python 3.13 on Windows or Python 3.12 on Linux to match the supplied lockfiles.

Use an isolated demo database. Do not seed or run integration tests against production or shared data.

<a id="getting-started--installation"></a>
## 🚀 Getting Started & Installation

### 1. Run the complete Docker stack

From the repository root in PowerShell:

```powershell
# Only copy the example if .env does not already exist.
Copy-Item .env.example .env
# Review/edit .env before starting the stack.
docker compose up --build -d --wait
docker compose exec api python -m scripts.seed_users
```

The root `.env.example` is the canonical Compose/backend example. Keep existing local configuration when updating the source. Replace example credentials before using the stack outside disposable local development.

| Service | Default address |
|---|---|
| Storefront | http://localhost:3000/store |
| Admin sign-in | http://localhost:3000/login |
| Admin dashboard | http://localhost:3000/dashboard |
| API Swagger UI | http://localhost:8000/docs |
| API health | http://localhost:8000/api/v1/health |
| MinIO console | http://localhost:9001 |
| MinIO API | localhost:9000 |
| MariaDB | localhost:3307 |
| Redis | localhost:6379 |

Compose runs migrations before starting the API and worker. Confirm the schema version:

```powershell
docker compose exec api alembic current
```

The current head is `b6c7d8e9f0a1`. See the [migration guide](docs/MIGRATION_NOTES.md) for revision history and rollback limits. Stop old try-on workers before upgrading. Deploy the new API, frontend and workers together. Existing queued jobs without an approved destination must be submitted again.

Clients can send an `Idempotency-Key` header of up to 64 characters with `POST /api/v1/orders/checkout-cart` and `POST /api/v1/orders/track/{public_code}/reorder`. Retry a lost response with the same key and body to retrieve the original order, and the same payment page, without reserving inventory again. Use a new key for each new purchase. Reusing the same key with a different request for that buyer returns HTTP 409.

To run a second stack on the same machine, give it its own project name (`docker compose -p <name> ...`) and its own host ports.

### 2. Develop the frontend locally

Keep the backend and infrastructure in Docker:

```powershell
docker compose up --build -d --wait mariadb redis minio migrate api arq_worker vton_worker
cd frontend
Copy-Item .env.example .env.local
pnpm install --frozen-lockfile
pnpm dev
```

If Docker's frontend is already using port 3000, stop that service or use `pnpm dev --port 3001` and add the new origin to backend `CORS_ORIGINS`.

### 3. Run the backend outside Docker

From `backend/` on Windows:

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install --require-hashes -r requirements-dev-windows-lock.txt
.venv/Scripts/python.exe -m pip check
Copy-Item ../.env.example .env
```

On Linux/Python 3.12, install `requirements-dev-lock.txt` using `.venv/bin/python` instead.

Edit `backend/.env`: set `DATABASE_URL` and `REDIS_URL` to the host-exposed MariaDB/Redis ports, and `MINIO_ENDPOINT` to the host-exposed MinIO endpoint. Container names such as `mariadb:3306` only resolve inside the Compose network. Credentials must match the root configuration; URL-encode special characters in connection-string credentials. Match the API port and CORS origin to your frontend.

```powershell
.venv/Scripts/python.exe -m alembic upgrade head
.venv/Scripts/python.exe -m uvicorn app.main:app --reload --port 8000
```

### 4. Start the ARQ background worker

In a second configured `backend/` terminal:

```powershell
.venv/Scripts/python.exe -m arq app.worker.WorkerSettings
```

A real Redis connection is required for queued notifications and scheduled order expiration. `REDIS_URL=memory://` is a test/fallback mode, not a durable in-memory queue. The Compose worker is available when native worker behavior is unsuitable for your platform.

Compose starts a separate `vton_worker` for 2D try-on and scheduled cleanup ([what each worker does](docs/VTON_2D.md#3-hai-worker-đóng-vai-trò-gì), in Vietnamese). When running natively, start `.venv/Scripts/python.exe -m arq app.vton_worker.WorkerSettings` in a separate terminal with the same settings as the API. Set `VTON_ENABLED=false` to stop new submissions while retaining cleanup. The default processor is the FASHN Space on Hugging Face. See [photo handling and consent](docs/VTON_2D.md).

<a id="configuration"></a>
## ⚙️ Configuration

Environment variables override `.env`. The frontend has its own `.env.local` for native development. Do not commit real secrets or local `.env` files.

| Settings | Purpose |
|---|---|
| `MARIADB_ROOT_PASSWORD`, `MARIADB_DATABASE`, `MARIADB_USER`, `MARIADB_PASSWORD` | Database setup; application connections use the app user |
| `REDIS_PASSWORD` | Redis authentication |
| `SECRET_KEY` | JWT signing key; minimum 32 characters |
| `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD`, `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY`, `MINIO_BUCKET` | Object-storage credentials and bucket |
| `MINIO_EXTERNAL_URL`, `NEXT_PUBLIC_IMAGE_HOST` | Browser-accessible image origin |
| `NEXT_PUBLIC_API_BASE_URL` | API origin or base ending in `/api/v1` |
| `CORS_ORIGINS` | Comma-separated allowed frontend origins |
| `REFRESH_COOKIE_SECURE`, `REFRESH_COOKIE_SAMESITE` | Refresh-cookie policy; use secure=false only for local plain HTTP |
| `FORWARDED_ALLOW_IPS` | Trusted reverse-proxy addresses |
| `STRIPE_SECRET_KEY` | Stripe sandbox key (`sk_test_...`) for card payments; the API and `arq_worker` both need it. Empty: the shop sells with COD only. A live key is refused unless `APP_ENV=production` |
| `STRIPE_WEBHOOK_SECRET` | Checks that webhook calls come from Stripe (`whsec_...`). Empty: every call is refused, and the order page and the worker ask Stripe instead |
| `STOREFRONT_URL` | Where Stripe sends the shopper back to; Compose defaults to `http://localhost:` plus `FRONTEND_PORT` |
| `ORDER_EXPIRE_MINUTES` | How long an unpaid card order keeps its stock; default 30 minutes, at most 1380, shared by API and worker |
| `APP_ENV` | `development`, `test`, `staging`, or `production`, in upper or lower case. The API and workers do not start with any other value |
| `SEED_ADMIN_PASSWORD` | Password of the seeded admin. `SEED_CUSTOMER_PASSWORD` has no effect yet; see [Default Seed Accounts](#default-seed-accounts) |
| `EMAILS_ENABLED`, `EMAILS_CONSOLE_LOG` | Email disabled, console-only, or SMTP mode |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `EMAILS_FROM_EMAIL`, `EMAILS_FROM_NAME` | SMTP sender configuration |
| `MARIADB_PORT`, `REDIS_PORT`, `MINIO_PORT`, `MINIO_CONSOLE_PORT`, `API_PORT`, `FRONTEND_PORT` | Host-port overrides |

Compose derives `DATABASE_URL` and `REDIS_URL` from its credentials unless explicitly overridden. After changing host ports, update the corresponding public URLs and `CORS_ORIGINS`. **Rebuild the frontend when changing `NEXT_PUBLIC_*` values** because they are embedded at build time.

Compose configures the frontend's internal MinIO rewrite through `MINIO_INTERNAL_URL`; browsers use `/storage/<bucket>/...`. Vercel Analytics renders only when `NODE_ENV=production` and `VERCEL=1`; the self-hosted Docker build does not load its script by default.

To send real email, set `EMAILS_ENABLED=true`, `EMAILS_CONSOLE_LOG=false`, and valid SMTP credentials. Console mode delivers nothing: it writes the whole email, with the customer's name and order, to the worker log. With email disabled, the log still names the recipient.

<a id="default-seed-accounts"></a>
## 👤 Default Seed Accounts

| Role | Email | Password when seeded in Docker |
|---|---|---|
| Admin | admin@truelook.test | `SEED_ADMIN_PASSWORD` in the root `.env`; `DemoAdmin!482` in the example |
| Customer | user@truelook.test | `User@12345` |

`scripts/seed_users.py` creates only the two demo accounts above; products and images are managed through the admin UI.

The customer password is the script's own default: Compose passes `SEED_CUSTOMER_PASSWORD`, but the script reads `SEED_USER_PASSWORD`. Outside Docker the script reads both variables from the shell, not from `backend/.env`, and the admin default is `Admin@12345`. Existing account passwords are preserved unless `--reset-password` is passed. The seed is for development/demo environments, not production.

To create a separate admin account interactively:

```powershell
docker compose exec api python -m app.cli create-admin --email admin@your-domain.test --username shopadmin
```

The CLI prompts for a password; public registration cannot assign an admin role.

<a id="api-documentation"></a>
## 📚 API Documentation

Swagger UI is available at `/docs`, ReDoc at `/redoc`, and the OpenAPI document at `/openapi.json`. Application endpoints use `/api/v1`.

| Group | Main operations |
|---|---|
| `/users` | Register, login, refresh, logout, current profile/password; admin customer management |
| `/categories` | Public reads and admin CRUD; hierarchy limited to two levels |
| `/products` | Public catalog/detail, filters, reviews, admin CRUD and image management |
| `/variants` | Admin variant management and audited stock adjustment |
| `/orders` | Cart checkout, owner/admin reads, cancellation, status changes, payment webhook, reconciliation and public tracking |
| `/dashboard` | Admin metrics, recent orders and low-stock summaries |
| `/vton` | 2D try-on: product eligibility, daily quota, tasks, private photo and result downloads, deletion |
| `/health` | Database/Redis status |

Paged collections use `{ "items": [], "total": 0, "limit": 20, "offset": 0 }`; individual endpoints define their own default limits. Application errors use `{ "code": "...", "message": "...", "details": null }`. FastAPI request-validation errors retain their 422 format. See OpenAPI for exact payloads and access requirements.

### Checkout and payment behavior

- `POST /api/v1/orders/checkout-cart` requires authentication and a `variant_id` on each line. The limit is 50 lines and 99 units per variant across all lines. The storefront sends `expected_unit_price` and `expected_currency` from variant lookup. A mismatch returns HTTP 409 with `cart_price_changed` before stock is reserved. Legacy clients can omit the expected values. Each cart uses one currency. Paying by card requires VND and a total from 15,000 to 999,999,999 ₫.
- COD starts as `confirmed`. After `confirmed → shipped → delivered`, recording receipt sets `payment_status=paid` and keeps `status=delivered`. A receipt while in transit keeps `status=shipped`.
- A card order starts as `pending`. The answer carries `checkout_url`, the Stripe page to send the shopper to. It is `null` if Stripe did not answer; the order exists all the same, and its page offers "Pay now".
- A buyer may have up to five unpaid pending orders. A sixth card checkout returns HTTP 429 without reserving stock. The limit also applies to concurrent requests.
- `POST /api/v1/orders/track/{public_code}/payment` (the buyer or an admin) asks Stripe for the current state, records a payment it finds, and returns `checkout_url` while the order can still be paid.
- `POST /api/v1/orders/stripe-webhook` takes Stripe's signed `checkout.session.completed` events. The shop asks Stripe for the payment page before it records anything, so repeated or late events change nothing.
- Once an order passes `expires_at`, the worker closes its payment page and only then releases the stock. A payment made at the last moment is recorded instead. While Stripe cannot be reached the order waits, for two hours at most.
- Cancelling an unpaid card order closes its payment page first. Only an admin can cancel a paid one, which refunds it. If Stripe refuses the refund, the order stays as it is. Refunds made in the Stripe Dashboard are not read back.
- Public order tracking uses `GET /api/v1/orders/track/{public_code}` and masks personal data.

See the [payment setup](docs/PAYMENT_SETUP.md) for the keys to provide and common errors, and the [payment demo](docs/DEMO_PAYMENTS.md) for test cards and what to show. Both are in Vietnamese.

<a id="frontend--session-behavior"></a>
## 🔐 Frontend & Session Behavior

The API client normalizes `NEXT_PUBLIC_API_BASE_URL` so `/api/v1` appears once. Use `localhost` or `127.0.0.1` consistently and configure CORS/cookies for the same frontend origin.

Access tokens stay in frontend memory. Refresh tokens use HttpOnly cookies and persistent device sessions. Tabs coordinate refresh/session changes, while separate devices have independent refresh sessions. Logout revokes the current device's refresh session; changing a password revokes all refresh sessions. Already-issued access tokens retain their expiration semantics.

Every full page load refreshes the session. A signed-in session may do so 30 times per minute; visitors without a valid session share that limit per address. The site treats only a 401 as signed out. After any other failure it keeps the page and offers another try.

The cart persists variant IDs and quantities in the browser; the server remains authoritative at checkout. Wishlist data is browser-only and is not synchronized between accounts or devices. The checkout page blocks a second submission while one is pending. It also sends an `Idempotency-Key` derived from the buyer and the order details, so repeating the same checkout after a lost response returns the first order.

<a id="testing"></a>
## 🧪 Testing

### Backend unit and regression tests

From `backend/` with development dependencies installed:

```powershell
$env:REDIS_URL='memory://'
$env:EMAILS_ENABLED='false'
.venv/Scripts/python.exe -m pytest tests --ignore=tests/integration -q
.venv/Scripts/python.exe -m ruff check app tests
.venv/Scripts/python.exe -m ruff format --check app tests
```

Fixtures create/drop SQLite tables in `./test.db` in the process working directory. Keep that file dedicated to tests. Open a fresh terminal or remove test environment overrides before running the application again.

### Disposable MariaDB integration tests

From the repository root with Docker running:

```powershell
backend/.venv/Scripts/python.exe .github/scripts/run_integration.py
```

The script creates an owned disposable database/container, exercises migration/concurrency cases, and removes its resources. Do not point `TEST_DATABASE_URL` at data you need to keep.

### Frontend checks

From `frontend/`:

```powershell
pnpm test
pnpm exec tsc --noEmit
pnpm exec eslint . --max-warnings=0
pnpm build
```

### Full-stack build and browser smoke

Install frontend dependencies and Chromium first (`pnpm exec playwright install chromium` from `frontend/`). Then, from the repository root:

```powershell
$env:SMOKE_BROWSER_TESTS='1'
backend/.venv/Scripts/python.exe .github/scripts/compose_smoke.py
```

This builds source in a separate Compose project, verifies the API/worker/Redis/MinIO and browser flows, then removes that project's containers and volumes.

<a id="operations--backups"></a>
## 🛠 Operations & Backups

```powershell
docker compose ps
docker compose logs --tail 100 api arq_worker vton_worker frontend
docker compose exec arq_worker arq --check app.worker.WorkerSettings
docker compose exec vton_worker arq --check app.vton_worker.WorkerSettings
```

- Startup failures: inspect `.env`, migration logs, database credentials, and `alembic current`.
- Authentication failures: check hostname consistency, `CORS_ORIGINS`, and the HTTP/HTTPS refresh-cookie settings.
- Missing images: check MinIO, bucket/public URLs, the internal image rewrite, and build-time frontend settings.
- Failed requests: search the API log for the id in the response's `X-Request-ID` header. The app's own log lines carry it, along with the time, level, and module.
- Stalled expiration or notifications: check the ARQ worker, Redis authentication, and email mode. Card orders also need `STRIPE_SECRET_KEY` in the worker. Successful enqueue does not prove SMTP delivery.
- Health reports database/Redis status; `storage=configured` is not a live MinIO availability check. Verify the worker and storage separately.
- `docker compose down` retains volumes. Adding `--volumes` deletes that project's database and image data.

See [backup and restore](docs/DEMO_BACKUP.md). SQL dumps do not include MinIO objects: back up product images separately, especially admin uploads.

<a id="current-limits--new-modules"></a>
## 🧩 Current Limits & New Modules

Contact does not submit messages, wishlist is browser-only, and blog/careers/press pages are informational. Dynamic shipping rates, carrier integrations, coupons, and partial refunds are not implemented. Card payments work in a Stripe sandbox only. Load/p95 latency, GPU inference, and real SMTP delivery have not been benchmarked or certified.

A new module should start as a feature slice with its own router, schemas, service, models, and Alembic revisions. Preserve `variant_id` contracts, order-item snapshots, and inventory invariants. Long-running work needs its own durable task states, retries/idempotency, recovery behavior, and worker/queue boundaries rather than sharing order-expiration work. User photos require private storage, ownership checks, and a retention/deletion policy; the public product-image path is not suitable.

Virtual try-on is documented in [2D](docs/VTON_2D.md) and [3D](docs/VTON_3D.md). A stable release still requires environment-specific acceptance and recovery checks; green unit tests alone are not production certification.

<a id="license"></a>
## 📄 License

Proprietary project. No public license is granted by this repository.
