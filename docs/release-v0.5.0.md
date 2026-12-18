# SupportDesk AI v0.5.0

SupportDesk AI is a multi-organisation help desk built with FastAPI, PostgreSQL, and React. Customers can submit tickets and follow public replies. Agents can manage priority, leave internal notes, and review AI-generated reply drafts grounded in published documentation. [Try the live demo](https://supportdesk.phlpneo.com/) · [Source code](https://github.com/PHLP-Neo/supportdesk-ai)

## Try the visitor workflow

Click **Try live demo**, create a ticket, and note its number. Switch to the agent role, raise the ticket’s priority, and post a public reply. Switch back to the customer role to see the saved priority and reply. The temporary workspace opens without credentials. Public organisation registration and visitor attachment uploads are disabled.

## Verified on the hosted application

- **Ticket handling.** A visitor created a ticket, switched roles, saved an agent priority change and public reply, and saw both in the customer view. The ticket history recorded the change.
- **Protected attachments.** An existing staff account downloaded an attachment through the hosted application.
- **Staff AI assistance.** One FastAPI support question returned an editable draft with citations from published documentation. An unsupported SAML question returned an insufficient-evidence message. Staff choose whether to post a draft as a public reply.

## Verified in the local development environment

- **Organisation onboarding.** A Resend activation email reached the test inbox. The activated account signed in as an admin, and the used link was rejected. A separate single-use invitation placed the new customer in the issuing organisation.
- **Durable webhook delivery.** A ticket update, audit entry, and outbox job commit in one PostgreSQL transaction. Local Celery and Redis rehearsals covered broker downtime, worker termination, a temporary HTTP 503, and a permanent HTTP 400. The mock receiver applied the event once across repeated deliveries. A separate check verified deduplication after restarting the receiver.
- **Knowledge publication.** Staff search kept serving the previous citation after a failed replacement and switched after a successful publication. Tests also verified that a retired source disappears from new searches and drafts while other sources stay searchable.

The hosted AI workflow uses keyword retrieval and is available to staff accounts. Semantic retrieval and the background-worker experiments are available in the source repository. Held-out evaluation is in progress. [Repository and CI](https://github.com/PHLP-Neo/supportdesk-ai/actions)
