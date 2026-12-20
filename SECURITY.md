# Security policy

## Reporting a vulnerability

**Do not open a public issue for a security problem.**

Report it privately through GitHub's private vulnerability reporting: on the repository
page, **Security → Report a vulnerability**. Include:

- what is affected (component, version or commit);
- how to reproduce it, ideally with a minimal example;
- the impact you expect (data exposure, bypass of a rule or approval, code execution);
- whether you would like to be credited.

Never include real customer data, credentials or personal data in a report. Use synthetic
examples.

## What to expect

| Step | Target |
| --- | --- |
| Acknowledgement | within 3 working days |
| Initial assessment and severity | within 10 working days |
| Fix or mitigation for critical and high issues | within 30 days of assessment |
| Public advisory | after a fix is available, coordinated with the reporter |

## Scope

In scope: everything in this repository, including the rule monitor (`niyamic_ai.core`), rule
compiler (`niyamic_ai.rules`), decision records (`niyamic_ai.trace`), redaction (`niyamic_ai.redact`),
signal adapters, exporters, the MCP server, the MATLAB worker and the web GUI.

Particularly valuable:
- ways to make a rule pass when it should fail;
- ways to forge or silently alter a decision record or an evidence report;
- PII that survives redaction;
- prompt injection that changes a verdict or an action;
- bypassing the policy allowlist, approval tokens or authentication.

Out of scope: findings that need an already-compromised host or administrator access;
denial of service through unrealistic load against a local development server; issues in
third-party services (report those to the vendor).

## Supported versions

Security fixes go to the latest release and to `main`.

## Handling secrets in this project

- Secrets live in environment variables, a git-ignored `.env`, or Azure Key Vault in
  deployment; never in code, configs or tests. `.env.example` lists names only.
- `make check` runs `gitleaks` and `pip-audit`; the pre-commit hook runs `gitleaks` on
  every commit.
- Reports, decision records, logs and exports pass through the redactor before they are
  written.
