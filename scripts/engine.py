#!/usr/bin/env python3
"""engine.py — gemeinsame Implementierungs-Engine der Software-Factory.

Einzige Quelle für Modellwahl, LLM-Aufrufe, den Implementier-Arbeitszyklus und
die unabhängigen Checks. Sowohl der Datei-Runner (``runner.py``) als auch die
Deck-Pipeline (``agent_pipeline.py``) importieren von hier, statt eigene Kopien
zu pflegen.

Wichtig:
  * Modelle und Endpunkte kommen aus ``config/factory.yaml`` (``models``),
    nicht aus hardcodierten Konstanten. Fällt die Config weg, greifen
    sinnvolle Defaults.
  * Kein Deck-/Nextcloud-Zugriff: diese Engine ist transportfrei.
  * Kein ``git push``/``merge``/``deploy`` im Arbeitszyklus.

Sicherheit des ``run``-Werkzeugs:
  * Der Implementierer darf nur Kommandos aus einer kuratierten Allowlist
    ausführen (siehe ``DEFAULT_ALLOWED_COMMANDS``). Verkettungen werden
    segmentweise geprüft; ``git`` ist ausschließlich lesend erlaubt.
  * Die Allowlist ist über ``harness.allowed_commands`` in
    ``config/factory.yaml`` überschreibbar.
  * Das ist eine Härtung, keine OS-Sandbox: ``python3``/``node`` können
    weiterhin beliebigen Code ausführen. Für echte Isolation braucht es
    Container/Namespaces.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import ssl
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

try:  # Relative Importe je nach Einstiegspfad (scripts/ oder Projektroot).
    from factory_common import factory_config, parse_kv_section, parse_sections
except ImportError:  # pragma: no cover - Fallback für direkten Aufruf
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from factory_common import factory_config, parse_kv_section, parse_sections


# --- Budget-Defaultwerte ---------------------------------------------------
DEFAULT_WALLTIME = 1800  # 30 min, falls Ticket nichts angibt
DEFAULT_TURNS = 20
DEFAULT_FILES = 15
LLM_MAX_TOKENS = 3072
LLM_TIMEOUT = 400        # pro LLM-Call (s)
RUN_TIMEOUT = 60         # pro Check-Subprozess (s)

OPENROUTER_URL = "https://openrouter.ai/api/v1"
OPENROUTER_KEY = os.environ.get("OPENROUTER_API_KEY", "")
OPENROUTER_MODEL = os.environ.get("OPENROUTER_MODEL", "meta-llama/llama-3.1-8b-instruct")


# =============================================================================
# Shell-Allowlist für das "run"-Werkzeug des Implementierers
# =============================================================================
# Grundsatz: nur eine kuratierte Menge harmloser Entwicklerkommandos. Alles,
# was nicht explizit erlaubt ist, wird abgelehnt. Die Liste lässt sich in
# config/factory.yaml unter harness.allowed_commands überschreiben.
#
# Hinweis: python3/node dürfen natürlich beliebigen Code ausführen — die
# Allowlist verhindert Shell-Fußangeln und gefährliche Binaries, ersetzt aber
# keine OS-Sandbox.
DEFAULT_ALLOWED_COMMANDS = frozenset({
    "python", "python3", "pytest", "py.test",
    "node", "npm", "npx",
    "ls", "cat", "head", "tail", "wc", "find", "grep", "egrep", "fgrep",
    "sort", "uniq", "cut", "tr", "awk", "sed",
    "echo", "printf", "pwd", "cd", "true", "false", "test", "[",
    "mkdir", "touch", "cp", "mv", "ln", "diff", "cmp", "stat", "file",
    "basename", "dirname", "realpath", "readlink",
})

# git nur lesend: keine push/merge/reset/commit/checkout … Auch branch/tag/
# remote/config fehlen absichtlich: ohne Flags können sie schreiben
# (Branch anlegen, Tag setzen, Remote ändern, Config schreiben).
GIT_READ_ONLY_SUBCOMMANDS = frozenset({
    "status", "diff", "log", "show", "rev-parse", "ls-files",
    "describe", "blame", "grep",
})

# Sicherheitsnetz zusätzlich zur Allowlist. Diese Muster werden im *gesamten*
# Kommandotext abgelehnt, auch wenn das erste Wort erlaubt wäre
# (z. B. ``find . -exec rm {} \;``).
DANGEROUS_PATTERNS = (
    r"(?i)\bgit\s+(push|merge|rebase|reset|clean|commit|checkout|switch|add|stash)\b",
    r"(?i)\b(sudo|doas|su)\b",
    r"(?i)\brm\s+-[a-z]*r[a-z]*f|\brm\s+-[a-z]*f[a-z]*r",
    r"(?i)\bmkfs|wipefs\b|shred\b|blkdiscard\b",
    r"(?i)\bdd\s+if=",
    r"(?i)\bchmod\s+[0-7]*7[0-7]*\s+/|\bchown\b[^\n]*\s+/",
    r"(?i)(curl|wget)[^\n]*\|\s*(?:ba|z|k)?sh\b",
    r"(?i)\b(shutdown|reboot|halt|poweroff)\b",
    r"(?i)-exec(dir)?\b|-delete\b",
    r"(?i):\(\)\s*\{",
)


def allowed_commands() -> frozenset[str]:
    """Erlaubte Kommandos: Default-Liste oder Überschreibung aus der Config."""
    try:
        extra = factory_config().get("harness", {}).get("allowed_commands")
        if isinstance(extra, list) and extra:
            return frozenset(str(item).strip() for item in extra if str(item).strip())
    except Exception:
        pass
    return DEFAULT_ALLOWED_COMMANDS


REDIRECTION_RE = re.compile(r"\d*>&\d+|&>>?\s*\S+|\d*>>?\s*\S+|\d*<\s*\S+")
OUTPUT_REDIRECT_RE = re.compile(r"\d*>>?\s*(\S+)")


def _strip_redirections(text: str) -> str:
    """Entfernt einfache Shell-Redirektionen aus dem Kommandotext.

    Muss VOR dem Aufteilen in Segmente passieren, damit ``2>&1`` nicht als
    eigenes Kommando ``1`` interpretiert wird.
    """
    return REDIRECTION_RE.sub(" ", text)


def _unsafe_redirect_target(text: str) -> str | None:
    """Liefert ein Ausgabe-Ziel außerhalb des Workspace (sonst None)."""
    for match in OUTPUT_REDIRECT_RE.finditer(text):
        target = match.group(1).strip("'\"")
        if target in ("/dev/null", "/dev/stdout", "/dev/stderr"):
            continue
        if target.startswith("/") or ".." in Path(target).parts:
            return target
    return None


def command_allowed(command: str) -> tuple[bool, str]:
    """Prüft ein Shell-Kommando gegen die Allowlist.

    Gibt (erlaubt, grund) zurück. Verkettungen (``&&``, ``;``, ``|``) werden
    segmentweise geprüft, damit kein unerlaubtes Kommando „hinten" durchrutscht.
    """
    text = (command or "").strip()
    if not text:
        return False, "leeres Kommando"
    if "$(" in text or "`" in text:
        return False, "Befehlssubstitution ist nicht erlaubt"
    for pattern in DANGEROUS_PATTERNS:
        if re.search(pattern, text):
            return False, "gefährliches Muster abgelehnt"
    unsafe_target = _unsafe_redirect_target(text)
    if unsafe_target is not None:
        return False, f"Umleitung außerhalb des Workspace: {unsafe_target}"
    text = _strip_redirections(text)
    allowed = allowed_commands()
    # Newlines trennen in der Shell ebenfalls Kommandos — mit aufnehmen, sonst
    # könnte ein erlaubtes Kommando eine unerlaubte Zeile „mitziehen".
    for segment in re.split(r"&&|\|\||[;&|\n]", text):
        segment = segment.strip()
        if not segment:
            continue
        try:
            tokens = shlex.split(segment, posix=True)
        except ValueError as exc:
            return False, f"Kommando nicht parsebar: {exc}"
        argv = tokens
        if not argv:
            continue
        exe = argv[0]
        if "/" in exe:
            return False, f"Pfad als Kommando nicht erlaubt: {exe}"
        if exe == "git":
            sub = next((item for item in argv[1:] if not item.startswith("-")), "")
            if sub not in GIT_READ_ONLY_SUBCOMMANDS:
                return False, f"git {sub or '(ohne Unterbefehl)'} ist nicht erlaubt (nur lesend)"
            continue
        if exe not in allowed:
            return False, f"Kommando nicht erlaubt: {exe}"
    return True, ""


def _ctx() -> ssl.SSLContext:
    """SSL-Kontext (lokale, selbstsignierte Endpunkte zulassen)."""
    c = ssl.create_default_context()
    c.check_hostname = False
    c.verify_mode = ssl.CERT_NONE
    return c


def model_list() -> list[dict]:
    """Modell-Endpunkte aus factory.yaml, mit robusten Defaults."""
    try:
        models_cfg = factory_config().get("models") or {}
    except Exception:
        models_cfg = {}
    return [
        {
            "type": "local",
            "name": "kiara",
            "url": str(models_cfg.get("kiara_endpoint_local")
                       or models_cfg.get("kiara_endpoint")
                       or "http://127.0.0.1:8080/v1"),
            "model": str(models_cfg.get("worker_model") or "bonsai2-27b"),
        },
        {
            "type": "local",
            "name": "flaps",
            "url": str(models_cfg.get("flaps_endpoint_fallback")
                       or models_cfg.get("flaps_endpoint")
                       or "http://192.168.5.20:8080/v1"),
            "model": str(models_cfg.get("flaps_model") or "strata"),
        },
        {
            "type": "local",
            "name": "hathi",
            "url": str(models_cfg.get("hathi_endpoint_fallback")
                       or models_cfg.get("hathi_endpoint")
                       or "http://192.168.5.26:8080/v1"),
            "model": str(models_cfg.get("hathi_model") or "swift-1.5-iq2_xs"),
        },
    ]


# Rückwärtskompatibler Name (bisherige Tests/Importe nutzten runner.MODELS).
MODELS = model_list()


# =============================================================================
# Ticket-Parsing (nutzt den gemeinsamen Parser aus validate_ticket)
# =============================================================================
def parse_ticket(text: str) -> dict:
    """Parsiert '## '-Sektionen in ein normalisiertes dict."""
    sections, _errors = parse_sections(text or "")
    norm: dict = {}
    for key_raw, value in sections.items():
        key = key_raw.lower().strip()
        if key == "goal":
            norm["goal"] = value
        elif key in ("success criteria", "success_criteria"):
            norm["success_criteria"] = value
        elif key in ("acceptance examples", "acceptance_examples", "acceptance"):
            norm["acceptance"] = value
        elif key == "forbidden":
            norm["forbidden"] = value
        elif key == "checks":
            norm["checks"] = value
        elif key == "budget":
            norm["budget"] = value
        elif key in ("router", "model"):
            norm["router"] = value
        elif key in ("cwd", "workdir"):
            norm["cwd"] = value
    return norm


def parse_time_or_int(v: str):
    """Parsiert '15m' -> 900, '2h' -> 7200, '300' -> 300 (Sekunden)."""
    v = (v or "").strip().lower()
    if not v:
        return None
    if v.isdigit():
        return int(v)
    m = re.match(r"^(\d+)(ms|h|m|s)?$", v)
    if m:
        n = int(m.group(1))
        u = m.group(2) or "s"
        return n * (1000 if u == "ms" else 1 if u == "s" else 60 if u == "m" else 3600)
    try:
        return int(v)
    except Exception:
        return None


def parse_budget(budget_text: str) -> dict:
    b = {"max_walltime": DEFAULT_WALLTIME, "max_turns": DEFAULT_TURNS,
         "max_files": DEFAULT_FILES}
    kv = parse_kv_section(budget_text or "")
    for k in b:
        val = kv.get(k)
        if val is None:
            continue
        if k == "max_walltime":
            b[k] = parse_time_or_int(val) or b[k]
        elif k == "max_files":
            try: b[k] = int(val)
            except Exception: pass
        elif k == "max_turns":
            try: b[k] = int(val)
            except Exception: pass
    # Factory-Limits sind eine UNTERGRENZE: sie heben ein kleineres Budget der
    # Karte an, senken ein höheres aber nie. Reversibel über config/factory.yaml.
    try:
        lim = factory_config()["limits"]
        b["max_walltime"] = max(b["max_walltime"],
                                int(lim.get("max_walltime_minutes", 0)) * 60)
        b["max_turns"] = max(b["max_turns"], int(lim.get("max_turns", 0)))
        b["max_files"] = max(b["max_files"], int(lim.get("max_files", 0)))
    except Exception:
        pass
    return b


# =============================================================================
# Modell-Choice / LLM-Abfrage
# =============================================================================
def get_available_model(url: str, preferred: str):
    """Ollama OpenAI-kompatibel: GET /v1/models -> verfügbares Modell-Name."""
    try:
        req = urllib.request.Request(
            url.rstrip("/") + "/models",
            method="GET",
            # llama.cpp liefert /v1/models nur, wenn der Client keine
            # (fehlerhafte) Komprimierung verlangt — wie in model_health.
            headers={"Accept": "application/json", "Accept-Encoding": "identity"},
        )
        with urllib.request.urlopen(req, timeout=5) as r:
            data = json.loads(r.read().decode())
        models = [(m.get("id") or m.get("model")) for m in data.get("data", [])]
    except Exception:
        return None
    models = [m for m in models if m]
    if preferred in models:
        return preferred
    return models[0] if models else None


def choose_models(norm: dict):
    """Orchestrator-Entscheidung (nach Aufgabe): Liste (name, cfg), primary zuerst."""
    hint = (norm.get("router") or norm.get("model") or "").strip().lower()
    order = []
    if hint in ("openrouter", "openrouter.com", "cloud") and OPENROUTER_KEY:
        order.append(("openrouter", {"type": "openrouter", "url": OPENROUTER_URL,
                                     "model": OPENROUTER_MODEL, "key": OPENROUTER_KEY}))
    order.extend((cfg["name"], cfg) for cfg in model_list())
    live = []
    for name, cfg in order:
        if cfg["type"] == "openrouter":
            live.append((name, cfg))
        else:
            model = get_available_model(cfg["url"], cfg["model"])
            if model:
                c = dict(cfg)
                c["model"] = model
                live.append((name, c))
    return live


def llm_call(name, cfg, messages, max_tokens=LLM_MAX_TOKENS, timeout=LLM_TIMEOUT,
             temperature=0.2, json_mode=True):
    """OpenAI-kompatibler Chat-Completion. json_mode erzwingt ein JSON-Objekt."""
    if cfg["type"] == "openrouter":
        url = cfg["url"] + "/chat/completions"
        headers = {"Content-Type": "application/json",
                   "Authorization": "Bearer " + cfg["key"]}
        model = cfg["model"]
    else:
        url = cfg["url"].rstrip("/") + "/chat/completions"
        headers = {"Content-Type": "application/json"}
        model = cfg["model"]
    payload = {"model": model, "messages": messages, "temperature": temperature,
               "max_tokens": max_tokens, "top_p": 1.0}

    def _send(p):
        body = json.dumps(p).encode()
        req = urllib.request.Request(url, data=body, method="POST", headers=headers)
        with urllib.request.urlopen(req, context=_ctx(), timeout=timeout) as r:
            return json.loads(r.read().decode())

    if json_mode:
        try:
            data = _send({**payload, "response_format": {"type": "json_object"}})
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="ignore").lower()
            # Variante 1: Der Server lehnt response_format ab (400).
            # Variante 2: llama.cpp meldet fehlgeschlagenes Structured Output
            # als Fehler (500/502, z. B. 'structured_output_failed' bei zu
            # knapper Ausgabegrenze). Beides: ein Versuch ohne Erzwingung.
            hints = ("response_format" in body or "json_object" in body
                     or "structured_output" in body)
            if hints or exc.code in (400, 422, 500, 502):
                data = _send(payload)
            else:
                raise
    else:
        data = _send(payload)
    msg = data["choices"][0]["message"]
    # kiara antwortet in "content", flaps teils nur in "reasoning_content".
    return (msg.get("content") or msg.get("reasoning_content") or "").strip()


def llm_call_any(models, messages, max_tokens=LLM_MAX_TOKENS, timeout=LLM_TIMEOUT):
    """Probiert Modelle in Reihenfolge. (name, content, fehler)."""
    failures = []
    for name, cfg in models:
        try:
            text = llm_call(name, cfg, messages, max_tokens, timeout)
        except Exception as exc:
            failures.append(f"{name} {cfg.get('url', '')}: {exc}")
            continue
        if text:
            return name, text, ""
        failures.append(f"{name} {cfg.get('url', '')}: leere Antwort")
    return None, None, "; ".join(failures)


def judge_models_for(implementer_model, models):
    """Für den unabhängigen Judge: bevorzugt ein Modell != Implementer."""
    alt = [m for m in models if m[0] != implementer_model]
    return alt if alt else models


# =============================================================================
# Implementier-Agent (Work-Loop)
# =============================================================================
SYSTEM_IMPLEMENTER = (
    "Du bist der IMPLEMENTIERER in einer lokalen Software-Factory (autonome "
    "Arbeitsumgebung, nur Python-Standardbibliothek, keine Cloud).\n"
    "Erstelle das Artefakt, das das Ticket verlangt, direkt in der aktuellen "
    "Workspace-Datei (alle Pfade relativ).\n"
    "Du hast ein kleines Toolkit. Du darfst pro Runde EXAKT einen der folgenden "
    "JSON-Aufrufe tun (nichts anderes, kein Prosa, keine Code-Blöcke):\n"
    '  {"tool":"write","args":{"path":"...","content":"..."}}  -> Datei anlegen/überschreiben\n'
    '  {"tool":"read","args":{"path":"..."}}  -> Datei lesen\n'
    '  {"tool":"run","args":{"cmd":"..."}}  -> Kommando ausführen (z. B. python3 ...)\n'
    '  {"tool":"list","args":{}}  -> Dateien auflisten\n'
    '  {"tool":"done","args":{"summary":"..."}}  -> fertig, am Ende\n'
    "Regeln:\n"
    "- Teste deinen Code mit `run`, bevor du `done` antwortest.\n"
    "- Erstelle nur die Dateien, die nötig sind (respektiere Budget max_files).\n"
    "- Mache den Code so, dass die CHECKS passen.\n"
    "- Bei `done` gib eine kurze Zusammenfassung der Arbeit (1-3 Sätze).\n"
)


def build_ticket_block(norm: dict) -> str:
    b = []
    if norm.get("goal"):
        b.append("ZIEL:\n" + norm["goal"])
    if norm.get("success_criteria"):
        b.append("ERFOLGSKRITERIEN:\n" + norm["success_criteria"])
    if norm.get("acceptance"):
        b.append("AKZEPTANZBEISPIELE:\n" + norm["acceptance"])
    if norm.get("forbidden"):
        b.append("VERBOTEN:\n" + norm["forbidden"])
    b.append("CHECKS (müssen am Ende passen; werden von der Station, NICHT von dir "
             "ausgeführt):\n" + (norm.get("checks") or "(keine)"))
    return "\n\n".join([s for s in b if s])


def execute_tool(tool, a, cwd, files):
    """Führt ein Werkzeug aus (sandbox: cwd). (ausgabe, fehler) zurück."""
    cw = os.path.normpath(cwd)
    if tool == "write":
        p = os.path.normpath(os.path.join(cwd, a.get("path", "")))
        if not (p == cw or p.startswith(cw + os.sep)):
            return "blockiert: Pfad außerhalb Workspace", "write-path"
        os.makedirs(os.path.dirname(p) or cwd, exist_ok=True)
        content = a.get("content", "")
        try:
            with open(p, "w", encoding="utf-8") as f:
                f.write(content)
            files.add(os.path.relpath(p, cw))
        except OSError as e:
            return "schreibfehler: " + str(e), "write-err"
        return f"geschrieben: {os.path.relpath(p, cw)}", None
    elif tool == "read":
        p = os.path.normpath(os.path.join(cwd, a.get("path", "")))
        if not (p == cw or p.startswith(cw + os.sep)):
            return "blockiert", "read-path"
        if not os.path.isfile(p):
            return "nicht gefunden", "read-missing"
        try:
            return open(p, encoding="utf-8").read()[:3000], None
        except Exception as e:
            return "fehlgeschlagen: " + str(e), "read"
    elif tool == "run":
        cmd = (a.get("cmd") or "").strip()
        if not cmd:
            return "leeres Kommando", "run"
        ok, why = command_allowed(cmd)
        if not ok:
            return f"blockiert ({why}): {cmd[:200]}", "run-blocked"
        try:
            r = subprocess.run(cmd, shell=True, cwd=cwd, timeout=RUN_TIMEOUT,
                               capture_output=True, text=True)
            out = (r.stdout or "").strip()
            err = (r.stderr or "").strip()
            if r.returncode:
                out = (out + ("\n[stderr] " + err if err else ""))[:3000]
            return out, (f"exit {r.returncode}" if r.returncode else "exit 0")
        except subprocess.TimeoutExpired:
            return "", "timeout"
        except Exception as e:
            return "", "fehlgeschlagen: " + str(e)
    elif tool == "list":
        entries = []
        for _root, _dirs, files_ in os.walk(cwd):
            for fn in sorted(files_):
                rel = os.path.relpath(os.path.join(_root, fn), cwd)
                try:
                    size = os.path.getsize(os.path.join(_root, fn))
                except Exception:
                    size = "?"
                entries.append(f"{rel} ({size})")
        return "\n".join(entries[:200]) or "(leer)", None
    else:
        return "unbekanntes Werkzeug", f"tool {tool}"


def do_work_engine(ticket_id, norm, models, budget, workdir):
    """Implementier-Agent im eigenen JSON-Tool-Loop (kleine lokale Modelle)."""
    os.makedirs(workdir, exist_ok=True)
    max_turns = int(budget.get("max_turns") or DEFAULT_TURNS)
    max_files = int(budget.get("max_files") or DEFAULT_FILES)
    walltime = int(budget.get("max_walltime") or DEFAULT_WALLTIME)
    start = time.monotonic()
    ticket_block = build_ticket_block(norm)
    messages = [
        {"role": "system", "content": SYSTEM_IMPLEMENTER},
        {"role": "user", "content":
         "WORKSPACE = . (alle Pfade relativ)\n\n"
         + ticket_block + "\n\nBEGIN"},
    ]
    files = set()
    summary = ""
    last_model = None
    parse_fail = 0
    errors = []
    turn = 0
    done_called = False
    for turn in range(1, max_turns + 1):
        if time.monotonic() - start > walltime:
            errors.append(f"walltime ({walltime}s) überschritten")
            break
        if len(files) > max_files:
            errors.append(f"max_files ({max_files}) überschritten")
            break
        model_name, content, call_error = llm_call_any(models, messages, LLM_MAX_TOKENS, LLM_TIMEOUT)
        if content is None:
            detail = f": {call_error}" if call_error else ""
            errors.append(f"kein Modell erreichbar{detail}")
            break
        last_model = model_name
        parsed = extract_json(content)
        if parsed is None:
            parse_fail += 1
            if parse_fail >= 3:
                errors.append(f"Agent-JSON unlesbar nach {parse_fail} Versuchen")
                break
            messages.append({"role": "assistant", "content": content})
            messages.append({"role": "user", "content":
                "Deine Antwort war KEIN gültiges JSON-Objekt. Antworte EXAKT mit "
                "einem einzigen JSON-Objekt (Schema oben): kein Prosa, keine "
                "Code-Blöcke."})
            continue
        tool = (parsed.get("tool") or "").lower()
        a = parsed.get("args") or {}
        if tool == "done":
            summary = a.get("summary", "")
            done_called = True
            break
        result, err = execute_tool(tool, a, workdir, files)
        messages.append({"role": "assistant", "content": json.dumps(parsed)})
        out = result or ""
        errpart = f"\n[exit {err}]" if err else ""
        messages.append({"role": "user", "content": f"TOOL_RESULT {tool}:\n{out[:3000]}{errpart}"})
    else:
        errors.append("max_turns erreicht, kein done")
    return {
        "ok": done_called,
        "model": last_model,
        "summary": summary,
        "turns": turn,
        "files": sorted(files),
        "errors": errors,
    }


# =============================================================================
# Worker-Backend: 'engine' (eigener Tool-Loop) oder 'opencode' (externer Agent)
# =============================================================================
def worker_backend() -> str:
    """Worker-Backend aus config/factory.yaml; Default ist 'engine'."""
    try:
        return str((factory_config().get("worker") or {}).get("backend") or "engine").strip().lower()
    except Exception:
        return "engine"


def worker_worktree() -> bool:
    """worker.worktree in config/factory.yaml; Default true.

    true: der Implementierungs-Worker bekommt einen isolierten Git-Worktree
    (work/<ticket>/) statt eines Verzeichnisses im Haupt-Checkout — sonst
    könnte ein externer Agent (--auto) direkt im echten Arbeitsbaum ändern.
    """
    try:
        val = (factory_config().get("worker") or {}).get("worktree", True)
        return bool(val) if isinstance(val, bool) else str(val).strip().lower() in ("1", "true", "ja", "yes")
    except Exception:
        return True


def opencode_config() -> dict:
    try:
        return dict((factory_config().get("worker") or {}).get("opencode") or {})
    except Exception:
        return {}


def opencode_model_for(name) -> str:
    """Factory-Modellname -> opencode-Modell-ID (provider/model). Leer, wenn unbekannt."""
    mapped = str((opencode_config().get("models") or {}).get(name) or "").strip()
    if mapped:
        return mapped
    # Eingebaute Zuordnung, wenn die Config fehlt: flaps läuft in opencode unter
    # Provider 'strata'.
    builtin = {
        "kiara": "kiara/bonsai2-27b",
        "flaps": "strata/qwen3.8-flash-next-iq3_s",
    }
    return builtin.get(name or "", "")


def implement_prompt(ticket_id, norm) -> str:
    """Arbeitsauftrag für externe Agenten (gleicher Ticket-Block wie der interne Loop)."""
    return (
        f"Du bist der Implementierungs-Worker des Factory-Tickets {ticket_id}. "
        "Arbeite im aktuellen Verzeichnis und lege Dateien an oder ändere sie, "
        "damit der Auftrag erfüllt ist.\n"
        "Erfinde keine Zugangsdaten oder Repositories. Kein git push, merge oder deploy.\n"
        "Die Verzeichnisse tickets/, state/, work/ und deck/ gehören der Factory-Pipeline — "
        "verschiebe oder ändere dort nichts, das erledigen die Stationen.\n"
        "Wenn die geforderte Implementierung bereits im Projekt existiert, erfinde keine "
        "neuen Dateien, sondern belege die Abnahme mit den tatsächlichen Befehlen.\n"
        "Antworte am Ende mit einem Block, der in einer eigenen Zeile mit 'NACHWEIS:' "
        "beginnt: für jede Abnahmebedingung der ausgeführte Befehl und seine (gekürzte) "
        "Ausgabe. Ohne diesen Block gilt die Arbeit als unbelegt.\n"
        "Fasse am Ende in wenigen Sätzen zusammen: welche Dateien du angelegt oder "
        "geändert hast und wie damit die Abnahme erfüllt ist.\n\n"
        + build_ticket_block(norm)
    )


def _snapshot_files(root_dir):
    """relpath -> (größe, mtime). Dient der Änderungserkennung nach einem Worker-Lauf."""
    out = {}
    for base, _dirs, names in os.walk(root_dir):
        for fn in names:
            p = os.path.join(base, fn)
            try:
                st = os.stat(p)
            except OSError:
                continue
            out[os.path.relpath(p, root_dir)] = (st.st_size, st.st_mtime)
    return out


def _changed_files(before, workdir):
    after = _snapshot_files(workdir)
    return sorted(rel for rel, sig in after.items() if before.get(rel) != sig)


def _git_changes(workdir):
    """Änderungsliste aus `git status` — respektiert .gitignore.

    Der reine Dateisnapshot meldete jeden __pycache__-, .pytest_cache- und
    Lock-Rest als "Arbeitsergebnis" und machte die Review-Kommentare
    unlesbar. In einem Git-Worktree (Worker-Lauf) ist git status die saubere
    Quelle; kein Git-Verzeichnis -> None (Aufrufer fällt auf den Snapshot zurück).
    """
    if not os.path.exists(os.path.join(str(workdir), ".git")):
        return None
    try:
        r = subprocess.run(
            ["git", "-C", str(workdir), "status", "--porcelain", "-uall"],
            capture_output=True, text=True, timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    files: list[str] = []
    for line in (r.stdout or "").splitlines():
        status, path = line[:2], line[3:].split(" -> ")[-1].strip().strip('"')
        if path == "factory_state.json":
            continue  # Pipeline-eigener State, kein Arbeitsergebnis
        if status in ("??", "M ", " M", "A ", "AM", "AD", "D ", "R ", "C ", "T ", "U ") and path:
            files.append(path)
    return sorted(files)


def _worker_files(before, workdir):
    git = _git_changes(workdir)
    return git if git is not None else _changed_files(before, workdir)


def _worker_summary(out: str) -> str:
    """Übernimmt den NACHWEIS-Block, sonst die letzten Zeilen der Agent-Ausgabe."""
    lines = (out or "").strip().splitlines()
    marker = max((i for i, l in enumerate(lines) if l.strip().startswith("NACHWEIS")), default=None)
    chosen = lines[marker:] if marker is not None else lines[-40:]
    return "\n".join(chosen[:120])[:6000]


def do_work_opencode(ticket_id, norm, models, budget, workdir):
    """Implementier-Agent über 'opencode run' (nicht-interaktiv, --auto).

    Gleiches Protokoll wie do_work_engine: ok/model/summary/files/errors.
    Budget max_walltime ist die harte Zeitgrenze für den Agent-Prozess.
    """
    cfg = opencode_config()
    binary = str(cfg.get("binary") or "opencode")
    if not (shutil.which(binary) or os.path.isfile(binary)):
        return {"ok": False, "model": None, "summary": "", "files": [],
                "errors": [f"opencode nicht gefunden: {binary}"]}
    model_name = models[0][0] if models else None
    oc_model = opencode_model_for(model_name) if model_name else ""
    if not oc_model:
        return {"ok": False, "model": model_name, "summary": "", "files": [],
                "errors": [f"kein opencode-Modell konfiguriert für Worker-Modell: {model_name or '?'}"]}
    os.makedirs(workdir, exist_ok=True)
    timeout_s = int(budget.get("max_walltime") or DEFAULT_WALLTIME)
    cmd = [binary, "run", "--auto", "--model", oc_model,
           "--title", f"factory-{ticket_id}", implement_prompt(ticket_id, norm)]
    before = _snapshot_files(workdir)
    started = time.monotonic()
    try:
        r = subprocess.run(cmd, cwd=workdir, timeout=timeout_s,
                           capture_output=True, text=True)
        rc, out, err = r.returncode, (r.stdout or ""), (r.stderr or "")
    except subprocess.TimeoutExpired:
        return {"ok": False, "model": model_name, "summary": "",
                "files": _worker_files(before, workdir), "turns": 0,
                "errors": [f"walltime ({timeout_s}s) überschritten"]}
    except OSError as exc:
        return {"ok": False, "model": model_name, "summary": "", "files": [], "turns": 0,
                "errors": [f"opencode-Aufruf fehlgeschlagen: {exc}"]}
    summary = _worker_summary(out)
    errors = [] if rc == 0 else [f"opencode exit {rc}: {(err or out).strip()[:500]}"]
    return {
        "ok": rc == 0,
        "model": model_name,
        "opencode_model": oc_model,
        "summary": summary,
        "turns": 1,
        "files": _worker_files(before, workdir),
        "seconds": round(time.monotonic() - started, 1),
        "errors": errors,
    }


def do_work(ticket_id, norm, models, budget, workdir):
    """Implementier-Agent: vermittelt zum konfigurierten Worker-Backend.

    'engine' (Default): eigener JSON-Tool-Loop. 'opencode': externer
    Coding-Agent über 'opencode run' — steuert das jeweils passende Modell.
    """
    if worker_backend() == "opencode":
        return do_work_opencode(ticket_id, norm, models, budget, workdir)
    return do_work_engine(ticket_id, norm, models, budget, workdir)


# =============================================================================
# Unabhängige Checks (Gate)
# =============================================================================
def extract_json(s):
    if not s or not isinstance(s, str):
        return None
    t = s.strip()
    # Fenced Code-Block: Sprach-Tag und Zaun entfernen, Inhalt behalten.
    t = re.sub(r"(?s)^```[a-zA-Z0-9_-]*\s*(.*?)\s*```$", r"\1", t).strip()
    try:
        obj = json.loads(t)
        return obj if isinstance(obj, dict) else None
    except Exception:
        pass
    first = t.find("{")
    last = t.rfind("}")
    if first != -1 and last > first:
        try:
            obj = json.loads(t[first:last + 1])
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return None


def run_command_checks(norm, cwd, budget=0):
    """Führt die ## Checks-Commands aus (unabhängig vom Implementierer)."""
    checks_text = norm.get("checks") or ""
    results = []
    # Checks validieren das Projekt-Root der Deliverable ("## Cwd", relativ zur
    # Workdir). Ohne "## Cwd" -> Workdir-Root.
    check_cwd = os.path.normpath(os.path.join(cwd, (norm.get("cwd") or "").strip()))
    for raw in checks_text.splitlines():
        line = raw.strip()
        if not line:
            continue
        line = re.sub(r"^\s*[-*]\s*", "", line).strip()
        line = re.sub(r"^\s*\d+\.\s*", "", line).strip()
        if not line or line.startswith("#"):
            continue
        if re.search(r"(?i)\bgit\s+(push|merge)\b", line):
            results.append({"cmd": line, "ok": False, "exit": -1, "out": "blockiert"})
            continue
        try:
            r = subprocess.run(line, shell=True, cwd=check_cwd, timeout=RUN_TIMEOUT,
                               capture_output=True, text=True)
            results.append({"cmd": line, "ok": r.returncode == 0, "exit": r.returncode,
                            "out": (r.stdout + "\n" + r.stderr).strip()[:1000]})
        except subprocess.TimeoutExpired:
            results.append({"cmd": line, "ok": False, "exit": -1, "out": "timeout"})
        except Exception as e:
            results.append({"cmd": line, "ok": False, "exit": -1, "out": str(e)})
    return results


