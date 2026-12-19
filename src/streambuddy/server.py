"""Lokale Weboberfläche (http://127.0.0.1:7870) und Overlay für OBS (http://127.0.0.1:7870/overlay)."""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import config, cutter, gpu, hoeren, jobs, llm, render, sitzung, stimmen

WEB = Path(__file__).parent / "web"
app = FastAPI(title="StreamBuddy")
_NOWIN = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}


@app.exception_handler(ValueError)
async def _value_error(_, exc: ValueError):
    return JSONResponse({"fehler": str(exc)}, status_code=400)


@app.exception_handler(RuntimeError)
async def _runtime_error(_, exc: RuntimeError):
    return JSONResponse({"fehler": str(exc)}, status_code=500)


@app.on_event("startup")
def _startup() -> None:
    config.ensure_dirs()
    gpu.start()
    # Gemma gleich im Hintergrund laden, dann ist beim Streamstart alles bereit
    threading.Thread(target=lambda: _still(llm.starten), daemon=True).start()
    threading.Thread(target=render.encoder, daemon=True).start()


def _still(f, *a):
    try:
        return f(*a)
    except Exception:
        return None


@app.on_event("shutdown")
def _shutdown() -> None:
    if sitzung.AKTIV:
        sitzung.AKTIV.beenden()
    llm.stoppen()


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


app.mount("/static", StaticFiles(directory=WEB), name="static")


@app.get("/overlay", response_class=HTMLResponse)
def overlay():
    return (WEB / "overlay.html").read_text(encoding="utf-8")


@app.get("/media/{pfad:path}")
def media(pfad: str):
    p = (config.DATA / pfad).resolve()
    if config.DATA not in p.parents or not p.is_file():
        raise HTTPException(404)
    return FileResponse(p)


# ---------------------------------------------------------------- Status und Einstellungen

@app.get("/api/status")
def status():
    s = sitzung.AKTIV
    return {"gpu": gpu.state(), "llm": llm.status(), "encoder": render.encoder_name() if render.encoder.cache_info().currsize else None,
            "sitzung": s.status() if s and not s.stop.is_set() else None, "jobs": jobs.liste(),
            "abgebrochen": None if s and not s.stop.is_set() else sitzung.abgebrochen_info(),
            "whisper_da": _whisper_da(), "daten": str(config.DATA)}


def _whisper_da() -> bool:
    hf = Path(os.environ["HF_HOME"]) / "hub" / ("models--" + config.WHISPER.replace("/", "--"))
    return hf.exists()


@app.get("/api/einstellungen")
def einstellungen_lesen():
    return config.einstellungen()


@app.post("/api/einstellungen")
def einstellungen_schreiben(e: dict = Body(...)):
    neu = config.speichern(e)
    if sitzung.AKTIV:
        sitzung.AKTIV.neu_laden()
    return neu


@app.get("/api/stimmen")
def stimmen_liste():
    return stimmen.liste()


@app.post("/api/stimmen/probe")
def stimmen_probe(d: dict = Body(...)):
    p = stimmen.probe(d["stimme"], d.get("name") or "Chibi", float(d.get("tempo", 1.0)))
    return {"url": "/media/" + p.relative_to(config.DATA).as_posix() + f"?t={time.time():.0f}"}


@app.get("/api/mikrofone")
def mikrofone():
    return hoeren.mikrofone()


# ---------------------------------------------------------------- Stream

@app.post("/api/stream/start")
def stream_start(d: dict = Body(default={})):
    if sitzung.AKTIV and not sitzung.AKTIV.stop.is_set():
        raise ValueError("Es läuft schon ein Stream.")
    datei = d.get("test_datei") or None
    if datei and not Path(datei).is_file():
        raise ValueError(f"Datei nicht gefunden: {datei}")
    sitzung.AKTIV = sitzung.Sitzung(quelle_datei=datei, tempo=float(d.get("tempo", 1.0)), titel=d.get("titel", ""),
                                    fortsetzen=bool(d.get("fortsetzen", True)))
    sitzung.AKTIV.starten()
    return sitzung.AKTIV.status()


