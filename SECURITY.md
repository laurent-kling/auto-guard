# Security policy

## Supported versions

| Version | Supported |
|---|---|
| 0.3.x | ✅ |
| < 0.3 | ❌ |

## What counts as a security issue

auto-guard runs on every tool call. When it switches the session to manual mode, it can auto-approve exactly one plain read-only call. Please report privately anything that could make it:

- auto-approve a call that writes, executes code, pipes, or reaches the network
- switch to a mode other than manual (`default`), or loosen permissions
- read or write files outside `<temp dir>/auto-guard/`
- block Claude Code, or fail in a way that is not "fail open"

## How to report

Use GitHub's private vulnerability reporting: open the **Security** tab of this repository and choose **Report a vulnerability**. Please don't open a public issue for a security problem.

This is a personal project maintained on a best-effort basis. Reports are read and answered as time allows, and confirmed issues are fixed in a new release with a note in [`CHANGELOG.md`](CHANGELOG.md).
