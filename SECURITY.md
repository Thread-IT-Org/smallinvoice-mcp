# Security policy

## Reporting a vulnerability

Please report security issues privately through GitHub's
[private vulnerability reporting](https://github.com/Thread-IT-Org/smallinvoice-mcp/security/advisories/new)
("Report a vulnerability" on the Security tab). Do not open a public issue
with the details.

If that form is not available, open a public issue that only asks the
maintainers for a private contact, without describing the problem, and we
will get back to you.

Include what you found, how to reproduce it and which version or commit you
used. We aim to acknowledge reports within a few working days.

## Supported versions

Only the latest commit on the default branch is supported. There are no
maintained release branches.

## Handling credentials

This server runs locally over stdio and sends your smallinvoice credentials
only to the smallinvoice API. Keep it that way:

- Never commit `.env`, `.mcp.json`, `business_config.json` or any file with a
  client id, client secret or token. All of them are gitignored; use the
  `*.example` files as templates.
- Prefer a secret manager (for example `op run --env-file=.env`) over plain
  values in client configuration files.
- If a credential leaks, revoke it in smallinvoice (Home > Users > API V2)
  and create a new one.
- Never put real customer documents or data into issues, pull requests or
  test fixtures.

## Issues on smallinvoice's side

Problems with the smallinvoice service itself, including API access, IP
whitelisting and the December 2026 security incident, are handled by
smallinvoice support: support@smallinvoice.com. This project is not
affiliated with smallinvoice.