@app.post("/api/stream/stop")
def stream_stop(d: dict = Body(default={})):
    s = sitzung.AKTIV
    if not s:
        raise ValueError("Es läuft kein Stream.")
    s.beenden()
    if not d.get("cutter", True):
        return {"ok": True, "job": None}
    e = config.einstellungen()
    aufnahme = Path(d["aufnahme"]) if d.get("aufnahme") else (
        Path(s.quelle_datei) if s.quelle_datei else cutter.neueste_aufnahme(e["allgemein"]["aufnahme_ordner"], s.t0))
    if not aufnahme or not aufnahme.is_file():
        return {"ok": True, "job": None, "hinweis": "Keine Aufnahme gefunden. Auf der Seite Shorts kannst du eine Datei wählen."}
    # OBS schreibt nach dem Stoppen noch kurz; erst dann schneiden
    return {"ok": True, "job": _cutter_job(aufnahme, s.ordner, warten=15)}


def _cutter_job(aufnahme: Path, ordner: Path, warten: int = 0) -> dict:
    s_meta = ordner / "sitzung.json"
    if s_meta.exists():
        m = json.loads(s_meta.read_text(encoding="utf-8"))
        m["aufnahme"] = str(aufnahme)
        s_meta.write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")

    def lauf(fortschritt):
        time.sleep(warten)
        return [str(p) for p in cutter.ausfuehren(aufnahme, ordner, ordner / "shorts", fortschritt)]
    return jobs.neu("cutter", f"Shorts aus {aufnahme.name}", lauf, sitzung=ordner.name)


@app.post("/api/cutter/start")
def cutter_start(d: dict = Body(...)):
    aufnahme = Path(d["aufnahme"].strip().strip('"'))
    if not aufnahme.is_file():
        raise ValueError(f"Datei nicht gefunden: {aufnahme}")
    if d.get("sitzung"):
        ordner = config.SITZUNGEN / Path(d["sitzung"]).name
    else:
        ordner = config.SITZUNGEN / (time.strftime("%Y-%m-%d_%H-%M-%S") + "_datei")
        ordner.mkdir(parents=True)
        (ordner / "sitzung.json").write_text(json.dumps({"id": ordner.name, "titel": aufnahme.stem, "start": time.time(),
                                                         "ende": time.time(), "aufnahme": str(aufnahme), "test": True},
                                                        ensure_ascii=False), encoding="utf-8")
    return _cutter_job(aufnahme, ordner)


@app.post("/api/frage")
def frage(d: dict = Body(...)):
    s = sitzung.AKTIV
    if not s or s.stop.is_set():
        raise ValueError("Starte zuerst einen Stream (Seite Start), dann kann der Co-Host antworten.")
    s.frage_stellen(d.get("user") or "Test", d["text"])
    return {"ok": True}


@app.get("/api/overlay/events")
def overlay_events(nach: int = 0, sid: str = ""):
    s = sitzung.AKTIV
    if not s:
        return {"sid": "", "events": []}
    # neue Sitzung: Nummern fangen wieder bei 1 an, also alles ab Anfang schicken
    return {"sid": s.id, "events": s.events(nach if sid == s.id else 0)}


@app.get("/api/overlay/stil")
def overlay_stil():
    c = config.einstellungen()["cohost"]
    return {"name": c["name"], "sekunden": c["overlay_sekunden"]}


# ---------------------------------------------------------------- Sitzungen und Shorts

def _short_info(o: Path, sid: str) -> dict:
    s = json.loads((o / "short.json").read_text(encoding="utf-8"))
    v = s.get("version", 0)
    return {"sitzung": sid, "nr": o.name, "titel": s["titel"], "grund": s["grund"], "punkte": s["punkte"],
            "dauer": round(s["ende"] - s["start"], 1), "gerendert": s.get("gerendert", False),
            "video": f"/media/sitzungen/{sid}/shorts/{o.name}/short.mp4?v={v}" if (o / "short.mp4").exists() else None,
            "clip": f"/media/sitzungen/{sid}/shorts/{o.name}/clip.mp4"}


