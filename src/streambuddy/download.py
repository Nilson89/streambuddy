"""Lädt Programme und Modelle (einmalig, etwa 20 GB). Aufruf: python -m streambuddy.download rocm|cuda

- llama.cpp (MIT) als fertiges Windows-Paket von GitHub, passend zur Grafikkarte
- Gemma 3 27B QAT 4 Bit von ggml-org (Gemma Terms of Use), versteht Text und Bilder
- Whisper large-v3-turbo von OpenAI (MIT) für die Spracherkennung
- eine deutsche Piper-Stimme (Thorsten, CC0), weitere lädt die Oberfläche bei Bedarf

Unter Linux kommt statt des Windows-Pakets das llama.cpp-Paket für Ubuntu (tar.gz).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

from . import config, stimmen

LLAMA_TAG = "b13171"   # getestet mit der Radeon AI PRO R9700
GEMMA_REPO = "ggml-org/gemma-3-27b-it-qat-GGUF"
GEMMA_DATEIEN = [("gemma-3-27b-it-qat-Q4_0.gguf", config.GEMMA), ("mmproj-model-f16-27B.gguf", config.GEMMA_MMPROJ)]


def _laden(url: str, ziel: Path) -> None:
    print(f"  {url.rsplit('/', 1)[-1]}")
    req = urllib.request.Request(url, headers={"User-Agent": "streambuddy-installer"})
    with urllib.request.urlopen(req) as r, open(ziel, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)


def muster(art: str, windows: bool) -> list[str]:
    """Paketnamen im llama.cpp-Release. Unter Linux gibt es die Pakete für Ubuntu, sie laufen auch auf anderen
    aktuellen Distributionen (getestet auf CachyOS)."""
    if windows:
        return [r"bin-win-rocm-[\d.]+-x64\.zip$"] if art == "rocm" else \
            [r"^llama-.*bin-win-cuda-12[\d.]*-x64\.zip$", r"^cudart-llama-bin-win-cuda-12[\d.]*-x64\.zip$"]
    # Unter Linux bringt das cudart-Paket die CUDA-Bibliotheken mit, dann braucht es kein CUDA Toolkit
    return [r"^llama-.*bin-ubuntu-rocm-[\d.]+-x64\.tar\.gz$"] if art == "rocm" else \
        [r"^llama-.*bin-ubuntu-cuda-12[\d.]*-x64\.tar\.gz$", r"^cudart-llama-.*bin-ubuntu-cuda-12[\d.]*-x64\.tar\.gz$"]


def _auspacken(paket: Path, ziel: Path) -> None:
    if paket.name.endswith(".zip"):
        with zipfile.ZipFile(paket) as f:
            f.extractall(ziel)
    else:
        with tarfile.open(paket) as f:
            f.extractall(ziel, filter="data")


def llama(art: str) -> None:
    exe = list(config.LLAMA.rglob("llama-server.exe" if os.name == "nt" else "llama-server"))
    marker = config.LLAMA / "version.txt"
    if exe and marker.exists() and marker.read_text().strip() == f"{LLAMA_TAG}-{art}":
        print(f"- llama.cpp {LLAMA_TAG} ({art}) ist schon da")
        return
    print(f"- llama.cpp {LLAMA_TAG} für {art.upper()}")
    api = f"https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/{LLAMA_TAG}"
    rel = json.load(urllib.request.urlopen(urllib.request.Request(api, headers={"User-Agent": "streambuddy-installer"})))
    namen = {a["name"]: a["browser_download_url"] for a in rel["assets"]}
    shutil.rmtree(config.LLAMA, ignore_errors=True)
    config.LLAMA.mkdir(parents=True)
    for m in muster(art, os.name == "nt"):
        treffer = sorted(n for n in namen if re.search(m, n))
        if not treffer:
            raise RuntimeError(f"Kein passendes llama.cpp-Paket ({m}) im Release {LLAMA_TAG}")
        z = config.LLAMA / treffer[-1]
        _laden(namen[treffer[-1]], z)
        _auspacken(z, config.LLAMA)
        z.unlink()
    marker.write_text(f"{LLAMA_TAG}-{art}")


def gemma() -> None:
    from huggingface_hub import hf_hub_download

    for datei, ziel in GEMMA_DATEIEN:
        if ziel.exists():
            print(f"- {ziel.name} ist schon da")
            continue
        print(f"- {ziel.name} (von {GEMMA_REPO})")
        p = Path(hf_hub_download(GEMMA_REPO, datei, local_dir=config.MODELS / ".hf"))
        p.replace(ziel)
    shutil.rmtree(config.MODELS / ".hf", ignore_errors=True)


def whisper() -> None:
    from huggingface_hub import snapshot_download

    print(f"- {config.WHISPER}")
    snapshot_download(config.WHISPER, allow_patterns=["*.json", "*.safetensors", "*.txt"])


def main() -> int:
    art = sys.argv[1] if len(sys.argv) > 1 else "rocm"
    config.ensure_dirs()
    frei = shutil.disk_usage(config.DATA).free / 2 ** 30
    print(f"Ziel: {config.DATA} ({frei:.0f} GB frei)")
    if frei < 25:
        print("Achtung: unter 25 GB frei. Programme und Modelle brauchen etwa 20 GB.")
    llama(art)
    gemma()
    whisper()
    print("- Stimme Thorsten")
    stimmen.laden("de_DE-thorsten-high")
    shutil.rmtree(config.STIMMEN / ".hf", ignore_errors=True)
    print("Fertig.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
