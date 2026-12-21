# Console interaction design

The dashboard uses a dark background, restrained color, explicit text labels and UTC time. Teal indicates healthy state and the primary action. Amber means degraded and red means offline. Each state has a text equivalent.

| View | Data and actions |
|---|---|
| Overview | Compare the latest readings with the start of the selected interval. Switch between Network, Requests and Latency. Inspect health and search services. |
| Services | Filter by name or state. Open a service for numeric readings and a preselected simulation target. |
| Live metrics | Inspect chart samples in a newest-first table with explicit units. |
| Simulations | Start one scenario, confirm stop, and expand a run to compare evidence and recovery. |
| Audit log | Inspect recent workspace actions and UTC timestamps. |
| Account | Leave the isolated demo or sign out. Register a Viewer or resume an existing account. |

## Interaction checks

- On small screens the sidebar becomes a menu. Tables scroll horizontally. Controls remain reachable by keyboard, and Escape dismisses dialogs.
- Poll the overview every five seconds. Display connecting, live or stale state. Keep the last known snapshot during a refresh failure and retry automatically. A session expiry returns to sign-in.
- No matches and empty simulation history have dedicated messages. During a fault, identify the active service and scenario above the data. Stop requires confirmation.
- Follow-up work includes independent panel failure states, logs and incident drill-down, AI source references and role administration.