@app.get("/api/sitzungen")
def sitzungen():
    out = []
    for o in sorted(config.SITZUNGEN.glob("*/sitzung.json"), reverse=True):
        m = json.loads(o.read_text(encoding="utf-8"))
        shorts = sorted((o.parent / "shorts").glob("*/short.json"))
        n_antw = sum(1 for _ in open(o.parent / "antworten.jsonl", encoding="utf-8")) if (o.parent / "antworten.jsonl").exists() else 0
        out.append({"id": o.parent.name, "titel": m.get("titel") or "", "start": m.get("start"), "ende": m.get("ende"),
                    "aufnahme": m.get("aufnahme"), "shorts": len(shorts), "antworten": n_antw})
    return out


@app.get("/api/sitzungen/{sid}/shorts")
def shorts(sid: str):
    o = config.SITZUNGEN / Path(sid).name / "shorts"
    return [_short_info(p.parent, sid) for p in sorted(o.glob("*/short.json"))]


def _short_ordner(sid: str, nr: str) -> Path:
    o = config.SITZUNGEN / Path(sid).name / "shorts" / Path(nr).name
    if not (o / "short.json").exists():
        raise HTTPException(404)
    return o


@app.get("/api/shorts/{sid}/{nr}")
def short_lesen(sid: str, nr: str):
    o = _short_ordner(sid, nr)
    s = json.loads((o / "short.json").read_text(encoding="utf-8"))
    s.update(_short_info(o, sid))
    return s


EDITIERBAR = ("titel", "start", "ende", "ebenen", "hintergrund", "hook", "captions", "stil", "woerter", "layout")


@app.post("/api/shorts/{sid}/{nr}")
def short_speichern(sid: str, nr: str, d: dict = Body(...)):
    o = _short_ordner(sid, nr)
    s = json.loads((o / "short.json").read_text(encoding="utf-8"))
    for k in EDITIERBAR:
        if k in d:
            s[k] = d[k]
    s["gerendert"] = False
    (o / "short.json").write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
    if d.get("rendern", True):
        j = jobs.neu("render", f"Short {nr} rendern", lambda f: str(render.rendern(o, f)), sitzung=sid, nr=nr)
        return {"ok": True, "job": j}
    return {"ok": True}


@app.post("/api/shorts/{sid}/{nr}/loeschen")
def short_loeschen(sid: str, nr: str):
    import shutil

    shutil.rmtree(_short_ordner(sid, nr))
    return {"ok": True}


@app.get("/api/standbild")
def standbild(datei: str, t: float = 60.0):
    """Ein Bild aus einer Aufnahme, für den Layout-Editor auf der Cutter-Seite."""
    p = Path(datei.strip().strip('"'))
    if not p.is_file():
        raise HTTPException(404, "Datei nicht gefunden")
    r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{t:.1f}", "-i", str(p), "-frames:v", "1",
                        "-vf", "scale=1280:-2", "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "3", "-"],
                       capture_output=True, **_NOWIN)
    if not r.stdout:
        raise HTTPException(400, "Kein Bild an dieser Stelle")
    return Response(r.stdout, media_type="image/jpeg")


@app.post("/api/ordner")
def ordner_oeffnen(d: dict = Body(...)):
    p = (config.DATA / d.get("pfad", "")).resolve()
    if config.DATA != p and config.DATA not in p.parents:
        raise HTTPException(400)
    if os.name == "nt":
        os.startfile(p if p.is_dir() else p.parent)
    return {"ok": True}


def run(host: str, port: int) -> None:
    import uvicorn

    uvicorn.run(app, host=host, port=port, log_level="warning")
