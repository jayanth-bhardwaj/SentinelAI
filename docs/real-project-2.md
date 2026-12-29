# Relay Desk

**Real Project 2 of 3 • Multi-company support desk**

Build a private web application where two companies handle customer requests independently. A customer opens a ticket, an agent replies, a manager tracks deadlines, and a worker delivers notifications. Every action should leave evidence the team can verify.

> Status • Proposed build for the developer. No Project 2 software or test results are claimed here. SentinelAI integration details were checked against revision abbbb16.

## 01 / The project brief

Project 1 covered orders, payments and receipts. Project 2 asks a different question. Can one application serve two companies safely when agents work at the same time and one of its dependencies goes offline?

### The demonstration

1. A customer at Harbor opens a high-priority ticket. An agent at Pine cannot see it, even though Pine also has a ticket numbered 1042.
2. Two Harbor agents claim it at the same moment. Only one wins. Their manager sees who won and when.
3. The winner posts a private note, then a public reply. Only the reply reaches the customer and stops the first-response clock.
4. Pause the notification worker. A second ticket crosses its deadline. Restart the worker and show one escalation, the delayed delivery and the matching monitoring records.

### Reading map

| Pages | Build decision |
| --- | --- |
| 02–04 | Choose the services, define access and design the screens. |
| 05–07 | Set the ticket rules, deadlines, tables and database constraints. |
| 08–10 | Implement the API, concurrent edits, workers and cache. |
| 11–12 | Connect the application to SentinelAI and validate the data format. |
| 13–14 | Organize the repository and build in dependency order. |
| 15–16 | Run the acceptance cases and prepare the GitHub handoff. |

> Scope • Deliver one working application with persistent data. Keep the three-project limit. Project 3 stays unassigned. Leave AI, billing, file uploads and public deployment outside this build.

## 02 / System design

Use one repository with a browser client, an API, a worker and a telemetry sender. A single PostgreSQL database owns business data. Redis holds disposable summaries.

~~~mermaid
flowchart LR
  UI[React browser] -->|HTTPS| API[Express API]
  API --> PG[(PostgreSQL)]
  API --> R[(Redis cache)]
  PG --> W[Worker]
  W --> PG
  W --> M[Mailpit test inbox]
  PG --> S[Telemetry sender]
  S -->|HTTPS| O[Private SentinelAI]
~~~

### Recommended stack

| Component | Responsibility |
| --- | --- |
| React, TypeScript, Vite | Responsive portal and agent inbox. Use the same origin for the UI and API. |
| Node.js 24, Express 5 | Validate inputs with Zod, enforce access and issue trace IDs. Use pg for parameterized SQL and explicit transactions. |
| PostgreSQL 16 | Tickets, identities, permissions, durable jobs, audit history and approved telemetry. Apply numbered SQL migrations. |
| Redis 7 | Cache short-lived manager summaries. The application must work when it is unavailable. |
| Node worker and Mailpit | Check deadlines and deliver notices to a private test mailbox. No customer email leaves staging. |
| Docker Compose | Start the stack on a private network. Publish the web entry point on loopback. Keep data in named volumes. |

> Why this stack • Express exercises a second backend framework. The Python ASGI wrapper used with Project 1 cannot instrument Express. Use a small server-side event sender for this project.

## 03 / Companies, people and permissions

A tenant is a company with its own members and records. One person can belong to both companies under different roles. Choose a workspace explicitly after signing in.

### Permission matrix

| Action | Customer | Agent | Manager | Owner |
| --- | --- | --- | --- | --- |
| Read tickets | Own | Team | Company | Company |
| Open a ticket | Own | No | No | No |
| Claim work | No | Team | Company | Company |
| Add a public reply | Own | Assigned | Company | Company |
| Read private notes | Never | Team | Company | Company |
| Add a private note | No | Assigned | Company | Company |
| Reassign or change priority | No | No | Yes | Yes |
| Resolve | No | Assigned | Yes | Yes |
| Reopen | Own | Assigned | Yes | Yes |
| View reports and audit | No | No | Yes | Yes |
| Manage members and policy | No | No | No | Yes |

