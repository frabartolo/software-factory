"""Tests für den json_mode-Fallback von engine.llm_call (llama.cpp-Varianten)."""

from __future__ import annotations

import io
import json
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import engine  # noqa: E402

CFG = {"type": "local", "url": "http://modell:8080/v1", "model": "testmod"}


class _Resp:
    def __init__(self, content: str) -> None:
        self._payload = json.dumps(
            {"choices": [{"message": {"content": content}}]}
        ).encode()

    def read(self) -> bytes:
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def _http_error(code: int, body: bytes) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "http://modell:8080/v1/chat/completions", code, "Fehler", {}, io.BytesIO(body)
    )


class JsonModeFallbackTest(unittest.TestCase):
    def _run_with(self, fake_urlopen, **kwargs):
        with mock.patch.object(engine.urllib.request, "urlopen", side_effect=fake_urlopen):
            return engine.llm_call("m", CFG, [{"role": "user", "content": "hi"}], **kwargs)

    def test_structured_output_502_retries_without_json_mode(self) -> None:
        calls = []

        def fake(req, context=None, timeout=None):
            payload = json.loads(req.data.decode())
            calls.append("response_format" in payload)
            if "response_format" in payload:
                raise _http_error(502, b'{"error":{"type":"structured_output_failed"}}')
            return _Resp('{"pass": true}')

        out = self._run_with(fake)
        self.assertEqual(out, '{"pass": true}')
        self.assertEqual(calls, [True, False])

    def test_400_without_hint_still_retries(self) -> None:
        calls = []

        def fake(req, context=None, timeout=None):
            payload = json.loads(req.data.decode())
            calls.append("response_format" in payload)
            if "response_format" in payload:
                raise _http_error(400, b'{"error":"unsupported"}')
            return _Resp('{"ok": 1}')

        out = self._run_with(fake)
        self.assertEqual(out, '{"ok": 1}')
        self.assertEqual(calls, [True, False])

    def test_unrelated_401_is_not_retried(self) -> None:
        calls = []

        def fake(req, context=None, timeout=None):
            calls.append(1)
            raise _http_error(401, b'{"error":"missing key"}')

        with self.assertRaises(urllib.error.HTTPError):
            self._run_with(fake)
        self.assertEqual(len(calls), 1)

    def test_plain_call_never_sends_response_format(self) -> None:
        seen = []

        def fake(req, context=None, timeout=None):
            seen.append(json.loads(req.data.decode()))
            return _Resp("hallo")

        out = self._run_with(fake, json_mode=False)
        self.assertEqual(out, "hallo")
        self.assertNotIn("response_format", seen[0])


if __name__ == "__main__":
    unittest.main()
