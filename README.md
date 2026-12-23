# wot-map-helper

Heatmapy pozycji w **World of Tanks** dla każdej klasy (LT/MT/HT/TD/SPG), budowane z replayów
i wyświetlane w przeglądarce (drugi monitor / telefon). Aplikacja sama wykrywa trwającą bitwę
(mapa, spawn, Twój czołg) i przełącza widok.

## Warstwy

| Twoja klasa | Warstwy |
|---|---|
| **SPG** | najczęstsze cele (wróg stoi w miejscu, ważone: HT/TD > MT > SPG > LT) · pozycje arty, która przeżywa · gdzie stoi wroga arta |
| **LT / MT / HT / TD** | dobre pozycje dla Twojej klasy (ważone przeżyciem) · gdzie zwykle są wrogowie · linie wrogich TD · strefy ostrzału wrogiej arty |

Każdą warstwę da się filtrować po spawnie i fazie bitwy (0–2 min, 2–6 min, 6+ min, auto wg zegara).
Kliknięcie na mapie rysuje okręgi zasięgu działa i widzenia. Kratka A–K / 1–0 jest jak w grze.

## Wykrywanie bitwy na żywo

Nie wymaga żadnych zebranych danych. Źródła, wszystkie to pliki, które gra sama zapisuje:

| Co | Skąd | Kiedy |
|---|---|---|
| mapa | `game.log`: `[SPACE] Loading space: spaces/<mapa>` | ekran ładowania |
| Twój czołg → klasa | `game.log`: `Tips context for battle: ... compactDescr = N` + `data/vehicle_ids.json` | ~2 s później |
| Twoja drużyna | pozycja startowa Twojego pojazdu (`Avatar.set_playerVehicleID` w logu) w `replays/temp.wotreplay` vs. bazy z `meta.json` | początek odliczania |
| powrót do garażu | `game.log`: ładowanie przestrzeni garażu (`h41_…`) | od razu |

W trakcie bitwy `temp.wotreplay` to surowy strumień pakietów bez nagłówka JSON (nagłówek
i szyfrowanie gra dopisuje po bitwie). Drużyna wymaga więc włączonego nagrywania replayów.
Na mapach bez baz (np. szturm, tryby specjalne) spawn trzeba wybrać ręcznie.

## Zgodność z zasadami gry

Program **nie** czyta pamięci gry, **nie** modyfikuje klienta i **nie** pokazuje niczego
o bieżącej bitwie poza tym, co i tak wiesz na starcie (mapa, Twoja drużyna, Twój czołg).
Z nagrania trwającej bitwy czyta wyłącznie własną pozycję startową, nigdy pozycje innych graczy. Heatmapy to statystyka z
wcześniejszych bitew, czyli ta sama wiedza co w poradnikach map.
Nie przerabiaj tego na nakładkę w grze ani nie dodawaj śledzenia wrogów na żywo, bo to już
podpada pod zakazane mody.

## Szybki start

```bash
./wot.sh            # przygotowuje wszystko, uruchamia serwer w tle i otwiera przeglądarkę
./wot.sh update     # po patchu gry / co jakiś czas: zależności, kod, mapy, heatmapy
./wot.sh stop | restart | status | logs
./wot.sh start --lan   # podgląd z telefonu w sieci lokalnej
```

`./wot.sh` przy każdym starcie kopiuje nowe replaye z gry do `data/replays_archive/`
(bez duplikatów, więc nawet przy „tylko ostatnia bitwa” każda bitwa zostaje), przebudowuje
heatmapy, jeśli coś przybyło, a po zmianie wersji gry robi ponowny `extract`.

## Automatyczna aktualizacja po bitwie

Działający serwer sam aktualizuje dane: po powrocie do garażu (z `game.log`, a dodatkowo co minutę)
kopiuje nowy replay do archiwum, dokłada tę jedną bitwę do heatmapy jej mapy (ok. 0,2 s)
i odświeża stronę. Na stronie pojawia się na chwilę „Heatmapy zaktualizowane: +1 bitwa (mapa)”.
Restart nie jest potrzebny. Log: `./wot.sh logs`.

`./wot.sh update` nadal przydaje się po patchu gry (nowe mapy i pojazdy) albo gdy chcesz przeliczyć
wszystko od zera (`--force`).

## Instalacja

```bash
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -e '.[dev]'
cp config.example.toml config.toml      # ustaw game_dir
.venv/bin/python -m wotmap locate       # pomaga znaleźć katalog gry w Wine/Lutris/Steam
```

Steam (snap): katalog gry to `~/snap/steam/common/.local/share/Steam/steamapps/common/World of Tanks/eu`
(klient siedzi w podfolderze regionu). Sprawdzone na kliencie v.2.4.2.2.

W grze: **Ustawienia → Ogólne → Nagrywanie replayów: „Wszystkie”** (przy „Ostatnia bitwa” każdy replay nadpisuje poprzedni) (wymagane do auto-wykrywania i do zbierania danych).

## Użycie

```bash
.venv/bin/python -m wotmap extract          # mapy, minimapy, bazy, klasy pojazdów z plików gry
.venv/bin/python -m wotmap build            # heatmapy z <game_dir>/replays (lub podaj katalogi)
.venv/bin/python -m wotmap build ~/replaye_z_netu --append
.venv/bin/python -m wotmap serve            # http://127.0.0.1:8765
.venv/bin/python -m wotmap serve --host 0.0.0.0   # podgląd z telefonu w LAN
```

Podgląd bez gry: `.venv/bin/python scripts/make_demo.py && .venv/bin/python -m wotmap serve`
(mapa „Demo”, dane losowe).

## Gdy build nie widzi pozycji

Nagłówek replaya jest stabilny, ale format pakietów zmienia się z patchami. Uruchom:

```bash
.venv/bin/python -m wotmap inspect ścieżka/do/bitwy.wotreplay
```

Pokaże typy pakietów i ile pozycji znalazł. Jeśli 0 albo „ID pojazdów nie pasują”, poszukaj
częstego typu pakietu i ustaw `position_packet` / `position_offset` w `config.toml`.

## Ograniczenia

- Dokładne pozycje (pakiet 0x0A) są w replayu tylko dla pojazdów w pobliżu nagrywającego
  lub wykrytych, także sojuszników. Warstwy pokazują więc „gdzie zwykle się kogoś widzi”.
- W trybie standardowym większość map nie ma w plikach gry punktów spawnu, tylko bazy.
- Jakość zależy od liczby bitew na mapę i spawn. Licznik jest w panelu; sensownie robi się od ~30.
- Wczesna faza jest liczona od pierwszego ruchu pojazdu (koniec odliczania); auto-faza w UI
  zakłada ~35 s od ekranu ładowania do startu.
- Po ręcznym `python -m wotmap build` zrestartuj `serve` (`./wot.sh` robi to sam).

## Struktura

```
wotmap/replay.py      parser .wotreplay (nagłówek JSON + Blowfish/zlib + pakiety)
wotmap/packed_xml.py  dekoder binarnego XML BigWorld
wotmap/gamefiles.py   extract z res/packages/*.pkg
wotmap/heatmap.py     agregacja: [rodzaj, drużyna, klasa, faza, wiersz, kolumna]
wotmap/compose.py     warstwy zależne od klasy gracza
wotmap/live.py        wykrywanie bitwy z temp.wotreplay
wotmap/server.py      HTTP (stdlib) + wotmap/web/ (frontend)
```
