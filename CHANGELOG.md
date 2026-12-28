# SentinelAI releases

## 0.2.0 — production packaging

- A single application image serves the console and API and runs a separate worker. The production Compose stack uses Caddy for HTTPS and a separately managed MySQL database.
- Production readiness checks the installed database revision, worker version and heartbeat alongside existing job deadlines. The default local setup keeps its existing behavior.
- New release tools check disk space and database identity, verify a pre-migration backup, serialize migrations and keep the last two healthy image references for same-schema rollback.
- Operators can create accounts in a terminal with public registration closed. The Vite development proxy now includes the three telemetry paths under `/v1`.
- The only schema change since `cc71da6e3a09` is the `worker_heartbeat` table at `d4a8b236f015`. No existing records are rewritten by that migration.

Read [production setup and recovery](docs/production.md) before upgrading. This version number identifies the source. A successful release requires a tested image digest and a verified deployment.
