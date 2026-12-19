@echo off
chcp 65001 >nul
setlocal
title StreamBuddy Installation

rem ===================================================================
rem  StreamBuddy - Installation fuer Windows 10/11
rem  Installiert Git, uv und ffmpeg (per winget), holt StreamBuddy von GitHub,
rem  richtet Python mit PyTorch fuer deine Grafikkarte ein und laedt llama.cpp
rem  und die KI-Modelle (ca. 20 GB). Diese eine Datei reicht, einfach doppelklicken.
rem  Erneut ausfuehren = Update.
rem ===================================================================

set "REPO=https://github.com/Nilson89/streambuddy.git"
if not exist "%~dp0pyproject.toml" goto :holen

rem --- Laeuft im StreamBuddy-Ordner --------------------------------------
cd /d "%~dp0"
rem Erst den neuesten Stand holen, dann die neue install.bat starten. Alles in einem Block:
rem Windows liest .bat-Dateien waehrend der Ausfuehrung von der Platte, und Git ersetzt diese hier.
if /i not "%~1"=="__weiter" if exist ".git" (
    call :refreshpath
    git pull --ff-only || echo  [WARNUNG] Update von GitHub nicht moeglich, es geht mit dem vorhandenen Stand weiter.
    call "%~f0" __weiter && exit /b 0 || exit /b 1
)
rem Paket-Cache neben StreamBuddy statt im Benutzerprofil (C: ist oft voll; gleiche Platte erlaubt Hardlinks)
if not defined UV_CACHE_DIR set "UV_CACHE_DIR=%~dp0.cache\uv"
echo.
echo  =============================================
echo   StreamBuddy Installation
echo  =============================================
echo.
echo  Benoetigt: Grafikkarte mit 32 GB Grafikspeicher (ab 16 GB mit dem kleineren Modell), 32 GB RAM,
echo  etwa 25 GB freien Speicher und eine Internetverbindung.
echo  Ordner: %CD%
echo.
if /i not "%~2"=="__ohnepause" pause

where winget >nul 2>&1 || (echo  [FEHLER] winget fehlt. Installiere den "App-Installer" aus dem Microsoft Store. & goto :fail)
call :ensure git Git.Git "Git" || goto :fail
call :ensure uv astral-sh.uv "uv" || goto :fail
call :ensure ffmpeg Gyan.FFmpeg "ffmpeg" || goto :fail
call :refreshpath
where git >nul 2>&1 || (echo  [FEHLER] Git ist installiert, aber noch nicht im PATH. Fenster schliessen und neu starten. & goto :fail)
where uv >nul 2>&1 || (echo  [FEHLER] uv ist installiert, aber noch nicht im PATH. Fenster schliessen und neu starten. & goto :fail)
where ffmpeg >nul 2>&1 || (echo  [FEHLER] ffmpeg ist installiert, aber noch nicht im PATH. Fenster schliessen und neu starten. & goto :fail)

rem --- Grafikkarte erkennen ------------------------------------------
call :gpukind
if "%TORCH%"=="none" (
    echo  [FEHLER] Keine passende Grafikkarte gefunden ^(AMD Radeon RX 7000/9000, Radeon PRO oder NVIDIA^).
    goto :fail
)
echo  Grafikkarte: %GPUNAME%
if not "%GPUGB%"=="0" if %GPUGB% LSS 30 echo  [HINWEIS] Die Karte hat %GPUGB% GB Grafikspeicher. StreamBuddy nimmt darauf Gemma 4 12B, das 31B braucht 32 GB.

rem --- Python-Umgebung ----------------------------------------------
echo.
echo  [1/3] Python-Umgebung einrichten ...
if not exist ".venv\Scripts\python.exe" uv venv --python 3.12 .venv || goto :fail
if "%TORCH%"=="rocm" (
    rem AMDs PyTorch mit ROCm fuer Windows, passend zur GPU-Familie
    uv pip install --python .venv\Scripts\python.exe --index-url https://stable.repo.amd.com/rocm/whl-next/ "torch[device-%GFX%]" torchvision || goto :fail
) else (
    uv pip install --python .venv\Scripts\python.exe --index-url https://download.pytorch.org/whl/cu128 torch torchvision || goto :fail
)
uv pip install --python .venv\Scripts\python.exe -e . || goto :fail
rem pruefen, dass kein anderes Paket ein PyTorch ohne GPU-Unterstuetzung nachgezogen hat
set "ROCM_SDK_TARGET_FAMILY=custom"
.venv\Scripts\python.exe -c "import torch; print('  PyTorch', torch.__version__)"
.venv\Scripts\python.exe -m streambuddy.geraet
.venv\Scripts\python.exe -c "import transformers, piper_tts; print('  Spracherkennung und Stimme bereit')" || (echo  [FEHLER] Pakete lassen sich nicht laden. & goto :fail)

