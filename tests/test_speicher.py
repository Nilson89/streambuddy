"""Grafikspeicher der Spracherkennung: keine Attention-Karten des Encoders.

Aufruf: python -m unittest tests.test_speicher
"""
import sys
import types
import unittest
from unittest import mock

from streambuddy import hoeren


class KeinSpeicher(RuntimeError):
    pass


def falsches_torch():
    return types.SimpleNamespace(float16="float16", cuda=types.SimpleNamespace(
        OutOfMemoryError=KeinSpeicher, empty_cache=mock.Mock()))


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
