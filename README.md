# StreamBuddy

Dein KI-Team für den Stream, komplett lokal auf deiner Grafikkarte:

- **Co-Host:** hört deinen Stream mit, liest den Twitch-Chat und beantwortet Fragen der Zuschauer mit eigener Stimme. Er kennt alles, was du im Stream gesagt hast, und sagt ehrlich, wenn er etwas nicht weiß.
- **Cutter:** sucht nach dem Stream die besten Momente aus Ton, Bild und Chat und baut daraus fertige Hochkant-Shorts mit Captions.
- **Shorts-Editor:** Ausschnitte verschieben und skalieren, Anfang und Ende trimmen, Hook und Wörter korrigieren, neu rendern.

> 🇬🇧 A local AI co-host and clip cutter for streamers, running entirely on your own GPU (32 GB for the large model, 16 GB for the small one). The interface is German for now, English voices and answers are available.

**[install.bat herunterladen](https://github.com/Nilson89/streambuddy/releases/latest/download/install.bat)** (Windows 10/11)

Status: im Aufbau (Beta).

## Voraussetzungen

- Grafikkarte mit 32 GB Grafikspeicher für Gemma 4 31B. Mit weniger Speicher nimmt StreamBuddy Gemma 4 12B (ab 16 GB). Gemma 4 ist auf einer NVIDIA RTX 5090 getestet, das 12B dort mit auf 16 GB begrenztem Speicher. Auf der AMD Radeon AI PRO R9700 lief bisher Gemma 3, Gemma 4 dort noch nicht.
- 32 GB RAM, etwa 25 GB freier Speicher
- OBS Studio für Stream und Aufnahme

Modelle: Gemma 4 31B oder 12B QAT (Apache 2.0) für Text und Bilder, Whisper large-v3-turbo (MIT) für die Sprache, Piper-Stimmen für den Co-Host. Alles läuft offline auf deinem PC, nichts geht in die Cloud.

## Welches Modell?

Gemessen auf einer RTX 5090 mit dem Prompt des Co-Hosts auf einem 92-Minuten-Stream (Transkript ganz im Prompt,
16 Fragen, deren Antwort im Stream vorkam, und 4, deren Antwort nie vorkam; 5 Durchläufe, Median):

| Modell | Download | richtig | richtig, aber Beleg-Zeit falsch | erfunden | Antwort (warm) | Grafikspeicher mit 64k |
|---|---|---|---|---|---|---|
| Gemma 3 27B QAT Q4_0 (bisher) | 16,8 GB | 6 von 16 | 6 | 3 | 1,0 s | 22 GB |
| Gemma 4 12B QAT Q4_0 | 7,2 GB | 12 von 16 | 2 | 1 | 0,5 s | 9 GB |
| Gemma 4 26B-A4B QAT Q4_0 | 15,6 GB | 7 von 16 | 3 | 1 | 0,3 s | 17 GB |
| Gemma 4 31B QAT Q4_0 | 18,9 GB | 15 von 16 | 0 | 1 | 1,1 s | 25 GB |

Die Fragen nach Dingen, die nie gesagt wurden, haben alle vier Modelle ehrlich beantwortet. Das 26B-A4B ist am
schnellsten, findet aber deutlich weniger. Darum 31B ab 32 GB, sonst 12B.

## Installation (Windows 10/11)

[install.bat](https://github.com/Nilson89/streambuddy/releases/latest/download/install.bat) herunterladen und doppelklicken. Das Skript fragt nach dem Zielordner, installiert bei Bedarf Git, uv und ffmpeg (per winget), holt StreamBuddy von GitHub, richtet Python mit dem passenden PyTorch für deine Grafikkarte ein und lädt llama.cpp und die Modelle (ca. 20 GB). Warnt Windows vor der heruntergeladenen Datei, kannst du sie vorher im Editor ansehen: Es ist ein lesbares Skript.

Danach startest du StreamBuddy mit `streambuddy.cmd` im Zielordner. Die Oberfläche öffnet sich unter http://127.0.0.1:7870. **Update:** `install.bat` noch einmal starten. Einstellungen, Streams und Shorts im Ordner `data` bleiben erhalten.

## So richtest du es ein

1. **Co-Host:** Namen vergeben, Stimme wählen (Probehören), deinen Twitch-Kanal und das Mikrofon mit deiner Stimme eintragen.
2. **Overlay:** In OBS eine Browserquelle mit `http://127.0.0.1:7870/overlay` anlegen (1920×1080, „Audio über OBS steuern“ an). Dort erscheinen Frage und Antwort, und die Stimme kommt über diese Quelle in deinen Stream.
3. **Cutter:** OBS-Aufnahmeordner eintragen. Unter „Layout“ ein Standbild aus einer Aufnahme laden und die Ausschnitte für Facecam und Spiel aufziehen.
4. **Stream:** Auf der Seite Start „Stream starten“ drücken. Zuschauer fragen mit `!frage …` oder `@Name …`. Nach „Stream beenden“ schneidet der Cutter die Aufnahme, und die Shorts liegen auf der Seite Shorts.

Wichtig: In OBS die Aufnahme beim Streamen mitlaufen lassen (Einstellungen → Ausgabe), sonst hat der Cutter nichts zu schneiden.

## Mehrere Grafikkarten

StreamBuddy rechnet auf der Karte mit dem meisten Grafikspeicher. Spiel und OBS bleiben auf deiner Gaming-Karte, wenn die Bildschirme dort angeschlossen sind. Mit `set STREAMBUDDY_GPU=gfx1201` (AMD) oder `set STREAMBUDDY_GPU=cuda` (NVIDIA) vor der Installation lässt sich die Wahl erzwingen.

## StreamBuddy auf einem eigenen PC (Dual-PC)

Steckt die KI-Karte nicht in deinem Stream-PC, läuft StreamBuddy auf dem zweiten Rechner, und OBS schickt den Ton übers Netzwerk:

0. StreamBuddy auf dem zweiten Rechner mit `streambuddy.cmd --host 0.0.0.0` starten (z. B. über eine Verknüpfung). Ohne `--host 0.0.0.0` ist die Oberfläche nur auf diesem Rechner selbst erreichbar.
1. Auf der Seite Co-Host bei Mikrofon „Netzwerk: OBS auf einem anderen PC sendet den Ton“ wählen.
2. In OBS auf dem Stream-PC unter Einstellungen → Stream „Benutzerdefiniert“ wählen, Server `rtmp://<IP des StreamBuddy-PCs>/live`, Streamschlüssel `streambuddy`. Am besten in einem eigenen OBS-Profil oder zusätzlich zu Twitch mit einem Multistream-Plugin.
3. Die Overlay-Quelle zeigt dann auf `http://<IP des StreamBuddy-PCs>:7870/overlay`.
4. Auf dem StreamBuddy-PC in der Windows-Firewall eingehend TCP 7870 (Oberfläche, Overlay) und 1935 (Ton) für dein lokales Netz freigeben.

## Lizenz

MIT. Die Modelle haben eigene Lizenzen (siehe oben).
