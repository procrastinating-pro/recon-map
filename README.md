# wot-map-helper

Heatmapy pozycji w **World of Tanks** dla każdej klasy (LT/MT/HT/TD/SPG), budowane z replayów
i wyświetlane w przeglądarce (drugi monitor / telefon). Aplikacja sama wykrywa trwającą bitwę
(mapa, spawn, Twój czołg) i przełącza widok.

## Warstwy

| Twoja klasa | Warstwy |
|---|---|
| **SPG** | najczęstsze cele (wróg stoi w miejscu, ważone: HT/TD > MT > SPG > LT) · pozycje arty, która przeżywa i zadaje obrażenia · gdzie stoi wroga arta · gdzie ginie arta |
| **LT / MT / HT / TD** | dobre pozycje dla Twojej klasy (przeżywalność + zadane obrażenia) · gdzie zwykle są wrogowie · linie wrogich TD · strefy ostrzału wrogiej arty · gdzie najczęściej ginie Twoja klasa |

**Dobre pozycje** to w połowie czas spędzony tam przez czołgi, które przeżyły, a w połowie
obrażenia zadane z tego miejsca (proporcję ustawia `damage_share` w `config.toml`).
Obrażenia i zniszczenia pochodzą z trafień zapisanych w replayu (`Vehicle.onHealthChanged`:
kto, kogo, ile HP). Strzał liczy się w miejscu strzelca, zniszczenie w miejscu ofiary.

Przy każdej warstwie jest **n**, czyli ile pojazdów danej klasy jest w danych. Przy n < 10
pojawia się ⚠: warstwa jest orientacyjna. Więcej danych da import replayów innych graczy.

Każdą warstwę da się filtrować po spawnie i fazie bitwy (0–2 min, 2–6 min, 6+ min, auto wg zegara).
Kliknięcie na mapie rysuje okręgi zasięgu działa i widzenia. Kratka A–K / 1–0 jest jak w grze.

## Zasięgi z plików gry

`extract` zapisuje do `data/vehicle_specs.json` parametry każdego pojazdu w konfiguracji top,
czyli ostatniej wieży i najwyższego poziomem działa. Zapisywane są nazwa, poziom, zasięg widzenia
(`circularVisionRadius`), zasięg działa i prędkość pocisku podstawowego.

- **Pojazd** ustawia się sam po wykryciu bitwy. Można go też wpisać ręcznie w panelu, a wybór
  jest zapamiętywany. Pojazd ustawia klasę i oba okręgi zasięgu.
- **Zasięg działa** = `min(maxDistance, v²·sin(2θ)/g)`, gdzie θ to maks. podniesienie lufy (≤ 45°).
  Dla czołgów wychodzi `maxDistance` (720 m), dla arty zasięg z balistyki, np. G.W. Panther 1299 m.
- **Widzenie**: wartość bazowa plus wybrany bonus (załoga, optyka), ucięta do 445 m jak w grze.
- **Arta**: po kliknięciu swojej pozycji cele poza zasięgiem działa są przygaszone.
  Podpowiedź pod kursorem pokazuje odległość i przybliżony czas lotu pocisku, albo
  „poza zasięgiem”. Czas lotu liczony jest na płaskim terenie, po niskim torze lotu.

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
./wot.sh import ~/Pobrane/replaye   # replaye innych graczy (pliki, foldery, .zip)
./wot.sh autostart on  # serwer startuje razem z grą i wyłącza się po jej zamknięciu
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

## Import replayów innych graczy

Twoje bitwy to kilka replayów na mapę, a do wiarygodnych heatmap potrzeba ich dziesiątek.
Pobierz replaye ręcznie (np. paczki z wotreplays) i dodaj je:

```bash
./wot.sh import ~/Pobrane/replaye           # folder (też podfoldery)
./wot.sh import paczka.zip bitwa.wotreplay  # .zip i pojedyncze pliki
```

Każdy plik jest sprawdzany. Odrzucane są pliki uszkodzone, replaye z innym formatem pakietów
(inna wersja gry) i małe bitwy (poniżej 10 pojazdów). Kopie lądują w `data/replays_import/`
pod nazwą z sumy kontrolnej, więc ten sam replay nigdy nie liczy się dwa razy, także gdy jest
już w archiwum Twoich bitew. Nowe bitwy są od razu dokładane do heatmap, a działający serwer
sam to zauważa i odświeża stronę. Restart nie jest potrzebny.

Import zbiera wszystko, co jest w pliku, także pozycje innych graczy z cudzych bitew.
To ta sama wiedza co w poradnikach map. Nic nie dotyczy bitwy, którą właśnie grasz.

## Autostart razem z grą

```bash
./wot.sh autostart on               # albo: on --no-browser
./wot.sh autostart status | off
journalctl --user -u wot-map-helper -f   # co robi
```

Instaluje usługę systemd użytkownika (`~/.config/systemd/user/wot-map-helper.service`),
która co 5 s sprawdza, czy działa proces `WorldOfTanks.exe`, czyli klient pod Proton/Wine.
Działa niezależnie od tego, czy grę uruchamiasz ze Steama, czy z launchera.

- **Gra wystartowała**: aktualizacja danych (jak `./wot.sh start`), start serwera
  i otwarcie strony w przeglądarce, ale tylko gdy żadna karta nie jest już otwarta.
- **Gra zamknięta**: po 30 s bez procesu gry serwer jest zatrzymywany. Ten zapas obejmuje
  restart klienta po patchu.

Usługa startuje razem z sesją. Możesz ją wyłączyć przez `./wot.sh autostart off`.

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
.venv/bin/python -m wotmap build            # od zera: archiwum + importy + replays_dirs
.venv/bin/python -m wotmap import ~/replaye_z_netu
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
- Obrażenia widać tylko wtedy, gdy strzelec był w zasięgu nagrywającego. Ukryta wroga arta
  albo TD daleko w krzakach nie mają pozycji, więc ich strzały nie trafiają do warstwy.
- Zasięgi dotyczą konfiguracji top i pocisku podstawowego. Różnice wysokości terenu nie są
  uwzględniane: z góry arta strzela dalej, pod górę bliżej.
- Import nie rozróżnia trybów bitwy: szturm i bitwa spotkaniowa mieszają się ze standardem.

## Struktura

```
wotmap/replay.py      parser .wotreplay (nagłówek JSON + Blowfish/zlib + pakiety)
wotmap/packed_xml.py  dekoder binarnego XML BigWorld
wotmap/gamefiles.py   extract z res/packages/*.pkg
wotmap/heatmap.py     agregacja: [rodzaj, drużyna, klasa, faza, wiersz, kolumna]
wotmap/compose.py     warstwy zależne od klasy gracza
wotmap/live.py        wykrywanie bitwy z game.log i temp.wotreplay
wotmap/autoupdate.py  dokładanie bitw po powrocie do garażu, przeładowanie po imporcie
wotmap/importer.py    import replayów innych graczy
wotmap/server.py      HTTP (stdlib) + wotmap/web/ (frontend)
```
