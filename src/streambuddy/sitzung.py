"""Eine Stream-Sitzung: mithören, Twitch-Chat lesen, Fragen beantworten.

Ordner data/sitzungen/<id>/:
  sitzung.json      Start, Ende, Aufnahme, Einstellungen
  transkript.jsonl  {"t": Sekunden seit Start, "text": ...}
  chat.jsonl        {"t": ..., "user": ..., "msg": ...}   (nimmt der Cutter danach als Signal)
  antworten.jsonl   Fragen und Antworten des Co-Hosts, audio/NNNN.wav
"""
from __future__ import annotations

import json
import queue
import re
import socket
import threading
import time
from pathlib import Path

import numpy as np

from . import config, hoeren, llm, stimmen

MAX_KONTEXT_ZEICHEN = 150_000   # ca. 45k Token Transkript im Prompt
FORTSETZEN_SEK = 2 * 3600       # Ein Stream, der ohne Ende vor höchstens 2 h aufgehört hat, wird fortgesetzt

SCHEMA = {"type": "object", "properties": {
    "art": {"type": "string", "enum": ["stream", "allgemein"]},
    "beleg": {"type": "string"},
    "antwort": {"type": "string"}}, "required": ["art", "beleg", "antwort"]}


def hms(t: float) -> str:
    t = max(0, int(t))
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"


def _lesen(datei: Path) -> list[dict]:
    """jsonl-Datei lesen; eine halb geschriebene letzte Zeile (Absturz beim Schreiben) wird übersprungen und aus
    der Datei entfernt. Sonst hinge die nächste Zeile an der halben, und beide wären verloren."""
    if not datei.exists():
        return []
    text = datei.read_text(encoding="utf-8", errors="replace")
    out, kaputt = [], not text.endswith("\n")
    for z in text.splitlines():
        try:
            out.append(json.loads(z))
        except json.JSONDecodeError:
            kaputt = True
    if kaputt and text:
        neu = datei.with_name(datei.name + ".neu")   # erst daneben schreiben, dann ersetzen
        neu.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in out), encoding="utf-8")
        neu.replace(datei)
    return out


def abgebrochen(jetzt: float | None = None) -> Path | None:
    """Ordner der letzten Live-Sitzung, die ohne Ende abgebrochen ist (Absturz, Neustart des PCs) und deren
    letzte Zeile höchstens FORTSETZEN_SEK alt ist. Testläufe mit Aufnahme-Datei werden nie fortgesetzt."""
    jetzt = jetzt or time.time()
    for p in sorted(config.SITZUNGEN.glob("*/sitzung.json"), reverse=True):
        try:
            m = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if m.get("test"):
            continue
        if m.get("ende"):
            return None          # die letzte Live-Sitzung wurde sauber beendet
        zuletzt = max(f.stat().st_mtime for f in [p, *p.parent.glob("*.jsonl")])
        return p.parent if jetzt - zuletzt <= FORTSETZEN_SEK else None
    return None


def abgebrochen_info() -> dict | None:
    """Für die Oberfläche: Titel und Streamzeit der Sitzung, die beim nächsten Start fortgesetzt würde."""
    o = abgebrochen()
    if not o:
        return None
    try:
        m = json.loads((o / "sitzung.json").read_text(encoding="utf-8"))
        zuletzt = max(f.stat().st_mtime for f in [o / "sitzung.json", *o.glob("*.jsonl")])
    except (OSError, json.JSONDecodeError):
        return None
    return {"id": o.name, "titel": m.get("titel") or "", "streamzeit": hms(zuletzt - float(m.get("start") or zuletzt))}


