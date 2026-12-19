"""Gedächtnis über die 150.000 Zeichen hinaus: eine Frage zu Minute 10 eines langen Streams findet ihre Stelle.

Aufruf: python -m unittest tests.test_gedaechtnis
"""
import threading
import unittest

from streambuddy import gedaechtnis
from streambuddy.sitzung import MAX_KONTEXT_ZEICHEN, Sitzung, hms


def lange_sitzung(stunden: float = 5.0) -> Sitzung:
    s = Sitzung.__new__(Sitzung)     # ohne Ordner und Threads, nur der Prompt-Teil
    s.lock = threading.Lock()
    s.chat = []
    s.e = {"allgemein": {"streamer": "Michel", "sprache": "de"},
           "cohost": {"persona": "Du bist {name} bei {streamer}.", "name": "Chibi", "laenge": "kurz",
                      "tabus": "Politik"}}
    zeilen, t = [], 0.0
    while t < stunden * 3600:
        zeilen.append({"t": t, "text": f"Wir laufen weiter durch den Sumpf und sammeln Holz, Runde {int(t)}."})
        t += 6
    zeilen[100] = {"t": 600.0, "text": "Ich habe heute ein schönes Budweiser aufgemacht."}
    s.transkript = zeilen
    return s


class Gedaechtnis(unittest.TestCase):
    def test_frage_zu_minute_zehn_findet_die_stelle(self):
        s = lange_sitzung()
        teil = s._transkript_teil("Welches Bier hat Michel aufgemacht?")
        self.assertIn("Budweiser", teil)
        self.assertIn("[0:10:00]", teil)

    def test_auszug_bleibt_klein(self):
        s = lange_sitzung()
        teil = s._transkript_teil("Welches Bier hat Michel aufgemacht?")
        self.assertLess(len(teil), MAX_KONTEXT_ZEICHEN // 3)

    def test_letzte_zehn_minuten_immer_dabei(self):
        s = lange_sitzung()
        teil = s._transkript_teil("Welches Bier hat Michel aufgemacht?")
        self.assertIn(f"[{hms(s.transkript[-1]['t'])}]", teil)

    def test_kurzer_stream_unveraendert_ganz(self):
        s = lange_sitzung(stunden=0.5)
        teil = s._transkript_teil("Welches Bier?")
        self.assertIn("STREAM BISHER:\n", teil)
        self.assertEqual(teil.count("\n[") , len(s.transkript))

    def test_kleiner_kontext_schaltet_frueher_um(self):
        # 16k Kontext: 60 Minuten Dauerreden (rund 45.000 Zeichen) passen nicht mehr ganz, bei 64k schon
        s = lange_sitzung(stunden=1.0)
        s.e["allgemein"]["kontext"] = 65536
        self.assertIn("STREAM BISHER:\n", s._transkript_teil("Welches Bier hat Michel aufgemacht?"))
        s.e["allgemein"]["kontext"] = 16384
        teil = s._transkript_teil("Welches Bier hat Michel aufgemacht?")
        self.assertIn("Auszüge", teil)
        self.assertIn("Budweiser", teil)
        self.assertLessEqual(len(teil), gedaechtnis.platz(16384, MAX_KONTEXT_ZEICHEN) + 2000)   # mit Persona

    def test_platz_nach_kontext(self):
        self.assertEqual(gedaechtnis.platz(65536, 150_000), 137_579)   # 150.000 Zeichen wären 64.500 Token
        self.assertEqual(gedaechtnis.platz(16384, 150_000), 29_444)
        self.assertEqual(gedaechtnis.platz(262144, 150_000), 150_000)  # nie mehr als bisher

    def test_auszug_haelt_die_grenze(self):
        s = lange_sitzung()
        kurz = gedaechtnis.auszug(s.transkript, "Sumpf Holz Runde sammeln laufen", hms, 9000)
        self.assertLessEqual(len(kurz), 9000)
        self.assertIn(f"[{hms(s.transkript[-1]['t'])}]", kurz)        # die letzten Minuten bleiben

    def test_bm25_ordnet_nach_treffer(self):
        p = gedaechtnis.bm25([["holz", "sumpf"], ["budweiser", "bier"], ["holz"]], ["budweiser"])
        self.assertEqual(max(range(3), key=lambda i: p[i]), 1)
        self.assertEqual(p[0], 0.0)


if __name__ == "__main__":
    unittest.main()
