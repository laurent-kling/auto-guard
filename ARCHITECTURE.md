# Architecture

`auto-guard` switches a Claude Code session to **manual mode** (`⏸ manual mode on`, permission mode `default`) when the **context window is more than 74 % full** or the **5-hour or 7-day plan usage is above 94 %**. This document explains how that works and why it is built this way. Installation and configuration are in [`README.md`](README.md) and [`plugins/auto-guard/README.md`](plugins/auto-guard/README.md). The version history is in [`CHANGELOG.md`](CHANGELOG.md).

## 1. The two constraints that shape the design

| Constraint | Consequence |
|---|---|
| **No hook event receives the context % or the rate limit %.** Only the status line command gets them, in its JSON (`context_window.used_percentage`, `rate_limits.five_hour` / `seven_day` with `used_percentage` and `resets_at`). A plugin cannot ship a status line\. | A **status line bridge** is placed in front of the user's status line. It saves the percentages to a state file that the hooks read |
| **A hook can change the permission mode in only one documented way:** a `PermissionRequest` answer `decision: {behavior: "allow", updatedPermissions: [{type: "setMode", mode: "default", destination: "session"}]}`. `PermissionRequest` fires only when a permission dialog appears\. | **Two hooks.** `PreToolUse` forces a dialog (`permissionDecision: "ask"`) when a threshold is exceeded, and `PermissionRequest` answers it with `allow` + `setMode` |

Because `setMode` requires `allow`, one tool call is always auto-approved together with the switch. To keep that harmless, the switch is carried only by a **read-only call** (the *carrier*), matched exactly.

## 2. Components

```mermaid
flowchart LR
    CC["Claude Code"] -->|"statusline JSON on stdin"| BR["auto_guard.py bridge"]
    BR -->|"session snapshot"| SNAP[("state dir: SESSION_ID.json")]
    BR -->|"5-hour and 7-day usage"| CACHE[("state dir: account.usage.json")]
    BR -->|"same JSON bytes"| HUD["your statusline (optional)"]
    HUD -->|"status line text"| CC
    CC -->|"PreToolUse"| PRE["auto_guard.py pretooluse"]
    PRE -->|"reads"| SNAP
    PRE -->|"reads"| CACHE
    PRE -->|"carrier call: writes"| MARK[("state dir: SESSION_ID.carrier.json")]
    CC -->|"PermissionRequest"| PERM["auto_guard.py permissionrequest"]
    PERM -->|"exact match against"| MARK
    PERM -->|"allow plus setMode default"| CC
    CC -->|"SessionEnd"| END["auto_guard.py sessionend"]
    END -->|"deletes"| SNAP
    END -->|"deletes"| MARK
```

Everything is one file, [`plugins/auto-guard/scripts/auto_guard.py`](plugins/auto-guard/scripts/auto_guard.py): Python 3.9+, standard library only, with one subcommand per entry point.

| Subcommand | Started by | Job |
|---|---|---|
| `bridge [--] [downstream …]` | the user's `statusLine.command` | Save the snapshot and the usage cache, then run the real status line with the same stdin bytes |
| `pretooluse` | `hooks/hooks.json`, every tool (`*`) | Force `ask` above a threshold; leave a marker for a carrier call |
| `permissionrequest` | `hooks/hooks.json`, every tool (`*`) | `allow` + `setMode default` for the exact marked call only |
| `sessionend` | `hooks/hooks.json` | Remove this session's snapshot and marker |

## 3. Repository layout

```
.claude-plugin/marketplace.json            marketplace "auto-guard" (one plugin, source ./plugins/auto-guard)
plugins/auto-guard/
  .claude-plugin/plugin.json               name, version, license, userConfig thresholds
  .claude-plugin/icon.png                  plugin icon
  hooks/hooks.json                         PreToolUse, PermissionRequest, SessionEnd (exec form)
  scripts/auto_guard.py                    the whole implementation
  tests/test_auto_guard.py                 unittest suite (52 tests) + fixtures/
  images/                                  icon sources (SVG, 64 px and 1024 px PNG)
  README.md, LICENSE
ARCHITECTURE.md, CHANGELOG.md, README.md, LICENSE
```