class Sitzung:
    def __init__(self, quelle_datei: str | None = None, tempo: float = 1.0, titel: str = "",
                 fortsetzen: bool = True):
        alt = abgebrochen() if fortsetzen and not quelle_datei else None
        self.id = alt.name if alt else time.strftime("%Y-%m-%d_%H-%M-%S")
        self.ordner = config.SITZUNGEN / self.id
        (self.ordner / "audio").mkdir(parents=True, exist_ok=True)
        self.e = config.einstellungen()
        self.t0 = time.time()
        self.tempo = tempo
        self.quelle_datei = quelle_datei
        self.transkript: list[dict] = []
        self.chat: list[dict] = []
        self.antworten: list[dict] = []
        self.fragen: queue.Queue = queue.Queue()
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.letzte_frage: dict[str, float] = {}
        self.fehler = ""
        self.meta = {"id": self.id, "titel": titel, "start": self.t0, "ende": None, "aufnahme": quelle_datei,
                     "test": bool(quelle_datei)}
        if alt:
            self._fortsetzen()
        self._meta_speichern()

    def _fortsetzen(self) -> None:
        """Transkript, Chat und Antworten der abgebrochenen Sitzung wieder einlesen. Die Streamzeit läuft dort
        weiter, wo sie aufgehört hat, plus die Zeit, die der Absturz gedauert hat."""
        alt = json.loads((self.ordner / "sitzung.json").read_text(encoding="utf-8"))
        self.transkript = _lesen(self.ordner / "transkript.jsonl")
        self.chat = _lesen(self.ordner / "chat.jsonl")
        self.antworten = _lesen(self.ordner / "antworten.jsonl")
        self.t0 = float(alt.get("start") or self.t0)
        self.meta.update(start=self.t0, titel=alt.get("titel") or self.meta["titel"],
                         fortgesetzt=alt.get("fortgesetzt", 0) + 1)

    # ------------------------------------------------------------ Hilfen
    def jetzt(self) -> float:
        return (time.time() - self.t0) * self.tempo

    def _meta_speichern(self) -> None:
        (self.ordner / "sitzung.json").write_text(json.dumps(self.meta, ensure_ascii=False, indent=1), encoding="utf-8")

    def _anhaengen(self, datei: str, obj: dict) -> None:
        with open(self.ordner / datei, "a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")

    def neu_laden(self) -> None:
        """Einstellungen aus der Oberfläche übernehmen, ohne die Sitzung neu zu starten."""
        self.e = config.einstellungen()

    # ------------------------------------------------------------ Start / Stop
    def starten(self) -> None:
        threading.Thread(target=self._starten, daemon=True).start()

    def _starten(self) -> None:
        try:
            llm.starten()
        except Exception as ex:
            self.fehler = str(ex)
            return
        threading.Thread(target=self._antworten, daemon=True).start()
        threading.Thread(target=self._vorwaermen, daemon=True).start()
        threading.Thread(target=hoeren.wachhalten, args=(self.stop,), daemon=True).start()
        if self.e["cohost"]["twitch_kanal"] and not self.quelle_datei:
            threading.Thread(target=self._twitch, args=(self.e["cohost"]["twitch_kanal"],), daemon=True).start()
        self._mithoeren()

    def beenden(self) -> None:
        self.stop.set()
        self.meta["ende"] = time.time()
        self._meta_speichern()

    def status(self) -> dict:
        with self.lock:
            return {"id": self.id, "laeuft": not self.stop.is_set(), "streamzeit": hms(self.jetzt()),
                    "fortgesetzt": self.meta.get("fortgesetzt", 0),
                    "fehler": self.fehler, "llm": llm.status()["zustand"],
                    "transkript": self.transkript[-8:], "chat": self.chat[-12:],
                    "antworten": self.antworten[-6:], "warteschlange": self.fragen.qsize()}

    # ------------------------------------------------------------ Mithören
    def _mithoeren(self) -> None:
        mic = self.e["cohost"]["mikrofon"]
        if self.quelle_datei:
            quelle = hoeren.aus_datei(self.quelle_datei, tempo=self.tempo, stop=self.stop)
        elif mic:
            quelle = hoeren.mithoeren(mic, stop=self.stop)
        else:
            self.fehler = "Kein Mikrofon eingestellt (Seite Co-Host). Der Co-Host hört nicht mit, beantwortet aber den Chat."
            self.stop.wait()
            return
        # Die Quelle zählt ab ihrem Start. Nach dem Fortsetzen läuft die Streamzeit aber schon: ohne den Versatz
        # stünden die neuen Zeilen wieder bei 0:00 im Transkript, vor denen von vor dem Absturz.
        versatz = self.jetzt() if self.meta.get("fortgesetzt") else 0.0
        letzte = ""
        for t, pcm in quelle:
            if np.sqrt(np.mean(pcm ** 2)) < 0.003:   # Stille
                continue
            try:
                seg = hoeren.transkribieren(pcm, batch=1)
            except Exception as ex:
                self.fehler = f"Spracherkennung: {ex}"
                continue
            for s in seg:
                if s["text"].lower() == letzte:
                    continue
                letzte = s["text"].lower()
                e = {"t": round(versatz + t + s["start"], 1), "text": s["text"]}
                with self.lock:
                    self.transkript.append(e)
                self._anhaengen("transkript.jsonl", e)

    # ------------------------------------------------------------ Chat
    def chat_rein(self, user: str, msg: str) -> None:
        e = {"t": round(self.jetzt(), 1), "user": user, "msg": msg}
        with self.lock:
            self.chat.append(e)
        self._anhaengen("chat.jsonl", e)
        c = self.e["cohost"]
        if not c["an"]:
            return
        ausl = [re.escape(a) for a in c["ausloeser"] if a] + ["@" + re.escape(c["name"])]
        m = re.match(r"^\s*(" + "|".join(ausl) + r")\b[\s,:]*(.*)", msg, re.I)
        if not (m and m.group(2).strip()):
            return
        if time.time() - self.letzte_frage.get(user.lower(), 0) < float(c["abklingzeit"]):
            return
        self.letzte_frage[user.lower()] = time.time()
        self.fragen.put({"user": user, "frage": m.group(2).strip(), "t": e["t"]})

    def _twitch(self, kanal: str) -> None:
        kanal = kanal.strip().lstrip("#").lower()
        while not self.stop.is_set():
            try:
                s = socket.create_connection(("irc.chat.twitch.tv", 6667), timeout=60)
                s.sendall(f"NICK justinfan{int(time.time()) % 100000}\r\nJOIN #{kanal}\r\n".encode())
                rest = ""
                while not self.stop.is_set():
                    try:
                        daten = s.recv(4096).decode("utf-8", "ignore")
                    except socket.timeout:
                        continue
                    if not daten:
                        break
                    rest += daten
                    *zeilen, rest = rest.split("\r\n")
                    for z in zeilen:
                        if z.startswith("PING"):
                            s.sendall(b"PONG :tmi.twitch.tv\r\n")
                            continue
                        m = re.match(r":(\w+)!\S+ PRIVMSG #\w+ :(.*)", z)
                        if m:
                            self.chat_rein(m.group(1), m.group(2))
                s.close()
            except Exception as ex:
                self.fehler = f"Twitch-Chat: {ex}"
            self.stop.wait(5)

    # ------------------------------------------------------------ Antworten
    def _persona(self) -> str:
        c, a = self.e["cohost"], self.e["allgemein"]
        p = c["persona"].format(name=c["name"], streamer=a["streamer"])
        laenge = "Höchstens ein bis zwei kurze Sätze." if c["laenge"] == "kurz" else "Höchstens drei kurze Sätze."
        sprache = "Antworte auf Deutsch." if a["sprache"] == "de" else "Answer in English."
        return (f"{p}\n{sprache} {laenge} Deine Antwort wird vorgelesen: keine Emojis, keine Listen, kein Markdown.\n"
                f"Unten steht alles, was {a['streamer']} bisher im Stream gesagt hat, mit Streamzeit. Wenn dort \"ich\" "
                f"steht, ist das {a['streamer']}, nicht du. Sprich über {a['streamer']} in der dritten Person und gib "
                f"Aussagen in eigenen Worten wieder, nie als wörtliches Zitat. Erfinde nichts, was nicht gesagt wurde. "
                f"Tabu: {c['tabus']}. Sprich den Fragenden mit Namen an.")

    def _transkript_teil(self) -> str:
        with self.lock:
            text = "\n".join(f"[{hms(e['t'])}] {e['text']}" for e in self.transkript)
        if len(text) > MAX_KONTEXT_ZEICHEN:
            text = "(Anfang gekürzt)\n" + text[-MAX_KONTEXT_ZEICHEN:]
        return self._persona() + "\n\nSTREAM BISHER:\n" + text

    def _prompt(self, f: dict) -> str:
        with self.lock:
            ch = "\n".join(f"[{hms(e['t'])}] {e['user']}: {e['msg']}" for e in self.chat[-40:])
        s = self.e["allgemein"]["streamer"]
        return (self._transkript_teil() + f"\n\nLETZTE CHATNACHRICHTEN:\n{ch}\n\n"
                f"Jetzt ist Streamzeit {hms(self.jetzt())}. {f['user']} fragt: {f['frage']}\n\n"
                f"Antworte als JSON. art: \"stream\", wenn es um {s} oder den Stream geht, sonst \"allgemein\". "
                f"beleg: die Streamzeit (h:mm:ss) der Stelle, an der {s} genau dazu etwas sagt, oder \"keiner\". "
                f"Bei art stream und beleg keiner sagst du ehrlich, dass {s} dazu noch nichts erzählt hat, und schlägst "
                f"vor, direkt zu fragen. Nur in diesem einen Fall, bei allen anderen Antworten (auch bei art allgemein) nicht. antwort: der Text, der vorgelesen wird.")

    def frage_stellen(self, user: str, frage: str) -> None:
        """Für den Testknopf in der Oberfläche."""
        self.fragen.put({"user": user, "frage": frage, "t": round(self.jetzt(), 1)})

    def _antworten(self) -> None:
        nr = max([a.get("id", 0) for a in self.antworten] + [0])   # nach Fortsetzen weiterzählen
        while not self.stop.is_set():
            try:
                f = self.fragen.get(timeout=1)
            except queue.Empty:
                continue
            nr += 1
            try:
                try:
                    d, info = llm.json_fragen(self._prompt(f), SCHEMA, max_tokens=500)
                except ValueError:
                    # Antwort zu lang und abgeschnitten: noch einmal, diesmal ausdrücklich kurz
                    d, info = llm.json_fragen(self._prompt(f) + " Antworte diesmal besonders kurz.", SCHEMA,
                                              max_tokens=500)
                antwort = d["antwort"].strip()
                c = self.e["cohost"]
                t = time.time()
                wav = stimmen.sprechen(antwort, self.ordner / "audio" / f"{nr:04d}.wav", c["stimme"], c["tempo"])
                e = {"id": nr, "user": f["user"], "frage": f["frage"], "antwort": antwort,
                     "audio": f"/media/sitzungen/{self.id}/audio/{wav.name}", "t": round(self.jetzt(), 1),
                     "sek_ki": info["sek"], "sek_stimme": round(time.time() - t, 1),
                     "art": d.get("art"), "beleg": d.get("beleg"), "name": c["name"]}
            except Exception as ex:
                self.fehler = f"Antwort: {ex}"
                continue
            if self.fehler.startswith("Antwort"):
                self.fehler = ""   # Fehler einer früheren Frage nicht ewig anzeigen
            with self.lock:
                self.antworten.append(e)
            self._anhaengen("antworten.jsonl", e)

    def _vorwaermen(self) -> None:
        stand = 0
        while not self.stop.wait(20):
            if self.fragen.empty() and len(self.transkript) != stand:
                stand = len(self.transkript)
                llm.vorwaermen(self._transkript_teil())

    def events(self, nach: int) -> list[dict]:
        with self.lock:
            return [e for e in self.antworten if e["id"] > nach]


AKTIV: Sitzung | None = None
