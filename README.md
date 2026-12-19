# StreamBuddy

Dein KI-Team für den Stream, komplett lokal auf deiner Grafikkarte:

- **Co-Host:** hört deinen Stream mit, liest den Twitch-Chat und beantwortet Fragen der Zuschauer mit eigener Stimme. Er kennt alles, was du im Stream gesagt hast, und sagt ehrlich, wenn er etwas nicht weiß.
- **Cutter:** sucht nach dem Stream die besten Momente aus Ton, Bild und Chat und baut daraus fertige Hochkant-Shorts mit Captions.
- **Shorts-Editor:** Ausschnitte verschieben und skalieren, Anfang und Ende trimmen, Hook und Wörter korrigieren, neu rendern.

> 🇬🇧 A local AI co-host and clip cutter for streamers, running entirely on your own 32 GB GPU. The interface is German for now, English voices and answers are available.

**[install.bat herunterladen](https://github.com/Nilson89/streambuddy/releases/latest/download/install.bat)** (Windows 10/11)

Status: im Aufbau (Beta).

## Voraussetzungen

- Grafikkarte mit 32 GB Grafikspeicher (getestet: AMD Radeon AI PRO R9700). Mit 24 GB geht es mit kleinerem Kontext (Seite Cutter → Kontext 16k).
- 32 GB RAM, etwa 25 GB freier Speicher
- OBS Studio für Stream und Aufnahme

Modelle: Gemma 3 27B QAT (Gemma Terms of Use) für Text und Bilder, Whisper large-v3-turbo (MIT) für die Sprache, Piper-Stimmen für den Co-Host. Alles läuft offline auf deinem PC, nichts geht in die Cloud.

## Installation (Windows 10/11)

[install.bat](https://github.com/Nilson89/streambuddy/releases/latest/download/install.bat) herunterladen und doppelklicken. Das Skript fragt nach dem Zielordner, installiert bei Bedarf Git, uv und ffmpeg (per winget), holt StreamBuddy von GitHub, richtet Python mit dem passenden PyTorch für deine Grafikkarte ein und lädt llama.cpp und die Modelle (ca. 20 GB). Warnt Windows vor der heruntergeladenen Datei, kannst du sie vorher im Editor ansehen: Es ist ein lesbares Skript.

Danach startest du StreamBuddy mit `streambuddy.cmd` im Zielordner. Die Oberfläche öffnet sich unter http://127.0.0.1:7870. **Update:** `install.bat` noch einmal starten. Einstellungen, Streams und Shorts im Ordner `data` bleiben erhalten.

## Installation (Linux)

Getestet auf CachyOS (Arch) mit einer NVIDIA RTX 5090, Treiber 620: Installation, Co-Host und Cutter.

AMD unter Linux ist nicht getestet. Das Skript lädt dafür PyTorch mit ROCm 7.2 und llama.cpp für ROCm. Anders als das
CUDA-Paket bringt das ROCm-Paket von llama.cpp seine Bibliotheken nicht mit: Es braucht `libamdhip64.so.7`,
`libhipblas.so.3` und `librocblas.so.5` aus einer ROCm-Installation des Systems.

Vorher über den Paketmanager installieren: `git`, `ffmpeg`, [uv](https://docs.astral.sh/uv/) und für das Mikrofon
PulseAudio oder PipeWire mit `pactl` (bei den meisten Desktops schon da). Ein CUDA Toolkit braucht es nicht, nur den
Treiber: llama.cpp bringt seine CUDA-Bibliotheken mit.

```
curl -fsSLO https://github.com/Nilson89/streambuddy/raw/main/install.sh
bash install.sh
```

Das Skript erkennt die Karte über `nvidia-smi` bzw. `rocminfo`, holt StreamBuddy nach `~/streambuddy` (anderer Ordner:
`STREAMBUDDY_DIR=...`), richtet Python 3.12 mit PyTorch ein und lädt llama.cpp und die Modelle (ca. 20 GB). Gestartet
wird mit `./streambuddy.sh` im Zielordner, die Oberfläche liegt unter http://127.0.0.1:7870. **Update:** `install.sh`
noch einmal starten (die heruntergeladene oder die im Zielordner), der Ordner `data` bleibt.

Mikrofon: Auf der Seite Co-Host stehen die Quellen aus `pactl list short sources`. Die Einträge mit `.monitor` am Ende
sind der Ton, der gerade abgespielt wird (zum Beispiel ein Discord-Call), nicht ein Mikrofon. Mit „netzwerk“ kommt der
Ton wie unter Windows per RTMP aus OBS.

Schrift der Shorts: Voreingestellt ist Arial Black, die es unter Linux meist nicht gibt. Dann nimmt ffmpeg eine
Ersatzschrift. Unter Cutter → Schrift kannst du eine installierte eintragen (`fc-list : family` zeigt sie).

## So richtest du es ein

1. **Co-Host:** Namen vergeben, Stimme wählen (Probehören), deinen Twitch-Kanal und das Mikrofon mit deiner Stimme eintragen.
2. **Overlay:** In OBS eine Browserquelle mit `http://127.0.0.1:7870/overlay` anlegen (1920×1080, „Audio über OBS steuern“ an). Dort erscheinen Frage und Antwort, und die Stimme kommt über diese Quelle in deinen Stream.
3. **Cutter:** OBS-Aufnahmeordner eintragen. Unter „Layout“ ein Standbild aus einer Aufnahme laden und die Ausschnitte für Facecam und Spiel aufziehen.
4. **Stream:** Auf der Seite Start „Stream starten“ drücken. Zuschauer fragen mit `!frage …` oder `@Name …`. Nach „Stream beenden“ schneidet der Cutter die Aufnahme, und die Shorts liegen auf der Seite Shorts.

Wichtig: In OBS die Aufnahme beim Streamen mitlaufen lassen (Einstellungen → Ausgabe), sonst hat der Cutter nichts zu schneiden.

## Mehrere Grafikkarten

StreamBuddy rechnet auf der Karte mit dem meisten Grafikspeicher. Spiel und OBS bleiben auf deiner Gaming-Karte, wenn die Bildschirme dort angeschlossen sind. Mit `set STREAMBUDDY_GPU=gfx1201` (AMD) oder `set STREAMBUDDY_GPU=cuda` (NVIDIA) vor der Installation lässt sich die Wahl erzwingen, unter Linux mit `STREAMBUDDY_GPU=cuda bash install.sh` bzw. `=rocm`.

## StreamBuddy auf einem eigenen PC (Dual-PC)

Steckt die KI-Karte nicht in deinem Stream-PC, läuft StreamBuddy auf dem zweiten Rechner, und OBS schickt den Ton übers Netzwerk:

0. StreamBuddy auf dem zweiten Rechner mit `streambuddy.cmd --host 0.0.0.0` starten (z. B. über eine Verknüpfung). Ohne `--host 0.0.0.0` ist die Oberfläche nur auf diesem Rechner selbst erreichbar.
1. Auf der Seite Co-Host bei Mikrofon „Netzwerk: OBS auf einem anderen PC sendet den Ton“ wählen.
2. In OBS auf dem Stream-PC unter Einstellungen → Stream „Benutzerdefiniert“ wählen, Server `rtmp://<IP des StreamBuddy-PCs>/live`, Streamschlüssel `streambuddy`. Am besten in einem eigenen OBS-Profil oder zusätzlich zu Twitch mit einem Multistream-Plugin.
3. Die Overlay-Quelle zeigt dann auf `http://<IP des StreamBuddy-PCs>:7870/overlay`.
4. Auf dem StreamBuddy-PC in der Windows-Firewall eingehend TCP 7870 (Oberfläche, Overlay) und 1935 (Ton) für dein lokales Netz freigeben.

## Lizenz

MIT. Die Modelle haben eigene Lizenzen (siehe oben).
