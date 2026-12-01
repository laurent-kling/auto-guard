"""auto-guard: switch Claude Code to manual mode above context / usage limits.

Standard library only. Python 3.9+. macOS, Linux and Windows.

Subcommands (one per entry point):
    bridge [--] [downstream ...]   statusline wrapper: save percentages, then
                                   run the real statusline with the same JSON
    pretooluse                     PreToolUse hook
    permissionrequest              PermissionRequest hook
    sessionend                     SessionEnd hook

Why a bridge: no hook event receives context % or rate-limit %; only the
statusline JSON does, and plugins cannot ship a statusline.

Why two hooks: the only hook output that changes the permission mode is a
PermissionRequest decision {"behavior": "allow", "updatedPermissions":
[{"type": "setMode", ...}]}, and PermissionRequest fires only when a dialog
would appear. So PreToolUse forces "ask"; for a read-only "carrier" call it
also leaves a marker, and PermissionRequest allows exactly that call while
switching the session to "default" (manual) mode.

Everything fails open: on any error the hooks print nothing and exit 0.
Behaviour matches the bash/jq version 0.1.0 (lib.sh, guard.sh,
bridge-statusline.sh), plus a PowerShell read classifier for Windows and
(0.2.1) an account-wide usage cache, so plan usage is also enforced in the
first turn of a new session.
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional, Tuple

# shutil and subprocess are imported inside the bridge functions only: the
# hooks run on every tool call and do not need them (startup time).

CONTEXT_DEFAULT = 74.0
USAGE_DEFAULT = 94.0

# Tools that never change anything: they may carry the mode switch.
CARRIER_TOOLS = frozenset(
    ["Read", "Glob", "Grep", "LS", "NotebookRead", "ToolSearch", "LSP", "TodoWrite"]
)
# Interaction tools: never forced to ask, never used as carriers.
INTERACTION_TOOLS = frozenset(["AskUserQuestion", "EnterPlanMode", "ExitPlanMode"])

# Bash (POSIX shell, also Git Bash on Windows): one plain read-only command.
READONLY_BASH = frozenset(["cat", "head", "tail", "ls", "wc", "grep", "rg", "find", "pwd"])
BASH_BAD_CHARS = frozenset("|;&<>`$(){}\\\n\r")
BASH_BAD_TEXT = ("-exec", "-ok", "-delete", "-fprint", "-fls", "--pre")

# PowerShell tool (Windows): one plain read-only cmdlet or alias.
READONLY_POWERSHELL = frozenset(
    w.lower()
    for w in [
        "Get-Content", "gc", "type", "cat",
        "Get-ChildItem", "gci", "dir", "ls",
        "Select-String", "sls",
        "Get-Location", "pwd",
        "Test-Path", "Get-Item", "Measure-Object",
    ]
)
POWERSHELL_BAD_CHARS = frozenset("|;&$(){}@<>`\n\r")
# UNC paths (\\server\share, //server/share) would make Windows authenticate to
# a remote host, so they never qualify even though the cmdlet only reads.
POWERSHELL_BAD_TEXT = ("-command", "invoke-", "start-", "-encodedcommand", "\\\\", "//")

SID_RE = re.compile(r"[A-Za-z0-9_-]+")

SETMODE_OUTPUT_PERMISSIONS = [{"type": "setMode", "mode": "default", "destination": "session"}]


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def is_number(value: Any) -> bool:
    """JSON number (not bool), finite."""
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def fmt(value: Any) -> str:
    """Format a number the way jq prints it: 80 -> '80', 74.1 -> '74.1'."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def parse_threshold(*raw_values: Optional[str]) -> Optional[float]:
    """First non-empty value wins; None (fail open) if it is not a finite number."""
    for raw in raw_values:
        if raw is None or raw.strip() == "":
            continue
        try:
            value = float(raw)
        except ValueError:
            return None
        return value if math.isfinite(value) else None
    return None


def thresholds() -> Tuple[Optional[float], Optional[float]]:
    """AUTO_GUARD_* env (explicit override) > plugin userConfig > default."""
    env = os.environ
    context = parse_threshold(
        env.get("AUTO_GUARD_CONTEXT_MAX"),
        env.get("CLAUDE_PLUGIN_OPTION_CONTEXT_THRESHOLD"),
        fmt(CONTEXT_DEFAULT),
    )
    usage = parse_threshold(
        env.get("AUTO_GUARD_USAGE_MAX"),
        env.get("CLAUDE_PLUGIN_OPTION_USAGE_THRESHOLD"),
        fmt(USAGE_DEFAULT),
    )
    return context, usage