## 4. How the switch happens

```mermaid
sequenceDiagram
    autonumber
    participant CC as Claude Code
    participant BR as bridge
    participant ST as state dir
    participant PRE as pretooluse
    participant PR as permissionrequest
    CC->>BR: statusline JSON after an API response
    BR->>ST: write SESSION_ID.json and account.usage.json
    BR->>CC: downstream statusline output, unchanged
    CC->>PRE: PreToolUse for Read
    PRE->>ST: read the snapshot and the cache
    PRE->>ST: over a threshold and Read is a carrier, write the marker
    PRE->>CC: permissionDecision ask, with the reason
    CC->>PR: PermissionRequest for the same Read
    PR->>ST: marker matches tool_name and tool_input exactly
    PR->>ST: delete the marker
    PR->>CC: allow plus setMode default
    Note over CC: status bar shows manual mode on
```

From then on the session is in manual mode, so every later hook call returns early (step 1 of the decision below) and Claude Code itself asks before each action.

If the first call above the threshold is **not** a carrier (for example an `Edit`), `pretooluse` still answers `ask` with *"Manual approval required (manual mode pending)"*. Nothing is auto-approved, and the switch happens at the next plain read.

## 5. Hook decision

```mermaid
flowchart TD
    A["Hook input on stdin"] --> B{"AUTO_GUARD_DISABLE is 1?"}
    B -->|"yes"| Z["Print nothing, exit 0"]
    B -->|"no"| C{"session_id valid?"}
    C -->|"no"| Z
    C -->|"yes"| D{"event is sessionend?"}
    D -->|"yes"| D1["Delete snapshot and marker"] --> Z
    D -->|"no"| E{"mode already default, manual or plan?"}
    E -->|"yes"| E1["Delete marker"] --> Z
    E -->|"no"| F{"interaction tool?"}
    F -->|"yes"| Z
    F -->|"no"| G{"any threshold exceeded?"}
    G -->|"no"| Z
    G -->|"yes"| H{"event"}
    H -->|"pretooluse"| I{"carrier call?"}
    I -->|"yes"| I1["Write marker, answer ask: approving switches to manual mode"]
    I -->|"no"| I2["Answer ask: manual approval required"]
    H -->|"permissionrequest"| J{"marker equals this call?"}
    J -->|"no"| Z
    J -->|"yes"| J1["Delete marker, answer allow plus setMode default"]
```

- **Interaction tools** (`AskUserQuestion`, `EnterPlanMode`, `ExitPlanMode`) are never forced to ask and never carry the switch.
- **`AUTO_GUARD_SETMODE=0`** turns off the marker and the `setMode` answer. The plugin then only forces prompts. It is a fallback in case a future Claude Code release stops honouring `setMode`.

## 6. State

The state directory is `AUTO_GUARD_STATE_DIR`, or else `<tempfile.gettempdir()>/auto-guard` (for example `$TMPDIR/auto-guard` on macOS, `%TEMP%\auto-guard` on Windows).

| File | Written by | Content | Removed |
|---|---|---|---|
| `<session_id>.json` | bridge | `context_pct`, `five_hour_pct`, `five_hour_resets_at`, `seven_day_pct`, `seven_day_resets_at`, `written_at` | at `SessionEnd` |
| `<session_id>.carrier.json` | `pretooluse` | `{tool_name, tool_input}` of the carrier call | when matched, at `SessionEnd`, or once the mode is manual |
| `account.usage.json` | bridge | per window: `{pct, resets_at, observed_at}` | never (each entry expires through `resets_at`) |

- **Session ids** must match `[A-Za-z0-9_-]+`, so a crafted id can't escape the state directory, and `account.usage.json` (with its dot) can never clash with a session file.
- **Writes are atomic:** a temporary file in the same directory, then `os.replace`. On Windows `os.replace` fails with `PermissionError` while another process has the file open, so it is retried 3 times, 10 ms apart, and then the write is skipped.
- **Snapshot merge:** the context % is overwritten on every update. A rate-limit window missing from an update keeps its previous value.

