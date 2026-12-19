"""Fortsetzen nach Absturz: eine Live-Sitzung ohne Ende von vor unter 2 h wird wieder eingelesen.

Aufruf: python -m unittest tests.test_fortsetzen
"""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from streambuddy import config, sitzung


class Fortsetzen(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = mock.patch.object(config, "SITZUNGEN", Path(self.tmp.name))
        self.p.start()

    def tearDown(self):
        self.p.stop()
        self.tmp.cleanup()

    def alte_sitzung(self, id_="2026-12-19_20-00-00", ende=None, test=False, alter_s=600):
        o = config.SITZUNGEN / id_
        (o / "audio").mkdir(parents=True)
        start = time.time() - alter_s - 3600
        (o / "sitzung.json").write_text(json.dumps({"id": id_, "titel": "Valheim", "start": start, "ende": ende,
                                                    "aufnahme": None, "test": test}))
        (o / "transkript.jsonl").write_text('{"t": 10.0, "text": "Ich mache ein Budweiser auf."}\n'
                                            '{"t": 3000.0, "text": "Wir bauen ein Floß."}\n{"t": 30')   # halbe Zeile
        (o / "chat.jsonl").write_text('{"t": 12.0, "user": "pixelwelt", "msg": "Prost!"}\n')
        (o / "antworten.jsonl").write_text('{"id": 7, "user": "pixelwelt", "frage": "x", "antwort": "y"}\n')
        alt = time.time() - alter_s
        for f in o.glob("*"):
            os.utime(f, (alt, alt))
        return o

    def test_abgebrochen_wird_fortgesetzt(self):
        o = self.alte_sitzung()
        s = sitzung.Sitzung()
        self.assertEqual(s.id, o.name)
        self.assertEqual([e["t"] for e in s.transkript], [10.0, 3000.0])   # halbe Zeile übersprungen
        self.assertEqual(s.chat[0]["user"], "pixelwelt")
        self.assertGreater(s.jetzt(), 4000)                               # Streamzeit läuft weiter
        self.assertEqual(json.loads((o / "sitzung.json").read_text())["fortgesetzt"], 1)

    def test_halbe_zeile_wird_aus_der_datei_entfernt(self):
        # sonst hängt die erste neue Zeile an der halben, und der Cutter scheitert später an der Datei
        o = self.alte_sitzung()
        s = sitzung.Sitzung()
        s._anhaengen("transkript.jsonl", {"t": 4100.0, "text": "Weiter geht es."})
        zeilen = [json.loads(z) for z in (o / "transkript.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([z["t"] for z in zeilen], [10.0, 3000.0, 4100.0])

    def test_neue_zeilen_stehen_hinter_den_alten(self):
        # die Quelle zählt nach dem Neustart wieder ab 0; im Transkript muss es mit der Streamzeit weitergehen
        self.alte_sitzung()
        s = sitzung.Sitzung()
        s.e["cohost"]["mikrofon"] = "testmikro"
        laut = sitzung.np.full(16000, 0.5, dtype=sitzung.np.float32)
        with mock.patch.object(sitzung.hoeren, "mithoeren", return_value=iter([(0.0, laut)])), \
                mock.patch.object(sitzung.hoeren, "transkribieren",
                                  return_value=[{"start": 2.0, "ende": 4.0, "text": "Da bin ich wieder."}]):
            s._mithoeren()
        self.assertEqual(s.transkript[-1]["text"], "Da bin ich wieder.")
        self.assertGreater(s.transkript[-1]["t"], 4000)
        self.assertEqual([e["t"] for e in s.transkript], sorted(e["t"] for e in s.transkript))

    def test_neue_sitzung_zaehlt_wie_bisher_ab_null(self):
        s = sitzung.Sitzung()
        s.e["cohost"]["mikrofon"] = "testmikro"
        laut = sitzung.np.full(16000, 0.5, dtype=sitzung.np.float32)
        with mock.patch.object(sitzung.hoeren, "mithoeren", return_value=iter([(0.0, laut)])), \
                mock.patch.object(sitzung.hoeren, "transkribieren",
                                  return_value=[{"start": 2.0, "ende": 4.0, "text": "Hallo."}]):
            s._mithoeren()
        self.assertEqual(s.transkript[-1]["t"], 2.0)

    def test_abwaehlen_startet_neue_sitzung(self):
        o = self.alte_sitzung()
        self.assertEqual(sitzung.abgebrochen_info()["id"], o.name)
        self.assertEqual(sitzung.abgebrochen_info()["titel"], "Valheim")
        self.assertNotEqual(sitzung.Sitzung(fortsetzen=False).id, o.name)

    def test_sauber_beendet_neue_sitzung(self):
        o = self.alte_sitzung(ende=time.time() - 600)
        self.assertNotEqual(sitzung.Sitzung().id, o.name)

    def test_zu_alt_neue_sitzung(self):
        o = self.alte_sitzung(alter_s=3 * 3600)
        self.assertNotEqual(sitzung.Sitzung().id, o.name)

    def test_testlauf_nie_fortsetzen(self):
        o = self.alte_sitzung(test=True)
        self.assertIsNone(sitzung.abgebrochen())
        self.assertNotEqual(sitzung.Sitzung().id, o.name)

    def test_testlauf_mit_datei_setzt_nichts_fort(self):
        o = self.alte_sitzung()
        self.assertNotEqual(sitzung.Sitzung(quelle_datei="aufnahme.mkv").id, o.name)


if __name__ == "__main__":
    unittest.main()
