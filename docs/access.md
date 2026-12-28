# Account and project access

Projects remain private when upgraded. Administrators manage platform accounts and receive no implicit access to project content. There are no default administrator credentials. A trusted database operator can bootstrap a verified account with `python -m backend.role USERNAME Administrator`. Verify the intended user before granting the role. Existing account roles remain unchanged during migration.

## Account controls

- **Security Center → Change password** requires the current password and ends all sessions on success. Sign in again with the new password. Ingest keys stay valid.
- **Security Center → Administration** is available to registered administrators. It lists 50 accounts per page, the 30 latest administrator changes and application disk usage. The storage warning appears below 10% free space or 512 MiB free, whichever threshold is larger. Monitor remote databases and backup volumes separately.
- Each account change requires the acting administrator's password. Administrators cannot change their own account here. Role changes, suspension, reactivation and forced sign-out invalidate the target's sessions. These actions appear in the administrator and target audit histories.
- Suspension blocks sign-in and ingestion with that account's keys. Existing website schedules and previously granted viewer access continue. Reactivation restores key eligibility. Rotate keys if compromise is suspected.
- Viewer accounts can read. Member and Analyst accounts can manage their own projects. Administrator accounts also manage registered users. Shares begin read-only. Owners can delegate limited incident actions to eligible members. Demo sessions are excluded.
- Registration stays open by default for existing deployments. Set `SENTINEL_REGISTRATION=closed` and restart the API to reject new registrations after enrollment. Restrict access at the deployment boundary too.

## Sharing a project

Open **Settings → Project access**. Confirm the registered username before inviting. Pending invitations show the project name and inviter on the recipient's Projects page. They grant no reading access and expire after seven days. Each project supports up to 50 pending or accepted entries including expired invitations until removed.

After acceptance the viewer sees readings, source details, website addresses, incident notes, evidence, analytics and read-only Copilot answers. They can download service reports. Keep sensitive details out of project names and notes. Only the owner manages keys, ingestion settings, configuration, reviews, training, alert rules, deletion and further sharing. The alert inbox remains personal to the owner.

Use **Refresh viewers** to check acceptances. Owners can revoke access and viewers can leave in Settings. The API enforces revocation on subsequent requests. Connected dashboards clear withdrawn projects on refresh. Information already displayed or copied cannot be recalled. Project deletion removes outstanding and accepted grants.

## Organization and teams

Each eligible project owner has one named organization with up to 25 teams. Under **Security Center → Organization and teams**, create a team and choose its incident permissions. Invite people through the parent project's Settings. Once a person accepts, assign their membership to a team in the organization panel. Membership applies to one parent project and its linked services. A person can belong to different teams on different projects. Team names do not change the on-call schedule or grant access to any other project.

| Capability | Viewer | Contributor | Responder | Owner |
| --- | --- | --- | --- | --- |
| Read shared data and export reports | Yes | Yes | Yes | Yes |
| Add incident notes | No | Yes | Yes | Yes |
| Acknowledge and stop escalation | No | No | Yes | Yes |
| Dismiss, resolve, configure, share or manage keys | No | No | No | Yes |

A platform Viewer remains read-only. Removing a team returns its members to ordinary viewer access. Reassign a membership to change its permissions. Revoke a share to remove access entirely. Delegated actions record the acting username. Owners can inspect the workspace audit log. The API checks accepted membership on each write.

## Limits, devices and jobs

- **Administration → Manage account → Change quotas** sets the combined root and child limit from 1 to 50. Lowering the limit blocks further creation without deleting data. The event cap applies separately to each service and each UTC minute. Zero disables the cap. A quota change requires the administrator's password and preserves active sessions.
- The event quota counts newly accepted records via the ingest and OTLP endpoints. Duplicate retries do not count. A packet exceeding the remaining allowance rolls back, including any incident changes, and returns HTTP 429 with Retry-After. Configure a cap large enough for one packet or split large batches. File imports and scheduled website checks are separate. Apply proxy-level request and size limits independently.
- **Project Settings → Reading retention** combines the count limit with an optional age limit from 1 to 3,650 days. Zero disables age expiry. Shortening requires confirmation. Expiry is based on arrival time, runs when saving and then daily, and clears saved models if readings expire. Incident evidence, notes, exports, audit history and backups have separate lifetimes. A restored or replayed record can count again after its original has expired.
- **Security Center → Session access** shows a coarse browser and operating system label for each other session. These labels come from the client and cannot prove device identity. Revoke one session by its independent identifier or sign out all other sessions. Legacy sessions without identifiers support bulk sign-out.
- **Background jobs** lists your report schedules and latest 100 failed notification deliveries. Retry only after checking the destination. **Platform health** exposes aggregate queue deadlines, failed deliveries and the most recent verified backup marker to administrators. The API does not expose another owner's project content through this panel.

See `backend/governance.py`, `backend/access.py`, `backend/maintenance.py`, `backend/projects.py` and `frontend/src/Governance.tsx`.
