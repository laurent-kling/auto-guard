"""Tests for auto_guard.py (standard library unittest, any OS).

    python -m unittest discover -s plugins/auto-guard/tests -v

The first part ports, case for case, the 67 checks of the bash suite of
v0.1.0 (tests/run-tests.sh). End-to-end cases run the script in a
subprocess with the current interpreter (sys.executable), exactly as Claude
Code does: python -I -X utf8 auto_guard.py <subcommand>.
"""
from __future__ import annotations

import ast
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from typing import Any, Callable, Dict, List, Optional
from unittest import mock

sys.dont_write_bytecode = True  # keep __pycache__ out of the plugin directory

HERE =os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.normpath(os.path.join(HERE, "..", "scripts", "auto_guard.py"))
FIXTURES = os.path.join(HERE, "fixtures")
FAR = 4102444800  # 2100-01-01

_spec = importlib.util.spec_from_file_location("auto_guard", SCRIPT)
sp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sp)  # type: ignore[union-attr]


def fixture(name: str) -> Dict[str, Any]:
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as handle:
        return json.load(handle)


def windows_without_bash() -> bool:
    return os.name == "nt" and sp.shell_argv("x")[0] == "powershell"


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.state = tempfile.mkdtemp(prefix="auto-guard-test-")
        self.env = {
            k: v for k, v in os.environ.items()
            if not k.startswith(("AUTO_GUARD_", "CLAUDE_PLUGIN_OPTION_"))
        }
        self.env["AUTO_GUARD_STATE_DIR"] = self.state
        self.snap = os.path.join(self.state, "test-session-1.json")
        self.marker = os.path.join(self.state, "test-session-1.carrier.json")

    def tearDown(self) -> None:
        shutil.rmtree(self.state, ignore_errors=True)

    # -- running the script -------------------------------------------------
    def run_script(self, args: List[str], stdin: Any, env: Optional[Dict[str, str]] = None) -> str:
        data = stdin if isinstance(stdin, bytes) else json.dumps(stdin).encode("utf-8")
        full_env = dict(self.env)
        full_env.update(env or {})
        result = subprocess.run(
            [sys.executable, "-I", "-X", "utf8", SCRIPT] + args,
            input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=full_env,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        return result.stdout.decode("utf-8")

    def statusline(self, mutate: Optional[Callable[[Dict[str, Any]], None]] = None,
                   downstream: Optional[List[str]] = None) -> str:
        data = fixture("statusline.json")
        if mutate:
            mutate(data)
        return self.run_script(["bridge", "--"] + (downstream or []), data)

    def set_usage(self, ctx: Any, five: Any, seven: Any, five_reset: int = FAR) -> None:
        def mutate(d: Dict[str, Any]) -> None:
            d["context_window"]["used_percentage"] = ctx
            d["rate_limits"]["five_hour"]["used_percentage"] = five
            d["rate_limits"]["seven_day"]["used_percentage"] = seven
            d["rate_limits"]["five_hour"]["resets_at"] = five_reset
        self.statusline(mutate)

    def hook_input(self, which: str, **changes: Any) -> Dict[str, Any]:
        data = fixture("pretooluse-{}.json".format(which))
        data.update(changes)
        return data

    def pre(self, which: str = "write", env: Optional[Dict[str, str]] = None, **changes: Any) -> str:
        return self.run_script(["pretooluse"], self.hook_input(which, **changes), env)

    def perm(self, which: str = "write", **changes: Any) -> str:
        data = self.hook_input(which, **changes)
        data["hook_event_name"] = "PermissionRequest"
        data.pop("tool_use_id", None)
        return self.run_script(["permissionrequest"], data)

    @staticmethod
    def decision(out: str) -> str:
        return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out else ""

    def snapshot(self) -> Dict[str, Any]:
        with open(self.snap, encoding="utf-8") as handle:
            return json.load(handle)


# ===========================================================================
# Port of the 67 bash checks (v0.1.0 tests/run-tests.sh)
# ===========================================================================
class TestBridge(Base):
    def test_default_line(self) -> None:
        self.assertEqual(self.statusline().rstrip("\n"), "ctx 50% \u00b7 5h 10% \u00b7 7d 30%")

    def test_writes_snapshot(self) -> None:
        self.statusline()
        snap = self.snapshot()
        self.assertEqual((snap["context_pct"], snap["five_hour_pct"], snap["seven_day_pct"]), (50, 10, 30))

    @unittest.skipIf(windows_without_bash(), "one-string downstream needs a POSIX shell here")
    def test_downstream_one_arg_form(self) -> None:
        cmd = '"{}" -c "import sys,json; print(json.load(sys.stdin)[\'model\'][\'display_name\'])"'.format(
            sys.executable.replace("\\", "/"))
        self.assertEqual(self.statusline(downstream=[cmd]).strip(), "Opus 5.5")

    def test_downstream_argv_form(self) -> None:
        argv = [sys.executable, "-c", "import sys,json; print(json.load(sys.stdin)['version'])"]
        self.assertEqual(self.statusline(downstream=argv).strip(), "2.1.332")

    def test_missing_rate_limits_keeps_previous(self) -> None:
        self.statusline()
        self.statusline(lambda d: d.pop("rate_limits"))
        snap = self.snapshot()
        self.assertEqual((snap["five_hour_pct"], snap["seven_day_pct"]), (10, 30))

    def test_invalid_json_passes_through(self) -> None:
        argv = [sys.executable, "-c", "import sys; sys.stdout.write(sys.stdin.read())"]
        self.assertEqual(self.run_script(["bridge", "--"] + argv, b"not json"), "not json")

    def test_unsafe_session_id_ignored(self) -> None:
        self.statusline(lambda d: d.update(session_id="../../etc/x"))
        self.assertEqual(os.listdir(self.state), [])


class TestThresholds(Base):
    def test_exactly_at_thresholds_is_noop(self) -> None:
        self.set_usage(74, 94, 94)
        self.assertEqual(self.pre(), "")

    def test_context_74_1_asks(self) -> None:
        self.set_usage(74.1, 10, 10)
        self.assertEqual(self.decision(self.pre()), "ask")

    def test_five_hour_94_5_asks(self) -> None:
        self.set_usage(50, 94.5, 10)
        self.assertEqual(self.decision(self.pre()), "ask")

    def test_seven_day_95_asks(self) -> None:
        self.set_usage(50, 10, 95)
        self.assertEqual(self.decision(self.pre()), "ask")

    def test_expired_window_ignored(self) -> None:
        self.set_usage(50, 99, 10, five_reset=1000)
        self.assertEqual(self.pre(), "")

    def test_null_percentages_noop(self) -> None:
        def mutate(d: Dict[str, Any]) -> None:
            d["context_window"]["used_percentage"] = None
            d.pop("rate_limits")
        self.statusline(mutate)
        self.assertEqual(self.pre(), "")

    def test_missing_snapshot_noop(self) -> None:
        self.assertEqual(self.pre(), "")

    def test_env_threshold_override(self) -> None:
        self.set_usage(80, 10, 10)
        self.assertEqual(self.pre(env={"AUTO_GUARD_CONTEXT_MAX": "90"}), "")

    def test_non_numeric_threshold_fails_open(self) -> None:
        self.set_usage(80, 10, 10)
        self.assertEqual(self.pre(env={"AUTO_GUARD_CONTEXT_MAX": "abc"}), "")

    def test_disable(self) -> None:
        self.set_usage(80, 10, 10)
        self.assertEqual(self.pre(env={"AUTO_GUARD_DISABLE": "1"}), "")


class TestModesAndTools(Base):
    def setUp(self) -> None:
        super().setUp()
        self.set_usage(80, 10, 10)

    def test_manual_like_modes_noop(self) -> None:
        for mode in ("default", "manual", "plan"):
            with self.subTest(mode=mode):
                self.assertEqual(self.pre(permission_mode=mode), "")

    def test_automatic_modes_ask(self) -> None:
        for mode in ("auto", "acceptEdits", "bypassPermissions"):
            with self.subTest(mode=mode):
                self.assertEqual(self.decision(self.pre(permission_mode=mode)), "ask")

    def test_ask_user_question_untouched(self) -> None:
        self.assertEqual(self.pre(tool_name="AskUserQuestion"), "")

    def test_non_read_only_leaves_no_marker(self) -> None:
        self.pre()
        self.assertFalse(os.path.exists(self.marker))


class TestCarrier(Base):
    def setUp(self) -> None:
        super().setUp()
        self.set_usage(80, 10, 10)

    def test_full_carrier_flow(self) -> None:
        self.assertEqual(self.decision(self.pre("read")), "ask")
        with open(self.marker, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["tool_name"], "Read")
        self.assertEqual(self.perm("write"), "", "another call")
        self.assertEqual(self.perm("read", tool_input={"file_path": "/etc/passwd"}), "", "different input")
        out = json.loads(self.perm("read"))
        self.assertEqual(out["hookSpecificOutput"]["decision"]["behavior"], "allow")
        self.assertEqual(out["hookSpecificOutput"]["decision"]["updatedPermissions"],
                         [{"type": "setMode", "mode": "default", "destination": "session"}])
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "PermissionRequest")
        self.assertFalse(os.path.exists(self.marker), "marker consumed")
        self.assertEqual(self.perm("read"), "", "second PermissionRequest")

    def test_setmode_off(self) -> None:
        env = {"AUTO_GUARD_SETMODE": "0"}
        self.assertEqual(self.pre("read", env=env), "")
        self.assertEqual(self.decision(self.pre("write", env=env)), "ask")


