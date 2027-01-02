#!/usr/bin/env bash
# Uruchamianie i aktualizacja wot-map-helper. Opis poleceń: funkcja usage (./wot.sh help).
# Komunikaty: t "angielski" "polski" "niemiecki", język z `language` w config.toml.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

VENV="$ROOT/.venv"
PY="$VENV/bin/python"
DATA="$ROOT/data"
ARCHIVE="$DATA/replays_archive"
IMPORTS="$DATA/replays_import"
PIDFILE="$DATA/server.pid"
LOGFILE="$DATA/server.log"
STAMP_VERSION="$DATA/.game_version"
STAMP_BUILD="$DATA/.last_build"
REBUILD_MARK="$DATA/.rebuild_needed"      # jest = po extract nie było jeszcze udanej pełnej przebudowy

c_info=$'\e[36m'; c_ok=$'\e[32m'; c_warn=$'\e[33m'; c_err=$'\e[31m'; c_off=$'\e[0m'
info() { printf '%s==>%s %s\n' "$c_info" "$c_off" "$*"; }
ok()   { printf '%s ✓%s %s\n' "$c_ok" "$c_off" "$*"; }
warn() { printf '%s !%s %s\n' "$c_warn" "$c_off" "$*" >&2; }
die()  { printf '%s ✗%s %s\n' "$c_err" "$c_off" "$*" >&2; exit 1; }

# Tekst w wybranym języku: t "angielski" "polski" "niemiecki" (domyślnie angielski)
UI_LANG="$(sed -n "s/^[[:space:]]*language[[:space:]]*=[[:space:]]*[\"']\([a-z]*\)[\"'].*/\1/p" config.toml 2>/dev/null | head -n1 || true)"
t() {
    case "$UI_LANG" in
        pl) printf '%s' "$2" ;;
        de) printf '%s' "$3" ;;
        *)  printf '%s' "$1" ;;
    esac
}

