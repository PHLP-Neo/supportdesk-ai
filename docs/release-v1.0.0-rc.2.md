# SupportDesk AI v1.0.0-rc.2

Deployed on 20 December 2026 from commit `abdfe2a`. [Live demo](https://supportdesk.phlpneo.com/)

## Try the visitor workflow

1. Click **Try live demo** and create a ticket as a customer.
2. Switch to agent view, open the ticket, and click **Suggest category**.
3. Review the suggestion. Select a category and click **Save changes** to apply it.

## What was verified

- The hosted admin page loaded the organisation account directory and operations dashboard.
- A visitor received a category suggestion in about 27 seconds without operator intervention. The saved category stayed unchanged until an agent chose to save.
- The `rc.2` upgrade preserved ticket, comment, and attachment counts. Readiness and storage checks passed. The paired cutover backup was copied off-host and checksum-verified.
- The separate GCP benchmark recorded 8,854 measured requests with zero failures across three 10-user trials. See the [deployment runbook](deployment.md) for the test setup and results.
- The classifier scored 0.6263 macro-F1 on 142,320 held-out issues. Question and documentation recall remain the weakest classes, so suggestions require agent review.

The release candidate is available for portfolio review. The independent ownership exercise is still pending.