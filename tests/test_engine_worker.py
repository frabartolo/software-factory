"""Tests für das Worker-Backend 'opencode' (engine.do_work-Vermittlung)."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import engine  # noqa: E402


def config_with(worker: dict):
    """factory_config-Stub, der nur den worker-Abschnitt liefert."""
    return mock.patch.object(engine, "factory_config", return_value={"worker": worker})


class WorkerBackendTest(unittest.TestCase):
    def test_default_is_engine(self) -> None:
        with config_with({}):
            self.assertEqual(engine.worker_backend(), "engine")

    def test_reads_opencode_from_config(self) -> None:
        with config_with({"backend": "opencode"}):
            self.assertEqual(engine.worker_backend(), "opencode")

    def test_worker_worktree_defaults_to_true(self) -> None:
        with config_with({}):
            self.assertTrue(engine.worker_worktree())

    def test_worker_worktree_can_be_disabled(self) -> None:
        with config_with({"worktree": False}):
            self.assertFalse(engine.worker_worktree())
        with config_with({"worktree": "false"}):
            self.assertFalse(engine.worker_worktree())

    def test_do_work_dispatches_to_opencode(self) -> None:
        with config_with({"backend": "opencode"}), \
                mock.patch.object(engine, "do_work_opencode", return_value={"ok": True}) as oc, \
                mock.patch.object(engine, "do_work_engine") as eng:
            result = engine.do_work("T-1", {}, [("kiara", {})], {}, "/tmp/wd")
        self.assertEqual(result, {"ok": True})
        oc.assert_called_once()
        eng.assert_not_called()

    def test_do_work_dispatches_to_engine_by_default(self) -> None:
        with config_with({}), \
                mock.patch.object(engine, "do_work_opencode") as oc, \
                mock.patch.object(engine, "do_work_engine", return_value={"ok": True}) as eng:
            result = engine.do_work("T-1", {}, [("kiara", {})], {}, "/tmp/wd")
        self.assertEqual(result, {"ok": True})
        oc.assert_not_called()
        eng.assert_called_once()


class OpencodeModelMappingTest(unittest.TestCase):
    def test_config_mapping_wins(self) -> None:
        with config_with({"opencode": {"models": {"kiara": "custom/model-x"}}}):
            self.assertEqual(engine.opencode_model_for("kiara"), "custom/model-x")

    def test_builtin_fallback_without_config(self) -> None:
        with config_with({}):
            self.assertEqual(engine.opencode_model_for("kiara"), "kiara/bonsai2-27b")
            self.assertEqual(
                engine.opencode_model_for("flaps"), "strata/qwen3.8-flash-next-iq3_s"
            )

    def test_unknown_model_maps_to_empty(self) -> None:
        with config_with({}):
            self.assertEqual(engine.opencode_model_for("unbekannt"), "")


class WorkerSummaryAndFilesTest(unittest.TestCase):
    def _git_repo(self, wd: str) -> None:
        for args in (
            ["git", "-C", wd, "init", "-q"],
            ["git", "-C", wd, "config", "user.email", "f@factory"],
            ["git", "-C", wd, "config", "user.name", "factory"],
        ):
            subprocess.run(args, check=True, capture_output=True)

    def test_git_changes_ignore_ignored_and_state(self) -> None:
        with tempfile.TemporaryDirectory() as wd:
            self._git_repo(wd)
            Path(wd, ".gitignore").write_text("__pycache__/\nreports/\n", encoding="utf-8")
            Path(wd, "a.py").write_text("print(1)\n", encoding="utf-8")
            subprocess.run(["git", "-C", wd, "add", "-A"], check=True, capture_output=True)
            subprocess.run(["git", "-C", wd, "commit", "-qm", "basis"], check=True, capture_output=True)
            Path(wd, "__pycache__").mkdir()
            Path(wd, "__pycache__", "a.pyc").write_text("x", encoding="utf-8")
            Path(wd, "reports").mkdir()
            Path(wd, "reports", "r.json").write_text("{}", encoding="utf-8")
            Path(wd, "a.py").write_text("print(2)\n", encoding="utf-8")
            Path(wd, "docs.md").write_text("neu\n", encoding="utf-8")
            Path(wd, "factory_state.json").write_text("{}", encoding="utf-8")

            self.assertEqual(engine._git_changes(wd), ["a.py", "docs.md"])

    def test_non_git_dir_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as wd:
            self.assertIsNone(engine._git_changes(wd))

    def test_worker_summary_prefers_nachweis_block(self) -> None:
        out = "Denke nach...\nmehr Gelaber\nNACHWEIS:\n$ pytest\n172 passed\n"
        self.assertEqual(engine._worker_summary(out), "NACHWEIS:\n$ pytest\n172 passed")

    def test_worker_summary_falls_back_to_tail(self) -> None:
        out = "\n".join(f"zeile {i}" for i in range(100))
        self.assertTrue(engine._worker_summary(out).startswith("zeile 60"))


class DoWorkOpencodeTest(unittest.TestCase):
    norm = {"goal": "Ein Skript bauen", "checks": "python3 -m py_compile a.py"}
    budget = {"max_walltime": 60, "max_turns": 5, "max_files": 5}

    def test_binary_missing_reports_error(self) -> None:
        with mock.patch.object(engine.shutil, "which", return_value=None), \
                config_with({"opencode": {"binary": "opencode"}}):
            result = engine.do_work_opencode("T-1", self.norm, [("kiara", {})], self.budget, "/tmp/wd")
        self.assertFalse(result["ok"])
        self.assertIn("opencode nicht gefunden", result["errors"][0])

    def test_unknown_worker_model_reports_error(self) -> None:
        with mock.patch.object(engine.shutil, "which", return_value="/usr/bin/opencode"), \
                config_with({}):
            result = engine.do_work_opencode(
                "T-1", self.norm, [("unbekannt", {})], self.budget, "/tmp/wd"
            )
        self.assertFalse(result["ok"])
        self.assertIn("kein opencode-Modell", result["errors"][0])

    def test_happy_path_returns_files_and_summary(self) -> None:
        completed = mock.Mock(returncode=0, stdout="Erledigt.\nZusammenfassung.", stderr="")
        with tempfile.TemporaryDirectory() as wd, \
                mock.patch.object(engine.shutil, "which", return_value="/usr/bin/opencode"), \
                config_with({"opencode": {"models": {"kiara": "kiara/bonsai2-27b"}}}), \
                mock.patch.object(engine.subprocess, "run", return_value=completed) as run:

            def create_file(*_args, **_kw):
                Path(wd, "a.py").write_text("print(1)\n", encoding="utf-8")
                return completed

            run.side_effect = create_file
            result = engine.do_work_opencode("T-1", self.norm, [("kiara", {})], self.budget, wd)

        self.assertTrue(result["ok"])
        self.assertEqual(result["model"], "kiara")
        self.assertEqual(result["opencode_model"], "kiara/bonsai2-27b")
        self.assertEqual(result["files"], ["a.py"])
        self.assertIn("Zusammenfassung", result["summary"])
        self.assertEqual(result["errors"], [])
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[:4], ["opencode", "run", "--auto", "--model"])
        self.assertIn("kiara/bonsai2-27b", cmd)
        self.assertIn("Factory-Tickets T-1", cmd[-1])

    def test_nonzero_exit_is_error(self) -> None:
        completed = mock.Mock(returncode=1, stdout="", stderr="Modell nicht erreichbar")
        with tempfile.TemporaryDirectory() as wd, \
                mock.patch.object(engine.shutil, "which", return_value="/usr/bin/opencode"), \
                config_with({}), \
                mock.patch.object(engine.subprocess, "run", return_value=completed):
            result = engine.do_work_opencode("T-1", self.norm, [("kiara", {})], self.budget, wd)
        self.assertFalse(result["ok"])
        self.assertIn("exit 1", result["errors"][0])

    def test_walltime_timeout_is_error(self) -> None:
        with tempfile.TemporaryDirectory() as wd, \
                mock.patch.object(engine.shutil, "which", return_value="/usr/bin/opencode"), \
                config_with({}), \
                mock.patch.object(
                    engine.subprocess, "run",
                    side_effect=subprocess.TimeoutExpired(cmd="opencode", timeout=60),
                ):
            result = engine.do_work_opencode("T-1", self.norm, [("kiara", {})], self.budget, wd)
        self.assertFalse(result["ok"])
        self.assertIn("walltime (60s) überschritten", result["errors"][0])

    def test_existing_untouched_files_not_reported(self) -> None:
        completed = mock.Mock(returncode=0, stdout="ok", stderr="")
        with tempfile.TemporaryDirectory() as wd, \
                mock.patch.object(engine.shutil, "which", return_value="/usr/bin/opencode"), \
                config_with({}), \
                mock.patch.object(engine.subprocess, "run", return_value=completed):
            Path(wd, "alt.py").write_text("alt\n", encoding="utf-8")
            before = engine._snapshot_files(wd)
            after = engine._changed_files(before, wd)
        self.assertEqual(after, [])


class ImplementPromptTest(unittest.TestCase):
    def test_prompt_contains_ticket_sections(self) -> None:
        norm = {
            "goal": "Zieltext",
            "success_criteria": "Erfolg",
            "acceptance": "Normalfall",
            "forbidden": "Nichts löschen",
            "checks": "pytest -q",
        }
        text = engine.implement_prompt("FACT-9", norm)
        for fragment in ("FACT-9", "Zieltext", "Erfolg", "Normalfall", "Nichts löschen", "pytest -q"):
            self.assertIn(fragment, text)


if __name__ == "__main__":
    unittest.main()