usage() {
    t "Start and update wot-map-helper.

  ./wot.sh                 = start: updates data, runs the server in the background, opens the browser
  ./wot.sh start --fg      server in the foreground (Ctrl+C quits)
  ./wot.sh stop            stops the server
  ./wot.sh restart
  ./wot.sh status
  ./wot.sh update          dependencies + code (git pull) + game data after a patch + heatmaps
  ./wot.sh update --force  forces a new extract and rebuild
  ./wot.sh import <paths>  adds other players' replays (files, folders, .zip)
  ./wot.sh autostart on    the server starts with the game and stops when it closes
  ./wot.sh autostart off   [--no-browser with \"on\": do not open a tab]
  ./wot.sh autostart status
  ./wot.sh logs            follow the server log
" "Uruchamianie i aktualizacja wot-map-helper.

  ./wot.sh                 = start: aktualizuje dane, uruchamia serwer w tle, otwiera przeglądarkę
  ./wot.sh start --fg      serwer na pierwszym planie (Ctrl+C kończy)
  ./wot.sh stop            zatrzymuje serwer
  ./wot.sh restart
  ./wot.sh status
  ./wot.sh update          zależności + kod (git pull) + dane z gry po patchu + heatmapy
  ./wot.sh update --force  wymusza ponowny extract i przebudowę
  ./wot.sh import <ścieżki> dodaje replaye innych graczy (pliki, foldery, .zip)
  ./wot.sh autostart on    serwer sam startuje z grą i wyłącza się po jej zamknięciu
  ./wot.sh autostart off   [--no-browser przy \"on\": bez otwierania karty]
  ./wot.sh autostart status
  ./wot.sh logs            podgląd logu serwera
" "wot-map-helper starten und aktualisieren.

  ./wot.sh                 = start: aktualisiert Daten, startet den Server im Hintergrund, öffnet den Browser
  ./wot.sh start --fg      Server im Vordergrund (Strg+C beendet)
  ./wot.sh stop            stoppt den Server
  ./wot.sh restart
  ./wot.sh status
  ./wot.sh update          Abhängigkeiten + Code (git pull) + Spieldaten nach einem Patch + Heatmaps
  ./wot.sh update --force  erzwingt neues Auslesen und Neuerstellen
  ./wot.sh import <Pfade>  fügt Replays anderer Spieler hinzu (Dateien, Ordner, .zip)
  ./wot.sh autostart on    der Server startet mit dem Spiel und endet mit ihm
  ./wot.sh autostart off   [--no-browser bei \"on\": keinen Tab öffnen]
  ./wot.sh autostart status
  ./wot.sh logs            Serverlog verfolgen
"
}

# ---------- środowisko ----------

ensure_venv() {
    local upgrade="${1:-}"
    if [[ ! -x "$PY" ]]; then
        info "$(t "Creating the Python environment (.venv)" "Tworzę środowisko Pythona (.venv)" "Erstelle die Python-Umgebung (.venv)")"
        python3 -m venv --system-site-packages "$VENV" || die "$(t "could not create the venv (sudo apt install python3-venv)" "nie udało się utworzyć venv (sudo apt install python3-venv)" "venv konnte nicht erstellt werden (sudo apt install python3-venv)")"
        upgrade=1
    fi
    if [[ -n "$upgrade" ]]; then
        info "$(t "Installing/updating dependencies" "Instaluję/aktualizuję zależności" "Installiere/aktualisiere Abhängigkeiten")"
        mkdir -p "$DATA"
        if ! { "$VENV/bin/pip" install -q --upgrade pip && "$VENV/bin/pip" install -q --upgrade -e '.[dev]'; } \
                >"$DATA/pip.log" 2>&1; then
            tail -n 20 "$DATA/pip.log" >&2
            die "$(t "installing the dependencies failed (full log: data/pip.log)" "instalacja zależności nie powiodła się (pełny log: data/pip.log)" "Installation der Abhängigkeiten fehlgeschlagen (vollständiges Log: data/pip.log)")"
        fi
        ok "$(t "Dependencies ready" "Zależności gotowe" "Abhängigkeiten bereit")"
    fi
}

# Wartość z config.toml, przeliczona przez wotmap.config (ścieżki z ~ itd.)
cfg() {
    "$PY" -c "from wotmap.config import load; c = load(); v = $1; print('' if v is None else v)"
}

ensure_config() {
    if [[ ! -f config.toml ]]; then
        info "$(t "No config.toml – looking for the game" "Brak config.toml – szukam gry" "Keine config.toml – suche das Spiel")"
        local found
        found="$("$PY" -m wotmap locate 2>/dev/null | head -n1 || true)"
        [[ -n "$found" ]] || die "$(t "WoT not found. Copy config.example.toml to config.toml and set game_dir." "nie znaleziono WoT. Skopiuj config.example.toml do config.toml i ustaw game_dir." "WoT nicht gefunden. Kopiere config.example.toml nach config.toml und setze game_dir.")"
        printf 'game_dir = "%s"\n' "$found" > config.toml
        ok "$(t "Created config.toml: $found" "Utworzono config.toml: $found" "config.toml erstellt: $found")"
    fi
    GAME_DIR="$(cfg c.game_dir)"
    [[ -n "$GAME_DIR" && -d "$GAME_DIR/res" ]] || die "$(t "game_dir in config.toml does not point to the game folder: '$GAME_DIR'" "game_dir w config.toml nie wskazuje katalogu gry: '$GAME_DIR'" "game_dir in config.toml zeigt nicht auf den Spielordner: '$GAME_DIR'")"
    PORT="$(cfg c.port)"
}

game_version() {
    sed -n 's:.*<version>\s*\(.*\)\s*</version>.*:\1:p' "$GAME_DIR/version.xml" 2>/dev/null | head -n1 | xargs
}

# ---------- dane ----------

# Po patchu gry (inna wersja w version.xml) trzeba odświeżyć mapy i listę pojazdów.
update_gamefiles() {
    local force="${1:-}" ver ver_name
    ver="$(game_version)"
    local want have
    want="$("$PY" -c 'from wotmap.gamefiles import EXTRACT_VERSION; print(EXTRACT_VERSION)')"
    have="$(cat "$DATA/.extract_version" 2>/dev/null || true)"
    if [[ -z "$force" && -f "$STAMP_VERSION" && "$(cat "$STAMP_VERSION")" == "$ver" && "$want" == "$have" \
          && -f "$DATA/vehicle_classes.json" && -f "$DATA/vehicle_ids.json" && -f "$DATA/vehicle_specs.json" ]]; then
        ok "$(t "Game data is up to date ($ver)" "Dane z gry aktualne ($ver)" "Spieldaten sind aktuell ($ver)")"
        return 1
    fi
    ver_name="${ver:-$(t "unknown version" "nieznana wersja" "unbekannte Version")}"
    info "$(t "Extracting maps and vehicles from the game files ($ver_name)" "Wyciągam mapy i pojazdy z plików gry ($ver_name)" "Lese Karten und Fahrzeuge aus den Spieldateien ($ver_name)")"
    mkdir -p "$DATA"
    touch "$REBUILD_MARK"
    # bez zapisu wersji następny start spróbuje ponownie (set -e tu nie działa: funkcja jest w warunku)
    if ! "$PY" -m wotmap extract; then
        warn "$(t "extracting the game data failed – the next start will try again" "wyciąganie danych z gry nie powiodło się – następny start spróbuje ponownie" "Lesen der Spieldaten fehlgeschlagen – der nächste Start versucht es erneut")"
        return 1
    fi
    echo "$ver" > "$STAMP_VERSION"
    return 0
}

# Kopiuje replaye z gry do archiwum (nazwa = suma kontrolna, więc bez duplikatów).
# Dzięki temu nawet przy ustawieniu "tylko ostatnia bitwa" każda bitwa zostaje zachowana.
archive_replays() {
    local src="$GAME_DIR/replays" n=0 f sum
    mkdir -p "$ARCHIVE"
    [[ -d "$src" ]] || { warn "$(t "folder $src is missing" "brak katalogu $src" "Ordner $src fehlt")"; return 0; }
    while IFS= read -r -d '' f; do
        sum="$(md5sum "$f" | cut -c1-16)"
        if [[ ! -e "$ARCHIVE/$sum.wotreplay" ]]; then
            cp -p "$f" "$ARCHIVE/$sum.wotreplay"
            n=$((n + 1))
        fi
    done < <(find "$src" -maxdepth 1 -name '*.wotreplay' ! -name 'temp.wotreplay' -print0)
    local total
    total="$(find "$ARCHIVE" -name '*.wotreplay' | wc -l)"
    if (( n > 0 )); then ok "$(t "New replays: $n (in the archive: $total)" "Nowe replaye: $n (w archiwum: $total)" "Neue Replays: $n (im Archiv: $total)")"; else ok "$(t "No new replays (in the archive: $total)" "Brak nowych replayów (w archiwum: $total)" "Keine neuen Replays (im Archiv: $total)")"; fi
    NEW_REPLAYS=$n
}

build_heatmaps() {
    local force="${1:-}"
    local sources=("$ARCHIVE" "$IMPORTS")
    local extra
    while IFS= read -r extra; do
        [[ -n "$extra" ]] && sources+=("$extra")
    done < <(cfg "'\n'.join(str(p) for p in c.replays_dirs)")

    if ! "$PY" -m wotmap build --check; then
        info "$(t "The new program version uses more data – full heatmap rebuild" "Nowa wersja programu liczy więcej danych – pełna przebudowa heatmap" "Die neue Programmversion nutzt mehr Daten – Heatmaps werden komplett neu erstellt")"
        force=1
    fi
    [[ -f "$REBUILD_MARK" ]] && force=1   # nowe dane z gry, a stare bitwy jeszcze nieprzeliczone
    if [[ -z "$force" && -f "$STAMP_BUILD" && "${NEW_REPLAYS:-0}" -eq 0 ]] \
       && [[ -z "$(find "${sources[@]}" -name '*.wotreplay' -newer "$STAMP_BUILD" -print -quit 2>/dev/null)" ]]; then
        ok "$(t "Heatmaps are up to date" "Heatmapy aktualne" "Heatmaps sind aktuell")"
        return 1
    fi
    if [[ -z "$(find "${sources[@]}" -name '*.wotreplay' -print -quit 2>/dev/null)" ]]; then
        warn "$(t "No replays – the heatmaps will be empty. Set replay recording to “All” in the game." "Brak replayów – heatmapy będą puste. Ustaw w grze nagrywanie replayów na „Wszystkie”." "Keine Replays – die Heatmaps bleiben leer. Stelle die Replay-Aufzeichnung im Spiel auf „Alle“.")"
        return 1
    fi
    info "$(t "Building heatmaps" "Buduję heatmapy" "Erstelle Heatmaps")"
    # archiwum + importy + replays_dirs; zapisuje też $STAMP_BUILD
    if ! "$PY" -m wotmap build; then
        warn "$(t "building the heatmaps failed" "budowanie heatmap nie powiodło się" "Erstellen der Heatmaps fehlgeschlagen")"
        return 1
    fi
    rm -f "$REBUILD_MARK"
    return 0
}

refresh_data() {
    local force="${1:-}" changed=""
    update_gamefiles "$force" && changed=1 || true
    archive_replays
    # nowe dane z gry (np. klasy nowych czołgów) = trzeba przeliczyć heatmapy
    build_heatmaps "${force:-$changed}" && changed=1 || true
    DATA_CHANGED="$changed"
}

# ---------- serwer ----------

server_pid() {
    [[ -f "$PIDFILE" ]] || return 1
    local pid
    pid="$(cat "$PIDFILE")"
    if kill -0 "$pid" 2>/dev/null && grep -q "wotmap" "/proc/$pid/cmdline" 2>/dev/null; then
        echo "$pid"
        return 0
    fi
    rm -f "$PIDFILE"
    return 1
}

wait_for_server() {
    local i
    for i in $(seq 1 50); do
        curl -fsS "http://127.0.0.1:$PORT/api/state" >/dev/null 2>&1 && return 0
        sleep 0.2
    done
    return 1
}

open_browser() {
    local url="http://127.0.0.1:$PORT"
    if [[ -n "${NO_BROWSER:-}" ]]; then
        return
    fi
    if command -v xdg-open >/dev/null; then
        xdg-open "$url" >/dev/null 2>&1 &
    fi
}

start_server() {
    local fg=""
    for arg in "$@"; do
        case "$arg" in
            --fg) fg=1 ;;
            --no-browser) NO_BROWSER=1 ;;
            *) die "$(t "unknown option: $arg" "nieznana opcja: $arg" "unbekannte Option: $arg")" ;;
        esac
    done
    if pid="$(server_pid)"; then
        ok "$(t "The server is already running (PID $pid): http://127.0.0.1:$PORT" "Serwer już działa (PID $pid): http://127.0.0.1:$PORT" "Der Server läuft bereits (PID $pid): http://127.0.0.1:$PORT")"
        open_browser
        return
    fi
    if curl -fsS "http://127.0.0.1:$PORT/" >/dev/null 2>&1; then
        die "$(t "port $PORT is used by another process (change port in config.toml)" "port $PORT jest zajęty przez inny proces (zmień port w config.toml)" "Port $PORT wird von einem anderen Prozess benutzt (ändere port in config.toml)")"
    fi

    if [[ -n "$fg" ]]; then
        info "$(t "Server in the foreground (Ctrl+C quits)" "Serwer na pierwszym planie (Ctrl+C kończy)" "Server im Vordergrund (Strg+C beendet)")"
        (wait_for_server && open_browser) &
        exec "$PY" -m wotmap serve
    fi

    info "$(t "Starting the server in the background" "Uruchamiam serwer w tle" "Starte den Server im Hintergrund")"
    mkdir -p "$DATA"
    nohup "$PY" -m wotmap serve >"$LOGFILE" 2>&1 &
    echo $! > "$PIDFILE"
    if wait_for_server; then
        ok "$(t "The server is running (PID $(cat "$PIDFILE")): http://127.0.0.1:$PORT" "Serwer działa (PID $(cat "$PIDFILE")): http://127.0.0.1:$PORT" "Der Server läuft (PID $(cat "$PIDFILE")): http://127.0.0.1:$PORT")"
        open_browser
    else
        warn "$(t "The server does not respond. Log:" "Serwer nie odpowiada. Log:" "Der Server antwortet nicht. Log:")"
        tail -n 20 "$LOGFILE" >&2
        exit 1
    fi
}