class TestBashCarriers(Base):
    ACCEPTED = [
        "cat stop-process-claude-plugin.md", "  head -n 5 README.md", "ls -la", "wc -l a b",
        "grep -rn foo src", "rg TODO", 'find . -name "*.md"', "pwd", "tail -20 log.txt",
    ]
    REJECTED = [
        "cat a | sh", "cat a; rm -rf b", "cat a && rm b", "cat a > b", "cat < a",
        "cat $(echo a)", "cat `echo a`", "cat $HOME/x", "find . -delete", "find . -exec rm {} +",
        "find . -fprint out", "rg --pre=sh x", "rm file", "FOO=1 cat a", "sed -n 1p a",
        "cat a &", "cat a\nrm b", "cat a\\", "echo hi", "",
    ]

    def setUp(self) -> None:
        super().setUp()
        self.set_usage(80, 10, 10)

    def classify(self, command: str) -> str:
        remove = getattr(sp, "remove")
        remove(self.marker)
        out = self.pre(tool_name="Bash", tool_input={"command": command, "description": "t"})
        if os.path.exists(self.marker):
            return "carrier"
        return "ask" if self.decision(out) == "ask" else "none"

    def test_accepted(self) -> None:
        for command in self.ACCEPTED:
            with self.subTest(command=command):
                self.assertEqual(self.classify(command), "carrier")

    def test_rejected_still_ask(self) -> None:
        for command in self.REJECTED:
            with self.subTest(command=command):
                self.assertEqual(self.classify(command), "ask")

    def test_permission_request_for_bash_carrier(self) -> None:
        bash = {"tool_name": "Bash", "tool_input": {"command": "cat x.txt", "description": "t"}}
        self.pre("read", **bash)
        out = json.loads(self.perm("read", **bash))
        decision = out["hookSpecificOutput"]["decision"]
        self.assertEqual((decision["behavior"], decision["updatedPermissions"][0]["mode"]), ("allow", "default"))


