# Incident response and breach notification

This runbook covers personal-data breaches and security incidents in Niyamic-ai
deployments. It follows the Digital Personal Data Protection Act, 2023 (DPDP) and
the DPDP Rules: a personal-data breach must be reported to the Data Protection
Board of India and to each affected data principal. Check the current Rules and
any sector rules (RBI, SEBI, IRDAI, CERT-In's 6-hour reporting window for cyber
incidents) with counsel. Timelines below are targets, not legal advice.

## Roles

| Role | Who | Does |
|---|---|---|
| Incident lead | On-call engineering lead | Runs the response, keeps the timeline |
| Data protection contact | Client's DPO, plus DTInfinityAI's privacy lead | Decides notifications, talks to the Board |
| Security engineer | On-call | Containment, forensics, evidence preservation |
| Communications | Client-appointed | Notices to data principals |

## Timeline

| When | Step |
|---|---|
| 0 | Detect: alert, report to the security contact in `SECURITY.md`, or a failed `niyamic-ai verify` |
| ≤ 1 h | Triage: open an incident record (who, what, when, systems, data types). Assign the lead |
| ≤ 6 h | If it is a cyber incident under CERT-In directions: report to CERT-In. Contain: rotate keys in Key Vault, revoke tokens, disable affected webhooks or vendors with the data-residency flag, block accounts |
| ≤ 24 h | Preserve evidence: snapshot logs, decision traces (verify their chains first and record the head hashes), access logs. Do not edit traces |
| Without delay | Notify the Data Protection Board and affected data principals as the DPDP Rules require: nature and extent of the breach, likely consequences, measures taken, steps people can take, and a contact |
| ≤ 72 h | Detailed report to the Board (if the Rules require it): facts, cause, mitigation, notifications sent |
| ≤ 14 days | Post-incident review: root cause, fixes, rule or test added, this runbook updated |

## Checks specific to Niyamic-ai

* `niyamic-ai verify <trace> --key-env NIYAMIC_AI_TRACE_KEY --rules <pack>` on every trace in
  the affected window. A broken chain is itself an incident (tampering).
* Langfuse and OTel exports carry no turn text by design; confirm no custom
  exporter changed that.
* If a signal-model vendor is implicated, switch the gate to the keyword provider
  and hand off on all hard-block rules until resolved.
* Record the incident in the client's DPDP audit trail (data-principal rights log).

## Contacts

Fill in per deployment: client DPO, DTInfinityAI security contact (see `SECURITY.md`),
CERT-In (incident@cert-in.org.in), the Data Protection Board's reporting portal.