stop_server() {
    local pid
    if ! pid="$(server_pid)"; then
        ok "$(t "The server is not running" "Serwer nie działa" "Der Server läuft nicht")"
        return
    fi
    kill "$pid"
    for _ in $(seq 1 25); do
        kill -0 "$pid" 2>/dev/null || break
        sleep 0.2
    done
    kill -0 "$pid" 2>/dev/null && kill -9 "$pid"
    rm -f "$PIDFILE"
    ok "$(t "Server stopped" "Serwer zatrzymany" "Server gestoppt")"
}

status() {
    local pid
    if pid="$(server_pid)"; then
        ok "$(t "The server is running (PID $pid): http://127.0.0.1:$PORT" "Serwer działa (PID $pid): http://127.0.0.1:$PORT" "Der Server läuft (PID $pid): http://127.0.0.1:$PORT")"
        curl -fsS "http://127.0.0.1:$PORT/api/state" 2>/dev/null | "$PY" -c '
import json, sys
s = json.load(sys.stdin)
names = dict(zip(("battle", "idle", "off"), sys.argv[2].split("|")))
print("   " + sys.argv[1], names.get(s["status"], s["status"]),
      ("- " + s.get("map_display", "")) if s["status"] == "battle" else "")' \
            "$(t "state:  " "stan:   " "Status: ")" \
            "$(t "in battle|in the garage|detection off" "w bitwie|w garażu|wykrywanie wyłączone" "im Gefecht|in der Garage|Erkennung aus")" || true
    else
        warn "$(t "The server is not running" "Serwer nie działa" "Der Server läuft nicht")"
    fi
    local mine imported maps
    mine="$(find "$ARCHIVE" -name '*.wotreplay' 2>/dev/null | wc -l)"
    imported="$(find "$IMPORTS" -name '*.wotreplay' 2>/dev/null | wc -l)"
    maps="$(find "$DATA/heatmaps" -name '*.npz' 2>/dev/null | wc -l)"
    echo "   $(t "game:   " "gra:    " "Spiel:  ") $GAME_DIR ($(game_version))"
    echo "   $(t "data:   " "dane:   " "Daten:  ") $(cat "$STAMP_VERSION" 2>/dev/null || t "no extract yet" "brak extract" "noch kein extract")"
    echo "   $(t "replays: $mine yours, $imported imported" "replaye: $mine Twoich, $imported zaimportowanych" "Replays: $mine eigene, $imported importierte")"
    echo "   $(t "maps with a heatmap:" "mapy z heatmapą:" "Karten mit Heatmap:") $maps"
    echo "   $(t "autostart with the game:" "autostart z grą:" "Autostart mit dem Spiel:") $(autostart_state)"
}

