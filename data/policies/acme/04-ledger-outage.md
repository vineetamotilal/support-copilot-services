# ACME Ledger Outage

When the ledger responds with ERR-LEDGER-503, pause automated refund posting.
Retry after 10 minutes and preserve the original request ID.
Escalate to the platform duty manager if the outage exceeds 30 minutes.
