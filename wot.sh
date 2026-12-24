#!/usr/bin/env bash
# Uruchamianie i aktualizacja wot-map-helper.
#
#   ./wot.sh                 = start: aktualizuje dane, uruchamia serwer w tle, otwiera przeglądarkę
#   ./wot.sh start --lan     serwer dostępny z telefonu w sieci lokalnej
#   ./wot.sh start --fg      serwer na pierwszym planie (Ctrl+C kończy)
#   ./wot.sh stop            zatrzymuje serwer
#   ./wot.sh restart
#   ./wot.sh status
#   ./wot.sh update          zależności + kod (git pull) + dane z gry po patchu + heatmapy
#   ./wot.sh update --force  wymusza ponowny extract i przebudowę
#   ./wot.sh import <ścieżki> dodaje replaye innych graczy (pliki, foldery, .zip)
#   ./wot.sh autostart on    serwer sam startuje z grą i wyłącza się po jej zamknięciu
#   ./wot.sh autostart off   [--no-browser przy "on": bez otwierania karty]
#   ./wot.sh autostart status
#   ./wot.sh logs            podgląd logu serwera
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

c_info=$'\e[36m'; c_ok=$'\e[32m'; c_warn=$'\e[33m'; c_err=$'\e[31m'; c_off=$'\e[0m'
info() { printf '%s==>%s %s\n' "$c_info" "$c_off" "$*"; }
ok()   { printf '%s ✓%s %s\n' "$c_ok" "$c_off" "$*"; }
warn() { printf '%s !%s %s\n' "$c_warn" "$c_off" "$*" >&2; }
die()  { printf '%s ✗%s %s\n' "$c_err" "$c_off" "$*" >&2; exit 1; }

# ---------- środowisko ----------

ensure_venv() {
    local upgrade="${1:-}"
    if [[ ! -x "$PY" ]]; then
        info "Tworzę środowisko Pythona (.venv)"
        python3 -m venv --system-site-packages "$VENV" || die "nie udało się utworzyć venv (sudo apt install python3-venv)"
        upgrade=1
    fi
    if [[ -n "$upgrade" ]]; then
        info "Instaluję/aktualizuję zależności"
        mkdir -p "$DATA"
        if ! { "$VENV/bin/pip" install -q --upgrade pip && "$VENV/bin/pip" install -q --upgrade -e '.[dev]'; } \
                >"$DATA/pip.log" 2>&1; then
            tail -n 20 "$DATA/pip.log" >&2
            die "instalacja zależności nie powiodła się (pełny log: data/pip.log)"
        fi
        ok "Zależności gotowe"
    fi
}

# Wartość z config.toml, przeliczona przez wotmap.config (ścieżki z ~ itd.)
cfg() {
    "$PY" -c "from wotmap.config import load; c = load(); v = $1; print('' if v is None else v)"
}

ensure_config() {
    if [[ ! -f config.toml ]]; then
        info "Brak config.toml – szukam gry"
        local found
        found="$("$PY" -m wotmap locate 2>/dev/null | head -n1 || true)"
        [[ -n "$found" ]] || die "nie znaleziono WoT. Skopiuj config.example.toml do config.toml i ustaw game_dir."
        printf 'game_dir = "%s"\n' "$found" > config.toml
        ok "Utworzono config.toml: $found"
    fi
    GAME_DIR="$(cfg c.game_dir)"
    [[ -n "$GAME_DIR" && -d "$GAME_DIR/res" ]] || die "game_dir w config.toml nie wskazuje katalogu gry: '$GAME_DIR'"
    PORT="$(cfg c.port)"
}

game_version() {
    sed -n 's:.*<version>\s*\(.*\)\s*</version>.*:\1:p' "$GAME_DIR/version.xml" 2>/dev/null | head -n1 | xargs
}

# ---------- dane ----------

# Po patchu gry (inna wersja w version.xml) trzeba odświeżyć mapy i listę pojazdów.
update_gamefiles() {
    local force="${1:-}" ver
    ver="$(game_version)"
    local want have
    want="$("$PY" -c 'from wotmap.gamefiles import EXTRACT_VERSION; print(EXTRACT_VERSION)')"
    have="$(cat "$DATA/.extract_version" 2>/dev/null || true)"
    if [[ -z "$force" && -f "$STAMP_VERSION" && "$(cat "$STAMP_VERSION")" == "$ver" && "$want" == "$have" \
          && -f "$DATA/vehicle_classes.json" && -f "$DATA/vehicle_ids.json" && -f "$DATA/vehicle_specs.json" ]]; then
        ok "Dane z gry aktualne ($ver)"
        return 1
    fi
    info "Wyciągam mapy i pojazdy z plików gry (${ver:-nieznana wersja})"
    "$PY" -m wotmap extract
    mkdir -p "$DATA"
    echo "$ver" > "$STAMP_VERSION"
    return 0
}

