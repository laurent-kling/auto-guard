# Auto Guard for Claude Code

#### Don’t let Claude Code’s auto mode surprise you: add a guard that switches to manual mode.

<img src="plugins/auto-guard/images/auto-guard.svg" alt="auto-guard" width="128" align="left">

A plugin for Claude Code that automatically **switches the session to manual mode** (`⏸ manual mode on`) when the **context window is more than 74% full** or the **plan usage (5-hour or 7-day window) exceeds 94%**.

Integrates seamlessly with [**Claude HUD**](https://github.com/jarrodwatts/claude-hud). The bridge runs in front of the HUD’s status line command and passes its output through unchanged.

The plugin, the marketplace and this repository are all named **`auto-guard`**.

- **Version 0.3.0:** Python 3.9+, standard library only, for macOS, Linux and Windows. 0.3.0 renamed the plugin from `stop-process` to `auto-guard`, with its script `auto_guard.py`, env vars `AUTO_GUARD_*` and state folder `auto-guard`. The behavior is unchanged.
- **License:** MIT.

> **What it does to your session.** Above a threshold, auto-guard **changes the session's permission mode to manual** (`setMode default`, for this session only). Until then it forces approval prompts. To carry the switch, it **auto-approves exactly one plain read-only call**, such as Read, a single `cat` or `Get-Content`. It never loosens permissions or edits your settings files. It has no network access and sends nothing anywhere. It writes only small state files under `<temp dir>/auto-guard/`. It works in Claude Code only. Details: [What this plugin does to your session](plugins/auto-guard/README.md#what-this-plugin-does-to-your-session).

## Status

| Platform | Verified |
|---|---|
| macOS | Unit tests (Python 3.13 and 3.9) and a headless run. The mode switch was verified interactively with 0.1.0, whose decision logic is identical (23 parity scenarios) |
| Windows | With 0.2.x: unit tests (Python 3.11), `claude plugin validate`, the interactive switch via the PowerShell tool, and the switch on a new session's first message |
| Linux | Not verified |

## How it works

```mermaid
flowchart LR
    CC["Claude Code"] -->|"statusline JSON"| BR["auto_guard.py bridge"]
    BR -->|"session snapshot"| S[("temp dir SESSION.json")]
    BR -->|"account-wide usage"| AU[("account.usage.json")]
    BR -->|"same JSON"| HUD["your statusline"]
    CC -->|"PreToolUse"| PRE["auto_guard.py pretooluse - ask when over a threshold"]
    PRE -->|"reads"| S
    PRE -->|"reads"| AU
    CC -->|"PermissionRequest"| PERM["auto_guard.py permissionrequest - allow plus setMode default"]
    PERM -->|"read-only call only"| CC
```

- **Why a status line bridge:** no hook receives the context or usage percentages; only the status line does. The bridge saves them, then runs your normal status line unchanged.
- **Why two hooks:** a hook can change the permission mode only by answering a permission prompt (`PermissionRequest` → `setMode`). `PreToolUse` therefore forces a prompt above a threshold. The switch is carried by one plain **read-only** call (Read, a single `cat`, or `Get-Content` on Windows), so nothing that writes is ever auto-approved.

The details are in [`ARCHITECTURE.md`](ARCHITECTURE.md), and the version history is in [`CHANGELOG.md`](CHANGELOG.md).

## Install

Requirements:
- A **`python` command** (≥ 3.9) on PATH. Hooks start it directly, without a shell.
- on macOS and Linux, where often only `python3` exists, provide `python`, e.g. `ln -s "$(command -v python3)" ~/.local/bin/python`.

```bash
claude plugin install auto-guard --marketplace laurent-kling/auto-guard      # one step (Claude Code ≥ 2.1.275)
# or, inside a session:
/plugin marketplace add laurent-kling/auto-guard
/plugin install auto-guard
```

Then put the bridge in front of your statusline in your settings. The plugin cannot ship a statusline, and without the bridge the hooks do nothing:

```json
"statusLine": {
  "type": "command",
  "command": "python -I -X utf8 '<plugin dir>/scripts/auto_guard.py' bridge -- '<your statusline command>' '<args>'"
}
```

On Windows, use forward slashes in the path. With nothing after `--`, the bridge prints its own `ctx 42% · 5h 10% · 7d 31%` line. Thresholds can be changed in `/config` (`userConfig`). Setup, configuration and limitations are in [`plugins/auto-guard/README.md`](plugins/auto-guard/README.md).

## Tests

```bash
python -B -m unittest discover -s plugins/auto-guard/tests -v
claude plugin validate plugins/auto-guard
```

## Documentation

| Document | Content |
|---|---|
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | How it works and why: components, the switch sequence, the hook decision, state files, thresholds, the read-only carrier rules, fail-open, cross-platform choices, configuration, limitations, sources |
| [`CHANGELOG.md`](CHANGELOG.md) | Version history, 0.1.0 to 0.3.0, with upgrade notes |
| [`SECURITY.md`](SECURITY.md) | Supported versions and how to report a vulnerability privately |
| [`plugins/auto-guard/README.md`](plugins/auto-guard/README.md) | Requirements, setup per OS, configuration, limitations |

## Layout

```
.claude-plugin/marketplace.json     local marketplace "auto-guard"
plugins/auto-guard/                 the plugin (manifest, hooks, script, tests, README, LICENSE, icon)
ARCHITECTURE.md                     how it works and why
CHANGELOG.md                        version history
SECURITY.md                         how to report a vulnerability
LICENSE                             MIT
```
