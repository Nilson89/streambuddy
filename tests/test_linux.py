"""Prüft die Linux-Wege ohne Grafikkarte und ohne Netz: Paketnamen, Mikrofonliste, Speicheranzeige.

Aufruf: python -m unittest tests.test_linux
"""
import json
import os
import subprocess
import unittest
from unittest import mock

from streambuddy import download, gpu, hoeren

# Echte Asset-Namen aus dem llama.cpp-Release b13171 (Stand 19.12.2026)
ASSETS = [
    "cudart-llama-bin-win-cuda-12.4-x64.zip", "cudart-llama-bin-win-cuda-13.5-x64.zip",
    "llama-b13171-bin-win-cuda-12.4-x64.zip", "llama-b13171-bin-win-cuda-13.5-x64.zip",
    "llama-b13171-bin-win-rocm-10.0-x64.zip", "cudart-llama-b13171-bin-ubuntu-cuda-12.8-x64.tar.gz",
    "cudart-llama-b13171-bin-ubuntu-cuda-13.5-x64.tar.gz", "llama-b13171-bin-ubuntu-cuda-12.8-x64.tar.gz",
    "llama-b13171-bin-ubuntu-cuda-13.5-x64.tar.gz", "llama-b13171-bin-ubuntu-cuda-13.5-arm64.tar.gz",
    "llama-b13171-bin-ubuntu-rocm-10.0-x64.tar.gz", "llama-b13171-bin-ubuntu-vulkan-x64.tar.gz",
    "llama-b13171-bin-ubuntu-x64.tar.gz",
]


def treffer(art, windows):
    import re
    return [sorted(n for n in ASSETS if re.search(m, n)) for m in download.muster(art, windows)]


class Pakete(unittest.TestCase):
    def test_linux_cuda_nimmt_ubuntu_cuda12_und_cudart(self):
        self.assertEqual(treffer("cuda", False), [["llama-b13171-bin-ubuntu-cuda-12.8-x64.tar.gz"],
                                                  ["cudart-llama-b13171-bin-ubuntu-cuda-12.8-x64.tar.gz"]])

    def test_linux_rocm_nimmt_ubuntu_rocm(self):
        self.assertEqual(treffer("rocm", False), [["llama-b13171-bin-ubuntu-rocm-10.0-x64.tar.gz"]])

    def test_windows_unveraendert(self):
        self.assertEqual(treffer("cuda", True), [["llama-b13171-bin-win-cuda-12.4-x64.zip"],
                                                 ["cudart-llama-bin-win-cuda-12.4-x64.zip"]])
        self.assertEqual(treffer("rocm", True), [["llama-b13171-bin-win-rocm-10.0-x64.zip"]])


@unittest.skipIf(os.name == "nt", "nur Linux")
class Mikrofon(unittest.TestCase):
    def test_pactl_liste_monitor_am_ende(self):
        aus = ("63\talsa_output.pci.monitor\tPipeWire\ts32le 2ch 48000Hz\tSUSPENDED\n"
               "64\talsa_input.usb-RODE_PodMic\tPipeWire\ts16le 1ch 48000Hz\tRUNNING\n")
        with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, aus, "")):
            self.assertEqual(hoeren.mikrofone(), ["alsa_input.usb-RODE_PodMic", "alsa_output.pci.monitor"])

    def test_ohne_pactl_leere_liste(self):
        with mock.patch("subprocess.run", side_effect=FileNotFoundError):
            self.assertEqual(hoeren.mikrofone(), [])

    def test_eingang_pulse(self):
        self.assertEqual(hoeren._eingang("alsa_input.x"), ["-f", "pulse", "-i", "alsa_input.x"])


@unittest.skipIf(os.name == "nt", "nur Linux")
class Bibliotheken(unittest.TestCase):
    def test_cudart_ordner_steht_im_pfad(self):
        import tempfile
        from pathlib import Path
        from streambuddy import config, llm
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for f in ("llama-b13171/llama-server", "llama-b13171/libggml-cuda.so",
                      "cudart-llama-b13171-bin-ubuntu-cuda-12.8-x64/libcudart.so.12"):
                (d / f).parent.mkdir(parents=True, exist_ok=True)
                (d / f).write_bytes(b"")
            with mock.patch.object(config, "LLAMA", d):
                pfad = llm._env()["LD_LIBRARY_PATH"].split(os.pathsep)
        self.assertIn(str(d / "llama-b13171"), pfad)
        self.assertIn(str(d / "cudart-llama-b13171-bin-ubuntu-cuda-12.8-x64"), pfad)


@unittest.skipIf(os.name == "nt", "nur Linux")
class AufnahmeStart(unittest.TestCase):
    def test_start_ist_ende_minus_laenge(self):
        # Linux kennt kein Anlegedatum: getctime ist dort das Ende der Aufnahme, der Chat läge um ihre Länge daneben
        import tempfile
        import time
        from pathlib import Path
        from streambuddy import cutter
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "aufnahme.mkv"
            f.write_bytes(b"x")
            ende = time.time() - 100
            os.utime(f, (ende, ende))
            self.assertAlmostEqual(cutter.aufnahme_start(f, 3600.0), ende - 3600.0, delta=1.0)

    def test_chat_landet_an_der_richtigen_stelle(self):
        import tempfile
        import time
        from pathlib import Path
        from streambuddy import cutter
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            f = d / "aufnahme.mkv"
            f.write_bytes(b"x")
            ende = time.time() - 100
            os.utime(f, (ende, ende))
            # Stream 30 s nach der Aufnahme gestartet, Nachricht 600 s nach Streamstart: in der Aufnahme bei 630 s
            (d / "sitzung.json").write_text(json.dumps({"start": ende - 3600.0 + 30.0, "test": False}))
            (d / "chat.jsonl").write_text(json.dumps({"t": 600.0, "user": "pixelwelt", "msg": "LUL"}) + "\n")
            t, user, _ = cutter.chat_laden(d, f, 3600.0)[0]
            self.assertAlmostEqual(t, 630.0, delta=1.0)
            self.assertEqual(user, "pixelwelt")


@unittest.skipIf(os.name == "nt", "nur Linux")
class Speicher(unittest.TestCase):
    def test_nvidia_smi_karte_mit_meistem_speicher(self):
        aus = "512, 8192, 3\n20480, 32607, 87\n"
        with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, aus, "")):
            self.assertEqual(gpu._linux_lesen(), {"belegt_gb": 20.0, "gesamt_gb": 31.8, "auslastung": 87})

    def test_rocm_smi_wenn_kein_nvidia(self):
        roc = json.dumps({"card0": {"VRAM Total Memory (B)": str(32 * 2 ** 30),
                                    "VRAM Total Used Memory (B)": str(21 * 2 ** 30), "GPU use (%)": "64"},
                          "system": {"Driver version": "6.16.6"}})

        def lauf(cmd, **kw):
            if cmd[0] == "nvidia-smi":
                raise FileNotFoundError
            return subprocess.CompletedProcess(cmd, 0, roc, "")
        with mock.patch("subprocess.run", side_effect=lauf):
            self.assertEqual(gpu._linux_lesen(), {"belegt_gb": 21.0, "gesamt_gb": 32.0, "auslastung": 64})


if __name__ == "__main__":
    unittest.main()