class TestSessionEnd(Base):
    def test_removes_snapshot_and_marker(self) -> None:
        self.set_usage(80, 10, 10)
        self.pre("read")
        self.run_script(["sessionend"], self.hook_input("read", hook_event_name="SessionEnd"))
        self.assertFalse(os.path.exists(self.snap))
        self.assertFalse(os.path.exists(self.marker))


# ===========================================================================
# New in 0.2.0
# ===========================================================================
class TestPowerShellClassifier(unittest.TestCase):
    ACCEPTED = [
        "Get-Content README.md", "gc a.txt", "type a.txt", "Get-ChildItem C:\\Users\\me",
        "gci", "dir", "ls", "Select-String -Path a.txt -Pattern foo", "sls foo a.txt",
        "Get-Location", "pwd", "Test-Path C:\\x", "Get-Item a.txt", "  get-content a.txt",
        "GET-CONTENT a.txt -Raw", "cat a.txt",
    ]
    REJECTED = [
        "Get-Content a | Out-File b", "Get-Content a; Remove-Item b", "Get-Content a & b",
        "Remove-Item a", "Get-Content $env:USERPROFILE\\x", "Get-Content (Get-Item a)",
        "Get-Content `a", "& notepad", "Start-Process x", "Get-Content a -Command x",
        "Invoke-Expression x", "Get-Content \\\\server\\share\\x", "Get-Content //server/share/x",
        "Get-Content a > b", "Get-Content @(a)", "Get-Content {a}", "Get-Content a\nRemove-Item b",
        "powershell -EncodedCommand abc", "Set-Content a b", "", "   ",
    ]

    def test_accepted(self) -> None:
        for command in self.ACCEPTED:
            with self.subTest(command=command):
                self.assertTrue(sp.is_readonly_powershell(command))

    def test_rejected(self) -> None:
        for command in self.REJECTED:
            with self.subTest(command=command):
                self.assertFalse(sp.is_readonly_powershell(command))

    def test_bash_rules_do_not_apply_to_powershell_tool(self) -> None:
        self.assertTrue(sp.is_carrier("PowerShell", {"command": "Get-Content a.txt"}))
        self.assertFalse(sp.is_carrier("Bash", {"command": "Get-Content a.txt"}))
        self.assertFalse(sp.is_carrier("PowerShell", {"command": "rm a.txt"}))


