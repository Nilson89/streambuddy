"""Live-Anzeige der Grafikkarte (Speicher und Auslastung), damit man sieht, was sie gerade leistet.

Unter Windows über die Leistungsindikatoren „GPU Adapter Memory“ und „GPU Engine“ (funktionieren mit AMD und NVIDIA),
unter Linux über nvidia-smi (NVIDIA) bzw. rocm-smi (AMD).
Gelesen wird alle 3 Sekunden in einem eigenen Thread; die Oberfläche fragt nur den letzten Wert ab.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time

from . import config

_STATE: dict = {"name": None, "gesamt_gb": None, "belegt_gb": None, "ausgelagert_gb": None, "auslastung": None, "zeit": None}
_PS = r"""
$c = Get-Counter -Counter '\GPU Adapter Memory(*)\Dedicated Usage','\GPU Adapter Memory(*)\Shared Usage','\GPU Process Memory(*)\Total Committed','\GPU Engine(*engtype_Compute*)\Utilization Percentage','\GPU Engine(*engtype_3D*)\Utilization Percentage' -ErrorAction SilentlyContinue
$m = @{}
foreach ($s in $c.CounterSamples) {
  if ($s.Path -match 'luid_(0x[0-9a-f]+_0x[0-9a-f]+)') { $l = $Matches[1] } else { continue }
  if (-not $m.ContainsKey($l)) { $m[$l] = @{d=0;s=0;p=0;c=0} }
  if ($s.Path -like '*dedicated usage*') { $m[$l].d += $s.CookedValue }
  elseif ($s.Path -like '*shared usage*') { $m[$l].s += $s.CookedValue }
  elseif ($s.Path -like '*total committed*') { $m[$l].p += $s.CookedValue }
  else { $m[$l].c = [math]::Max($m[$l].c, $s.CookedValue) }
}
$m | ConvertTo-Json -Compress
"""


def _device_info() -> None:
    try:
        r = subprocess.run([str(config.PYTHON), "-c",
                            "import torch,json;p=torch.cuda.get_device_properties(0);print(json.dumps([p.name,p.total_memory]))"],
                           capture_output=True, text=True, timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        name, total = json.loads(r.stdout.strip().splitlines()[-1])
        _STATE["name"], _STATE["gesamt_gb"] = name, round(total / 2 ** 30, 1)
    except Exception:
        pass


def _loop() -> None:
    _device_info()
    while True:
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-Command", _PS], capture_output=True, text=True, timeout=20,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            data = json.loads(r.stdout) if r.stdout.strip() else {}
            if data:
                # Unter ROCm zählt "Dedicated Usage" den Speicher der KI-Prozesse nicht mit, "Total Committed" je
                # Prozess aber schon. Belegt ist darum das Größere von beidem. Die Karte mit dem meisten belegten
                # Speicher ist die, auf der StreamBuddy rechnet.
                for x in data.values():
                    x["b"] = max(x["d"], x.get("p", 0))
                v = max(data.values(), key=lambda x: x["b"])
                _STATE.update(belegt_gb=round(min(v["b"], (_STATE["gesamt_gb"] or 999) * 2 ** 30) / 2 ** 30, 1),
                              ausgelagert_gb=round(v["s"] / 2 ** 30, 1),
                              auslastung=round(min(100, v["c"])), zeit=time.time())
        except Exception:
            pass
        time.sleep(3)


def _linux_lesen() -> dict | None:
    """Speicher und Auslastung der Karte mit dem meisten belegten Speicher, wie unter Windows."""
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total,utilization.gpu",
                            "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10)
        karten = [[float(x) for x in z.split(",")] for z in r.stdout.strip().splitlines() if z.strip()]
        if karten:
            b, g, a = max(karten, key=lambda k: k[0])
            return {"belegt_gb": round(b / 1024, 1), "gesamt_gb": round(g / 1024, 1), "auslastung": round(a)}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    try:
        r = subprocess.run(["rocm-smi", "--showmeminfo", "vram", "--showuse", "--json"],
                           capture_output=True, text=True, timeout=10)
        karten = []
        for v in json.loads(r.stdout).values():
            if not isinstance(v, dict) or "VRAM Total Memory (B)" not in v:
                continue   # neben den Karten steht dort auch ein Eintrag "system"
            b = float(v.get("VRAM Total Used Memory (B)", 0))
            g = float(v.get("VRAM Total Memory (B)", 0))
            a = float(str(v.get("GPU use (%)", 0)).strip("%") or 0)
            karten.append((b, g, a))
        if karten:
            b, g, a = max(karten)
            return {"belegt_gb": round(b / 2 ** 30, 1), "gesamt_gb": round(g / 2 ** 30, 1), "auslastung": round(a)}
    except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
        pass
    return None


def _linux_loop() -> None:
    _device_info()
    while True:
        v = _linux_lesen()
        if v:
            _STATE.update(belegt_gb=v["belegt_gb"], ausgelagert_gb=0.0, auslastung=v["auslastung"], zeit=time.time())
            _STATE["gesamt_gb"] = _STATE["gesamt_gb"] or v["gesamt_gb"]
        time.sleep(3)


def start() -> None:
    threading.Thread(target=_loop if os.name == "nt" else _linux_loop, daemon=True).start()


def state() -> dict:
    return dict(_STATE)
