"""Spracherkennung mit Whisper large-v3-turbo. Es gibt genau ein Modell im Prozess, das Co-Host und
Cutter gemeinsam nutzen. Zwei Kopien hätten zusammen mit Gemma den Grafikspeicher gesprengt.
"""
from __future__ import annotations

import re
import subprocess
import threading
from pathlib import Path
from typing import Iterator

import numpy as np

from . import config, sperre

SR = 16000
# Ton über das Netzwerk: OBS auf einem anderen PC streamt an StreamBuddy (rtmp://<IP dieses PCs>/live, Schlüssel
# streambuddy). Für Dual-PC-Setups oder wenn die KI-Karte in einem eigenen Rechner steckt.
NETZWERK = "netzwerk"
RTMP_PORT = 1935
_asr = None
_lock = threading.Lock()


def _ohne_encoder_karten(modul, args, kwargs):
    """Für Wort-Zeitstempel lässt transformers alle Attention-Karten ausgeben, auch die des Encoders. Gebraucht
    werden nur die des Decoders. Die des Encoders sind 32 Schichten x 20 Köpfe x 1500 x 1500 Werte je 30 Sekunden
    Ton (2,7 GB) und bleiben bis zum Ende im Grafikspeicher: 8 GB für einen Ausschnitt von 36 Sekunden."""
    kwargs["output_attentions"] = False
    return args, kwargs


def _modell():
    global _asr
    if _asr is None:
        import torch
        from transformers import pipeline

        _asr = pipeline("automatic-speech-recognition", model=config.WHISPER, dtype=torch.float16, device="cuda:0")
        _asr.model.get_encoder().register_forward_pre_hook(_ohne_encoder_karten, with_kwargs=True)
    return _asr


def _sprache() -> str:
    return config.einstellungen()["allgemein"]["sprache"]