class TestPowerShellEndToEnd(Base):
    def test_powershell_carrier_switches(self) -> None:
        self.set_usage(80, 10, 10)
        ps = {"tool_name": "PowerShell", "tool_input": {"command": "Get-Content README.md"}}
        self.assertEqual(self.decision(self.pre("read", **ps)), "ask")
        self.assertTrue(os.path.exists(self.marker))
        out = json.loads(self.perm("read", **ps))
        self.assertEqual(out["hookSpecificOutput"]["decision"]["behavior"], "allow")

    def test_powershell_write_only_asks(self) -> None:
        self.set_usage(80, 10, 10)
        ps = {"tool_name": "PowerShell", "tool_input": {"command": "Remove-Item a.txt"}}
        self.assertEqual(self.decision(self.pre("read", **ps)), "ask")
        self.assertFalse(os.path.exists(self.marker))


class TestEncoding(Base):
    def test_non_ascii_tool_input_and_arrow_output(self) -> None:
        self.set_usage(80, 10, 10)
        read = {"tool_input": {"file_path": "/tmp/donn\u00e9es/\u00e9t\u00e9-\u65e5\u672c.txt"}}
        self.assertEqual(self.decision(self.pre("read", **read)), "ask")
        out = json.loads(self.perm("read", **read))
        self.assertIn("\u2192 switched to manual mode", out["systemMessage"])

    def test_garbage_stdin_is_silent(self) -> None:
        for event in ("pretooluse", "permissionrequest", "sessionend"):
            with self.subTest(event=event):
                self.assertEqual(self.run_script([event], b"\xff\xfe not json"), "")


class TestUserConfig(Base):
    def test_plugin_option_threshold(self) -> None:
        self.set_usage(80, 10, 10)
        self.assertEqual(self.pre(env={"CLAUDE_PLUGIN_OPTION_CONTEXT_THRESHOLD": "90"}), "")
        self.assertEqual(self.decision(self.pre(env={"CLAUDE_PLUGIN_OPTION_CONTEXT_THRESHOLD": "70"})), "ask")

    def test_env_overrides_plugin_option(self) -> None:
        self.set_usage(80, 10, 10)
        env = {"CLAUDE_PLUGIN_OPTION_CONTEXT_THRESHOLD": "90", "AUTO_GUARD_CONTEXT_MAX": "70"}
        self.assertEqual(self.decision(self.pre(env=env)), "ask")

    def test_usage_option(self) -> None:
        self.set_usage(50, 85, 10)
        self.assertEqual(self.decision(self.pre(env={"CLAUDE_PLUGIN_OPTION_USAGE_THRESHOLD": "80"})), "ask")