# ---------- autostart razem z grą ----------
# Usługa systemd użytkownika uruchamia `wot.sh watch`: co kilka sekund sprawdza, czy działa
# klient gry (WorldOfTanks.exe pod Proton/Wine). Gra wystartowała → aktualizacja danych +
# serwer (+ karta w przeglądarce, jeśli żadna nie jest otwarta). Gra zamknięta → serwer stop.
# Działa niezależnie od tego, czy grę odpalasz ze Steama, launchera czy skrótu.

UNIT="wot-map-helper.service"
UNIT_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/$UNIT"
GAME_PROC='WorldOfTanks\.exe'
WATCH_POLL=${WOT_WATCH_POLL:-5}          # co ile sekund sprawdzamy proces gry
WATCH_GRACE=${WOT_WATCH_GRACE:-30}        # gra musi zniknąć na tyle sekund (restart klienta po patchu, zmiana konta)

# Tylko proces, który SAM jest WorldOfTanks.exe (pierwszy lub drugi argument, gdy Wine
# uruchamia go przez loader), a nie np. `grep WorldOfTanks.exe` w terminalu.
game_running() {
    local pid args
    for pid in $(pgrep -f "$GAME_PROC" 2>/dev/null); do
        args="$(tr '\0' '\n' < "/proc/$pid/cmdline" 2>/dev/null | head -n 2)" || continue
        while IFS= read -r arg; do
            [[ "${arg,,}" == *worldoftanks.exe ]] && return 0
        done <<< "$args"
    done
    return 1
}