def schleife(txt: str) -> bool:
    """Whisper-Schleifen wie "Ja. Ja. Ja. Ja." erkennen."""
    w = re.findall(r"\w+", txt.lower())
    return len(w) >= 6 and len(set(w)) <= max(2, len(w) // 4)


def _sauber(seg: list[dict]) -> list[dict]:
    raus, letzte = [], None
    for s in seg:
        t = s["text"].strip().lower()
        if not t or t == letzte or schleife(t) or re.fullmatch(r"(untertitel.*|vielen dank\.?|\.+|thank you\.?)", t):
            continue
        raus.append(s)
        letzte = t
    return raus


def transkribieren(pcm: np.ndarray, woerter: bool = False, batch: int = 8) -> list[dict]:
    """Liefert Abschnitte (oder mit woerter=True einzelne Wörter) mit start, ende, text in Sekunden.
    Reicht der Grafikspeicher nicht, läuft es mit halb so vielen Blöcken auf einmal noch einmal. Das dauert länger,
    und Whisper hört dabei einzelne Stellen anders (gemessen: 1 bis 2 von 129 Abschnitten). Danach gibt PyTorch den
    Speicher wieder frei, den es sonst für später behält: Gemma und der Video-Encoder brauchen ihn."""
    import torch

    while True:
        try:
            with _lock, sperre.KARTE:
                out = _modell()({"raw": pcm, "sampling_rate": SR}, return_timestamps="word" if woerter else True,
                                chunk_length_s=30, batch_size=batch,
                                generate_kwargs={"language": _sprache(), "task": "transcribe"})
            break
        except torch.cuda.OutOfMemoryError:
            if batch <= 1:
                raise RuntimeError("Zu wenig freier Grafikspeicher für die Spracherkennung (Whisper). Andere Programme "
                                   "schließen, die die Grafikkarte belegen, oder den Kontext für Gemma kleiner "
                                   "stellen.") from None
            batch //= 2
        finally:
            torch.cuda.empty_cache()
    seg = []
    for ch in out["chunks"]:
        a, e = ch["timestamp"]
        if a is None:
            continue
        seg.append({"start": float(a), "ende": float(e if e is not None else a + 1.0), "text": ch["text"].strip()})
    return seg if woerter else _sauber(seg)


def audio_laden(pfad: Path | str, start: float = 0.0, dauer: float | None = None) -> np.ndarray:
    """Tonspur als 16 kHz mono float32 (über ffmpeg, damit auch MKV aus OBS geht)."""
    cmd = ["ffmpeg", "-v", "error", "-nostdin"]
    if start:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", str(pfad)]
    if dauer:
        cmd += ["-t", f"{dauer:.3f}"]
    cmd += ["-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    r = subprocess.run(cmd, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        raise RuntimeError(f"Ton nicht lesbar: {r.stderr.decode(errors='replace')[-300:]}")
    return np.frombuffer(r.stdout, dtype=np.float32).copy()


def mikrofone() -> list[str]:
    """Audio-Eingänge (DirectShow), wie OBS und ffmpeg sie sehen."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return re.findall(r'"([^"]+)" \(audio\)', r.stderr)


def mithoeren(geraet: str, block: int = 15, stop: threading.Event | None = None) -> Iterator[tuple[float, np.ndarray]]:
    """Liest das Mikrofon (oder mit geraet=NETZWERK den Ton eines OBS-Streams) in Blöcken von `block` Sekunden.
    Liefert (Sekunden seit Start, Audio)."""
    import time

    netz = geraet == NETZWERK
    n, t, t0 = block * SR * 4, 0.0, time.time()
    while not (stop and stop.is_set()):
        if netz:
            quelle = ["-listen", "1", "-i", f"rtmp://0.0.0.0:{RTMP_PORT}/live/streambuddy", "-vn"]
        else:
            quelle = ["-f", "dshow", "-i", f"audio={geraet}"]
        p = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", *quelle, "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                             stdout=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if stop:   # beim Stoppen ffmpeg sofort beenden, auch wenn es noch auf OBS wartet (gibt den Port frei)
            threading.Thread(target=lambda p=p: (stop.wait(), p.kill()), daemon=True).start()
        try:
            while not (stop and stop.is_set()):
                roh = p.stdout.read(n)
                if len(roh) < n:
                    break
                if netz:   # Lücken (OBS kurz weg) nicht wegzählen: Zeit nach der Uhr
                    t = max(0.0, time.time() - t0 - block)
                yield t, np.frombuffer(roh, dtype=np.float32).copy()
                t += block
        finally:
            p.kill()
        if not netz:
            break
        if stop:   # OBS hat aufgehört zu senden: neu lauschen
            stop.wait(1)
        else:
            time.sleep(1)


def aus_datei(pfad: Path | str, block: int = 15, tempo: float = 1.0,
              stop: threading.Event | None = None) -> Iterator[tuple[float, np.ndarray]]:
    """Wie mithoeren, aber aus einer Aufnahme (zum Testen ohne Stream). tempo 4 = viermal so schnell."""
    import time

    pcm = audio_laden(pfad)
    t0 = time.time()
    for i in range(0, len(pcm) - block * SR, block * SR):
        if stop and stop.is_set():
            break
        t = i / SR
        warten = (t + block) / tempo - (time.time() - t0)
        if warten > 0:
            time.sleep(warten)
        yield t, pcm[i:i + block * SR]


def wachhalten(stop: threading.Event, takt: float = 2.0) -> None:
    """Hält die Grafikkarte während des Streams wach.

    Nach rund 10 bis 20 Sekunden ohne Arbeit geht die Karte in einen Stromsparzustand. Die nächste Anfrage an
    Gemma brauchte dann im Test 4 bis 5 statt gut 1 Sekunde. Eine winzige Rechnung alle 2 Sekunden verhindert das.
    """
    import torch

    x = torch.ones(256, 256, device="cuda:0", dtype=torch.float16)
    while not stop.wait(takt):
        try:
            (x @ x).sum().item()
        except Exception:
            return

