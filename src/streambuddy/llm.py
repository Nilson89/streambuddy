"""Gemma 4 über llama-server (llama.cpp), ein Prozess für Co-Host und Cutter.

Bei AMD läuft llama.cpp über ROCm/HIP. Vulkan ist absichtlich nicht vorgesehen: Mit großem Kontext
stürzte der Treiber im Test ab. Die HIP-Bibliotheken kommen aus dem PyTorch-Paket der venv
(_rocm_sdk_*), darum werden sie vor dem Start in den PATH gesetzt.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from . import config, sperre

PORT = 8780
URL = f"http://127.0.0.1:{PORT}"
_proc: subprocess.Popen | None = None
_lock = threading.Lock()        # immer nur eine Anfrage zur Zeit (ein Slot, damit der Cache greift)
_status = {"zustand": "aus", "fehler": ""}


def _exe() -> Path | None:
    for p in config.LLAMA.rglob("llama-server.exe" if os.name == "nt" else "llama-server"):
        return p
    return None


def _env() -> dict:
    env = dict(os.environ)
    site = Path(sys.prefix) / "Lib" / "site-packages"
    extra = [str(site / n / "bin") for n in ("_rocm_sdk_libraries", "_rocm_sdk_core") if (site / n / "bin").exists()]
    if extra:
        env["PATH"] = os.pathsep.join(extra + [env.get("PATH", "")])
    return env


def backend() -> str:
    exe = _exe()
    if not exe:
        return ""
    if (exe.parent / "ggml-hip.dll").exists():
        return "ROCm"
    if (exe.parent / "ggml-cuda.dll").exists():
        return "CUDA"
    return "CPU"


def status() -> dict:
    s = dict(_status)
    s["backend"] = backend()
    s["modell_da"] = config.gemma_pfade()[0].exists()
    return s


def laeuft() -> bool:
    try:
        urllib.request.urlopen(URL + "/health", timeout=3).read()
        return True
    except Exception:
        return False


def _startfehler(log: Path, modell: str) -> str:
    """Fehlertext, wenn llama-server beim Start abbricht. Zu wenig Grafikspeicher bekommt einen eigenen Hinweis."""
    try:
        text = log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    if "out of memory" in text or "unable to allocate" in text:
        return (f"Zu wenig Grafikspeicher für {modell}. In den Einstellungen das Modell auf 12B oder auto stellen "
                "und andere Programme schließen, die die Grafikkarte belegen.")
    return "llama-server ist beim Start beendet worden, siehe data/llama-server.log"


def starten(kontext: int | None = None) -> None:
    """Startet llama-server, falls er noch nicht läuft. Blockiert, bis das Modell geladen ist."""
    global _proc
    if laeuft():
        _status["zustand"] = "bereit"
        return
    exe = _exe()
    wahl = config.gemma_wahl()
    gemma, mmproj = config.gemma_pfade(wahl)
    if not exe or not gemma.exists():
        _status.update(zustand="fehlt", fehler="llama.cpp oder Gemma fehlt. install.bat noch einmal starten.")
        raise RuntimeError(_status["fehler"])
    kontext = kontext or int(config.einstellungen()["allgemein"]["kontext"])
    dev = {"ROCm": ["--device", "ROCm0"], "CUDA": ["--device", "CUDA0"]}.get(backend(), [])
    # Gemma 4 denkt auf Wunsch vor der Antwort; für eine Antwort, die vorgelesen wird, ist das aus
    cmd = [str(exe), *dev, "-ngl", "99", "-m", str(gemma), "--mmproj", str(mmproj), "--reasoning", "off",
           "-c", str(kontext), "-np", "1", "--host", "127.0.0.1", "--port", str(PORT), "--no-webui",
           # Kein Prompt-Cache im Arbeitsspeicher und keine SWA-Zwischenstände: Beides kopierte vor jeder Anfrage
           # Gigabytes und machte Antworten im Test bis zu 20 s langsamer. Der Cache auf der Karte bleibt aktiv.
           "--cache-ram", "0", "--ctx-checkpoints", "0"]
    log = open(config.DATA / "llama-server.log", "w", encoding="utf-8", errors="replace")
    _status.update(zustand="startet", fehler="", modell=wahl)
    _proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=_env(), cwd=str(exe.parent),
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    for _ in range(300):
        if _proc.poll() is not None:
            log.close()
            _status.update(zustand="fehler", fehler=_startfehler(config.DATA / "llama-server.log", gemma.name))
            raise RuntimeError(_status["fehler"])
        if laeuft():
            _status["zustand"] = "bereit"
            return
        time.sleep(1)
    _status.update(zustand="fehler", fehler="Gemma ist nach 5 Minuten noch nicht geladen")
    raise RuntimeError(_status["fehler"])


def stoppen() -> None:
    global _proc
    if _proc and _proc.poll() is None:
        _proc.terminate()
        try:
            _proc.wait(20)
        except subprocess.TimeoutExpired:
            _proc.kill()
    _proc = None
    _status["zustand"] = "aus"


def fragen(content, max_tokens: int = 400, schema: dict | None = None, temperatur: float = 1.0,
           timeout: int = 600) -> tuple[str, dict]:
    """Eine Anfrage an Gemma. content: Text oder Liste mit Text- und Bildteilen (OpenAI-Format).
    Sampling nach Googles Modellkarte für Gemma 4: temperature 1.0, top_p 0.95, top_k 64."""
    if not laeuft():
        starten()
    body = {"messages": [{"role": "user", "content": content}], "max_tokens": max_tokens,
            "temperature": temperatur, "top_p": 0.95, "top_k": 64, "cache_prompt": True}
    if schema:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "antwort", "schema": schema}}
    req = urllib.request.Request(URL + "/v1/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    with _lock, sperre.KARTE:
        t = time.time()
        r = json.load(urllib.request.urlopen(req, timeout=timeout))
    info = {"sek": round(time.time() - t, 1), **r.get("usage", {}), "cache": r.get("timings", {}).get("cache_n")}
    return r["choices"][0]["message"]["content"], info


def json_fragen(content, schema: dict, **kw) -> tuple[dict, dict]:
    txt, info = fragen(content, schema=schema, **kw)
    return json.loads(txt), info


def vorwaermen(text: str) -> None:
    """Liest einen Prompt-Anfang in den Cache, damit eine spätere Frage mit demselben Anfang sofort startet."""
    if not _lock.acquire(blocking=False):
        return
    if not sperre.KARTE.acquire(blocking=False):
        _lock.release()
        return
    try:
        body = {"messages": [{"role": "user", "content": text}], "max_tokens": 1, "cache_prompt": True}
        req = urllib.request.Request(URL + "/v1/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=300).read()
    except Exception:
        pass
    finally:
        sperre.KARTE.release()
        _lock.release()
