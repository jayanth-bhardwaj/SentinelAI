# Real Project 1 • A staging store

## 01 / System design

Use an authorized test copy of a real online store. A customer signs in, buys the last available item and receives a receipt. The operator should be able to explain each result using independent store records and the measurements in SentinelAI.

~~~mermaid
flowchart TD
    A[Customer or store admin] --> B[HTTPS gateway and storefront]
    B --> C[Store API]
    C --> D[(Store database)]
    C --> E[Sandbox payment provider]
    E -->|Signed result| C
    D --> F[Receipt worker]
    F --> G[Test inbox]
    C -.-> H[Private collector]
    F -.-> H
    D -.->|Aggregate stats| H
    H --> I[SentinelAI]
~~~

### Recommended starting stack

React and TypeScript for the storefront, FastAPI or Node.js for the API, PostgreSQL or MySQL for the store, and a worker reading a jobs table. Docker Compose gives each component a repeatable startup command. An existing equivalent stack is fine. A second API, Redis and Kubernetes can wait.

### Minimum handoff

Provide the authorized repository or staging URL, a short startup guide, a list of routes, two customer test identities and an administrator role. Supply sample product data, a sandbox payment method, a test inbox and a known successful order. Keep credentials in the project's secret store. A live production customer database is unnecessary.

### Boundaries

The store owns the orders and users. SentinelAI receives measurements through a server-side collector. It has no permission to change stock, charge cards or modify accounts. A monitoring outage must never block checkout.

## 02 / Screens and API contract

These routes are proposed for the store. Map equivalent routes from an existing app. Set up two customers so ownership checks can be verified across accounts.

| Screen or component | Store interface | Required behavior |
| --- | --- | --- |
| Account | POST /auth/login and /auth/logout | Use secure sessions, expire on logout and log an anonymous outcome. |
| Catalog | GET /products and /products/{id} | Search, paginate and display price and stock. Show an empty state. |
| Basket | GET /cart and PUT /cart/items/{id} | Add, remove and change quantity. Recheck price on the server. |
| Checkout | POST /orders | Require an Idempotency-Key. Return 201 with the order and status. Replays return the same order. |
| Payment | POST /payments/callback | Verify the sandbox signature and handle duplicate or late callbacks safely. |
| History | GET /orders and /orders/{id} | Return only the signed-in customer's orders. Show pending, paid and failed states. |
| Administration | PATCH /admin/products/{id} | Authorize on the server. Record who changed stock and when. |
| Service checks | GET /health and /ready | Separate a running process from database readiness. Return no private details. |

### Example checkout

Send a basket identifier and a fresh retry key. The server looks up products, computes prices in integer minor units and creates a pending order. Reusing the same key and basket must return the same order. Reject the same key with a changed basket using 409. Never accept a client-supplied total.

### Expected failures

Return 401 for an expired session, 403 for a forbidden administrative action, 409 for insufficient stock and 422 for invalid quantity. Preserve the cart after a recoverable failure. Display a retry action and an opaque support reference.

## 03 / Data model and transaction rules

Each table has a primary key. References below are foreign keys unless named otherwise. Keep timestamps in UTC. Use one currency per order and save the price paid at the time of checkout.

| Entity | Essential columns | Relationship or constraint |
| --- | --- | --- |
| users and sessions | role, password_hash, user_id, token_hash, expires_at | A user has many sessions. Store hashes only. |
| products | sku, name, price_minor, currency, available, reserved | Unique SKU. Quantities and prices stay nonnegative. |
| carts and cart_items | user_id, cart_id, product_id, quantity | One row per cart and product. Quantity is positive. |
| orders | user_id, retry_key, request_hash, state, total_minor, currency, created_at | Unique user and retry key. Index user and creation time. |
| order_items | order_id, product_id, unit_price_minor, quantity | One order has one or more price snapshots. |
| payments | order_id, provider_ref, state, amount_minor | Unique provider reference. Verify the order amount. |
| payment_events | event_ref, payment_id, received_at | Unique event reference prevents repeat application. |
| jobs | order_id, type, due_at, attempts, lease_until, state | Unique order and job type. Index state and due time. |
| audit_events | actor_alias, action, outcome, at, trace_id | Append business outcomes. Restrict access and retention. |

### Reservation and payment

Lock product rows in a stable order inside a short transaction. Check stock, decrease available quantity, increase reserved quantity and save the order together. Commit before contacting the payment sandbox. Use the order reference as the payment retry key.

### Failure and recovery

A verified success consumes the reservation and creates a receipt job in the same transaction. On confirmed failure, release stock once. After a timeout, reconcile with the provider before releasing stock or attempting another charge. Flag conflicting callbacks for operator review.

## 04 / Checkout execution and observability