# Kopiuje replaye z gry do archiwum (nazwa = suma kontrolna, więc bez duplikatów).
# Dzięki temu nawet przy ustawieniu "tylko ostatnia bitwa" każda bitwa zostaje zachowana.
archive_replays() {
    local src="$GAME_DIR/replays" n=0 f sum
    mkdir -p "$ARCHIVE"
    [[ -d "$src" ]] || { warn "brak katalogu $src"; return 0; }
    while IFS= read -r -d '' f; do
        sum="$(md5sum "$f" | cut -c1-16)"
        if [[ ! -e "$ARCHIVE/$sum.wotreplay" ]]; then
            cp -p "$f" "$ARCHIVE/$sum.wotreplay"
            n=$((n + 1))
        fi
    done < <(find "$src" -maxdepth 1 -name '*.wotreplay' ! -name 'temp.wotreplay' -print0)
    local total
    total="$(find "$ARCHIVE" -name '*.wotreplay' | wc -l)"
    if (( n > 0 )); then ok "Nowe replaye: $n (w archiwum: $total)"; else ok "Brak nowych replayów (w archiwum: $total)"; fi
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
        info "Nowa wersja programu liczy więcej danych – pełna przebudowa heatmap"
        force=1
    fi
    if [[ -z "$force" && -f "$STAMP_BUILD" && "${NEW_REPLAYS:-0}" -eq 0 ]] \
       && [[ -z "$(find "${sources[@]}" -name '*.wotreplay' -newer "$STAMP_BUILD" -print -quit 2>/dev/null)" ]]; then
        ok "Heatmapy aktualne"
        return 1
    fi
    if [[ -z "$(find "${sources[@]}" -name '*.wotreplay' -print -quit 2>/dev/null)" ]]; then
        warn "Brak replayów – heatmapy będą puste. Ustaw w grze nagrywanie replayów na „Wszystkie”."
        return 1
    fi
    info "Buduję heatmapy"
    "$PY" -m wotmap build   # archiwum + importy + replays_dirs; zapisuje też $STAMP_BUILD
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
    local host="127.0.0.1" fg=""
    for arg in "$@"; do
        case "$arg" in
            --lan) host="0.0.0.0" ;;
            --fg) fg=1 ;;
            --no-browser) NO_BROWSER=1 ;;
            *) die "nieznana opcja: $arg" ;;
        esac
    done
    if pid="$(server_pid)"; then
        ok "Serwer już działa (PID $pid): http://127.0.0.1:$PORT"
        open_browser
        return
    fi
    if curl -fsS "http://127.0.0.1:$PORT/" >/dev/null 2>&1; then
        die "port $PORT jest zajęty przez inny proces (zmień port w config.toml)"
    fi

    if [[ -n "$fg" ]]; then
        info "Serwer na pierwszym planie (Ctrl+C kończy)"
        (wait_for_server && open_browser) &
        exec "$PY" -m wotmap serve --host "$host"
    fi

    info "Uruchamiam serwer w tle"
    mkdir -p "$DATA"
    nohup "$PY" -m wotmap serve --host "$host" >"$LOGFILE" 2>&1 &
    echo $! > "$PIDFILE"
    if wait_for_server; then
        ok "Serwer działa (PID $(cat "$PIDFILE")): http://127.0.0.1:$PORT"
        [[ "$host" == "0.0.0.0" ]] && ok "Z telefonu: http://$(hostname -I | awk '{print $1}'):$PORT"
        open_browser
    else
        warn "Serwer nie odpowiada. Log:"
        tail -n 20 "$LOGFILE" >&2
        exit 1
    fi
}

stop_server() {
    local pid
    if ! pid="$(server_pid)"; then
        ok "Serwer nie działa"
        return
    fi
    kill "$pid"
    for _ in $(seq 1 25); do
        kill -0 "$pid" 2>/dev/null || break
        sleep 0.2
    done
    kill -0 "$pid" 2>/dev/null && kill -9 "$pid"
    rm -f "$PIDFILE"
    ok "Serwer zatrzymany"
}