## 7. Thresholds and the comparison

```mermaid
flowchart LR
    ENV["AUTO_GUARD_CONTEXT_MAX / AUTO_GUARD_USAGE_MAX"] -->|"else"| UC["userConfig: CLAUDE_PLUGIN_OPTION_CONTEXT_THRESHOLD / _USAGE_THRESHOLD"]
    UC -->|"else"| DEF["defaults 74 and 94"]
```

- The first non-empty value wins. A value that is not a finite number disables the guard (fail open).
- The comparison is a **strict `>`**: 74 % does not trigger, 74.1 % does.
- **Context** comes from this session's snapshot only.
- **Usage** is per account. Each window takes the **highest live value** from the session snapshot and the account-wide cache. A value is *live* while its `resets_at` is in the future. A cache entry is used only when it has a numeric `resets_at`, so it always expires.
- The cache exists because a new session has no snapshot until its first API response. Without it, tool calls in the first message would never be guarded on plan usage.

## 8. The carrier: what counts as read-only

The marker match is exact (`tool_name` and the whole `tool_input`), so only the very call that was checked can be auto-approved. The classifiers are **conservative allowlists**: a miss only means the user sees a normal prompt.

| Tool | Carrier when |
|---|---|
| `Read`, `Glob`, `Grep`, `LS`, `NotebookRead`, `ToolSearch`, `LSP`, `TodoWrite` | always |
| `Bash` | the first word is `cat`, `head`, `tail`, `ls`, `wc`, `grep`, `rg`, `find` or `pwd`; and the command contains none of `` \| ; & < > ` $ ( ) { } \ `` or a newline; and none of `-exec`, `-ok`, `-delete`, `-fprint`, `-fls`, `--pre` |
| `PowerShell` (Windows) | the first word, case-insensitive, is `Get-Content`, `gc`, `type`, `cat`, `Get-ChildItem`, `gci`, `dir`, `ls`, `Select-String`, `sls`, `Get-Location`, `pwd`, `Test-Path`, `Get-Item` or `Measure-Object`; and the command contains none of `` \| ; & $ ( ) { } @ < > ` `` or a newline; and none of `-command`, `invoke-`, `start-`, `-encodedcommand`, `\\`, `//` (UNC paths would authenticate to a remote host) |

`shlex` is deliberately not used: it follows POSIX rules only. Every rule has a unit test.

## 9. Fail open

The plugin must never block Claude Code because of its own fault.

- `hook_main` catches every `Exception`, and the `__main__` block catches every `BaseException`. The exit code is always 0. An exit code of 1 would appear as a hook error.
- Hooks print nothing unless they decide something. Missing state, unreadable JSON, an invalid threshold or a failed write all mean "do nothing".
- The bridge ignores its own errors and still runs the downstream status line.
- If `python` is not on PATH, Claude Code shows a non-blocking "Executable not found" notice for each hook, and the plugin does nothing.
- `AUTO_GUARD_LOG=<file>` appends one line per hook call (time, event, mode, tool, decision), including `error: <ExceptionType>` when the script failed open.

## 10. Cross-platform choices