class TestAccountUsageCache(Base):
    """0.2.1: plan usage is per account, so a new session is guarded from its first turn."""

    def other_session_pre(self, **changes: Any) -> str:
        return self.pre(session_id="new-session-2", **changes)

    def cache(self) -> Dict[str, Any]:
        with open(os.path.join(self.state, sp.USAGE_CACHE_NAME), encoding="utf-8") as handle:
            return json.load(handle)

    def test_bridge_writes_cache(self) -> None:
        self.set_usage(50, 96, 30)
        cache = self.cache()
        self.assertEqual((cache["five_hour"]["pct"], cache["seven_day"]["pct"]), (96, 30))
        self.assertEqual(cache["five_hour"]["resets_at"], FAR)

    def test_new_session_without_snapshot_uses_cache(self) -> None:
        self.set_usage(50, 96, 30)  # written by test-session-1
        out = self.other_session_pre()
        self.assertEqual(self.decision(out), "ask")
        self.assertIn("5-hour usage 96% > 94%", out)

    def test_context_is_not_shared(self) -> None:
        self.set_usage(99, 10, 10)
        self.assertEqual(self.other_session_pre(), "")

    def test_expired_cache_ignored(self) -> None:
        self.set_usage(50, 99, 10, five_reset=1000)
        self.assertEqual(self.other_session_pre(), "")

    def test_cache_without_resets_at_is_never_used(self) -> None:
        def mutate(d: Dict[str, Any]) -> None:
            d["rate_limits"]["five_hour"] = {"used_percentage": 99}
        self.statusline(mutate)
        self.assertNotIn("five_hour", self.cache())
        self.assertEqual(self.other_session_pre(), "")

    def test_highest_live_value_wins(self) -> None:
        # session 2 saw 80 % earlier; session 1 sees 96 % later in the same window
        self.statusline(lambda d: (d.update(session_id="new-session-2"),
                                   d["rate_limits"]["five_hour"].update(used_percentage=80)))
        self.assertEqual(self.other_session_pre(), "")
        self.set_usage(50, 96, 30)
        self.assertIn("5-hour usage 96%", self.other_session_pre())

    def test_corrupt_cache_fails_open(self) -> None:
        with open(os.path.join(self.state, sp.USAGE_CACHE_NAME), "w", encoding="utf-8") as handle:
            handle.write("{not json")
        self.assertEqual(self.other_session_pre(), "")

    def test_cache_survives_session_end(self) -> None:
        self.set_usage(50, 96, 30)
        self.run_script(["sessionend"], self.hook_input("read", hook_event_name="SessionEnd"))
        self.assertTrue(os.path.exists(os.path.join(self.state, sp.USAGE_CACHE_NAME)))
        self.assertEqual(self.decision(self.other_session_pre()), "ask")

    def test_cache_name_cannot_clash_with_a_session(self) -> None:
        self.assertFalse(sp.valid_sid(sp.USAGE_CACHE_NAME[: -len(".json")]))


class TestAtomicWrite(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.mkdtemp(prefix="auto-guard-aw-")
        self.path = os.path.join(self.dir, "s.json")

    def tearDown(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_retries_on_windows_style_permission_error(self) -> None:
        real = os.replace
        calls = {"n": 0}

        def flaky(src: str, dst: str) -> None:
            calls["n"] += 1
            if calls["n"] < 3:
                raise PermissionError("destination open in another process")
            real(src, dst)

        with mock.patch.object(sp.os, "replace", side_effect=flaky):
            self.assertTrue(sp.atomic_write_json(self.path, {"a": 1}, delay=0))
        self.assertEqual(calls["n"], 3)
        with open(self.path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), {"a": 1})

    def test_gives_up_and_cleans_temp_file(self) -> None:
        with mock.patch.object(sp.os, "replace", side_effect=PermissionError("locked")):
            self.assertFalse(sp.atomic_write_json(self.path, {"a": 1}, delay=0))
        self.assertEqual(os.listdir(self.dir), [])


class TestFailOpen(unittest.TestCase):
    def run_hook_in_process(self, env: Dict[str, str]) -> str:
        stdin = io.TextIOWrapper(io.BytesIO(json.dumps(fixture("pretooluse-write.json")).encode()))
        out = io.BytesIO()
        stdout = io.TextIOWrapper(out)
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "stdin", stdin), \
                mock.patch.object(sys, "stdout", stdout), \
                mock.patch.object(sp, "over_reasons", side_effect=RuntimeError("boom")):
            self.assertEqual(sp.hook_main("pretooluse"), 0)
        return out.getvalue().decode("utf-8")

    def test_exception_gives_no_output_and_is_logged(self) -> None:
        state = tempfile.mkdtemp(prefix="auto-guard-fo-")
        log = os.path.join(state, "trace.log")
        try:
            self.assertEqual(self.run_hook_in_process({"AUTO_GUARD_STATE_DIR": state, "AUTO_GUARD_LOG": log}), "")
            with open(log, encoding="utf-8") as handle:
                self.assertIn("error: RuntimeError", handle.read())
        finally:
            shutil.rmtree(state, ignore_errors=True)


class TestHelpers(unittest.TestCase):
    def test_fmt_like_jq(self) -> None:
        self.assertEqual([sp.fmt(74.0), sp.fmt(74.1), sp.fmt(80)], ["74", "74.1", "80"])

    def test_threshold_rejects_non_finite(self) -> None:
        self.assertIsNone(sp.parse_threshold("nan"))
        self.assertIsNone(sp.parse_threshold("inf"))
        self.assertEqual(sp.parse_threshold("", None, "74"), 74.0)

    def test_python_3_9_syntax(self) -> None:
        for path in (SCRIPT, os.path.abspath(__file__)):
            with self.subTest(path=os.path.basename(path)):
                with open(path, encoding="utf-8") as handle:
                    ast.parse(handle.read(), filename=path, feature_version=(3, 9))


if __name__ == "__main__":
    unittest.main()