def state_dir() -> str:
    configured = os.environ.get("AUTO_GUARD_STATE_DIR")
    if configured:
        return configured.rstrip("/\\") or configured
    return os.path.join(tempfile.gettempdir(), "auto-guard")


def valid_sid(sid: Any) -> bool:
    return isinstance(sid, str) and SID_RE.fullmatch(sid) is not None


def snapshot_path(sid: str) -> str:
    return os.path.join(state_dir(), sid + ".json")


def marker_path(sid: str) -> str:
    return os.path.join(state_dir(), sid + ".carrier.json")


# Account-wide plan usage (5-hour / 7-day windows are per account, not per
# session). The dot makes a clash with "<session_id>.json" impossible, because
# session ids cannot contain dots.
USAGE_CACHE_NAME = "account.usage.json"


def usage_cache_path() -> str:
    return os.path.join(state_dir(), USAGE_CACHE_NAME)


def parse_json(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return None


def as_dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def get_str(data: Dict[str, Any], key: str) -> str:
    value = data.get(key)
    return value if isinstance(value, str) else ""


def read_json_file(path: str) -> Any:
    try:
        with open(path, "rb") as handle:
            return parse_json(handle.read())
    except OSError:
        return None


def remove(*paths: str) -> None:
    for path in paths:
        try:
            os.remove(path)
        except OSError:
            pass


def atomic_write_json(path: str, data: Any, retries: int = 3, delay: float = 0.01) -> bool:
    """Write JSON to a temp file in the same directory, then os.replace it.

    On Windows, os.replace raises PermissionError while another process has the
    destination open (hooks run in parallel with the bridge): retry briefly,
    then give up and fail open.
    """
    directory = os.path.dirname(path) or "."
    try:
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-", suffix=".json")
    except OSError:
        return False
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, separators=(",", ":"))
        for attempt in range(retries):
            try:
                os.replace(tmp, path)
                return True
            except PermissionError:
                if attempt + 1 < retries:
                    time.sleep(delay)
        return False
    except OSError:
        return False
    finally:
        remove(tmp)  # no-op after a successful replace


def emit(obj: Dict[str, Any]) -> None:
    """Write JSON as UTF-8 bytes, independent of the console/pipe code page."""
    sys.stdout.buffer.write(json.dumps(obj, ensure_ascii=False).encode("utf-8"))
    sys.stdout.buffer.flush()


# --------------------------------------------------------------------------
# snapshot (written by the bridge, read by the hooks)
# --------------------------------------------------------------------------
def _window(new: Dict[str, Any], old: Dict[str, Any], name: str) -> Tuple[Any, Any]:
    """Rate-limit window: keep the previous value when this update lacks it."""
    window = as_dict(as_dict(new.get("rate_limits")).get(name))
    pct = window.get("used_percentage")
    if pct is None or pct is False:
        return old.get(name + "_pct"), old.get(name + "_resets_at")
    resets_at = window.get("resets_at")
    return pct, (None if resets_at is False else resets_at)


def update_usage_cache(data: Dict[str, Any], now: int) -> None:
    """Record the rate-limit windows present in this statusline update.

    A new session has no snapshot of its own until its first API response, so
    its first turn falls back to this account-wide cache (see over_reasons).
    Only windows with a numeric resets_at are cached, so a cached value always
    expires.
    """
    limits = as_dict(data.get("rate_limits"))
    updates: Dict[str, Any] = {}
    for name in ("five_hour", "seven_day"):
        window = as_dict(limits.get(name))
        pct, resets_at = window.get("used_percentage"), window.get("resets_at")
        if is_number(pct) and is_number(resets_at):
            updates[name] = {"pct": pct, "resets_at": resets_at, "observed_at": now}
    if not updates:
        return
    path = usage_cache_path()
    cache = as_dict(read_json_file(path))
    cache.update(updates)
    atomic_write_json(path, cache)


