# Service reports

Open **Reports** in the sidebar. Select one service, a daily, weekly or monthly window and an optional date in that period. Blank uses today. All boundaries use UTC and weeks begin on Monday. Use **Update report** to refresh. The screen shows a snapshot, not a continuously changing chart. Use Dashboard for a cross-project view.

## Reading the numbers

| Measurement | Calculation |
| --- | --- |
| Observed uptime | Successful scheduled website checks divided by all website checks received in the window. HTTP responses below 400 pass. Failures including network errors count against the service. |
| Service level | Compares the unrounded fraction to the current availability target. The same current target applies to historical reports. |
| Request errors | Typed request events with HTTP status 400 or higher. Traffic volume and availability checks are separate. |
| Resource use | Per-metric arithmetic mean over retained numeric observations. Daily reports use hourly buckets. Longer periods use daily buckets. |
| Opened and critical | Cases opened during the period and how many of those have critical severity. |
| Open at end | Includes unresolved cases that started before the period. A later closure does not close an incident early in a historical report. |
| Mean time to detect | Elapsed seconds from the first timed evidence in the triggering sequence to incident creation for incidents opened in the period. A silence incident starts at the missed deadline. Cases without valid evidence timestamps are excluded. |
| Mean time to resolve | Time from incident opening to recovery or documented resolution, counted in the period when it ended. Dismissals are excluded. |

Observations use **arrival time**, including imports. Gaps, pauses, missing signals and retention limits can affect coverage. Missing averages and availability appear as a dash. The availability estimate describes sampled checks. Do not use it as a guarantee of uninterrupted coverage or as billing evidence. Detection time estimates when the recorded evidence first became available to the source. It cannot establish when an underlying fault actually began.

## Export and schedule

Owners and accepted project readers can download PDF and CSV reports. The CSV contains the summary, bucket averages and recent incident list. The PDF includes the summary, main resource measurements and incident pages. Counts include all overlapping cases. The list includes the latest 100. No raw payloads, destination addresses or case notes are exported. Treat both files as private project data. Each download recomputes the selected period, so a current-period export can include newer arrivals.

Owners can set an optional target between 0.01% and 100%. Leave it empty to clear it. Each service can have one recurring schedule, initially off. Configure the owner's approved email destination and SMTP settings on the API and worker as described in [Operations](operations.md#external-delivery). Select a cadence and save. No report is sent when the schedule is created. The worker sends PDF and CSV attachments after the next UTC boundary. No external AI provider is used.

The schedule persists in the database. A worker claims a due schedule for five minutes and tries delivery up to five times with increasing delays. Delivery can repeat if a worker stops after SMTP accepts a message. After extended downtime it processes the pending window then advances to the next future boundary. Download other missed periods manually. **Security Center → Background jobs** shows scheduled work and allows retry of failed reports and failed notifications. Disabling a schedule prevents future claims. An in-flight message may already be on its way.

## Interface

- `GET /api/projects/{pid}/reports` accepts `period=daily|weekly|monthly`, optional `anchor` in Unix seconds and `output=json|csv|pdf`. JSON contains `report` and role-filtered `settings`. The end timestamp is exclusive.
- `POST /api/projects/{pid}/report-settings` accepts `cadence` and `target_bp`. For example, `{"cadence":"off","target_bp":9990}` sets 99.90% and disables delivery. Use null to clear the target.
- `GET /api/jobs` and `POST /api/projects/{pid}/retry` are scoped to the owner. Retry takes `{"kind":"report"}` or `{"kind":"notification","delivery_id":42}`.

Session authentication and the existing write header apply. See `backend/reports.py`, `backend/report_files.py`, `backend/governance.py`, `frontend/src/Reports.tsx` and `backend/tests/test_reports.py`.
