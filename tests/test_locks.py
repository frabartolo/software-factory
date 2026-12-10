"""Tests für die prozessübergreifenden Ticket-/Karten-Sperren (locks)."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import runner  # noqa: E402
from agent_pipeline import run_pipeline  # noqa: E402
from locks import LockBusy, lock_file, ticket_lock  # noqa: E402


class TicketLockTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_acquire_creates_lock_file_with_metadata(self) -> None:
        with ticket_lock("ticket-FACT-001", directory=self.dir):
            path = lock_file("ticket-FACT-001", self.dir)
            self.assertTrue(path.exists())
            text = path.read_text(encoding="utf-8")
            self.assertIn(str(os.getpid()), text)
            self.assertIn("ticket-FACT-001", text)

    def test_second_acquire_in_same_process_is_busy(self) -> None:
        with ticket_lock("ticket-X", directory=self.dir):
            with self.assertRaises(LockBusy):
                with ticket_lock("ticket-X", directory=self.dir):
                    pass

    def test_lock_is_released_after_exit(self) -> None:
        with ticket_lock("ticket-X", directory=self.dir):
            pass
        with ticket_lock("ticket-X", directory=self.dir):
            pass

    def test_lock_is_released_on_exception(self) -> None:
        with self.assertRaises(RuntimeError):
            with ticket_lock("ticket-X", directory=self.dir):
                raise RuntimeError("boom")
        with ticket_lock("ticket-X", directory=self.dir):
            pass

    def test_different_keys_do_not_block_each_other(self) -> None:
        with ticket_lock("ticket-A", directory=self.dir):
            with ticket_lock("ticket-B", directory=self.dir):
                pass

    def test_key_is_sanitized_into_the_lock_dir(self) -> None:
        path = lock_file("../../etc/passwd", self.dir)
        self.assertEqual(path.parent, self.dir)
        self.assertNotIn("/", path.name)

    def test_second_process_gets_exit_code_3(self) -> None:
        with ticket_lock("ticket-X", directory=self.dir):
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS / "locks.py"),
                    "acquire",
                    "ticket-X",
                    "--dir",
                    str(self.dir),
                ],
                capture_output=True,
                text=True,
            )
        self.assertEqual(proc.returncode, 3, proc.stderr)
        self.assertIn("Sperre belegt", proc.stderr)

    def test_second_process_can_acquire_after_release(self) -> None:
        with ticket_lock("ticket-X", directory=self.dir):
            pass
        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPTS / "locks.py"),
                "acquire",
                "ticket-X",
                "--dir",
                str(self.dir),
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)


class PipelineLockTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_run_pipeline_skips_a_locked_card(self) -> None:
        def never(*_args, **_kwargs):
            raise AssertionError("darf bei belegter Sperre nicht aufgerufen werden")

        with ticket_lock("deck-card-5", directory=self.dir):
            actions = run_pipeline(
                deck=None,
                live=[],
                assess=never,
                implement=never,
                critique=never,
                card_id=5,
                lock_dir=self.dir,
            )
        self.assertEqual(actions, [])

    def test_run_pipeline_does_not_lock_in_dry_run(self) -> None:
        # dry-run darf nie blockieren, auch wenn die Karte „gesperrt" wäre.
        class Deck:
            def cards(self, _title):
                return []

        with ticket_lock("deck-card-5", directory=self.dir):
            actions = run_pipeline(
                deck=Deck(),
                live=[],
                assess=lambda *a, **k: {},
                implement=lambda *a, **k: {},
                critique=lambda *a, **k: {},
                card_id=5,
                dry_run=True,
                lock_dir=self.dir,
            )
        self.assertEqual(actions, [])


class RunnerLockTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_process_ticket_skips_a_locked_ticket(self) -> None:
        args = argparse.Namespace(dry_run=False, deck_writeback=False)
        with mock.patch.dict(os.environ, {"FACTORY_ROOT": str(self.dir)}):
            with ticket_lock("ticket-FACT-X", directory=self.dir / "state" / "locks"):
                result = runner.process_ticket(self.dir / "FACT-X.md", args)
        self.assertTrue(result.get("skipped"))
        self.assertTrue(result.get("ok"))


if __name__ == "__main__":
    unittest.main()
