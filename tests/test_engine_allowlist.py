"""Tests für die Shell-Allowlist des Implementierer-Werkzeugs (engine)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import engine  # noqa: E402


class CommandAllowedTest(unittest.TestCase):
    def assertAllowed(self, command: str) -> None:
        ok, why = engine.command_allowed(command)
        self.assertTrue(ok, f"erwartet erlaubt, war blockiert ({why}): {command}")

    def assertBlocked(self, command: str) -> None:
        ok, _why = engine.command_allowed(command)
        self.assertFalse(ok, f"erwartet blockiert, war erlaubt: {command}")

    # --- erlaubt ---------------------------------------------------------
    def test_simple_python(self) -> None:
        self.assertAllowed("python3 hello.py")

    def test_pytest(self) -> None:
        self.assertAllowed("pytest -q")

    def test_node_and_npm(self) -> None:
        self.assertAllowed("node --check src/worker.js")
        self.assertAllowed("npm run build")
        self.assertAllowed("npx playwright test")

    def test_shell_builtins(self) -> None:
        self.assertAllowed("ls -la")
        self.assertAllowed("cat README.md")
        self.assertAllowed("true")

    def test_chained_allowed_commands(self) -> None:
        self.assertAllowed("mkdir -p out && python3 build.py")
        self.assertAllowed("python3 a.py; python3 b.py")
        self.assertAllowed("cat log.txt | grep error")

    def test_redirections_are_ignored(self) -> None:
        self.assertAllowed("python3 app.py > out.txt 2>&1")

    def test_redirect_outside_workspace_is_blocked(self) -> None:
        self.assertBlocked("python3 app.py > /etc/passwd")
        self.assertBlocked("python3 app.py > ../../outside.txt")

    def test_redirect_to_dev_null_is_allowed(self) -> None:
        self.assertAllowed("python3 app.py > /dev/null 2>&1")

    def test_git_read_only(self) -> None:
        self.assertAllowed("git status")
        self.assertAllowed("git diff --stat")
        self.assertAllowed("git log --oneline -5")

    def test_git_mutating_helpers_are_blocked(self) -> None:
        # Ohne Flags können diese schreiben (Branch/Tag/Remote/Config).
        self.assertBlocked("git branch neu")
        self.assertBlocked("git tag v1")
        self.assertBlocked("git remote add origin url")
        self.assertBlocked("git config --global user.name x")

    # --- blockiert -------------------------------------------------------
    def test_unknown_command(self) -> None:
        self.assertBlocked("curl https://example.com")
        self.assertBlocked("wget https://example.com")

    def test_git_write_commands(self) -> None:
        self.assertBlocked("git push origin main")
        self.assertBlocked("git merge feature")
        self.assertBlocked("git commit -m x")
        self.assertBlocked("git clean -fdx")

    def test_git_without_subcommand(self) -> None:
        self.assertBlocked("git")

    def test_command_substitution(self) -> None:
        self.assertBlocked("echo $(rm -rf /)")
        self.assertBlocked("echo `whoami`")

    def test_path_as_executable(self) -> None:
        self.assertBlocked("/usr/bin/python3 hello.py")
        self.assertBlocked("./run.sh")

    def test_find_exec_is_blocked(self) -> None:
        self.assertBlocked("find . -name x -exec rm {} \\;")

    def test_newline_does_not_smuggle_a_command(self) -> None:
        # Ohne Newline-Split würde hier nur "echo" geprüft.
        self.assertBlocked("echo hi\ncurl https://example.com")

    def test_chained_blocked_command(self) -> None:
        self.assertBlocked("echo hi && curl https://example.com")
        self.assertBlocked("ls; sudo reboot")

    def test_empty_command(self) -> None:
        self.assertBlocked("")
        self.assertBlocked("   ")

    # --- Config-Override -------------------------------------------------
    def test_config_override_replaces_defaults(self) -> None:
        with mock.patch.object(engine, "allowed_commands", return_value=frozenset({"ls"})):
            self.assertAllowed("ls")
            self.assertBlocked("python3 hello.py")

    # --- Integration in execute_tool ------------------------------------
    def test_execute_tool_blocks_and_reports_reason(self) -> None:
        out, err = engine.execute_tool("run", {"cmd": "git push"}, ".", set())
        self.assertEqual(err, "run-blocked")
        self.assertIn("blockiert", out)

    def test_execute_tool_runs_allowed_command(self) -> None:
        out, err = engine.execute_tool("run", {"cmd": "echo hallo"}, ".", set())
        self.assertEqual(err, "exit 0")
        self.assertEqual(out, "hallo")


if __name__ == "__main__":
    unittest.main()
