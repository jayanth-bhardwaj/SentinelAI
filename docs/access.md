# Account and project access

Projects remain private when upgraded. Administrators manage platform accounts and receive no implicit access to project content. There are no default administrator credentials. A trusted database operator can bootstrap a verified account with `python -m backend.role USERNAME Administrator`. Verify the intended user before granting the role. Existing account roles remain unchanged during migration.

## Account controls

- **Security Center → Change password** requires the current password and ends all sessions on success. Sign in again with the new password. Ingest keys stay valid.
- **Security Center → Administration** is available to registered administrators. It lists 50 accounts per page, the 30 latest administrator changes and application disk usage. The storage warning appears below 10% free space or 512 MiB free, whichever threshold is larger. Monitor remote databases and backup volumes separately.
- Each account change requires the acting administrator's password. Administrators cannot change their own account here. Role changes, suspension, reactivation and forced sign-out invalidate the target's sessions. These actions appear in the administrator and target audit histories.
- Suspension blocks sign-in and ingestion with that account's keys. Existing website schedules and previously granted viewer access continue. Reactivation restores key eligibility. Rotate keys if compromise is suspected.
- Viewer accounts can read. Member and Analyst accounts can manage their own projects. Administrator accounts also manage registered users. Sharing never grants write privileges. Demo sessions are excluded.
- Registration stays open by default for existing deployments. Set `SENTINEL_REGISTRATION=closed` and restart the API to reject new registrations after enrollment. Restrict access at the deployment boundary too.

## Sharing a project

Open **Settings → Project access**. Confirm the registered username before inviting. Pending invitations show the project name and inviter on the recipient's Projects page. They grant no reading access and expire after seven days. Each project supports up to 50 pending or accepted entries including expired invitations until removed.

After acceptance the viewer sees readings, source details, website addresses, incident notes, evidence, analytics and read-only Copilot answers. Keep sensitive details out of project names and notes. Only the owner manages keys, ingestion settings, configuration, reviews, training, alerts, deletion and further sharing. The alert inbox remains personal to the owner.

Use **Refresh viewers** to check acceptances. Owners can revoke access and viewers can leave in Settings. The API enforces revocation on subsequent requests. Connected dashboards clear withdrawn projects on refresh. Information already displayed or copied cannot be recalled. Project deletion removes outstanding and accepted grants.
