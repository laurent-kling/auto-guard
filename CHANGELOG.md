# Change Log

All notable changes to the `auto-guard` plugin. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html). How the plugin works is described in [`ARCHITECTURE.md`](ARCHITECTURE.md).

## [0.3.0] - 2026-12-01

The behavior is unchanged. Only names changed.

### Changed
- **Renamed from `stop-process` to `auto-guard`.** The repository, the marketplace and the plugin now share one name, so the install commands are `/plugin marketplace add laurent-kling/auto-guard` and `/plugin install auto-guard`, or in one step `claude plugin install auto-guard --marketplace laurent-kling/auto-guard`.
- The repository was renamed from `claude-manual-mode-guard` to `auto-guard`, then recreated with a clean history and made **public**. GitHub sign-in is no longer needed to install.
- Internal names now match:

  | Before | Now |
  |---|---|
  | `plugins/stop-process/` | `plugins/auto-guard/` |
  | `scripts/stop_process.py` | `scripts/auto_guard.py` |
  | `tests/test_stop_process.py` | `tests/test_auto_guard.py` |
  | `STOP_PROCESS_*` env vars | `AUTO_GUARD_*` |
  | state dir `<temp>/claude-stop-process` | `<temp>/auto-guard` |
  | message prefix `stop-process:` | `auto-guard:` |
  | marketplace `stop-process-local` | `auto-guard` |

- The `userConfig` keys (`context_threshold`, `usage_threshold`) are unchanged.

### Added
- `ARCHITECTURE.md` and `CHANGELOG.md`.
- `SECURITY.md`: supported versions, what counts as a security issue, and private reporting through GitHub (best effort).
- README section **"What this plugin does to your session"**:
  - it discloses the permission-mode change and the one auto-approved read-only call
  - it states that there is no network access and that only state files under `<temp dir>/auto-guard/` are written
  - it says the plugin works in Claude Code only
- `plugin.json`: `displayName` "Auto Guard", `homepage` and `repository` (https://github.com/laurent-kling/auto-guard). The `description` now names the permission-mode change.

### Removed
- The design and result documents (`docs/`) are no longer part of the repository. `ARCHITECTURE.md` replaces them.

### Upgrade notes
- `STOP_PROCESS_*` variables no longer have any effect. Use `AUTO_GUARD_*`.
- Update the bridge path in `statusLine.command` to `…/plugins/auto-guard/scripts/auto_guard.py`.
- The old state folder `<temp>/claude-stop-process` is no longer used and can be deleted.

## [0.2.1] - 2026-12-01

### Added
- **Account-wide usage cache** `account.usage.json`. The bridge records the latest 5-hour and 7-day usage, each with its `resets_at`. Each window takes the highest live value from the session and the cache, so plan usage is enforced from the **first message** of a new session. Before this, there was no data until that session's first API response. Context stays per session. Verified interactively on Windows.
- MIT `LICENSE`, also declared in `plugin.json`.
- Plugin icon (`.claude-plugin/icon.png`, "pause gauge") and its sources in `images/`.
- First publication in a private GitHub repository.

## [0.2.0] - 2026-11-30

### Changed
- **Rewritten in Python** (3.9+, standard library only) as one script with four subcommands: `bridge`, `pretooluse`, `permissionrequest`, `sessionend`. It replaces the bash + `jq` scripts and runs on macOS, Linux and Windows. Its decisions are identical to 0.1.0 on 23 parity scenarios.
- Hooks use the exec form, `python -I -X utf8 …`, so no shell is involved. On Windows, `command` must be a real `.exe`.

### Added
- **PowerShell read classifiers** for the Windows `PowerShell` tool, with plain `Get-Content`, `Get-ChildItem`, `Select-String` and similar cmdlets and aliases. UNC paths are rejected.
- **`userConfig` thresholds** (`context_threshold`, `usage_threshold`), editable in `/config`. Environment variables still override them.
- Windows robustness:
  - UTF-8 binary stdio
  - an `os.replace` retry when another process holds the file
  - Git Bash, then PowerShell, for a one-string downstream status line, and never WSL's `bash.exe` or `cmd.exe`
- Unit tests with `unittest`, including a Python 3.9 syntax check.
- A trace of each hook call that failed open records the exception type.

### Verified
- macOS: tests on Python 3.13 and 3.9, and a headless run.
- Windows (Python 3.11): tests, `claude plugin validate`, and the interactive switch through the PowerShell tool.

## [0.1.0] - 2026-11-30

### Added
- First version, in bash + `jq`, for macOS and Linux.
- **Status line bridge**, which saves the context % and the 5-hour and 7-day usage % for the hooks, then runs the user's status line unchanged.
- **Two-hook switch:** `PreToolUse` forces `ask` above 74 % context or 94 % usage. `PermissionRequest` then answers `allow` + `setMode default` for one exactly matched read-only call: the Read, Glob or Grep tools, or a plain `cat`, `head`, `ls` or `grep` command.
- Strict `>` comparisons. Usage windows past `resets_at` are ignored. Everything fails open.
- Environment overrides for the thresholds, disabling the plugin, turning off the switch, the state directory and a trace log.
- Verified interactively on macOS: the status bar switched to `⏸ manual mode on` through Read and through Bash `cat`.

[0.3.0]: https://github.com/laurent-kling/auto-guard/releases/tag/auto-guard--v0.3.0