def write_snapshot(raw: bytes) -> None:
    data = parse_json(raw)
    if not isinstance(data, dict):
        return
    sid = data.get("session_id")
    if not valid_sid(sid):
        return
    try:
        os.makedirs(state_dir(), exist_ok=True)
    except OSError:
        return
    update_usage_cache(data, int(time.time()))
    path = snapshot_path(sid)
    old = as_dict(read_json_file(path))
    five_pct, five_reset = _window(data, old, "five_hour")
    seven_pct, seven_reset = _window(data, old, "seven_day")
    context = as_dict(data.get("context_window")).get("used_percentage")
    atomic_write_json(
        path,
        {
            "session_id": sid,
            "written_at": int(time.time()),
            "context_pct": None if context is False else context,
            "five_hour_pct": five_pct,
            "five_hour_resets_at": five_reset,
            "seven_day_pct": seven_pct,
            "seven_day_resets_at": seven_reset,
        },
    )


def over_reasons(sid: str) -> str:
    """'; '-joined list of exceeded thresholds, or '' (also on any problem).

    Context % comes from this session's snapshot only. Plan usage is per
    account, so each window takes the highest *live* value among this session's
    snapshot and the account-wide cache: usage never decreases within a window,
    and an expired window (resets_at in the past) is ignored.
    """
    snap = as_dict(read_json_file(snapshot_path(sid)))
    cache = as_dict(read_json_file(usage_cache_path()))
    if not snap and not cache:
        return ""
    cmax, umax = thresholds()
    if cmax is None or umax is None:
        return ""
    now = int(time.time())

    def live(pct: Any, resets_at: Any) -> bool:
        return is_number(pct) and (not is_number(resets_at) or resets_at > now)

    reasons: List[str] = []
    ctx = snap.get("context_pct")
    if is_number(ctx) and ctx > cmax:
        reasons.append("context {}% > {}%".format(fmt(ctx), fmt(cmax)))
    for key, label in (("five_hour", "5-hour"), ("seven_day", "7-day")):
        candidates = []
        pct = snap.get(key + "_pct")
        if live(pct, snap.get(key + "_resets_at")):
            candidates.append(pct)
        cached = as_dict(cache.get(key))
        # the cache must carry a real resets_at so that it always expires
        if is_number(cached.get("resets_at")) and live(cached.get("pct"), cached.get("resets_at")):
            candidates.append(cached["pct"])
        if candidates and max(candidates) > umax:
            reasons.append("{} usage {}% > {}%".format(label, fmt(max(candidates)), fmt(umax)))
    return "; ".join(reasons)


# --------------------------------------------------------------------------
# read-only classifiers (deliberately conservative: a miss only means a prompt)
# --------------------------------------------------------------------------
def is_readonly_bash(command: str) -> bool:
    if not command or any(c in BASH_BAD_CHARS for c in command):
        return False
    if any(text in command for text in BASH_BAD_TEXT):
        return False
    words = command.split(None, 1)
    return bool(words) and words[0] in READONLY_BASH


def is_readonly_powershell(command: str) -> bool:
    if not command or any(c in POWERSHELL_BAD_CHARS for c in command):
        return False
    lowered = command.lower()
    if any(text in lowered for text in POWERSHELL_BAD_TEXT):
        return False
    words = lowered.split(None, 1)
    return bool(words) and words[0] in READONLY_POWERSHELL


def is_carrier(tool: str, tool_input: Dict[str, Any]) -> bool:
    if tool in CARRIER_TOOLS:
        return True
    command = get_str(tool_input, "command")
    if tool == "Bash":
        return is_readonly_bash(command)
    if tool == "PowerShell":
        return is_readonly_powershell(command)
    return False


# --------------------------------------------------------------------------
# hooks
# --------------------------------------------------------------------------
class Outcome:
    """What the hook decided, for the optional AUTO_GUARD_LOG trace."""

    def __init__(self) -> None:
        self.text = "noop"


