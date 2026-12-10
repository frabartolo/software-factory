"""Tests für model_health.py und die factory.py-Commands `health` / `route-test`.

Kern:
  * `health --model <name>` prüft nur das genannte Modell und beendet mit
    non-zero, wenn ein requiredes Modell fehlt (bisher: `unrecognized arguments`).
  * `route-test` zeigt die effektive Besetzung: fehlendes requiredes Modell
    (z. B. flaps) führt zu Fallback und einem Fehler-Ende statt blind `[OK]`.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import model_health  # noqa: E402


def _load_factory_cli():
    """Lädt das Wurzel-CLI (factory.py) isoliert.

    Es gibt zwei Module namens `factory` (Wurzel-CLI und scripts/factory.py).
    Per importlib mit eigenem Modulnamen laden, damit weder die sys.modules-
    Caches noch die sys.path-Reihenfolge das falsche Module wählen.
    """
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "factory_cli", str(ROOT / "factory.py")
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["factory_cli"] = module
    spec.loader.exec_module(module)
    return module


factory = _load_factory_cli()  # noqa: E402


def _routing():
    return {
        "kiara": {
            "role": "implementation_default",
            "health": {"endpoints": ["http://kiara:8080/v1/models"], "required": True},
        },
        "flaps": {
            "role": "review_verification",
            "health": {"endpoints": ["http://flaps:8080/v1/models"], "required": True},
            "on_unavailable": [
                "decompose_for_kiara",
                "queue_for_next_window",
                "escalate_human_with_spec",
            ],
        },
        "hathi": {
            "role": "occasional",
            "health": {"endpoints": ["http://hathi:8080/v1/models"], "required": False},
        },
    }


def _models():
    return {
        "default_worker": "kiara",
        "worker_model": "bonsai2-27b",
        "flaps_model": "qwen3.8-flash-next-iq3_s",
        "hathi_model": "swift-1.5-iq2_xs",
    }


class ModelHealthMainTest(unittest.TestCase):
    def _run_main(self, argv, check_route):
        with mock.patch.object(
            model_health, "factory_config", return_value={"routing": _routing()}
        ), mock.patch.object(
            model_health, "check_route", side_effect=check_route
        ) as m, contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            code = model_health.main(argv)
        return code, m

    def test_model_flag_checks_only_that_model(self):
        code, m = self._run_main(
            ["--model", "flaps"],
            lambda name, route: (True, f"{name}: erreichbar http://x"),
        )
        self.assertEqual(code, 0)
        self.assertEqual(m.call_count, 1)
        self.assertEqual(m.call_args[0][0], "flaps")

    def test_without_model_flag_checks_all(self):
        code, m = self._run_main(
            [],
            lambda name, route: (True, f"{name}: erreichbar http://x"),
        )
        self.assertEqual(code, 0)
        self.assertEqual(m.call_count, 3)

    def test_unknown_model_exit_2(self):
        code, m = self._run_main(
            ["--model", "bogus"],
            lambda name, route: (True, "unreachable"),
        )
        self.assertEqual(code, 2)
        self.assertEqual(m.call_count, 0)

    def test_required_model_unavailable_exit_1(self):
        code, m = self._run_main(
            ["--model", "flaps"],
            lambda name, route: (False, f"{name}: nicht erreichbar"),
        )
        self.assertEqual(code, 1)


class RouteTestCommandTest(unittest.TestCase):
    def _run(self, check_route):
        config = {"models": _models(), "routing": _routing()}
        with mock.patch.object(factory, "factory_config", return_value=config), \
                mock.patch.object(model_health, "check_route", side_effect=check_route) as m, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = factory.cmd_route_test(argparse.Namespace())
        return code, out.getvalue(), m

    def test_all_reachable_is_ok(self):
        code, out, m = self._run(
            lambda name, route: (True, f"{name}: erreichbar http://x")
        )
        self.assertEqual(code, 0)
        self.assertIn("[OK]", out)
        self.assertEqual(m.call_count, 3)

    def test_required_missing_fails_with_fallback(self):
        def check_route(name, route):
            return (False, f"{name}: nicht erreichbar") if name == "flaps" else (True, "ok")

        code, out, _ = self._run(check_route)
        self.assertEqual(code, 1)
        self.assertIn("[FEHLER", out)
        self.assertIn(
            "Besetzung über Fallback: decompose_for_kiara, queue_for_next_window, "
            "escalate_human_with_spec",
            out,
        )
        self.assertIn("flaps  = review_verification  [NICHT erreichbar]", out)

    def test_optional_missing_still_ok(self):
        def check_route(name, route):
            return (False, f"{name}: nicht erreichbar") if name == "hathi" else (True, "ok")

        code, out, _ = self._run(check_route)
        self.assertEqual(code, 0)
        self.assertIn("[OK]", out)
        self.assertIn("hathi  = occasional  [NICHT erreichbar]", out)


class HealthCommandTest(unittest.TestCase):
    def test_cmd_health_passes_model_flag(self):
        with mock.patch.object(model_health, "main", return_value=0) as m, \
                contextlib.redirect_stdout(io.StringIO()):
            code = factory.cmd_health(argparse.Namespace(model="kiara"))
        self.assertEqual(code, 0)
        m.assert_called_once_with(["--model", "kiara"])

    def test_cmd_health_without_model_checks_all(self):
        with mock.patch.object(model_health, "main", return_value=0) as m, \
                contextlib.redirect_stdout(io.StringIO()):
            code = factory.cmd_health(argparse.Namespace(model=None))
        self.assertEqual(code, 0)
        m.assert_called_once_with([])


if __name__ == "__main__":
    unittest.main()
