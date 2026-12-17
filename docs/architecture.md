# First milestone architecture

React and TypeScript render the console. FastAPI serves the built bundle and JSON API from one origin. SQLAlchemy and Alembic manage MySQL 8.4 in a persistent Compose volume bound to loopback. Python generates synthetic data only on request, with no background traffic generator or AI provider.

## Access and data flow

- The browser normally holds an opaque HttpOnly, SameSite=Lax session cookie. HTTPS deployments require the Secure flag. Each session is valid for eight hours. MySQL stores its SHA-256 digest. Authentication rotates the token and logout revokes the current token.
- Before sign-in, registration or demo creation, the console checks whether a short-lived cookie makes a round trip. If the cookie is missing, the server issues an opaque session token in the successful authentication response. The client sends it only to same-origin API endpoints via X-Sentinel-Session. A rejected tab token cannot silently fall back to another account’s cookie. The console verifies the profile before rendering the dashboard.
- This preview fallback keeps the token in sessionStorage for reloads, or in memory if storage is disabled. It never stores a password. Same-origin scripts can read sessionStorage. Keep scripts first-party and review the fallback before production deployment. Logout revokes the token on the server and clears it in the tab.
- Same-origin writes require the X-Sentinel header with value 1. CORS is disabled. The app rejects cross-site writes and bodies over 4 KiB. Login, registration and demo provisioning are limited per client address and route in each process.
- A user owns sessions, simulation runs and audit entries. All queries for private data derive the owner from the authenticated session. Demo provisioning creates a separate analyst with no password and no access to existing accounts.
- Viewers read their own data. Analysts and Administrators may also operate their own simulator. Only the trusted server-side role utility can grant roles. Administrator-specific management screens are pending.
- Start and stop lock the user row in MySQL and save evidence with the corresponding audit event in one transaction. Stop is idempotent. Immutable audit storage and multi-user incident approval are future requirements.

## API summary

| Method and path | Payload or parameters | Result |
|---|---|---|
| GET /api/health | Public readiness check | Database connectivity |
| POST /api/session-probe | Empty object | Cookie round-trip test with a 60-second nonce |
| POST /api/demo | Empty object | New isolated analyst session |
| POST /api/register or /api/login | username, password | Account profile and session |
| GET /api/me | Session cookie or tab token | Current profile |
| POST /api/logout | Empty object | Revoked session |
| GET /api/overview | minutes from 1 to 60 | Services, chart series, latest 100 runs and 100 audit entries |
| POST /api/runs | service, scenario | Saved run and initial evidence |
| POST /api/runs/{id}/stop | Empty object | Stopped run and recovery reading |

All timestamps are Unix seconds. A five-second bucket and service name seed each measurement. The same timestamp and scenario reproduce the same sample. Request rate sums the active services. Average latency and error rate are weighted by request count. CPU is the fleet mean. Failed outage probes are shown on the service and excluded from request-weighted measures.

## Development boundary

This build is intended for private evaluation. The development MySQL user can run migrations. Separate migration and runtime permissions before release. Add expired demo cleanup, session retention, shared abuse limits, password recovery, service-specific rules, persistent raw telemetry, private backups and restore tests before broader use. History reconstruction can miss short scenarios between chart samples. The run record preserves initial evidence.
