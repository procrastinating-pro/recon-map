# recon-map

## 🧠 Mapa do World of Tanks, która sama się uczy, gdy grasz

**Ty grasz. Ona zapamiętuje.** Po każdej bitwie Recon Map sam dokłada ją do swojej wiedzy: gdzie czołgi
przeżywały, skąd zadawały obrażenia, którędy jechał wróg i gdzie kończyły się błędy. Przy następnej bitwie
na tej mapie podpowiedzi są już o nią mądrzejsze. Bez klikania i bez wysyłania czegokolwiek do sieci.

**Każda bitwa, wygrana czy przegrana, uczy Twoją mapę.**

Zobaczysz ją w przeglądarce, na drugim monitorze. Sama wykrywa trwającą bitwę (mapę, spawn
i Twój czołg) i pokazuje pozycje dla Twojej klasy: LT, MT, HT, TD albo SPG.

💬 **Masz problem albo pomysł? Rozwijajmy Recon Map razem!** Napisz w
[Dyskusjach na GitHubie](https://github.com/procrastinating-pro/recon-map/discussions): co nie działa, czego brakuje
i co sprawdza się w Twoich bitwach. Przy problemie podaj system, wersję programu i komunikat błędu.
Chętnie przyjmę też poprawki w kodzie.

### ⬇️ Pobierz

| System | Instalator | Jak zainstalować |
|---|---|---|
| 🪟 **Windows** 10/11 (64-bit) | [Pobierz `.exe`](https://github.com/procrastinating-pro/recon-map/releases/latest) | uruchom plik `recon-map-…-setup.exe` |
| 🐧 **Linux**: Debian 12+, Ubuntu 24.04+ | [Pobierz `.deb`](https://github.com/procrastinating-pro/recon-map/releases/latest) | `sudo apt install ./recon-map_*_all.deb` |

Linki otwierają najnowsze wydanie; plik wybierz z listy „Assets”. Szczegóły: [Instalatory](#instalatory).

❤️ **Podoba Ci się Recon Map?** Program jest darmowy. Jeśli chcesz wesprzeć jego rozwój, możesz
[zostać sponsorem procrastinating-pro na GitHubie](https://github.com/sponsors/procrastinating-pro).

> **Nieoficjalne narzędzie fanowskie.** Projekt nie jest związany z Wargaming.net, nie jest przez
> nią wspierany ani zatwierdzony. „World of Tanks” i „Wargaming” to znaki towarowe Wargaming.net.
> Repozytorium zawiera kod i kilka zrzutów ekranu, a żadnych plików gry. Minimapy, mapy wysokości i parametry pojazdów program
> wyciąga lokalnie z Twojej instalacji gry (`data/`, poza repo). Nie rozpowszechniaj ich,
> bo należą do Wargaming. Używasz na własną odpowiedzialność; zasady gry opisuje sekcja
> [Zgodność z zasadami gry](#zgodność-z-zasadami-gry).

## Co z tego masz jako gracz

Ładuje się bitwa, a Ty zastanawiasz się, gdzie jechać? Recon Map sam rozpoznaje mapę, Twój czołg
i spawn, i pokazuje na drugim monitorze, co na tej mapie działało we wcześniejszych bitwach.

- **Dokąd jechać:** do trzech najlepszych pozycji dla Twojej klasy.
- **Czy zdążysz:** Twój typowy czas dojazdu i najwcześniejszy typowy czas wroga.
- **Czego się spodziewać:** gdzie zwykle stoją wrogowie, skąd strzelają TD i gdzie najczęściej ginie Twoja klasa.
- **Gdzie się schować:** miejsca osłonięte przed artą i stanowiska hull-down.
- **W co strzelać:** Twój czołg przeciw każdemu przeciwnikowi z bitwy: przebicie, liczba strzałów, wykrycie, DPM.
- **Grasz artą?** Najczęstsze cele oraz to, dokąd pocisk doleci, a gdzie zasłoni go budynek lub wzgórze.

W trakcie bitwy nic nie klikasz, a po bitwie program sam dokłada ją do danych.
**Nie pokazuje, gdzie wrogowie są teraz**, tylko gdzie zwykle bywali, jak poradnik do mapy.

**Na początku mapa jest prawie pusta**, bo uczy się z Twoich replayów. Szybciej zapełni ją
[import replayów innych graczy](#import-replayów-innych-graczy). Jak zacząć: [pobierz najnowszą wersję](https://github.com/procrastinating-pro/recon-map/releases/latest),
a w grze włącz nagrywanie replayów „Wszystkie”.

## Jak to wygląda

![Tiger II na Prochorowce: najlepsze pozycje, pole widzenia, typowe miejsca wrogów, plan na start i składy drużyn](docs/img/bitwa-ht.jpg)

*Ciężki czołg: najlepsze pozycje P1–P3, typowe miejsca wrogów, plan na start i składy drużyn. Przyciemnione w niebieskim okręgu: czego nie widać z P1.*

![Macierz starć: przebicie, liczba strzałów, wykrycie i DPM przeciw każdemu przeciwnikowi](docs/img/macierz-starc.jpg)

*Macierz starć: wszystkie pociski Twojego czołgu i każdego przeciwnika.*

![Artyleria na Karelii: widok dowódcy, cele, pozycje i miejsca, do których pocisk nie doleci](docs/img/arta.jpg)

*Arta: widok dowódcy z miejscami dla sojuszników D1, D2… na pierwsze starcie, trasa kołowego LT, typowe cele i miejsca, do których pocisk nie doleci (szare, w ukośne pasy).*

<details>
<summary>Więcej: styl „Heatmapa”</summary>

![Prochorowka w stylu Heatmapa](docs/img/heatmapa.jpg)

*Ta sama Prochorowka w stylu „Heatmapa”.*

</details>

Mapy i statystyki są prawdziwe, bitwa i składy drużyn przykładowe. Widoczne na zrzutach minimapy należą do Wargaming.net.

## Jak liczone są statystyki

Wszystko pochodzi z replayów: Twoich i zaimportowanych. Mapa jest podzielona na siatkę 64 × 64 pola,
a program zapisuje, co działo się w każdym polu, osobno dla klasy, spawnu i fazy bitwy.

| Co widzisz | Jak to jest liczone |
|---|---|
| **Najlepsze pozycje (P1–P3)** | pół na pół: czas spędzony w danym miejscu i zadane stamtąd obrażenia. Czas czołgów, które zginęły, liczy się tylko w 25% |
| **Gdzie są wrogowie** | ile czasu wrogowie tam spędzali, gdy byli wykryci (znaki ◇ i linie TD: tylko gdy stali w miejscu) |
| **Gdzie ginie Twoja klasa** | miejsca zniszczenia czołgów Twojej klasy z Twojego spawnu |
| **Czas dojazdu** | 20. percentyl, czyli mniej więcej co piąty czołg był tam tak szybko lub szybciej |
| **„Zdążysz”** | Twoja klasa jest na miejscu co najmniej 5 s przed najwcześniejszym typowym wrogiem w promieniu 100 m |
| **Osłona przed artą, hull-down, pole widzenia** | obliczone z rzeźby terenu; osłona i pole widzenia także z budynków |
| **Macierz starć** | parametry czołgów z plików gry, w konfiguracji top |

**Poziom czołgu:** im bliżej Twojego poziomu, tym mocniej coś się liczy: ten sam 100%, o jeden dalej 50%,
o dwa 25%, dalej 10%. Dla Twojej klasy w Twojej drużynie liczy się poziom czołgu, dla reszty poziomy całej bitwy.

**Ile temu ufać:** przy każdej warstwie jest **n**, czyli liczba czołgów w danych, a ⚠ oznacza, że to za mało.
Sensownie robi się od około 30 bitew na mapę. Przy P1–P3 widać też, **z ilu bitew** wynika dana pozycja:
„1 bitwa” to pojedynczy przypadek, a nie sprawdzone miejsce.

**Czego statystyki nie mówią:**

- To nie są szanse na wygraną. Wygrane i przegrane bitwy liczą się tak samo.
- Wrogów widać w replayu tylko po wykryciu, więc ukryty TD albo arta mogą nie zostawić śladu.
- Częsta pozycja nie zawsze jest dobra, zwłaszcza gdy danych jest mało.

## Warstwy

| Twoja klasa | Warstwy |
|---|---|
| **SPG** | najczęstsze cele (wróg stoi w miejscu, ważone: HT/TD > MT > SPG > LT) · pozycje arty, która przeżywa i zadaje obrażenia · gdzie stoi wroga arta · gdzie ginie arta |
| **LT / MT / HT / TD** | dobre pozycje dla Twojej klasy (przeżywalność + zadane obrażenia) · gdzie zwykle są wrogowie · linie wrogich TD · strefy ostrzału wrogiej arty · gdzie najczęściej ginie Twoja klasa |

**Dobre pozycje** to w połowie czas spędzony tam przez czołgi (tych, które zginęły, z wagą `dead_weight`,
domyślnie 0,25), a w połowie obrażenia zadane z tego miejsca (proporcję ustawia `damage_share` w `config.toml`).
Obrażenia i zniszczenia pochodzą z trafień zapisanych w replayu (`Vehicle.onHealthChanged`:
kto, kogo, ile HP). Strzał liczy się w miejscu strzelca, zniszczenie w miejscu ofiary.

Przy każdej warstwie jest **n**, czyli ile pojazdów danej klasy jest w danych. Przy n < 10
pojawia się ⚠: warstwa jest orientacyjna. Więcej danych da import replayów innych graczy.

Każdą warstwę da się filtrować po spawnie i fazie bitwy (0–2 min, 2–6 min, 6+ min, auto wg zegara).
Kliknięcie na mapie rysuje okręgi zasięgu działa i widzenia. Kratka A–K / 1–0 jest jak w grze.

### Które bitwy się liczą

- **Tylko tryb standardowy.** Bitwy spotkaniowe, szturm, Natarcie (7 na 7) i linia frontu używają
  innych baz i spawnów, więc są pomijane; `build` i `import` mówią, ile ich było.
- **Ważenie po poziomie** (przełącznik w panelu, domyślnie włączone). Bitwa, w której mógł zagrać czołg
  Twojego poziomu, liczy się w pełni, o poziom dalej w połowie, o dwa w ćwierci, dalej w 10%.
  Czołgi **Twojej klasy** w Twojej drużynie (dobre pozycje, zgony, czasy dojazdu) ważone są tą samą
  skalą, ale według **własnego** poziomu: dla ciężkiego VIII ósemka liczy się w pełni, siódemka w połowie.
  Liczą się proporcje, więc mapa nie znika, gdy są same bitwy z innych poziomów. Panel pokazuje,
  ile bitew i czołgów Twojej klasy jest z Twojego poziomu. **n** to nadal prawdziwa liczba pojazdów, a ⚠ uwzględnia wagi.

## Znakowanie taktyczne

Domyślny styl zamiast plam: **obszary z kreskowaniem i konturami** (cienki kontur = 30%
natężenia, gruby = 65%). Do tego znaki w uproszczonym stylu APP-6:

| Znak | Znaczenie |
|---|---|
| niebieski prostokąt **P1–P3** | najlepsze pozycje Twojej klasy (przeżywalność + obrażenia) |
| czerwony romb | gdzie dana klasa wroga zwykle stoi w tej fazie bitwy |
| ikona w ramce | ukośna kreska = LT (rozpoznanie), owal = MT, owal z kreską = HT, Λ = TD, koło = arta |
| niebieski łuk **HD** | stanowisko hull-down (z terenu, tylko tam, gdzie Twoja drużyna jeździ) |
| czerwona przerywana **LF 1:00** | linia fazowa: dokąd wróg typowo dociera najwcześniej w danym czasie |
| zielone kreskowanie krzyżowe | teren zasłania tor pocisku wrogiej arty (gdy grasz artą: sam zielony kontur) |
| białe × | zgony Twojej klasy |
| przyciemnienie w okręgu | czego nie widać z punktu analizy (teren i budynki) |
| szare w ukośne pasy, z białym obrysem (arta) | z punktu analizy pocisk tam nie doleci, bo tor zasłania teren albo budynek |
| niebieskie kółko **TY** | Twoja pozycja na żywo (opcja, można wyłączyć) |
| OBJ · BAZA | bazy: niebieska ciągła = Twoja, czerwona przerywana = wroga |

Na start wszystkie warstwy i opcje są włączone; wyłączone ręcznie przełączniki zapamiętuje przeglądarka.

Na szerokim ekranie wszystko mieści się bez przewijania: mapa na środku, plan i składy po lewej (grając artą:
plan i widok dowódcy, a składy po prawej), ustawienia po prawej. Gdy miejsca jest mało, tekst w panelach się zmniejsza.

Styl „Heatmapa” w panelu przywraca dawne plamy.

## Bez klikania: punkt analizy, plan na start, skład bitwy

Pole widzenia i tor lotu arty liczą się same. Punkt analizy wybierany jest w tej kolejności:
kliknięty punkt (jeśli klikniesz; „Wyczyść” wraca do automatu) → Twoja pozycja na żywo (opcja)
→ Twój spawn w trwającej bitwie → najlepsza pozycja (arta: P z największym pokryciem celów,
pozostałe klasy: P1). Panel pokazuje „Liczone z: …”.

- **Plan na start**: dla P1–P3 liczba bitew, z których wynika pozycja (Twoja klasa stała tam
  co najmniej 5 s albo stamtąd trafiała, w wybranej fazie; 1 = pojedynczy przypadek), typowy czas dojazdu Twojej klasy i najwcześniejszy czas
  dotarcia wroga w promieniu 100 m (z klasą), z oceną „zdążysz” albo „wróg może być pierwszy”
  (zapas 5 s). Dla arty dodatkowo **trafisz N% celów**: jaki udział typowych pozycji wroga
  (warstwa celów) pocisk z tej pozycji dosięga, tor lotu liczony nad terenem i budynkami.
  Kliknięcie wiersza ustawia punkt analizy na tę pozycję.
- **Skład bitwy**: wrogowie i sojusznicy, pogrupowani według klas, z poziomami. To ta sama
  lista, którą gra pokazuje na ekranie ładowania (pakiet listy areny na początku nagrania).
  Sprawdzone na 1710 z 1710 pojazdów z replayów. Macierz starć pokazuje wtedy dokładnie
  przeciwników z bieżącej bitwy. Osłona przed artą liczona jest balistyką prawdziwej wrogiej
  arty, a gdy wrogiej arty nie ma, warstwa znika i panel to mówi.
- **Moja pozycja na żywo** (opcja w panelu, można wyłączyć): z nagrania trwającej bitwy czytana
  jest wyłącznie pozycja **Twojego** pojazdu, czyli to, co i tak widzisz w grze. Nie daje
  żadnej ukrytej wiedzy; pozycji innych pojazdów program nie zapamiętuje. Serwer udostępnia ją
  tylko wtedy, gdy strona z włączoną opcją o nią prosi.

## Widok dowódcy (arta)

Grając artą, masz czas się rozglądać. Panel „Widok dowódcy” i turkusowe znaki **D1, D2…** pokazują,
gdzie warto widzieć sojuszników danego typu, żeby dało się ich wesprzeć **w pierwszym starciu**. Niezależnie
od wybranej fazy liczą się pierwsze 2 minuty i tylko Twoja połowa mapy: pola, do których Twoja drużyna ma drogą
bliżej niż wróg (gdy na mapie są bitwy tylko z jednego spawnu: bliżej w linii prostej), z typowymi celami w promieniu 500 m. W trakcie bitwy typy biorą się
z listy czołgów na ekranie ładowania, bez bitwy widać typowe rodzaje. Kliknięcie wiersza wyróżnia miejsce.

- **MT, HT, TD**: miejsca wybierają replaye (dobre pozycje danej klasy, bez pól spawnu), a teren je
  opisuje: otwarta linia strzału, osłony po bokach (budynek albo skarpa), hull-down, osłona przed wrogą artą.
  Rola z plików gry przesuwa wybór: snajperskie w stronę otwartych miejsc, szturmowe w stronę osłoniętych.
- **LT według rozpoznania, nie obrażeń.** Gąsienicowy dostaje stanowisko, z którego widać najwięcej typowych
  pozycji wroga (nie bliżej niż 150 m), kołowy trasę ze spawnu do punktu, w którym powinien zawrócić.
  Trasa biegnie po polach, którymi w replayach ktoś jechał.
- **Wesprzesz N% celów w pobliżu**: do jakiej części typowych celów 50–400 m od tego miejsca doleci Twój
  pocisk. Liczone z klikniętego punktu albo Twojej pozycji, a dopóki stoisz na spawnie, z najlepszej pozycji P.

Ograniczenia:

- **To podpowiedź, nie ranking.** Na 114 bitwach sam teren nie przewidywał, gdzie czołg wypadnie dobrze,
  a miejsca z innych bitew na tej samej mapie tylko słabo. Rola mówi, jak te czołgi zwykle grają; nie
  sprawdzaliśmy, czy dopasowanie roli do miejsca poprawia wynik.
- Większość miejsc wynika na razie z jednej bitwy (żółte „z 1 bitwy”).
- Krzaków nie ma w danych: wiadomo, skąd LT zobaczy wroga, ale nie, gdzie się schowa.
- Widok nie wie, gdzie sojusznicy są teraz, i nie śledzi ich (patrz „Zgodność z zasadami gry”).

## Czasy dotarcia (linie fazowe)

Dla każdej komórki mapy: kiedy pojazdy po raz pierwszy do niej docierają, liczone od startu
bitwy, w przedziałach po 10 s. Pokazywany czas to 20. percentyl, czyli „najwcześniej typowo”,
a nie pojedynczy rekord. Dziury w danych do 10 s są wypełniane linią prostą. Liczy się tylko
drużyna nagrywającego, bo sojuszników widać w replayu zawsze, a wrogów tylko po wykryciu.
Czasy wroga biorą się więc z replayów nagranych z przeciwnego spawnu. Do tego przydaje się import.
Pod kursorem widać czasy per klasa, np. „wróg najwcześniej: LT 0:25 · MT 0:40 · HT 1:20”.

## Macierz starć

Przycisk **Macierz starć** w górnym pasku pokazuje zamiast mapy, dla wybranego pojazdu, porównanie z najczęstszymi przeciwnikami z Twoich replayów
(±2 poziomy). Przeciwników można dopisać ręcznie. Każdy pocisk ma osobną tabelę: w pierwszej jest podstawowy
pocisk Twój i przeciwnika, w drugiej drugi, w trzeciej trzeci (zwykle HE). Kolumny:

- **Ty → on**: Twoje przebicie na wybranym dystansie przeciw nominalnemu pancerzowi kadłuba
  (przód, bok, tył) i wieży. Kolory: zielony ≥ 1,8×, żółty 1,1–1,8× (zależy od kąta),
  czerwony < 1,1×. **OVM** oznacza przebicie kalibrem (kaliber > 3× grubość płyty).
- **On → Ty**: to samo dla jego pocisku przeciw Twojemu pancerzowi.
- **Strzały**: ile trafień z przebiciem potrzeba do zniszczenia.
- **Wykrycie**: z jakiej odległości Ty widzisz jego, a on Ciebie, obaj na postoju:
  `zasięg − (zasięg − 50) · kamuflaż`, bez krzaków.
- **DPM**: obrażenia na minutę danym pociskiem, przy założeniu przebicia (HE bez przebicia zadaje dużo mniej).
  Kolor: porównanie z podstawowym pociskiem drugiej strony.

W tym widoku panele mapy są schowane. Pojazd i bonus do widzenia ustawia się w widoku mapy.

Domyślny dystans to mediana odległości, z których Twoja klasa trafiała na tej mapie (z replayów).
Pancerz jest **nominalny, bez nachylenia**: realnie, zwłaszcza z przodu, bywa dużo grubszy.
Przebicie spada liniowo między 100 a 500 m (`piercingPower` z plików gry).

## Analiza terenu

`extract` zapisuje mapę wysokości każdej mapy (`data/maps/<mapa>/terrain.npz`, siatka co 1,56
albo 3,125 m, z kafli `spaces/<mapa>/*.cdata_processed`).

- **Pole widzenia**: z punktu analizy przyciemnia to, czego nie widać z wysokości działa
  (2,3 m) w zasięgu widzenia.
- **Arta: dokąd doleci pocisk**: niski tor pocisku z punktu analizy do każdego miejsca,
  z prędkością pocisku, grawitacją i maks. podniesieniem lufy z plików gry (wybrana arta albo
  typowa arta poziomu) oraz z różnicą wysokości. Szary obszar w ukośne pasy oznacza, że tor zasłania teren
  albo budynek, przyciemnienie, że cel jest poza zasięgiem. Pod kursorem widać
  „lot ~3,2 s” albo „tor zasłania teren lub budynek – nie doleci”. Z bliska tor jest bardzo
  płaski (na 150 m wznosi się kilka metrów), więc w miastach domy zasłaniają dużo.
- **Osłona przed artą**: dla pozycji, w których zwykle stoi wroga arta, liczony jest niski tor
  pocisku typowej arty Twojego poziomu do każdej komórki. Jeśli teren go przecina, komórka
  jest osłonięta. Pokazywane tylko tam, gdzie Twoja drużyna bywa.
- **Hull-down**: grzbiet 0,8–2,1 m nad gruntem 4–16 m przed pojazdem, w kierunku, z którego
  zwykle przychodzi wróg (±20°), przy wolnym widoku z wysokości wieży 30–300 m dalej.

**Budynki** (od wersji danych 3): `extract` czyta ze `spaces/<mapa>/space.bin` obiekty
statyczne (sekcje BSMI: macierze instancji, BSMO: bbox i nazwy modeli). Brane są budynki, mury,
wagony i wraki od 2 m wysokości, jako prostopadłościany z bbox modelu, zapisane w `terrain.npz`
jako wysokość wierzchu (`obj_dm`, siatka ok. 1 m). Uwzględniają je pole widzenia, tor lotu arty, osłona przed
artą i widok znad grzbietu przy hull-down (sam grzbiet HD to tylko teren). Ograniczenia:

- bbox bywa większy niż ściany (np. dom w kształcie L), więc w gęstej zabudowie pole widzenia jest zaniżone.
  Na Ensku i Berlinie program uznaje za możliwe tylko 33–39% trafień z replayów, na otwartych mapach ok. 75%;
- dachy, wnętrza hal i część ruin są pominięte, bo czołgi pod nimi i przez nie jeżdżą;
- gdy pozycja P wypada w budynku, widok liczy się z najbliższego wolnego miejsca (do 30 m);
- 10 m wokół strzelca i 4 m przy celu przeszkody są pomijane (czołg nie stoi w budynku);
- **skał, drzew i krzaków nie ma**: wzgórza są w mapie wysokości, a prostopadłościan wokół
  skały zasłaniałby dużo więcej niż w grze. Domy zniszczalne liczone są jak całe.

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
| skład obu drużyn | `replays/temp.wotreplay`: lista pojazdów areny (nick, czołg, drużyna), jak na ekranie ładowania | początek odliczania |
| Twoja pozycja (opcja) | `replays/temp.wotreplay`: pakiety pozycji **tylko Twojego** pojazdu, czytane przyrostowo | na bieżąco |
| powrót do garażu | `game.log`: ładowanie przestrzeni garażu (`h41_…`) | od razu |

W trakcie bitwy `temp.wotreplay` to surowy strumień pakietów bez nagłówka JSON (nagłówek
i szyfrowanie gra dopisuje po bitwie). Drużyna wymaga więc włączonego nagrywania replayów.
Na mapach bez baz (np. szturm, tryby specjalne) spawn trzeba wybrać ręcznie.

## Zgodność z zasadami gry

Program **nie** czyta pamięci gry, **nie** modyfikuje klienta i **nie** pokazuje niczego
o bieżącej bitwie poza tym, co i tak widzisz w grze: mapa, Twoja drużyna, Twój czołg, skład
obu drużyn (ekran ładowania, panele drużyn) i opcjonalnie Twoja własna pozycja (minimapa).
Z nagrania trwającej bitwy nigdy nie czyta pozycji innych graczy. Heatmapy to statystyka z
wcześniejszych bitew, czyli ta sama wiedza co w poradnikach map.
Nie przerabiaj tego na nakładkę w grze ani nie dodawaj śledzenia wrogów na żywo, bo to już
podpada pod zakazane mody.

## Szybki start

```bash
./wot.sh            # przygotowuje wszystko, uruchamia serwer w tle i otwiera przeglądarkę
./wot.sh update     # po patchu gry / co jakiś czas: zależności, kod, mapy, heatmapy
./wot.sh stop | restart | status | logs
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
(inna wersja gry), inne tryby niż standardowy i małe bitwy (poniżej 10 pojazdów). Kopie lądują w `data/replays_import/`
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

## Instalatory

Gotowe pliki są w [najnowszym wydaniu](https://github.com/procrastinating-pro/recon-map/releases/latest):

| System | Plik | Instalacja |
|---|---|---|
| Debian 12+, Ubuntu 24.04+ | `recon-map_<wersja>_all.deb` | `sudo apt install ./recon-map_<wersja>_all.deb` |
| Windows 10/11 (64-bit) | `recon-map-<wersja>-setup.exe` | uruchom; nie wymaga administratora ani Pythona |

Potem uruchom **Recon Map** z menu (na Debianie też polecenie `recon-map`). Program sam znajduje grę,
wyciąga z niej dane (pierwszy raz i po patchu trwa to dłużej), dokłada nowe replaye, uruchamia serwer
i otwiera przeglądarkę. Jeśli nie znajdzie gry, zapyta o katalog. Zamknięcie okna kończy program.

- Dane i `config.toml`: `~/.local/share/recon-map/` albo `%LOCALAPPDATA%\recon-map\`.
  Odinstalowanie ich nie usuwa.
- Import: `recon-map import <pliki lub foldery>`, na Windowsie
  `%LOCALAPPDATA%\Programs\recon-map\recon-map.cmd import <pliki lub foldery>`.
- Instalator Windows nie jest podpisany cyfrowo, więc SmartScreen może ostrzec:
  „Więcej informacji” → „Uruchom mimo to”.
- Autostart razem z grą jest na razie tylko w `wot.sh`.

Budowanie na Linuksie (wynik w `dist/`): `packaging/build_deb.sh` i `packaging/build_windows.sh`
(wymaga `nsis`, `curl`, `unzip`, `pip`, Pillow). Wydanie: podnieś `version` w `pyproject.toml`
i wypchnij tag `v<wersja>`; GitHub Actions zbuduje, sprawdzi i opublikuje oba pliki.

## Instalacja z kodu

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
```

Podgląd bez gry (mapa „Demo”, dane losowe, http://127.0.0.1:8766):

```bash
.venv/bin/python scripts/make_demo.py
.venv/bin/python -m wotmap --config data-demo/config.toml serve
```

Demo ma osobny katalog `data-demo/`, więc nie rusza Twoich danych w `data/`.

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
- Skład bitwy i pozycja na żywo wymagają włączonego nagrywania replayów (jak drużyna ze spawnu).

## Licencja

Kod: MIT (plik `LICENSE`). Licencja nie obejmuje plików gry, danych z nich wyciągniętych
ani minimap widocznych na zrzutach ekranu.

## Struktura

```
wotmap/replay.py      parser .wotreplay (nagłówek JSON + Blowfish/zlib + pakiety)
wotmap/packed_xml.py  dekoder binarnego XML BigWorld
wotmap/gamefiles.py   extract z res/packages/*.pkg
wotmap/heatmap.py     agregacja: [rodzaj, drużyna, klasa, faza, wiersz, kolumna]
wotmap/battles.py     zapis osobno dla każdej bitwy, sumowanie z wagami (poziom bitwy i czołgu)
wotmap/compose.py     warstwy zależne od klasy gracza
wotmap/command.py     widok dowódcy dla arty: miejsca dla sojuszników według typu
wotmap/live.py        wykrywanie bitwy z game.log i temp.wotreplay
wotmap/autoupdate.py  dokładanie bitw po powrocie do garażu, przeładowanie po imporcie
wotmap/importer.py    import replayów innych graczy
wotmap/server.py      HTTP (stdlib) + wotmap/web/ (frontend)
wotmap/launcher.py    `start` dla wersji z instalatora (odpowiednik wot.sh)
wotmap/oscompat.py    różnice Linux/Windows
packaging/            budowanie .deb i instalatora Windows
```