| Topic | Choice | Why |
|---|---|---|
| Launcher | Exec form: `"command": "python", "args": ["-I", "-X", "utf8", "${CLAUDE_PLUGIN_ROOT}/scripts/auto_guard.py", "<event>"]` | No shell is involved on any OS. On Windows, `command` must be a real `.exe`, and `python.exe` is one |
| `-I` | Isolated mode | Ignores `PYTHON*` variables and the user site, so the environment can't change the behaviour |
| `-X utf8` + binary stdio | UTF-8 everywhere | Windows pipes are not UTF-8 by default. JSON is read and written as UTF-8 bytes |
| Standard library only, Python 3.9+ | No dependencies, no `uv` | Nothing to install beyond Python. No `match` and no runtime `X \| Y` types. A test checks the syntax with `ast.parse(feature_version=(3, 9))` |
| Lazy imports | `shutil` and `subprocess` only inside the bridge | The hooks run on every tool call. A hook call takes about 20 ms on the reference Mac |
| Downstream statusline | Several arguments are run directly. A single string runs in `bash` (or `/bin/sh`) on macOS and Linux. On Windows it runs in Git Bash (`CLAUDE_CODE_GIT_BASH_PATH` or `bash` on PATH, but never WSL's `System32\bash.exe`), or else `powershell -NoProfile -Command`. Never `cmd.exe` | The same command works with or without Git Bash |

## 11. Configuration

| Setting | Default | Effect |
|---|---|---|
| `userConfig.context_threshold` (`/config`) | 74 | Context % above which the session switches |
| `userConfig.usage_threshold` (`/config`) | 94 | 5-hour or 7-day usage % above which the session switches |
| `AUTO_GUARD_CONTEXT_MAX`, `AUTO_GUARD_USAGE_MAX` | unset | Override `userConfig` |
| `AUTO_GUARD_SETMODE` | `1` | `0`: only force prompts; never switch the mode |
| `AUTO_GUARD_DISABLE` | `0` | `1`: hooks do nothing (the bridge still renders) |
| `AUTO_GUARD_STATE_DIR` | `<temp>/auto-guard` | State directory |
| `AUTO_GUARD_LOG` | unset | Path of a trace file, one line per hook call |

## 12. Limitations

- **The bridge is required.** Without it in `statusLine.command`, no state exists and the hooks never act.
- **Context in the first turn:** a resumed large conversation is not guarded on context until the statusline has seen the first API response. Usage is covered by the account cache.
- **One call is auto-approved** with the switch. It is always a plain read.
- A turn without any plain read only produces prompts. The mode switches at the next read.
- **`claude -p` and `dontAsk` mode** turn the forced `ask` into a denial, and `PermissionRequest` does not fire there.
- **API-key accounts** get no `rate_limits` in the statusline JSON, so only the context rule applies.
- **Verified** on macOS and Windows. **Linux is not verified.**

## 13. Tests

```bash
python -B -m unittest discover -s plugins/auto-guard/tests -v   # 52 tests; -B keeps __pycache__ out of the plugin
claude plugin validate plugins/auto-guard
```

The suite covers:
- the decisions for every mode and tool class
- the Bash and PowerShell classifiers
- thresholds and `userConfig`
- snapshot merging and the usage cache
- the atomic-write retry
- UTF-8 input and output
- fail-open on bad input and on exceptions
- the Python 3.9 syntax check

The mode switch itself can only be checked interactively, because `PermissionRequest` does not fire under `-p`:

```bash
AUTO_GUARD_CONTEXT_MAX=1 AUTO_GUARD_LOG=/tmp/auto-guard.log claude --plugin-dir ./plugins/auto-guard --permission-mode auto
```

Ask for any file read. The status bar should show `⏸ manual mode on`, and the log should contain `permissionrequest … allow+setMode default`.

## Sources

| Source | Used for |
|---|---|
| https://code.claude.com/docs/en/hooks | Hook events and input, `PreToolUse` `permissionDecision`, `PermissionRequest` `updatedPermissions` / `setMode`, exec form, exit codes, the non-blocking failed start |
| https://code.claude.com/docs/en/statusline | Statusline JSON (`context_window`, `rate_limits`, `resets_at`), the shell that runs it, Windows paths |
| https://code.claude.com/docs/en/plugins-reference | Plugin layout, `hooks/hooks.json`, `${CLAUDE_PLUGIN_ROOT}`, `userConfig` and `CLAUDE_PLUGIN_OPTION_<KEY>` |
| https://code.claude.com/docs/en/permission-modes | `default` = manual mode, status-bar labels, `dontAsk` |
| https://code.claude.com/docs/en/tools-reference | The `PowerShell` tool |
| https://code.claude.com/docs/en/plugins/create-marketplace | `marketplace.json` |