status() {
    local pid
    if pid="$(server_pid)"; then
        ok "Serwer działa (PID $pid): http://127.0.0.1:$PORT"
        curl -fsS "http://127.0.0.1:$PORT/api/state" 2>/dev/null | "$PY" -c '
import json, sys
s = json.load(sys.stdin)
print("   stan:", {"battle": "w bitwie", "idle": "w garażu", "off": "wykrywanie wyłączone"}.get(s["status"], s["status"]),
      ("- " + s.get("map_display", "")) if s["status"] == "battle" else "")' || true
    else
        warn "Serwer nie działa"
    fi
    echo "   gra:     $GAME_DIR ($(game_version))"
    echo "   dane:    $(cat "$STAMP_VERSION" 2>/dev/null || echo 'brak extract')"
    echo "   replaye: $(find "$ARCHIVE" -name '*.wotreplay' 2>/dev/null | wc -l) Twoich," \
         "$(find "$IMPORTS" -name '*.wotreplay' 2>/dev/null | wc -l) zaimportowanych"
    echo "   mapy z heatmapą: $(find "$DATA/heatmaps" -name '*.npz' 2>/dev/null | wc -l)"
    echo "   autostart z grą: $(autostart_state)"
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
    if [[ ! -f "$UNIT_FILE" ]]; then echo "wyłączony"; return; fi
    if systemctl --user is-active --quiet "$UNIT"; then echo "włączony (czeka na grę)"; else echo "włączony, ale usługa nie działa – zobacz: journalctl --user -u $UNIT"; fi
}

autostart_on() {
    command -v systemctl >/dev/null || die "brak systemd – autostart wymaga systemctl --user"
    local browser=1
    for arg in "$@"; do
        case "$arg" in
            --no-browser) browser="" ;;
            *) die "nieznana opcja: $arg" ;;
        esac
    done
    mkdir -p "$(dirname "$UNIT_FILE")"
    cat > "$UNIT_FILE" <<UNIT_EOF
[Unit]
Description=WoT map helper – serwer startuje i kończy się razem z grą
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
    ok "Autostart włączony: serwer wystartuje razem z grą i wyłączy się po jej zamknięciu"
    [[ -z "$browser" ]] && ok "Bez otwierania przeglądarki (strona: http://127.0.0.1:$PORT)"
    echo "   log: journalctl --user -u $UNIT -f"
}

autostart_off() {
    if [[ -f "$UNIT_FILE" ]]; then
        systemctl --user disable --now "$UNIT" >/dev/null 2>&1 || true
        rm -f "$UNIT_FILE"
        systemctl --user daemon-reload
    fi
    ok "Autostart wyłączony"
}

watch_game() {
    local running="" gone_since=0 now
    NO_BROWSER=1
    stop_on_exit() {
        if [[ -n "$running" ]]; then
            info "Watcher kończy pracę – zatrzymuję serwer"
            stop_server
        fi
        exit 0
    }
    trap stop_on_exit TERM INT
    info "Czekam na grę (proces $GAME_PROC)"
    while true; do
        now=$(date +%s)
        if game_running; then
            gone_since=0
            if [[ -z "$running" ]]; then
                running=1
                info "Gra wystartowała – uruchamiam serwer"
                refresh_data || warn "aktualizacja danych nie powiodła się – startuję z tym, co jest"
                if [[ -n "${DATA_CHANGED:-}" ]] && server_pid >/dev/null; then stop_server; fi
                start_server || warn "serwer nie wystartował"
                [[ -n "${WOT_WATCH_BROWSER:-}" ]] && open_browser_if_needed &
            fi
        elif [[ -n "$running" ]]; then
            (( gone_since == 0 )) && gone_since=$now
            if (( now - gone_since >= WATCH_GRACE )); then
                info "Gra zamknięta – zatrzymuję serwer"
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
            warn "Masz lokalne zmiany w kodzie – pomijam git pull"
        else
            info "Aktualizuję kod (git pull)"
            git pull --ff-only || warn "git pull się nie udał – kod bez zmian"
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
            info "Nowe dane – restartuję działający serwer"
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
            info "Restartuję serwer, żeby wczytał nowe dane"
            stop_server
            NO_BROWSER=1 start_server
        fi
        ok "Aktualizacja zakończona"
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
        (( $# > 0 )) || die "podaj pliki, foldery lub .zip z replayami: ./wot.sh import ~/Pobrane/replaye"
        ensure_venv
        ensure_config
        update_gamefiles >/dev/null || true
        "$PY" -m wotmap import "$@"
        server_pid >/dev/null && ok "Działający serwer sam odświeża heatmapy po imporcie (bez restartu)"
        ;;
    autostart)
        ensure_venv
        ensure_config
        case "${1:-status}" in
            on) shift; autostart_on "$@" ;;
            off) autostart_off ;;
            status) echo "Autostart z grą: $(autostart_state)"; game_running && echo "Gra: działa" || echo "Gra: nie działa" ;;
            *) die "użycie: ./wot.sh autostart on|off|status" ;;
        esac
        ;;
    watch)
        ensure_venv
        ensure_config
        watch_game
        ;;
    logs)
        [[ -f "$LOGFILE" ]] || die "brak logu (serwer nie był uruchamiany w tle)"
        tail -n 50 -f "$LOGFILE"
        ;;
    -h|--help|help)
        sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'
        ;;
    *)
        die "nieznana komenda: $cmd (zobacz ./wot.sh help)"
        ;;
esac
