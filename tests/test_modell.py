"""Modellwahl Gemma 4: 31B ab 32 GB Grafikspeicher, sonst 12B; die Einstellung überstimmt "auto".

Aufruf: python -m unittest tests.test_modell
"""
import unittest
from unittest import mock

from streambuddy import config


class Modellwahl(unittest.TestCase):
    def wahl(self, modell, gb):
        e = config.einstellungen()
        e["allgemein"]["modell"] = modell
        with mock.patch.object(config, "einstellungen", return_value=e):
            return config.gemma_wahl(gb)

    def test_auto_nach_speicher(self):
        self.assertEqual(self.wahl("auto", 32.0), "31b")
        self.assertEqual(self.wahl("auto", 31.9), "31b")     # 32 GB-Karten melden etwas weniger
        self.assertEqual(self.wahl("auto", 24.0), "12b")
        self.assertEqual(self.wahl("auto", 16.0), "12b")
        self.assertEqual(self.wahl("auto", 0), "12b")

    def test_einstellung_ueberstimmt(self):
        self.assertEqual(self.wahl("12b", 32.0), "12b")
        self.assertEqual(self.wahl("31b", 16.0), "31b")

    def test_pfade_gehoeren_zusammen(self):
        for k, m in config.GEMMA_MODELLE.items():
            g, mm = config.gemma_pfade(k)
            self.assertEqual(g.name, m["datei"])
            self.assertEqual(mm.name, m["mmproj"])
            self.assertIn("gemma-4", m["repo"])


class KarteNurEinmalFragen(unittest.TestCase):
    def test_auto_fragt_die_karte_einmal(self):
        # die Oberfläche ruft den Status alle 1,5 s ab; jede Abfrage der Karte ist ein eigener Python-Prozess
        from streambuddy import geraet
        e = config.einstellungen()
        e["allgemein"]["modell"] = "auto"
        karten = {"hip": False, "geraete": [{"index": 0, "name": "Testkarte", "gb": 15.9, "integriert": False}]}
        with mock.patch.object(config, "einstellungen", return_value=e), \
                mock.patch.dict(config._karte, {"gb": None, "wieder": 0.0}), \
                mock.patch.object(geraet, "list_devices", return_value=karten) as fragen:
            self.assertEqual([config.gemma_wahl() for _ in range(5)], ["12b"] * 5)
            self.assertEqual(fragen.call_count, 1)

    def test_gescheiterte_abfrage_wartet_30_sekunden(self):
        from streambuddy import geraet
        e = config.einstellungen()
        e["allgemein"]["modell"] = "auto"
        gut = {"hip": False, "geraete": [{"index": 0, "name": "Testkarte", "gb": 31.8, "integriert": False}]}
        with mock.patch.object(config, "einstellungen", return_value=e), \
                mock.patch.dict(config._karte, {"gb": None, "wieder": 0.0}), \
                mock.patch.object(geraet, "list_devices", side_effect=[RuntimeError("Treiber"), gut]) as fragen:
            self.assertEqual([config.gemma_wahl() for _ in range(3)], ["12b"] * 3)
            self.assertEqual(fragen.call_count, 1)             # nicht bei jedem Statusabruf neu
            config._karte["wieder"] = 0.0                      # 30 Sekunden später
            self.assertEqual(config.gemma_wahl(), "31b")


class Startfehler(unittest.TestCase):
    def fehler(self, log_text):
        import tempfile
        from pathlib import Path
        from streambuddy import llm
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "llama-server.log"
            p.write_text(log_text, encoding="utf-8")
            return llm._startfehler(p, "gemma-4-31B_q4_0-it.gguf")

    def test_zu_wenig_speicher(self):
        # so steht es im Log, wenn das 31B auf einer 16-GB-Karte startet
        t = self.fehler("E ggml_backend_cuda_buffer_type_alloc_buffer: allocating 16818.28 MiB on device 0: "
                        "cudaMalloc failed: out of memory\nE llama_model_load: error loading model: unable to "
                        "allocate CUDA0 buffer\n")
        self.assertIn("Zu wenig Grafikspeicher", t)
        self.assertIn("12B", t)

    def test_anderer_fehler(self):
        self.assertIn("siehe data/llama-server.log", self.fehler("E something else\n"))


if __name__ == "__main__":
    unittest.main()