Track a purchase with a random trace ID. A trace connects observations from the same operation. Each individual measurement has its own stable event ID so it can be retried safely.

| Step | Action and durable result | Evidence to compare |
| --- | --- | --- |
| 1. Sign in | Create a session. Keep the store's customer identity private. | Anonymous success or failure and HTTP status. |
| 2. Browse | Search and add a product. Reprice the cart. | Route template, duration, request count and errors. |
| 3. Reserve | Commit a pending order and reserve stock once. | Order state, inventory change and request trace. |
| 4. Settle | Verify the sandbox result, change state and enqueue the receipt atomically. | Provider result, unique event and one job. |
| 5. Deliver | Worker claims the job with a time-limited lease. Send to a test inbox with a deduplication key. | Job delay, attempts, completion and one receipt. |
| 6. Recover | Retry temporary failures with increasing delays. Move exhausted work to manual review. | Error code, recovery time and final state. |

### A concrete stock check

Seed one item with available quantity 1 and reserved quantity 0. Two test customers submit orders for that item. Exactly one reservation should succeed. After a successful sandbox payment the stock must be 0 available and 0 reserved. After a confirmed failure it must return to 1 available and 0 reserved.

### Protect the business path

Write sanitized measurements to a bounded local queue. Forward them separately from checkout. Retry temporary delivery failures with the original event ID. Surface queue depth and dropped records. Keep the original results independently for comparison.

## 05 / Connect the store to SentinelAI

Create a staging project for the store. Under Operations → Services, add the API, worker and infrastructure sources. Use a separate write-only key for each sender. An authenticated private preview may reject outside collectors. Use an approved private route or a collector in the same environment.

| Source | Connection method | Expected signal |
| --- | --- | --- |
| Website | Approved public HTTPS status URL, if available | Uptime, response code and duration. Use a local probe for a private target. |
| API | Structured events to POST /api/ingest | Request rates, latency, error status, anonymous security events and trace IDs. |
| Worker | Structured log and numeric metric | Job errors and a single defined measure such as queue depth per metric service. |
| Store database | Read-only MySQL or PostgreSQL collector | Connection usage and probe latency. No order table access. |
| Server or container | Host or Docker collector | Resource pressure, health and container state. |
| Build | GitHub Actions connector | Workflow result and duration compared with GitHub history. |

### Example of one structured packet

```json
{"events":[{"kind":"request","event_id":"req-501","timestamp":1760000000,
  "trace_id":"checkout-42","span_id":"api-1","method":"POST",
  "route":"/orders","status":201,"latency_ms":184},
 {"kind":"log","event_id":"job-502","timestamp":1760000001,
  "trace_id":"checkout-42","category":"connection",
  "level":"warning","code":"MAIL_RETRY"}]}
```

Use current Unix seconds and new opaque IDs for each real run. For this example both events belong to one service. Split by key when the worker is a separate service. Send the key as a Bearer credential over HTTPS. Limit a structured packet to 30 events and 16 KiB. Exclude cookies, raw URLs, email addresses, payment data and request bodies.

Sources in SentinelAI v0.2.0 include backend/telemetry.py, backend/main.py, docs/operations.md and docs/monitoring.md.

## 06 / Live acceptance checklist

Use a disposable staging database. Seed a normal product, a last-unit product and an unavailable product. Record the release, UTC time window, source counts and operator for each run. These are proposed checks, not completed test results.

| Test | Procedure | Pass condition |
| --- | --- | --- |
| Happy path | Buy one item and refresh order history. | One paid order, correct stock, one test receipt and a matching trace. |
| Retry | Repeat the same checkout key and sandbox callback. | No second order, charge, reservation or job. |
| Stock race | Have two test buyers request the final unit. | Only one order reserves it. Stock never becomes negative. |
| Payment failure | Select the provider's documented decline scenario. | Order fails, stock is released and no receipt is sent. |
| Access control | Use a customer role on an admin action. Check ownership with two test accounts. | Denied outcome is recorded. Other users' data stays private. |
| Monitoring gap | Pause only the staging sender past its configured deadline and resume. | Silence case appears and recovers. Retried measurements are counted once. |
| Worker recovery | Restart the receipt worker during a test job. | An expired lease can be reclaimed. Delivery is deduplicated. |
| Reconciliation | Compare source counts and durations with SentinelAI for the same window. | Explain every gap. Check dashboard, PDF and CSV results. |

### First milestone

Start with one successful order, one declined payment and one retry. Compare the store, sandbox and test inbox with SentinelAI. Then collect normal traffic for several days. For model evaluation, keep at least 40 distinct dated samples per eligible metric and reserve later observations for validation.

### Handback

Record expected and actual results, timings, anonymous trace references and defects. Revoke temporary access and remove test keys. Keep production customer records and financial accounts outside the exercise.
