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

from . import config, gedaechtnis, hoeren, llm, stimmen

MAX_KONTEXT_ZEICHEN = 150_000   # ca. 45k Token Transkript im Prompt

SCHEMA = {"type": "object", "properties": {
    "art": {"type": "string", "enum": ["stream", "allgemein"]},
    "beleg": {"type": "string"},
    "antwort": {"type": "string"}}, "required": ["art", "beleg", "antwort"]}


def hms(t: float) -> str:
    t = max(0, int(t))
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"


class Sitzung:
    def __init__(self, quelle_datei: str | None = None, tempo: float = 1.0, titel: str = ""):
        self.id = time.strftime("%Y-%m-%d_%H-%M-%S")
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
        self._meta_speichern()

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
                e = {"t": round(t + s["start"], 1), "text": s["text"]}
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

    def _transkript_teil(self, frage: str | None = None) -> str:
        """Ganzer Stream, solange er in den Kontext passt. Darüber nur die Stellen zur Frage und die letzten zehn
        Minuten (gedaechtnis.auszug), statt den Anfang abzuschneiden."""
        with self.lock:
            zeilen = list(self.transkript)
        text = "\n".join(f"[{hms(e['t'])}] {e['text']}" for e in zeilen)
        platz = gedaechtnis.platz(int(self.e["allgemein"].get("kontext", 65536)), MAX_KONTEXT_ZEICHEN)
        if len(text) <= platz:
            return self._persona() + "\n\nSTREAM BISHER:\n" + text
        if frage is None:   # Vorwärmen: der Anfang ändert sich bei Auszügen mit jeder Frage, nur die Persona lohnt
            return self._persona()
        return (self._persona() + "\n\nSTREAM BISHER (Auszüge, die zur Frage passen, und die letzten zehn Minuten; "
                "\"...\" heißt: dazwischen wurde etwas anderes besprochen):\n"
                + gedaechtnis.auszug(zeilen, frage, hms, platz))

    def _prompt(self, f: dict) -> str:
        with self.lock:
            ch = "\n".join(f"[{hms(e['t'])}] {e['user']}: {e['msg']}" for e in self.chat[-40:])
        s = self.e["allgemein"]["streamer"]
        return (self._transkript_teil(f["frage"]) + f"\n\nLETZTE CHATNACHRICHTEN:\n{ch}\n\n"
                f"Jetzt ist Streamzeit {hms(self.jetzt())}. {f['user']} fragt: {f['frage']}\n\n"
                f"Antworte als JSON. art: \"stream\", wenn es um {s} oder den Stream geht, sonst \"allgemein\". "
                f"beleg: die Streamzeit (h:mm:ss) der Stelle, an der {s} genau dazu etwas sagt, oder \"keiner\". "
                f"Bei art stream und beleg keiner sagst du ehrlich, dass {s} dazu noch nichts erzählt hat, und schlägst "
                f"vor, direkt zu fragen. Nur in diesem einen Fall, bei allen anderen Antworten (auch bei art allgemein) nicht. antwort: der Text, der vorgelesen wird.")

    def frage_stellen(self, user: str, frage: str) -> None:
        """Für den Testknopf in der Oberfläche."""
        self.fragen.put({"user": user, "frage": frage, "t": round(self.jetzt(), 1)})

    def _antworten(self) -> None:
        nr = 0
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