autostart_state() {
    if [[ ! -f "$UNIT_FILE" ]]; then t "off" "wyłączony" "aus"; return; fi
    if systemctl --user is-active --quiet "$UNIT"; then t "on (waiting for the game)" "włączony (czeka na grę)" "an (wartet auf das Spiel)"
    else t "on, but the service is not running – see: journalctl --user -u $UNIT" "włączony, ale usługa nie działa – zobacz: journalctl --user -u $UNIT" "an, aber der Dienst läuft nicht – siehe: journalctl --user -u $UNIT"; fi
}

autostart_on() {
    command -v systemctl >/dev/null || die "$(t "no systemd – autostart needs systemctl --user" "brak systemd – autostart wymaga systemctl --user" "kein systemd – der Autostart benötigt systemctl --user")"
    local browser=1
    for arg in "$@"; do
        case "$arg" in
            --no-browser) browser="" ;;
            *) die "$(t "unknown option: $arg" "nieznana opcja: $arg" "unbekannte Option: $arg")" ;;
        esac
    done
    mkdir -p "$(dirname "$UNIT_FILE")"
    cat > "$UNIT_FILE" <<UNIT_EOF
[Unit]
Description=WoT map helper – $(t "server starts and stops with the game" "serwer startuje i kończy się razem z grą" "Server startet und endet mit dem Spiel")
After=graphical-session.target

