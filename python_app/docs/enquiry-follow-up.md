# Enquiry follow-up (private administrator workspace)

Sign in with the enrolled staff account and registered MFA device. The admin
home shows linked counts for consent/correction requests, new enquiries,
due follow-ups and all open enquiries only to users who can view enquiries.

Open a record, read the original submission, and use **Follow-up** to set its
status, optional next-contact date and private operational note. Update the
status to Waiting for reply only after an actual response has been sent; use
Closed when no more action is required. A closed record does not appear in
the due queue. The urgent queue is intended to surface consent withdrawal
and provenance correction requests so the responsible administrator can
review them promptly. Closing a record does not itself change consent,
publish a passport, respond to the sender or book an experience.

The original submission is immutable through this edit form. View-only
staff remain view-only, and access requires MFA and explicit permissions.
Workflow edits require both view and change permission; operation history
records actor, record ID, status transition and changed field names, not
the message, contact details or private note. No roles or assistant
credentials are changed. Keep sensitive details out of the notes.

Migration 0006 adds private workflow metadata; existing enquiries start as
New. Database defaults keep inserts by the preceding release compatible during deployment. No public form fields or API changes. Alerts and outbound messaging
are not enabled: the dashboard is the private operational queue.
