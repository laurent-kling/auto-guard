# Auto Guard for Claude Code

#### Don’t let Claude Code’s auto mode surprise you: add a guard that switches to manual mode.

<img src="images/auto-guard.svg" alt="auto-guard" width="128" align="left">

A plugin for Claude Code that automatically **switches the session to manual mode** (`⏸ manual mode on`) when the **context window is more than 74% full** or the **plan usage (5-hour or 7-day window) exceeds 94%**.

Integrates seamlessly with [**Claude HUD**](https://github.com/jarrodwatts/claude-hud). The bridge runs in front of the HUD’s status line command and passes its output through unchanged.

The plugin, the marketplace and this repository are all named **`auto-guard`**.

- **Version 0.3.0:** Python 3.9+, standard library only, for macOS, Linux and Windows. 0.3.0 renamed the plugin from `stop-process` to `auto-guard`, with its script `auto_guard.py`, env vars `AUTO_GUARD_*` and state folder `auto-guard`. The behavior is unchanged.
- **License:** MIT.

## What this plugin does to your session

auto-guard acts only while the context or plan usage is above its threshold. Then it:

- **Changes the permission mode** of the current session to manual mode (`default`), using Claude Code's documented `PermissionRequest` hook output (`setMode`, destination `session`).
  - It only ever switches *to* manual mode. It never loosens permissions, never adds allow rules, and never writes to your settings files.
- **Forces approval prompts** (`permissionDecision: "ask"`) for tool calls until the switch has happened.
- **Auto-approves exactly one plain read-only call** together with the switch, for example Read, a single `cat`, or `Get-Content`. Claude Code accepts `setMode` only together with `allow`.
  - The approved call must match exactly the call that was checked.
  - Nothing that writes, pipes or executes code is ever approved (see [How it works](#how-it-works)).

What it does **not** do:

- **Network:** no network access. It sends nothing anywhere and collects no personal data.
- **Files:** it writes only small JSON state files under `<temp dir>/auto-guard/`: percentages, reset times, and the one pending call. Session files are deleted when the session ends. The account-wide usage file expires through its reset times.
- **Software:** it installs nothing. It runs the bundled `scripts/auto_guard.py` with your own `python`.
- **Statusline:** the statusline bridge runs only the statusline command that *you* put after `--`, with the same input Claude Code sends.
- **Errors:** on any error it does nothing (fails open). It never blocks Claude Code.

It works in **Claude Code** only. Hooks and the statusline don't exist on claude.ai or in Cowork.

## Status

| Platform | Verified |
| -------- | -------- |
| macOS    | Unit tests (Python 3.13 and 3.9) and a headless run. The mode switch was verified interactively with 0.1.0, whose decision logic is identical (23 parity scenarios) |
| Windows  | With 0.2.x: unit tests (Python 3.11), `claude plugin validate`, the interactive switch via the PowerShell tool, and the switch on a new session's first message |
| Linux    | Not verified |

## Requirements

- A **`python` command on PATH** (Python ≥ 3.9). Hooks start it directly, with no shell (`"command": "python"`).
  - **Windows:** the python.org installer with "Add python.exe to PATH". If `python` opens the Microsoft Store, turn off the alias under *Settings → Apps → App execution aliases*.
  - **macOS / Linux:** many systems only have `python3`. Provide `python` with conda, pyenv, a compatibility package, or a symlink, for example `ln -s "$(command -v python3)" ~/.local/bin/python`.
  - Without it the hooks report `Executable not found in $PATH: "python"` and the plugin does nothing; it never blocks.

## Install

```bash
claude plugin install auto-guard --marketplace laurent-kling/auto-guard      # one step (Claude Code ≥ 2.1.275)
# or, inside a session:
/plugin marketplace add laurent-kling/auto-guard
/plugin install auto-guard
```

The repository is private, so git on that machine must be signed in to GitHub (`gh auth login`, or Git Credential Manager on Windows).

Then wire the bridge into your statusline (see [Setup](#setup)). Without it the hooks do nothing.

## How it works

1. **Statusline bridge** (`auto_guard.py bridge`). Hooks never receive context or usage percentages; only the statusline JSON does. The bridge saves them to `<temp dir>/auto-guard/<session_id>.json`, then runs your normal statusline with the same JSON and passes its output through.
   - It also keeps `account.usage.json`, the latest 5-hour and 7-day values for the whole account, with their reset times.
   - A new session uses that file until its own data arrives. Expired values are ignored.
2. **PreToolUse** (`auto_guard.py pretooluse`). Above a threshold, and unless the session is already in manual or plan mode, it returns `permissionDecision: "ask"`. For a **read-only carrier** call it also leaves a marker. Carriers are:
   - the tools Read, Glob, Grep, LS, NotebookRead, ToolSearch, LSP, TodoWrite
   - a single plain Bash read: `cat head tail ls wc grep rg find pwd`
   - a single plain PowerShell read: `Get-Content gc type cat Get-ChildItem gci dir ls Select-String sls Get-Location pwd Test-Path Get-Item Measure-Object`

   A command doesn't count if it contains pipes, `;`, `&`, redirects, `$`, backticks, backslashes (Bash), `@` (PowerShell), exec/write flags, `-Command`, `Invoke-`, `Start-`, or a UNC path.
3. **PermissionRequest** (`auto_guard.py permissionrequest`). For that exact carrier call only, it returns `allow` + `updatedPermissions: [{type: "setMode", mode: "default", destination: "session"}]`, which switches the session to manual mode.
4. **SessionEnd** deletes the session's state files.

## Setup

The hooks do nothing until the bridge is in your statusline, because a plugin cannot ship a statusline. Set `statusLine.command` in your settings:

| OS | `statusLine.command` |
|---|---|
| macOS / Linux | `python -I -X utf8 '<plugin>/scripts/auto_guard.py' bridge -- '<your statusline executable>' '<its args>'` |
| Windows | `python -I -X utf8 C:/<plugin>/scripts/auto_guard.py bridge` (forward slashes; append `-- node C:/…/statusline.mjs` to chain another statusline) |

For example, in `settings.json`:

```json
"statusLine": {
  "type": "command",
  "command": "python -I -X utf8 '<plugin dir>/scripts/auto_guard.py' bridge -- '<your statusline command>' '<args>'"
}
```

With a single string after `--`, the bridge runs it through a shell: bash or `sh`, or on Windows Git Bash or PowerShell. With several words it executes them directly. With none it prints `ctx 42% · 5h 10% · 7d 31%`.

To try it without installing, or from a local clone:

```bash
claude --plugin-dir ./plugins/auto-guard          # one session
claude plugin marketplace add ./                    # from the repo root (local marketplace)
claude plugin install auto-guard@auto-guard
```

## Configuration

| Setting | Default | Effect |
|---|---|---|
| `userConfig` `context_threshold` (asked when enabling; `/config`) | `74` | Context threshold (strict `>`) |
| `userConfig` `usage_threshold` | `94` | 5-hour / 7-day threshold (strict `>`) |
| env `AUTO_GUARD_CONTEXT_MAX` / `AUTO_GUARD_USAGE_MAX` | unset | Override `userConfig` (handy for tests) |
| env `AUTO_GUARD_SETMODE` | `1` | `0` = never switch the mode; only force prompts |
| env `AUTO_GUARD_DISABLE` | `0` | `1` = plugin does nothing |
| env `AUTO_GUARD_STATE_DIR` | `<temp dir>/auto-guard` | Snapshot directory (the bridge and the hooks must agree) |
| env `AUTO_GUARD_LOG` | unset | One trace line per hook call (event, mode, tool, decision or `error: <type>`) |

Hooks inherit Claude Code's environment, so export these variables before launching `claude`.

## Limitations

- The switch needs a read-only carrier call. A turn made only of writes or compound commands just gets approval prompts.
- That one carrier call is approved automatically, because `setMode` is only accepted together with `allow`.
- In `claude -p` and in `dontAsk` mode, the forced prompts become denials.
- Rate-limit data exists only for Pro/Max/Ultra subscriptions. Values can lag by one assistant message.
- Context % is per session and unknown until the first API response. A tool call in the first turn of a large *resumed* conversation is therefore not guarded by the context rule. The usage rule is guarded from the first turn, through the account-wide cache.
- `python` must exist under exactly that name (see [Requirements](#requirements)).

The design, state files, carrier rules and sources are in [`ARCHITECTURE.md`](../../ARCHITECTURE.md). The version history is in [`CHANGELOG.md`](../../CHANGELOG.md).

## Tests

From the repository root:

```bash
python -B -m unittest discover -s plugins/auto-guard/tests -v
claude plugin validate plugins/auto-guard
```
