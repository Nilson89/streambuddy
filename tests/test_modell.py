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


if __name__ == "__main__":
    unittest.main()
