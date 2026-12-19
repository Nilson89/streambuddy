"""Gedächtnis des Co-Hosts: zur Frage die passenden Stellen aus dem ganzen Stream holen.

Bisher ging bei jeder Frage das ganze Transkript mit, abgeschnitten bei 150.000 Zeichen (bei meinen drei Streams
wären das 3 bis 3,5 Stunden). Danach fiel der Anfang raus, und weil sich der Anfang des Prompts mit jeder Zeile
verschob, griff der Cache nicht mehr. Hier geht nur mit, was zur Frage passt (Stichwortsuche nach BM25 über
Minuten-Fenster), plus die letzten zehn Minuten. Das reicht für jede Streamlänge und passt auch in einen kleinen
Kontext.

Ohne neue Abhängigkeit: BM25 sind ein paar Zeilen.
"""
from __future__ import annotations

import math
import re
from collections import Counter

FENSTER = 60          # Sekunden pro Suchfenster
TREFFER = 8           # so viele Fenster kommen zur Frage mit (dazu je ein Nachbar davor und danach)
ZULETZT = 600         # die letzten zehn Minuten immer

_STOP = set("der die das und ist ein eine einen einem dem den des zu im in am an auf aus mit von für was wer wie wo "
            "wann welche welcher welches hat haben hatte er sie es ich du wir ihr man nicht noch auch nur so ja nee "
            "ne denn mal dann laut stream heute the and you".split())


def woerter(text: str) -> list[str]:
    return [w for w in re.findall(r"\w+", text.lower()) if len(w) > 2 and w not in _STOP]


def bm25(docs: list[list[str]], frage: list[str], k1: float = 1.5, b: float = 0.75) -> list[float]:
    n = len(docs)
    if not n:
        return []
    avg = sum(len(d) for d in docs) / n or 1.0
    df = Counter(w for d in docs for w in set(d))
    tf = [Counter(d) for d in docs]
    out = []
    for d, c in zip(docs, tf):
        s = 0.0
        for w in frage:
            if w not in c:
                continue
            idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
            s += idf * c[w] * (k1 + 1) / (c[w] + k1 * (1 - b + b * len(d) / avg))
        out.append(s)
    return out


def auszug(transkript: list[dict], frage: str, hms) -> str:
    """Die Zeilen, die zur Frage passen, und die letzten zehn Minuten, in Streamreihenfolge mit Streamzeit.
    "..." steht, wo dazwischen etwas anderes besprochen wurde."""
    if not transkript:
        return ""
    ende = transkript[-1]["t"]
    fenster: dict[int, list[dict]] = {}
    for e in transkript:
        fenster.setdefault(int(e["t"] // FENSTER), []).append(e)
    nummern = sorted(fenster)
    punkte = bm25([woerter(" ".join(e["text"] for e in fenster[f])) for f in nummern], woerter(frage))
    wahl = set()
    for i in sorted(range(len(nummern)), key=lambda i: -punkte[i])[:TREFFER]:
        if punkte[i] > 0:
            wahl |= {nummern[i] - 1, nummern[i], nummern[i] + 1}
    wahl |= {f for f in nummern if f * FENSTER >= ende - ZULETZT}
    zeilen, letzte = [], None
    for f in nummern:
        if f not in wahl:
            continue
        if letzte is not None and f != letzte + 1:
            zeilen.append("...")
        zeilen += [f"[{hms(e['t'])}] {e['text']}" for e in fenster[f]]
        letzte = f
    return "\n".join(zeilen)