### Enforce the boundary at every step

- Look up the session and active membership on every request. Derive the role from the database. Never trust role or owner fields sent by a browser.
- Scope the database query by workspace and by requester or team before reading rows. Apply the same filter to search, counts, history and notifications.
- An agent belongs to one team per workspace. A manager or owner may claim any unassigned company ticket. Reassign only to an active agent in the ticket's team. Hide out-of-scope records with 404. Use 403 for a forbidden action on a visible record.
- Remove a disabled member's access immediately. Requeue their open assignments, preserve the history and reject changes that remove the last active owner.

> Seed case • Give one user an Agent membership at Harbor and a Customer membership at Pine. Switching companies must clear cached views and change permissions without a new login.

## 04 / Screens and daily work

Use a desktop split view with a queue on the left and the selected ticket on the right. On a phone, open the detail view as a separate screen and preserve filters on return.

~~~text
HARBOR   /   Support                                      Maya   /   Agent
My queue      Unassigned      Overdue                      Search tickets

1042   Export is delayed       |  #1042   Export is delayed     High
       High     18 min left    |  Lena   09:12   Can you check the export?
1043   Invite problem          |  Maya   09:14   Checking the queue.
       Normal   Unassigned     |
                               |  Public reply     Internal note
                               |  [ Write a reply... ]   [ Send reply ]
~~~

### Required views

| View | What a user can do |
| --- | --- |
| Sign in and switch | Sign in, choose a company, see the active role, switch workspace and sign out. Use clear errors without disclosing account existence. |
| Customer portal | Create a ticket, track progress, read public messages, reply and reopen. Never return private text to the browser. |
| Agent inbox | Filter by assignment, status, priority or deadline. Search by number or title. Show 25 rows and a stable next page. |
| Ticket detail | Show status, owner, deadlines, public thread and staff notes. Use separate composers and explicit send labels to prevent accidental disclosure. |
| Manager console | Reassign work, filter overdue tickets and inspect response time, resolution time, delivery failures and the audit timeline. |
| Owner settings | Add an existing test user, set a role, disable access and change target times for future tickets. |

> Interaction checks • Show loading, empty, offline, denied and stale-edit states. Keep unsent text during a conflict within the same workspace. Support keyboard navigation, visible focus and text labels for every status.

## 05 / Ticket lifecycle and deadlines

An SLA is a service-level agreement. For this build it sets two deadlines, one for the first public staff reply and one for resolution. Use elapsed time around the clock, stored in UTC.

~~~mermaid
stateDiagram-v2
  [*] --> Open
  Open --> Active: claim
  Active --> Open: unassign
  Active --> Waiting: request customer input
  Waiting --> Active: customer replies
  Active --> Resolved: resolve
  Waiting --> Resolved: resolve
  Resolved --> Active: reopen within 48 hours
  Resolved --> Open: reopen without agent
  Resolved --> Closed: after 48 hours
~~~

| Priority | First reply | Resolution | Example |
| --- | --- | --- | --- |
| P1 • Urgent | 15 minutes | 2 hours | Entire workspace unavailable |
| P2 • High | 1 hour | 8 hours | A team cannot export reports |
| P3 • Normal | 4 hours | 24 hours | A single invitation failed |
| P4 • Low | 12 hours | 72 hours | General product question |

### Rules that prevent ambiguous results

- New tickets start Open and unassigned. A claim makes the ticket Active. Unassigning an open case returns it to Open. A public staff reply can request input and move it to Waiting. Customer replies to Open or Active leave the state unchanged.
- Copy both deadlines from the policy at creation. Changes to priority or policy do not move existing deadlines. Waiting does not pause either clock. Internal notes and automatic messages never count as a reply.
- Require a public staff reply before resolution. Reopening preserves the first-response result and starts a new resolution cycle with the original duration. Return to Open if the previous agent is unavailable. Closed is final.
- A response exactly at its deadline is on time. A missed deadline creates one breach per target and cycle. Detect late completions even if the worker was offline. Retain each cycle for reporting.

