# SentinelAI requirements and milestones

Working draft based on the SentinelAI Project Blueprint v1.0, sections 1–4 and 15–19. This first milestone tests the complete simulation experience before the separate ingestion pipeline is introduced.

## Acceptance criteria for this build

| ID | User outcome | Check |
|---|---|---|
| S1 | Explore a synthetic service fleet | First visit opens an isolated demo with six healthy services. No hardware access is needed. |
| S2 | Sign in privately | Registration defaults to Viewer. Password hashes use Argon2id. Logout invalidates the session. |
| S3 | Investigate a service | Filter by name or state. View throughput, latency, errors, CPU and memory. The chart includes 91 time samples and a UTC timestamp. |
| S4 | Trigger one controlled fault | Analyst or Administrator can select one of six faults. Reject a second active run with HTTP 409. |
| S5 | Restore normal simulation | Confirm stop, record a fresh healthy reading and preserve both readings across reload. Repeated stop calls produce one audit entry. |
| S6 | Protect workspace boundaries | Reject out-of-scope stop requests. A Viewer cannot change scenario state. An unauthenticated caller cannot read a private overview. |
| S7 | Recognize stale data | On refresh failure preserve the last response and show Stale, a retry control and the previous update time. |

Service health in this prototype is a deterministic label. Scenario thresholds are illustrative. No security incident, diagnosis or sustained recovery is inferred from a single reading.

## Next releases in dependency order

1. **Ingestion and storage** — define a versioned event envelope and separate log, metric and trace records. Authenticate sources, redact, deduplicate and persist UTC samples. Prove persistence after restart and handle out-of-order events, invalid batches and data loss.
2. **Monitoring MVP** — wire stored data into charts and a logs explorer. Add per-service rules, evidence links and controlled suspicious-login scenarios. Demonstrate alert correlation without duplicate incidents.
3. **ML evaluation** — use labeled simulator runs, split by time and scenario, compare statistical baselines and Isolation Forest, and report false positives and delay.
4. **Incident workflow** — assign owners, correlate evidence, enforce approval on a specific simulated action, verify recovery over time, and keep unresolved cases open.
5. **AI investigation** — restrict runbook retrieval by user, cite pages and telemetry, reject untrusted tool instructions and test uncertainty. Select an AI provider and spending cap before hosted use.
6. **Release engineering** — automate quality and security checks, add observability, rehearse backups, restore and rollback, then consider a budgeted private AWS staging release. Prove the complete story from a clean environment.

Open decisions include data retention, event volume targets, shared team permissions and cloud budget.