def run_hook(event: str, raw: bytes, outcome: Outcome) -> None:
    data = as_dict(parse_json(raw))
    sid = data.get("session_id")
    if not valid_sid(sid):
        return
    marker = marker_path(sid)

    if event == "sessionend":
        remove(snapshot_path(sid), marker)
        return

    if get_str(data, "permission_mode") in ("default", "manual", "plan"):
        remove(marker)
        return

    tool = get_str(data, "tool_name")
    if tool in INTERACTION_TOOLS:
        return

    reasons = over_reasons(sid)
    if not reasons:
        return

    setmode = os.environ.get("AUTO_GUARD_SETMODE", "1") == "1"
    tool_input = data.get("tool_input")

    if event == "pretooluse":
        if is_carrier(tool, as_dict(tool_input)):
            if not setmode:
                return
            if not atomic_write_json(marker, {"tool_name": data.get("tool_name"), "tool_input": tool_input}):
                return
            why = "auto-guard: {}. Approving this read-only call switches the session to manual mode.".format(reasons)
        else:
            why = "auto-guard: {}. Manual approval required (manual mode pending).".format(reasons)
        outcome.text = "ask: " + reasons
        emit({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "ask",
                "permissionDecisionReason": why,
            }
        })
        return

    if event == "permissionrequest":
        if not setmode:
            return
        expected = read_json_file(marker)
        if not isinstance(expected, dict):
            return
        if data.get("tool_name") != expected.get("tool_name") or tool_input != expected.get("tool_input"):
            return
        outcome.text = "allow+setMode default: " + reasons
        remove(marker)
        emit({
            "systemMessage": "auto-guard: {} \u2192 switched to manual mode.".format(reasons),
            "hookSpecificOutput": {
                "hookEventName": "PermissionRequest",
                "decision": {"behavior": "allow", "updatedPermissions": SETMODE_OUTPUT_PERMISSIONS},
            },
        })


def log_line(event: str, raw: bytes, outcome: str) -> None:
    path = os.environ.get("AUTO_GUARD_LOG")
    if not path:
        return
    data = as_dict(parse_json(raw))
    line = "{} {} mode={} tool={} {}\n".format(
        time.strftime("%H:%M:%S"), event,
        get_str(data, "permission_mode"), get_str(data, "tool_name"), outcome,
    )
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(line)
    except OSError:
        pass


def hook_main(event: str) -> int:
    if os.environ.get("AUTO_GUARD_DISABLE", "0") == "1":
        return 0
    raw = sys.stdin.buffer.read()
    outcome = Outcome()
    try:
        run_hook(event, raw, outcome)
    except Exception as exc:  # fail open, but leave a trace
        outcome.text = "error: " + type(exc).__name__
    finally:
        log_line(event, raw, outcome.text)
    return 0


# --------------------------------------------------------------------------
# statusline bridge
# --------------------------------------------------------------------------
def minimal_line(raw: bytes) -> str:
    data = parse_json(raw)
    if not isinstance(data, dict):
        return ""

    def pct(value: Any) -> str:
        return "{}%".format(math.floor(value)) if is_number(value) else "\u2013"

    limits = as_dict(data.get("rate_limits"))
    return "ctx {} \u00b7 5h {} \u00b7 7d {}\n".format(
        pct(as_dict(data.get("context_window")).get("used_percentage")),
        pct(as_dict(limits.get("five_hour")).get("used_percentage")),
        pct(as_dict(limits.get("seven_day")).get("used_percentage")),
    )


def shell_argv(command: str) -> List[str]:
    """argv that runs a one-string downstream command in a suitable shell."""
    import shutil

    if os.name != "nt":
        return [shutil.which("bash") or "/bin/sh", "-c", command]
    git_bash = os.environ.get("CLAUDE_CODE_GIT_BASH_PATH") or shutil.which("bash") or ""
    # C:\Windows\System32\bash.exe is WSL, not Git Bash.
    if git_bash and "system32" not in git_bash.lower():
        return [git_bash, "-c", command]
    return ["powershell", "-NoProfile", "-Command", command]


def bridge_main(args: List[str]) -> int:
    raw = sys.stdin.buffer.read()
    try:
        write_snapshot(raw)
    except Exception:
        pass  # never break the statusline
    if args and args[0] == "--":
        args = args[1:]
    if not args:
        sys.stdout.buffer.write(minimal_line(raw).encode("utf-8"))
        sys.stdout.buffer.flush()
        return 0
    import subprocess

    argv = shell_argv(args[0]) if len(args) == 1 else args
    sys.stdout.flush()
    try:
        # stdout/stderr are inherited: the downstream output passes through as-is
        return subprocess.run(argv, input=raw).returncode
    except OSError:
        return 127


# --------------------------------------------------------------------------
def main(argv: List[str]) -> int:
    if not argv:
        return 0
    command, rest = argv[0], argv[1:]
    if command == "bridge":
        return bridge_main(rest)
    if command in ("pretooluse", "permissionrequest", "sessionend"):
        return hook_main(command)
    return 0


if __name__ == "__main__":
    try:
        code = main(sys.argv[1:])
    except BaseException:  # fail open: never block Claude Code on our own error
        code = 0
    sys.exit(code)
