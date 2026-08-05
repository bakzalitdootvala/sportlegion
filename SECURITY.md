# Security Policy

**Language:** English · [Русский](SECURITY.ru.md)

## Supported versions

There are no tagged releases yet. The `master` branch is the only supported state, and security fixes land there.

## Reporting a vulnerability

**Please do not open a public GitHub issue for security vulnerabilities.**

Report privately through [GitHub Security Advisories](https://github.com/bakzalitdootvala/sportlegion/security/advisories/new). If private reporting is unavailable to you for any reason, open a public issue containing **only** the words "security report, requesting private channel" and no details — a maintainer will open a private advisory and invite you to it.

You can expect:

- An acknowledgement within 48 hours.
- A fix timeline, or an explanation of why the report does not require a fix, within 7 days of the acknowledgement.
- Credit in the release notes if you wish, once a fix ships.

## Safe harbour

Research conducted in good faith under this policy is authorised, and we will not pursue or support legal action over it. "Good faith" means: you only test against your own local deployment, you make no attempt to access, modify or exfiltrate anyone else's data, you avoid degrading any service, and you give us a reasonable window to respond before disclosing publicly.

If you are unsure whether a specific test crosses that line, ask first through the private channel above — asking is always in scope.

## Scope

There is no production traffic against SportLegion and the reference tenant is synthetic, so no real user data is at risk. The following are nonetheless in scope and reports are welcome:

- Authentication or authorization flaws (JWT handling, RBAC bypass, session fixation)
- Injection vectors (SQL, command, header, template)
- Secret leakage in code, logs, or responses
- Dependency vulnerabilities that are exploitable through project code paths
- Cryptographic misuse (weak hashing, insecure randomness, hard-coded keys)

## Out of scope

- Denial-of-service against non-production instances
- Social engineering of maintainers
- Issues in third-party services (report upstream)
- Vulnerabilities requiring physical or privileged access to a host
