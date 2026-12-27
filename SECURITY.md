# Security Policy

TraceLens is an MCP server that reads distributed trace data from Jaeger or
Grafana Tempo backends. This document explains how to report security
concerns and what to expect.

## Supported versions

| Version | Supported |
|---------|-----------|
| 0.5.x   | ✅        |
| < 0.5.0 | ❌        |

## Reporting a vulnerability

**Do not open a public GitHub issue for security vulnerabilities.**

If you discover a security issue, please contact the maintainer directly:

- Open a private GitHub security advisory in the
  [TraceLens repository](https://github.com/HarshPanchal18/TraceLens/security/advisories/new),
  or
- Email the repository owner through GitHub's contact mechanism.

Include as much detail as you can:

- Affected version(s) of TraceLens
- Backend type and version (Jaeger / Tempo)
- Steps to reproduce
- Proof of concept, if applicable
- Potential impact

## What to expect

- I will acknowledge your report within 5 business days.
- I will investigate and keep you informed of progress.
- If validated, I will work with you on a fix and coordinated disclosure.
- I will credit you (if you wish) in the release notes or security advisory.

## Scope

This policy covers the TraceLens MCP server code in this repository. It does not
cover third-party trace backends (Jaeger, Tempo) or the MCP client you connect
with.

## Thanks

Thank you for helping keep TraceLens and its users safe.