def scenario_judge(norm, models, cwd):
    """Unabhängiger Szenario-Judge (frischer LLM-Aufruf, anderer Rollenprompt)."""
    deliverables = {}
    for root, _dirs, files_ in os.walk(cwd):
        for fn in files_:
            full = os.path.join(root, fn)
            if fn.lower() == ".gitkeep":
                continue
            rel = os.path.relpath(full, cwd)
            try:
                if os.path.getsize(full) > 50000:
                    content = "<zu groß, abgeschnitten>"
                else:
                    content = open(full, encoding="utf-8").read()
            except Exception:
                content = "<nicht lesbar>"
            deliverables[rel] = content
    dt = "\n\n".join(f"===== {p} =====\n{c}" for p, c in deliverables.items())
    if not deliverables:
        dt = "(kein Artefakt erzeugt)"
    acceptance = norm.get("acceptance") or norm.get("success_criteria") or "(keine Akzeptanzbeispiele)"
    goal = norm.get("goal", "")
    prompt = (
        "Du bist ein UNABHÄNGIGER Verifier (Szenario-Judge) in einer Software-Factory. "
        "Du bist ein anderes Rollen-Modell als der Implementierer und darfst NICHT "
        "selbst arbeiten — nur PRÜFEN.\n\n"
        f"GOAL:\n{goal}\n\n"
        f"AKZEPTANZBEISPIELE / ERFOLGSKRITERIEN:\n{acceptance}\n\n"
        f"ARTEFAKTE (Dateien, die der Implementer in seiner Workspace erzeugt hat):\n"
        f"{dt}\n\n"
        "Bewerte, ob ALLE Akzeptanzkriterien erfüllt sind. Antworte EXAKT mit einem "
        "JSON-Objekt (nichts sonst):\n"
        '  { "pass": true|false, "reason": "...", "violations": ["..."] }\n'
        "Nur pass=true, wenn ALLE Kriterien nachweisbar erfüllt sind."
    )
    model_name, content, call_error = llm_call_any(models, [{"role": "user", "content": prompt}],
                                       max_tokens=1024, timeout=LLM_TIMEOUT)
    if content is None and call_error:
        return {"pass": False, "reason": "Judge nicht erreichbar: " + call_error[:300],
                "violations": ["judge-unreachable"], "model": model_name}
    parsed = extract_json(content)
    if parsed is None:
        return {"pass": False, "reason": "Judge antwortete nicht parsebar: " +
                    (content[:300] if content else ""), "violations": ["judge-parse-error"],
                "model": model_name}
    return {**parsed, "model": model_name}