[Service]
Type=simple
ExecStart=$ROOT/wot.sh watch
Environment=WOT_WATCH_BROWSER=$browser
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target
UNIT_EOF
    systemctl --user daemon-reload
    systemctl --user enable --now "$UNIT" >/dev/null 2>&1 || systemctl --user enable --now "$UNIT"
    systemctl --user restart "$UNIT"
    ok "$(t "Autostart on: the server will start with the game and stop when it closes" "Autostart włączony: serwer wystartuje razem z grą i wyłączy się po jej zamknięciu" "Autostart an: Der Server startet mit dem Spiel und endet mit ihm")"
    [[ -z "$browser" ]] && ok "$(t "Without opening the browser (page: http://127.0.0.1:$PORT)" "Bez otwierania przeglądarki (strona: http://127.0.0.1:$PORT)" "Ohne Browser zu öffnen (Seite: http://127.0.0.1:$PORT)")"
    echo "   log: journalctl --user -u $UNIT -f"
}

autostart_off() {
    if [[ -f "$UNIT_FILE" ]]; then
        systemctl --user disable --now "$UNIT" >/dev/null 2>&1 || true
        rm -f "$UNIT_FILE"
        systemctl --user daemon-reload
    fi
    ok "$(t "Autostart off" "Autostart wyłączony" "Autostart aus")"
}

watch_game() {
    local running="" gone_since=0 now
    NO_BROWSER=1
    stop_on_exit() {
        if [[ -n "$running" ]]; then
            info "$(t "The watcher is quitting – stopping the server" "Watcher kończy pracę – zatrzymuję serwer" "Der Watcher beendet sich – stoppe den Server")"
            stop_server
        fi
        exit 0
    }
    trap stop_on_exit TERM INT
    info "$(t "Waiting for the game (process $GAME_PROC)" "Czekam na grę (proces $GAME_PROC)" "Warte auf das Spiel (Prozess $GAME_PROC)")"
    while true; do
        now=$(date +%s)
        if game_running; then
            gone_since=0
            if [[ -z "$running" ]]; then
                running=1
                info "$(t "The game has started – starting the server" "Gra wystartowała – uruchamiam serwer" "Das Spiel läuft – starte den Server")"
                refresh_data || warn "$(t "updating the data failed – starting with what is there" "aktualizacja danych nie powiodła się – startuję z tym, co jest" "Datenaktualisierung fehlgeschlagen – starte mit den vorhandenen Daten")"
                if [[ -n "${DATA_CHANGED:-}" ]] && server_pid >/dev/null; then stop_server; fi
                start_server || warn "$(t "the server did not start" "serwer nie wystartował" "der Server ist nicht gestartet")"
                [[ -n "${WOT_WATCH_BROWSER:-}" ]] && open_browser_if_needed &
            fi
        elif [[ -n "$running" ]]; then
            (( gone_since == 0 )) && gone_since=$now
            if (( now - gone_since >= WATCH_GRACE )); then
                info "$(t "The game is closed – stopping the server" "Gra zamknięta – zatrzymuję serwer" "Das Spiel ist beendet – stoppe den Server")"
                stop_server
                running=""
                gone_since=0
            fi
        fi
        sleep "$WATCH_POLL" & wait $!
    done
}

# Otwiera kartę tylko, gdy żadna strona nie odpytuje serwera (stara karta łączy się sama w ~2 s).
open_browser_if_needed() {
    sleep 6
    local since
    since="$(curl -fsS "http://127.0.0.1:$PORT/api/clients" 2>/dev/null \
             | "$PY" -c 'import json,sys; v=json.load(sys.stdin)["seconds_since_poll"]; print("" if v is None else v)' || true)"
    if [[ -z "$since" ]] || "$PY" -c "import sys; sys.exit(0 if float('$since') > 10 else 1)"; then
        NO_BROWSER="" open_browser
    fi
}

