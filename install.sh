#!/usr/bin/env bash
# StreamBuddy unter Linux einrichten (Gegenstück zu install.bat).
#
#   curl -fsSLO https://github.com/Nilson89/streambuddy/raw/main/install.sh && bash install.sh
#
# Holt StreamBuddy von GitHub (oder nutzt diesen Ordner), richtet Python 3.12 mit dem passenden PyTorch für die
# Grafikkarte ein (NVIDIA: CUDA, AMD: ROCm) und lädt llama.cpp und die Modelle (ca. 20 GB).
# Braucht: git, ffmpeg, uv (https://docs.astral.sh/uv/) und für das Mikrofon PulseAudio oder PipeWire (pactl).
# Ein zweiter Aufruf ist ein Update: Einstellungen, Streams und Shorts im Ordner data bleiben erhalten.
# STREAMBUDDY_GPU=cuda oder =rocm erzwingt die Wahl, STREAMBUDDY_DIR den Zielordner.
set -euo pipefail

REPO="https://github.com/Nilson89/streambuddy"
ZIEL="${STREAMBUDDY_DIR:-$HOME/streambuddy}"

fehler() { echo "  [FEHLER] $*" >&2; exit 1; }

for p in git ffmpeg uv; do
    command -v "$p" >/dev/null || fehler "$p fehlt. Bitte über den Paketmanager installieren (uv: curl -LsSf https://astral.sh/uv/install.sh | sh)."
done
command -v pactl >/dev/null || echo "  [HINWEIS] pactl fehlt: ohne PulseAudio/PipeWire findet der Co-Host kein Mikrofon (Ton übers Netzwerk geht trotzdem)."

# Grafikkarte: NVIDIA über nvidia-smi, AMD über rocminfo/rocm-smi
art="${STREAMBUDDY_GPU:-}"
if [ -z "$art" ]; then
    if command -v nvidia-smi >/dev/null && nvidia-smi -L >/dev/null 2>&1; then art=cuda
    elif command -v rocminfo >/dev/null || command -v rocm-smi >/dev/null; then art=rocm
    else fehler "Keine NVIDIA- oder AMD-Karte mit Treiber gefunden (nvidia-smi bzw. rocminfo)."; fi
fi
case "$art" in cuda|rocm) ;; *) fehler "STREAMBUDDY_GPU=$art ist unbekannt (erlaubt: cuda, rocm)." ;; esac
echo "  Grafikkarte: $art"

# Code holen oder aktualisieren; liegt dieses Skript schon in einem StreamBuddy-Ordner, wird der genommen
hier="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "$hier/pyproject.toml" ] && grep -q '^name = "streambuddy"' "$hier/pyproject.toml"; then
    ZIEL="$hier"
elif [ -d "$ZIEL/.git" ]; then
    git -C "$ZIEL" pull --ff-only
elif [ -e "$ZIEL" ]; then
    fehler "$ZIEL gibt es schon, ist aber kein StreamBuddy-Ordner. STREAMBUDDY_DIR auf einen neuen Ordner setzen."
else
    git clone "$REPO" "$ZIEL"
fi
cd "$ZIEL"

[ -x .venv/bin/python ] || uv venv --python 3.12 .venv
if [ "$art" = rocm ]; then
    uv pip install --python .venv/bin/python --index-url https://download.pytorch.org/whl/rocm7.2 torch torchvision
else
    uv pip install --python .venv/bin/python --index-url https://download.pytorch.org/whl/cu128 torch torchvision
fi
uv pip install --python .venv/bin/python -e .
.venv/bin/python -c "import torch; print('  PyTorch', torch.__version__, '| Karte:', torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'keine')"
.venv/bin/python -m streambuddy.geraet || true
.venv/bin/python -m streambuddy.download "$art"

cat > streambuddy.sh <<'EOF'
#!/usr/bin/env bash
cd "$(dirname "$0")" && exec .venv/bin/python -m streambuddy "$@"
EOF
chmod +x streambuddy.sh
echo
echo "  Fertig. Start mit ./streambuddy.sh im Ordner $ZIEL"
echo "  Oberfläche: http://127.0.0.1:7870   Overlay für OBS: http://127.0.0.1:7870/overlay"
