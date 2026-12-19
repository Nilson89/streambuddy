"""Grafikspeicher der Spracherkennung: keine Attention-Karten des Encoders, bei vollem Speicher kleinere Blöcke.

Aufruf: python -m unittest tests.test_speicher
"""
import sys
import types
import unittest
from unittest import mock

import numpy as np

from streambuddy import hoeren


class KeinSpeicher(RuntimeError):
    pass


def falsches_torch():
    return types.SimpleNamespace(float16="float16", cuda=types.SimpleNamespace(
        OutOfMemoryError=KeinSpeicher, empty_cache=mock.Mock()))


class Whisper:
    """Steht für die Pipeline: reicht der Speicher nur für `passt` Blöcke auf einmal, bricht sie darüber ab."""

    def __init__(self, passt):
        self.passt, self.versuche = passt, []

    def __call__(self, ton, batch_size, **kw):
        self.versuche.append(batch_size)
        if batch_size > self.passt:
            raise KeinSpeicher("CUDA out of memory")
        return {"chunks": [{"timestamp": (0.0, 1.5), "text": " Hallo zusammen."}]}


class Speicher(unittest.TestCase):
    def lauf(self, passt, **kw):
        torch, w = falsches_torch(), Whisper(passt)
        with mock.patch.dict(sys.modules, {"torch": torch}), mock.patch.object(hoeren, "_modell", return_value=w), \
                mock.patch.object(hoeren, "_sprache", return_value="de"):
            try:
                return hoeren.transkribieren(np.zeros(16000, dtype=np.float32), **kw), w, torch
            except RuntimeError as ex:
                return ex, w, torch

    def test_voller_speicher_kleinere_bloecke(self):
        seg, w, torch = self.lauf(passt=2)
        self.assertEqual(w.versuche, [8, 4, 2])
        self.assertEqual(seg, [{"start": 0.0, "ende": 1.5, "text": "Hallo zusammen."}])

    def test_genug_speicher_ein_versuch(self):
        _, w, _ = self.lauf(passt=8)
        self.assertEqual(w.versuche, [8])

    def test_speicher_wird_danach_freigegeben(self):
        _, _, torch = self.lauf(passt=8)
        self.assertEqual(torch.cuda.empty_cache.call_count, 1)
        _, _, torch = self.lauf(passt=2)
        self.assertEqual(torch.cuda.empty_cache.call_count, 3)      # nach jedem Versuch, auch dem gescheiterten

    def test_reicht_es_gar_nicht_klarer_fehler(self):
        ex, w, _ = self.lauf(passt=0, batch=4)
        self.assertEqual(w.versuche, [4, 2, 1])
        self.assertIsInstance(ex, RuntimeError)
        self.assertNotIsInstance(ex, KeinSpeicher)
        self.assertIn("Grafikspeicher", str(ex))


class EncoderKarten(unittest.TestCase):
    def test_encoder_gibt_keine_karten_aus(self):
        args, kwargs = hoeren._ohne_encoder_karten(None, ("ton",), {"output_attentions": True, "return_dict": True})
        self.assertEqual(args, ("ton",))
        self.assertEqual(kwargs, {"output_attentions": False, "return_dict": True})

    def test_wird_beim_laden_am_encoder_angemeldet(self):
        pipe = mock.Mock()
        transformers = types.SimpleNamespace(pipeline=mock.Mock(return_value=pipe))
        with mock.patch.dict(sys.modules, {"torch": falsches_torch(), "transformers": transformers}), \
                mock.patch.object(hoeren, "_asr", None):
            hoeren._modell()
        pipe.model.get_encoder.return_value.register_forward_pre_hook.assert_called_once_with(
            hoeren._ohne_encoder_karten, with_kwargs=True)


if __name__ == "__main__":
    unittest.main()