update_code() {
    if git rev-parse --is-inside-work-tree >/dev/null 2>&1 && [[ -n "$(git remote)" ]]; then
        if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
            warn "$(t "You have local code changes – skipping git pull" "Masz lokalne zmiany w kodzie – pomijam git pull" "Lokale Codeänderungen vorhanden – überspringe git pull")"
        else
            info "$(t "Updating the code (git pull)" "Aktualizuję kod (git pull)" "Aktualisiere den Code (git pull)")"
            git pull --ff-only || warn "$(t "git pull failed – code unchanged" "git pull się nie udał – kod bez zmian" "git pull fehlgeschlagen – Code unverändert")"
        fi
    fi
}

# ---------- komendy ----------

cmd="${1:-start}"
shift || true

case "$cmd" in
    start)
        ensure_venv
        ensure_config
        refresh_data
        if [[ -n "${DATA_CHANGED:-}" ]] && server_pid >/dev/null; then
            info "$(t "New data – restarting the running server" "Nowe dane – restartuję działający serwer" "Neue Daten – starte den laufenden Server neu")"
            stop_server
        fi
        start_server "$@"
        ;;
    update)
        force=""
        [[ "${1:-}" == "--force" ]] && force=1
        update_code
        ensure_venv upgrade
        ensure_config
        refresh_data "$force"
        if server_pid >/dev/null; then
            info "$(t "Restarting the server to load the new data" "Restartuję serwer, żeby wczytał nowe dane" "Starte den Server neu, damit er die neuen Daten lädt")"
            stop_server
            NO_BROWSER=1 start_server
        fi
        ok "$(t "Update finished" "Aktualizacja zakończona" "Aktualisierung abgeschlossen")"
        ;;
    stop)
        ensure_venv
        ensure_config
        stop_server
        ;;
    restart)
        ensure_venv
        ensure_config
        stop_server
        start_server "$@"
        ;;
    status)
        ensure_venv
        ensure_config
        status
        ;;
    import)
        (( $# > 0 )) || die "$(t "give files, folders or a .zip with replays: ./wot.sh import ~/Downloads/replays" "podaj pliki, foldery lub .zip z replayami: ./wot.sh import ~/Pobrane/replaye" "gib Dateien, Ordner oder eine .zip mit Replays an: ./wot.sh import ~/Downloads/replays")"
        ensure_venv
        ensure_config
        update_gamefiles >/dev/null || true
        "$PY" -m wotmap import "$@"
        server_pid >/dev/null && ok "$(t "The running server refreshes the heatmaps after an import by itself (no restart)" "Działający serwer sam odświeża heatmapy po imporcie (bez restartu)" "Der laufende Server aktualisiert die Heatmaps nach dem Import selbst (ohne Neustart)")"
        ;;
    autostart)
        ensure_venv
        ensure_config
        case "${1:-status}" in
            on) shift; autostart_on "$@" ;;
            off) autostart_off ;;
            status) echo "$(t "Autostart with the game:" "Autostart z grą:" "Autostart mit dem Spiel:") $(autostart_state)"
                    if game_running; then echo "$(t "Game: running" "Gra: działa" "Spiel: läuft")"
                    else echo "$(t "Game: not running" "Gra: nie działa" "Spiel: läuft nicht")"; fi ;;
            *) die "$(t "usage: ./wot.sh autostart on|off|status" "użycie: ./wot.sh autostart on|off|status" "Verwendung: ./wot.sh autostart on|off|status")" ;;
        esac
        ;;
    watch)
        ensure_venv
        ensure_config
        watch_game
        ;;
    logs)
        [[ -f "$LOGFILE" ]] || die "$(t "no log (the server has not run in the background)" "brak logu (serwer nie był uruchamiany w tle)" "kein Log (der Server lief noch nicht im Hintergrund)")"
        tail -n 50 -f "$LOGFILE"
        ;;
    -h|--help|help)
        usage
        ;;
    *)
        die "$(t "unknown command: $cmd (see ./wot.sh help)" "nieznana komenda: $cmd (zobacz ./wot.sh help)" "unbekannter Befehl: $cmd (siehe ./wot.sh help)")"
        ;;
esac