> Example • A P2 ticket created at 09:00 is due at 10:00 and 17:00 UTC. A note at 09:40 has no effect. A public reply at 10:03 misses the first target by three minutes. Resolution at 16:30 still meets the second.

## 06 / Persistent data model

Use UUIDs for internal records. Each workspace assigns human-readable ticket numbers independently. Only the workspace plus the ticket ID identifies a ticket through the API.

~~~mermaid
erDiagram
  USER ||--o{ MEMBERSHIP : holds
  WORKSPACE ||--o{ MEMBERSHIP : grants
  WORKSPACE ||--o{ TEAM : contains
  TEAM ||--o{ TICKET : routes
  MEMBERSHIP ||--o{ TICKET : requests
  TICKET ||--o{ MESSAGE : contains
  TICKET ||--|{ TARGET : tracks
  TICKET ||--o{ AUDIT : records
  TARGET ||--o| BREACH : misses
  TICKET ||--o{ JOB : schedules
  JOB ||--o| NOTICE : delivers
~~~

### Core records

| Table | Fields and guarantees |
| --- | --- |
| users, sessions | ID, normalized unique email, password hash. Sessions store token digest, user, created time, expiry and revoked time. Never store a raw token. |
| workspaces | ID, name, timezone for display, next ticket number and dashboard revision. Update counters inside the ticket transaction. |
| teams, memberships | Team ID and workspace. Membership has workspace, user, optional team, role and active flag. Unique per workspace and user. |
| tickets | Workspace, ID, number, requester, team, assignee, title, priority, state, version, cycle and timestamps. The opening message contains the description. |
| messages | Workspace, ID, ticket, author membership, public or internal visibility, body and creation time. Preserve authorship on role changes. |

> Integrity rule • Give each company-owned parent a unique pair of workspace_id and id. Use both columns in child foreign keys, including those for ticket, team and membership. Check the assigned agent's role and team inside the same transaction.

## 07 / Storage and security rules

Separate the ticket history that people read, the job history that operators investigate and the small set of measurements that may leave the application.

| Table | Required fields and uniqueness |
| --- | --- |
| sla_policies | Workspace, priority, first-reply seconds, resolution seconds and version. One current policy per priority. Validate positive durations. |
| targets | Workspace, ticket, type, cycle, due_at, duration and met_at. One first-response target in cycle 1 and one resolution target per cycle. |
| breaches | Target ID, detected_at, due_at and escalation job reference. A unique target ID prevents a second breach. |
| audit_events | Workspace, actor alias, action, outcome, entity ID, time and trace ID. Append only. Keep message text, credentials and session data out. |
| jobs, notices | Workspace, ticket, event ID, recipient, kind, state, attempts, due_at, lease token and expiry. Unique job per event, recipient and kind. One in-app notice per job. |
| idempotency | Workspace, actor, method, operation, key digest, payload digest, resource ID and original response version. Unique within that scope. Retain 24 hours. |
| telemetry_outbox | Event ID, service, approved JSON, attempts, next attempt, lease and acknowledgement time. Separate this queue from notification jobs. |

### Database and session controls

- Index active tickets by workspace, team, state, updated time and ID. Add indexes for requester history, ticket messages, unmet deadlines and due or expired jobs. Use unique workspace ticket numbers.
- Hash passwords with Argon2id. Use random opaque sessions, secure HttpOnly SameSite cookies, CSRF protection on writes, login throttling, session rotation and immediate logout. Use local TLS for the browser.
- Give runtime and migration processes separate database roles. Keep authorizations in SQL and application checks. If using row-level security, set workspace context per transaction and test with a non-owner role.

> Privacy check • Use fictional accounts and a private mailbox. Show a role-safe timeline instead of exposing the full audit table to customers. Render messages as plain text and cap field sizes.

## 08 / HTTP API contract

Prefix application routes with /api. W means /workspaces/{wid}. T means W/tickets/{tid}. Internal IDs are opaque. Use JSON, UTC timestamps and an X-Trace-Id response header.

| Method and path | Inputs | Result |
| --- | --- | --- |
| POST /auth/login | email, password | 200 session cookie and user |
| GET /me | Session cookie | 200 active memberships |
| POST /auth/logout | CSRF token | 204 session revoked |
| GET W/tickets | state, mine, q, cursor, limit | 200 items and next_cursor |
| POST W/tickets | title, body, team_id, priority | 201 ticket, version and deadlines |
| GET T | Scoped ticket ID | 200 ticket and visible thread |
| POST T/claim | Current version | 200 assignment and new version |
| POST T/messages | body, visibility, request_input | 201 message and new version |
| PATCH T | assignee_id or priority | 200 manager-approved update |
| POST T/resolve or T/reopen | Current version | 200 updated state and cycle |
| GET W/summary or W/audit | Range and cursor | 200 restricted report or audit page |
| POST W/members | Existing user ID, role, team | 201 membership |
| PATCH W/members/{mid} | role, team_id or active | 200 membership |
| PUT W/policies/{priority} | Two durations in seconds | 200 saved policy version |

### Shared behavior

Use Idempotency-Key on creates and ticket actions. Send If-Match with the ticket's quoted version for every mutation of an existing ticket. Sort by updated_at and ID descending. Use an opaque cursor and a maximum of 100 rows.

Expose GET W/notices for the current member and GET W/teams for the routing picker. Return 401 for no session, 403 for denied visible actions, 404 for hidden records, 409 for conflicts, 422 for invalid fields and 429 for throttling. A safe error contains code, message, trace_id and, for a visible stale edit, current_version.

> Health routes • GET /health checks the process. GET /ready checks database access and schema version. Respond 503 if core writes cannot run. A Redis outage should show degraded cache status while ticket operations continue.

## 09 / One claim, two agents

An idempotent operation can be retried without applying the change twice. Use an idempotency key for duplicate requests and a version check for competing edits. They protect different cases.

~~~mermaid
sequenceDiagram
  participant A as Agent A
  participant B as Agent B
  participant API as Ticket API
  participant DB as PostgreSQL
  A->>API: Claim v7, key A
  B->>API: Claim v7, key B
  API->>DB: Claim if v7 and unassigned
  DB-->>API: Commit v8 with winner and audit
  API-->>A: 200, v8
  API->>DB: Try second claim at v7
  DB-->>API: No row changed
  API-->>B: 409, refresh ticket
~~~

### Transaction boundary

1. Authenticate and check workspace, team and action permission. Validate the input. Start a transaction and verify the current membership under lock.
2. Reserve the scoped idempotency key. If a matching result exists, reconstruct the result after checking current visibility. A different payload with the same key returns 409. Check replay before rejecting an old version.
3. Update only the row matching workspace, ticket, version and allowed state. Set the winner, change state and increment the version. If nothing changed, return 409 only when the ticket is still visible.
4. Write the audit event, required jobs and replay reference. Increment the dashboard revision. Commit together. Never wait on Redis, SMTP or SentinelAI while holding the row lock.

> Pass condition • One successful claim, one conflict and exactly one assignment in history. Repeating the winning request returns the same result. A second user must never obtain that result by reusing the key.

## 10 / Deadlines, delivery and caching

One worker process can run two loops. Keep overdue work in PostgreSQL so that restarts and Redis failures do not lose tickets, targets or notifications.

### Deadline and notification loops

| Step | Behavior |
| --- | --- |
| Find overdue work | Every 15 seconds inspect targets where due_at is in the past and met_at is missing or later than due_at. Recheck under a row lock and insert a unique breach with one escalation job. |
| Select recipient | A public staff reply notifies the requester. A customer reply notifies the assigned agent. Escalations notify the designated manager. An internal note never sends customer mail. |
| Claim | Select due jobs or expired leases with FOR UPDATE SKIP LOCKED. Set a random lease token, increment attempts and commit a 60-second lease. Use a short delivery timeout. |
| Deliver | Recheck recipient access. Create a unique in-app notice and send a generic link to Mailpit. Record completion only if the lease token still matches. Cancel ineligible jobs. |
| Recover | Retry temporary failures after 10, 30, 90 and 270 seconds with small random jitter. After five attempts mark failed. Keep a manager-visible retry record. |

### Cache without leaking company data

- Cache manager summary counts for 30 seconds. Use workspace ID, role, canonical filters and dashboard revision in the key. Read the current revision after authorization. Never cache ticket bodies or membership decisions.
- Increment the revision in the same transaction as each report-changing write, including a breach. A late cache fill can then populate only an obsolete key.
- On a miss or a short Redis timeout, compute the summary from PostgreSQL. Refresh visible queues every 15 seconds and after local edits. Discard responses belonging to a previous workspace.

> Delivery limit • A crash after SMTP accepts mail can cause a duplicate on retry. Use a stable Message-ID and reconcile with Mailpit. A unique database notice is enforceable. Exactly-once SMTP delivery cannot be assumed.

## 11 / Connect to SentinelAI

This page maps proposed Relay Desk services to features in SentinelAI abbbb16. Create a staging parent called Relay Desk API and add related services under it. Give each sender its own write key. Restrict access to the monitoring project to authorized operators.

| Service | Send or collect | Check in SentinelAI |
| --- | --- | --- |
| API | Express middleware sends one request event when a response finishes. Use the route template and measured duration. | Performance shows traffic, status and latency by endpoint. |
| Worker | Emit one structured log for each job result, such as notice_sent or delivery_retry. Copy the causative trace ID. | Explore links the request to the worker across services. |
| Queue | Once a minute send the count of due, incomplete jobs as a metric. Name it Ready jobs. | Compare with the same database count at sample time. |
| Deadlines | Send a separate metric named Open overdue targets. Count unmet, overdue targets at sample time. | Compare the trend with the manager's report. |
| Security | Send auth_success, auth_failure, access_denied or privilege_change with opaque actor and zone aliases. | Review security events and cases. Case creation depends on policy. |
| PostgreSQL | Configure a database alias and a read-only collector for aggregate connection use and latency. | Compare collector readings with database statistics. |
| Redis | Run sentinel_stream.py redis connected_clients with read-only access. | Compare each reading with Redis INFO at the same time. |
| Builds | Connect GitHub Actions, using the local connector for private repositories. | Match completed workflow runs to commits and outcomes. |

### Discovery and setup

In Projects, enter the authorized repository URL and inspect it, or use the private local scanner. Review suggestions before creating services. Add missing services manually, particularly Redis, security and the two named metrics. A database driver alone may not reveal the running database.

> Current boundary • SentinelAI business stages are specific to store orders and receipts. Keep ticket state and SLA history in Relay Desk. Use log codes and numeric metrics for this build. Do not relabel tickets as orders.

## 12 / Event contracts and safe replay

Use HTTPS POST /api/ingest with Content-Type application/json, a known body length and an Authorization Bearer service key held by the sender. Each example is a separate request. Only the sender has access to these keys.

### API response • API service

~~~json
{"events":[{"kind":"request","event_id":"req_01",
  "timestamp":1700000000,"method":"POST",
  "route":"/api/workspaces/{wid}/tickets/{tid}/messages",
  "status":201,"latency_ms":47.8,"trace_id":"tr_a71"}]}
~~~

### Notification delivered • Worker service

~~~json
{"events":[{"kind":"log","event_id":"job_01",
  "timestamp":1700000002,"level":"info","category":"availability",
  "code":"notice_sent","trace_id":"tr_a71"}]}
~~~

### Permission denied • Security service

~~~json
{"events":[{"kind":"security","event_id":"sec_01",
  "timestamp":1700000010,"event":"access_denied",
  "actor":"a_94cf","zone":"w_d012","trace_id":"tr_b42"}]}
~~~

### Ready jobs • Queue service

~~~json
{"events":[{"kind":"metric","event_id":"queue_01",
  "timestamp":1700000020,"value":3}]}
~~~

### Sender rules

- Replace example times with actual Unix seconds and use unique event IDs. Send at most 30 events and 16 KiB per packet. Reuse the original IDs on retries. Generate one random trace per operation, shared by its downstream jobs.
- Store only allowlisted fields. Keep user text, email, raw paths, cookies, customer IDs and credentials out. Derive separate opaque aliases per workspace. Flag failed exports locally.
- Verify accepted plus duplicates equals the batch size before acknowledging it. Retry timeouts, 429 and temporary server failures with backoff. Hold invalid data for review. Keep the queue bounded and expose drops.

> Counting rule • A denied 403 or stale-edit 409 counts as an HTTP error in this integration. Do not set the store's expected outcome field. Compare expected test errors separately from unplanned failures.

## 13 / Repository and startup contract

Use SentinelAI-Test-SupportDesk as the suggested repository name. Keep the application separate from SentinelAI. The commands and scripts below are build requirements for the new repository.

~~~text
apps/web/                 React portal and support console
apps/api/                 Express routes, sessions, permissions
apps/worker/              Deadline scans and notification delivery
apps/sender/              Approved event export and retry
packages/contracts/       Shared schemas, enums and API types
db/migrations/            Numbered PostgreSQL migrations
db/seed/                  Fictional companies and test fixtures
tests/                    Unit, integration and browser tests
docs/                     Architecture, routes and test runbook
.github/workflows/ci.yml  Build and verification
compose.yaml              Private local stack and named volumes
README.md                 Prerequisites and startup instructions
~~~

### One reproducible start

~~~sh
docker compose up -d --wait db redis mailpit
docker compose run --rm api npm run db:migrate
docker compose run --rm api npm run db:seed
docker compose up -d --build --wait api worker web
docker compose --profile monitoring up -d --build sender
~~~

Only start the optional sender when its destination and keys are configured. Include a short guide to trusting the local certificate. The web gateway should serve https://localhost:8446 and proxy /api to Express. Bind the Mailpit UI to 127.0.0.1:8026. Keep PostgreSQL and Redis internal.

### Configuration groups

| Group | What to provide privately |
| --- | --- |
| Application | DATABASE_URL, REDIS_URL, application origin, session secret, Mailpit host and SMTP port. Generate new staging credentials locally. |
| Monitoring | SENTINEL_INGEST, per-service key file paths and a separate alias secret. No frontend build variable may contain credentials. |

> Repeatability • The seed must be safe to rerun and refuse non-staging targets. Provide a lockfile and pinned runtime versions. Verify that restarting the stack retains users and tickets.

## 14 / Build order and exit checks

Finish each step with the indicated evidence. Use the same application, database schema and permissions in local tests and in the staging stack.

| Step | Build | Ready when |
| --- | --- | --- |
| 1 • Foundations | Workspace layout, database migrations, local HTTPS, health endpoints and fixture loader. | A clean checkout boots twice without duplicate records. |
| 2 • Identity | Sign-in, sign-out, company switcher, membership checks and owner settings. | A shared user changes role on switch. Revocation takes effect on the next request. |
| 3 • Ticket workflow | Customer portal, staff inbox, detail view, claims, notes, replies, resolution and reopening. | Two concurrent claims result in one owner. Private notes never appear in customer responses. |
| 4 • Deadlines | Versioned targets, worker, notices, test mailbox and escalation. | A pause across a deadline creates one breach. Replay preserves a single in-app notice. |
| 5 • Reports | Manager dashboard, audit filters and Redis summary cache. | Counts match SQL, remain company-specific and survive Redis downtime. |
| 6 • Monitoring | Express request events, worker logs, queue metrics, security events and sender. | A trace links a public reply to its delivery. A receiver outage does not block ticket changes. |
| 7 • Release | Tests, CI, startup guide, screenshots and handoff report. | A second developer can start the stack and reproduce the acceptance cases without production access. |

### Automation to include

- Unit tests cover permissions, status transitions, exact deadline boundaries and idempotency keys. Inject a controllable clock only in tests.
- Integration tests use real PostgreSQL and Redis. Exercise concurrent claims with two database connections, worker lease expiry and cache isolation.
- Playwright covers customer, agent and manager flows at 390 px and 1280 px. CI runs locked dependency installs, type checks, migrations, tests, frontend builds and container builds.

> Definition of complete • A working business workflow and independently verifiable monitoring evidence are both required. Each failed or untested acceptance case stays visible in the handoff.

## 15 / Acceptance tests with exact results

Seed Harbor and Pine. Give each one owner, one manager, two agents in Support and two customers. Include the shared user from section 03. Add a second team for access tests. Give each company a different ticket with the same display number. Use a fresh test window for every case.

### Baseline • One measured ticket

Use one signed-in Harbor customer and two agents. Exclude login, polls, health checks and setup traffic. Capture the six operations below in a serial test client. Count only those six trace IDs. Set the test clock or record precise timestamps.

| UTC | Operation | Expected result |
| --- | --- | --- |
| 09:00 | Customer opens P2 ticket | 201, ticket version 1, targets 10:00 and 17:00 |
| 09:02 | Agent A claims version 1 | 200, version 2, owner A |
| 09:03 | Agent B tries version 1 | 409, no assignment change |
| 09:10 | A writes an internal note | 201, version 3, no customer notice |
| 09:25 | A sends a public reply | 201, version 4, one customer notice |
| 09:40 | A resolves the ticket | 200, version 5, both targets met |

### Reconcile the same window

| Evidence | Exact expected result |
| --- | --- |
| Ticket and messages | One resolved ticket, one assignment and three messages including the opening description. Customer sees two messages. |
| SLA report | First response 25 minutes. Resolution 40 minutes. Two met targets and zero breaches. |
| Delivery | One notification job, one in-app notice and one test email on the healthy path. No automatic mail on creation or resolution in this fixture. |
| SentinelAI | Six request events, five successes, one client error and zero server errors. The worker's notice_sent log shares the public reply trace. |

> Verify identity • Run the scenario with current timestamps when sending real telemetry. Compare retained events for the same service and time window. Confirm the customer cannot retrieve the note, even in a raw API response.

## 16 / Recovery tests and GitHub handoff

Run these cases only against the isolated staging stack. Save a before-and-after count, a UTC time range, actual outcome and sanitized evidence for each case.

| Test | Expected result |
| --- | --- |
| Switch companies | Harbor data disappears on switch. Pine cannot retrieve Harbor ticket 1042 by ID. No shared cache result or private note leaks. |
| Claim race and retry | Send two simultaneous claims against a fresh Open ticket. One 200 and one 409. Replay the winner with the same key. No duplicate audit or assignment. |
| Miss a deadline | Pause the worker. Reply three minutes late. Resume and run two scans. Exactly one first-response breach and one escalation job exist. |
| Reopen and close | Reopen within 48 hours. A new resolution cycle starts. Once resolved again and the 48-hour window has elapsed, reopening is rejected. |
| Stop Redis | Existing users can read and update tickets. Summaries use PostgreSQL. After recovery the latest counts match the database. |
| Pause delivery | Make the test inbox unavailable. Retry after restoration. An expired lease is reclaimed. Check for duplicate email after an uncertain delivery. |
| Stop the sender | Finish a public reply while delivery to SentinelAI is paused. Resume, replay one retained event and verify one accepted record plus one duplicate acknowledgement. |
| Revoke access | Disable a member with an active session. The next workspace request fails. Another company membership remains usable. |

### What to send back

Push the completed app to its own GitHub repository on main. Share the authorized link, commit SHA, startup instructions, CI run and a completed test matrix. Include fixture roles, a few opaque trace references and known gaps. Never share passwords, tokens, private keys, database dumps or real customer tickets.

> Final check • Run a 24-hour private trial with periodic tickets, one planned recovery and delivery counts before and after. Document interruptions separately. The store-specific stability script needs adaptation for these queues. A short smoke test cannot establish a 24-hour result.

### SentinelAI reference files

At abbbb16, see frontend/public/sentinel_discover.py, frontend/src/Discovery.tsx, backend/telemetry.py, backend/business.py, backend/projects.py, backend/main.py, backend/operations.py, docs/operations.md and docs/monitoring.md.
