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

fehler() { echo "  [FEHLER] $*" >&2; exit 1; }

# Alles steht in einer Funktion, weil bash ein Skript beim Ausführen Stück für Stück von der Platte liest und
# "git pull" diese Datei ersetzen kann. So ist das Skript ganz gelesen, bevor es losläuft.
main() {
    local ziel="${STREAMBUDDY_DIR:-$HOME/streambuddy}" hier art p
    hier="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

    for p in git ffmpeg uv; do
        command -v "$p" >/dev/null || fehler "$p fehlt. Bitte über den Paketmanager installieren (uv: curl -LsSf https://astral.sh/uv/install.sh | sh)."
    done

    if [ "${1:-}" != "--weiter" ]; then
        # Code holen oder aktualisieren. Danach geht es mit der install.sh aus dem neuen Stand weiter.
        if [ -f "$hier/pyproject.toml" ] && grep -q '^name = "streambuddy"' "$hier/pyproject.toml"; then
            ziel="$hier"
            if [ -d "$ziel/.git" ]; then
                git -C "$ziel" pull --ff-only || echo "  [WARNUNG] Update von GitHub nicht möglich, es geht mit dem vorhandenen Stand weiter."
            fi
        elif [ -d "$ziel/.git" ]; then
            git -C "$ziel" pull --ff-only
        elif [ -e "$ziel" ]; then
            fehler "$ziel gibt es schon, ist aber kein StreamBuddy-Ordner. STREAMBUDDY_DIR auf einen neuen Ordner setzen."
        else
            git clone "$REPO" "$ziel"
        fi
        [ -f "$ziel/install.sh" ] || fehler "In $ziel fehlt die install.sh."
        exec bash "$ziel/install.sh" --weiter
    fi
    cd "$hier"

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
    if [ "$art" = rocm ]; then
        # Das CUDA-Paket von llama.cpp bringt seine Bibliotheken mit, das ROCm-Paket nicht (ldd libggml-hip.so)
        echo "  [HINWEIS] llama.cpp für ROCm braucht libamdhip64.so.7, libhipblas.so.3 und librocblas.so.5 aus einer"
        echo "            ROCm-Installation des Systems. AMD unter Linux ist nicht getestet."
    fi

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
    echo "  Fertig. Start mit ./streambuddy.sh im Ordner $hier"
    echo "  Oberfläche: http://127.0.0.1:7870   Overlay für OBS: http://127.0.0.1:7870/overlay"
}

main "$@"