rem --- Modelle ------------------------------------------------------
echo.
echo  [2/3] llama.cpp und KI-Modelle laden (ca. 20 GB, je nach Leitung 10 bis 40 Minuten) ...
.venv\Scripts\python.exe -m streambuddy.download %TORCH% || goto :fail

rem --- Startdatei ---------------------------------------------------
> "streambuddy.cmd" echo @echo off
>> "streambuddy.cmd" echo set "ROCM_SDK_TARGET_FAMILY=custom"
>> "streambuddy.cmd" echo "%%~dp0.venv\Scripts\python.exe" -m streambuddy %%*

echo.
echo  [3/3] Fertig. Starte StreamBuddy mit Doppelklick auf streambuddy.cmd in diesem Ordner:
echo  %CD%
echo  Die Oberflaeche oeffnet sich im Browser unter http://127.0.0.1:7870
echo.
pause
exit /b 0

rem ===================================================================
:holen
rem Einzeln heruntergeladen: StreamBuddy erst von GitHub holen
echo.
echo  =============================================
echo   StreamBuddy Installation
echo  =============================================
echo.
echo  Das Skript installiert Git, uv und ffmpeg, holt StreamBuddy von GitHub
echo  und laedt llama.cpp und die KI-Modelle (ca. 20 GB).
echo.
rem Schon installiert? Dann dort aktualisieren, sonst das Laufwerk mit dem meisten Platz vorschlagen
set "TARGET=C:\streambuddy"
for /f "usebackq delims=" %%D in (`powershell -NoProfile -Command "$l=@(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | Sort-Object FreeSpace -Descending); $v=$l | Where-Object { Test-Path ($_.DeviceID+'\streambuddy\.git') } | Select-Object -First 1; if(-not $v){$v=$l[0]}; $v.DeviceID+'\streambuddy'"`) do set "TARGET=%%D"
echo  Wohin soll StreamBuddy? Es braucht etwa 25 GB Platz.
echo  Enter = %TARGET%
set /p "TARGET=  Ordner: "
set "TARGET=%TARGET:"=%"
echo.
where winget >nul 2>&1 || (echo  [FEHLER] winget fehlt. Installiere den "App-Installer" aus dem Microsoft Store. & goto :fail)
call :ensure git Git.Git "Git" || goto :fail
call :refreshpath
where git >nul 2>&1 || (echo  [FEHLER] Git ist installiert, aber noch nicht im PATH. Fenster schliessen und neu starten. & goto :fail)
if exist "%TARGET%\.git" (
    echo  StreamBuddy ist schon da, hole Updates ...
    git -C "%TARGET%" pull --ff-only || goto :fail
) else (
    if exist "%TARGET%\" (
        echo  [FEHLER] "%TARGET%" gibt es schon, ist aber kein StreamBuddy-Ordner. Bitte einen neuen Ordner angeben.
        goto :fail
    )
    git clone "%REPO%" "%TARGET%" || goto :fail
)
if not exist "%TARGET%\install.bat" (echo  [FEHLER] In "%TARGET%" fehlt die install.bat. & goto :fail)
call "%TARGET%\install.bat" __weiter __ohnepause && exit /b 0 || exit /b 1

:gpukind
rem Auswahl in tools\gpu-wahl.ps1 (ignoriert Prozessorgrafik, fragt bei mehreren passenden Karten nach)
set "TORCH=none" & set "GFX=" & set "GPUNAME=" & set "GPUGB=0"
set "GPUFILE=%TEMP%\streambuddy-gpu.txt"
del "%GPUFILE%" >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\gpu-wahl.ps1" -Out "%GPUFILE%"
if not exist "%GPUFILE%" exit /b 0
for /f "usebackq tokens=1-4 delims=|" %%A in ("%GPUFILE%") do (set "TORCH=%%A" & set "GFX=%%B" & set "GPUNAME=%%C" & set "GPUGB=%%D")
del "%GPUFILE%" >nul 2>&1
if "%GFX%"=="-" set "GFX="
if "%GPUNAME%"=="-" set "GPUNAME="
exit /b 0

:ensure
where %1 >nul 2>&1 && exit /b 0
echo   - Installiere %~3 ...
winget install --id %2 -e --source winget --accept-package-agreements --accept-source-agreements --silent
exit /b 0

:refreshpath
for /f "usebackq delims=" %%P in (`powershell -NoProfile -Command "[Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')"`) do set "PATH=%%P"
exit /b 0

:fail
echo.
echo  Installation abgebrochen. Die Meldung oben zeigt den Grund.
echo  install.bat kann einfach noch einmal gestartet werden.
pause
exit /b 1
