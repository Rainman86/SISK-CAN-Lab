# SISK CAN Laboratory — AGH EiT

**Autor projektu / opiekun repozytorium:** Bartosz Franczyk (Rainman86).

**Wersja 2.3: firmware 2.3 + GUI 2.3, dokładnie dwa ECU.**

Wersja bazowa (firmware 2.0, GUI 2.2) została sprawdzona na dwóch fizycznych XIAO przez autora projektu. Wersja 2.3 zmienia mechanizm arbitrażu, READY i format wyników; wymaga wgrania nowego firmware na obie płytki i użycia nowego GUI. Autor projektu potwierdził działanie arbitrażu wersji 2.3 na dwóch fizycznych XIAO i zaakceptował publikację.

## Sprzęt

Dwa XIAO ESP32-C3, dwa transceivery VP230 / SN65HVD230, dwa kable USB-C i przewody CANH, CANL, GND. Każda płytka może być podłączona do osobnego komputera albo do dwóch portów COM tego samego laptopa.

| XIAO | Transceiver |
|---|---|
| D4 / SDA / GPIO6 | TX (D, wejście nadajnika) |
| D5 / SCL / GPIO7 | RX (R, wyjście odbiornika) |
| 3V3 | 3.3V |
| GND | GND |

**Nie używać D6/D7 (UART TX/RX).** Połączyć CANH–CANH, CANL–CANL, GND–GND. Nie łączyć wyjść 3V3 obu XIAO. Oba fabryczne rezystory terminujące 120 Ω pozostają w układzie; między CANH i CANL przy wyłączonym zasilaniu powinno być około 60 Ω. Nie podłączać ani nie odłączać przewodów przy włączonym zasilaniu.

## Instalacja

1. W Arduino IDE wybrać `XIAO_ESP32C3` (pakiet esp32 by Espressif Systems; wersja 3.3.12 była używana do testów bazowych), USB CDC On Boot: Enabled. Otworzyć `firmware/SISK_CAN_Lab_v2/SISK_CAN_Lab_v2.ino` (nazwa ścieżki zachowana dla zgodności z repo; po uruchomieniu firmware zgłasza **2.3**).
2. Wgrać identyczny plik na oba XIAO. Zamknąć Serial Monitor.
3. Uruchomić `URUCHOM_WINDOWS.bat` dwukrotnie lub w dwóch oknach CMD z katalogu projektu:

```cmd
py -m pip install -r desktop\requirements.txt
py desktop\can_gui.py
```

4. Wybrać odpowiednie porty COM i połączyć. W Diagnostyce przypisać jednoznacznie ECU 1 i ECU 2; numer zapisuje się do NVS. Ustawić oba w NORMAL, 250 kbit/s.

W tytule okna tej wersji pozostaje oznaczenie `v2.3 TEST`, ponieważ publikowany jest ten sam kod, który sprawdzono na sprzęcie.

Bez sprzętu: `DEMO_WINDOWS.bat` lub `py desktop\can_gui.py --demo`. Demo symuluje wynik, nie mierzy CAN. START w demo jest na ECU 1.

## TEST A — zwykła komunikacja

1. READY obu ECU wyłączone.
2. Z ECU 1 w zakładce Nadawanie wysłać ID `123`, dane `01 02 03 04`. Na ECU 2 w Monitor CAN oczekiwać ID 0x123, DLC 4, identyczne dane.
3. Powtórzyć w drugą stronę. Sprawdzić, że TX pending wraca do 0, a TEC/REC i bus_error nie rosną.
4. Można testować transmisję cykliczną i generator obciążenia tak jak w 2.2. Przed arbitrażem zatrzymać ruch i odczekać aż kolejki TX się opróżnią. READY ON również zatrzymuje generatory, ale nie usuwa starych ramek z kolejki.

## TEST B — arbitraż dwóch ECU

1. W zakładce Arbitraż ECU 1 ustawić ID `100`, ECU 2 `200` (HEX) i kliknąć Ustaw ID w każdym oknie.
2. Kliknąć Ustaw READY w obu oknach. Poczekać na 2/2 READY. Oba ECU muszą pracować w NORMAL z różnymi ID. READY wygasa dla odłączonego peera po ok. 2,6 s.
3. Kliknąć START **na ECU 1**. ECU 2 ma START nieaktywny, lecz bierze pełny udział w rywalizacji.
4. W ciągu około 0,5–2 s oczekiwać dwóch wierszy wyników w każdym oknie. Każdy ECU próbuje wysłać 24 ramki, z unikatowym numerem 0–23 i numerem próby w payloadzie. Oczekiwane `TX kolejka=24/24`, `TX zakończone=TAK`, `RX od peer=24/24`, `TX failed Δ=0`.
5. Jeżeli ECU 2 ma wzrost `arb_lost_delta`, ECU 1 nie ma wzrostu, a obie serie odebrano poprawnie, potwierdzamy arbitraż na korzyść ID 0x100. Nie oczekiwać konkretnej liczby przegranych: zależy od timingu.
6. Zamienić priorytety: ECU 1 ID `300`, ECU 2 ID `100`. Zmiana ID kasuje READY lokalnego ECU; uzyskać ponownie 2/2 READY i kliknąć START na ECU 1. Oczekiwać odwrotnego wyniku.
7. Powtórzyć 3–5 razy. Ustawić oba ID identyczne — START ma być zablokowany. Cofnąć READY jednego ECU — START ma być zablokowany. Po zakończeniu prób wyłączyć READY w obu oknach, aby wrócić do normalnego nadawania.

**Istotne:** pierwsza ramka nie musi należeć do ECU o niższym ID. Arbitraż działa tylko, gdy żądania transmisji konkurują na granicy ramek; nie przerywa ramki już nadawanej. Nie używamy kolejności odbioru na laptopie jako dowodu. Gdy oba liczniki arb_lost_delta wynoszą 0, wynik oznacza brak wykazania arbitrażu, nawet jeśli 48 ramek dotarło. W czasie krótkiej próby monitor per-frame jest wstrzymany, aby USB nie zakłócało harmonogramu. Liczniki i odbiór działają nadal.

### Mechanizm próby

ECU 1 wysyła PREPARE i czeka na GO. ECU 2 zatrzymuje heartbeat READY, opróżnia pozostałą kolejkę i wysyła GO oraz natychmiast kolejkuje 24 ramki danych. Po odebraniu GO ECU 1 kolejkuje swoje 24 ramki. Powstaje nakładający się ruch obu węzłów. Identyfikator niższy liczbowo wygrywa jednoczesny arbitraż standardowych ramek. Nie ma dodatkowej linii GPIO, gwarancji idealnej synchronizacji pierwszego bitu ani trzeciego ECU.

Liczniki TWAI zapisywane są przed serią i odejmowane po niej, przed wysłaniem wyników. Wynik zawiera liczbę odebranych unikatowych ramek peera (maska indeksów), informację o przyjęciu całej serii i opróżnieniu kolejki, przyrost utrat arbitrażu oraz błędów TX. Flaga clean oznacza brak przyrostu bus_error i rx_missed w oknie pomiarowym. Ostateczne potwierdzenie wymaga obu raportów z 24/24 RX i braku błędów. Liczniki raportowane przez drugi ECU są ograniczone do 255 w ramce kontrolnej; lokalny wynik ma pełną szerokość. Handshake ma timeout, a niepełne wyniki są oznaczane. START jest dostępny tylko na ECU 1, by uniknąć wyścigu dwóch koordynatorów.

### ID protokołu kontrolnego (standard CAN)

| ID | Funkcja |
|---|---|
| 0x700 | READY ECU 1 |
| 0x701 | READY ECU 2 |
| 0x702 | PREPARE (ECU 1) |
| 0x703 | GO (ECU 2) |
| 0x704 | RESULT ECU 1 |
| 0x705 | RESULT ECU 2 |

Identyfikatory użytkownika 0x000–0x6FF. Oddzielne ID READY i RESULT zapobiegają normalnej kolizji ramek sterujących z jednakowym identyfikatorem i różnymi danymi. Dwa węzły muszą mieć różne numery ECU. Nie mieszać firmware 2.0 i 2.3.

## Pozostałe funkcje

Monitor CAN (filtr programowy, CSV ostatnich 3000 ramek); nadawanie ręczne, cykliczne (10–60000 ms), burst (1–1000); diagnostyka TEC/REC, bus_error, arb_lost, tx_pending i Bus-Off; tryby NORMAL/LISTEN, 125/250/500 kbit/s. Normalne nadawanie jest blokowane podczas READY — wyłączyć READY przed testem ruchu. Zmiana bitrate/trybu reinstaluje kontroler; podczas próby konfiguracja jest blokowana. LISTEN nie potwierdza ACK.

## Testy oprogramowania

```cmd
py -m unittest discover -s desktop/tests -v
```

15 testów Pythona, w tym 6 GUI Tkinter z wirtualnym ekranem Linux, sprawdza parser, blokady START, demo, raporty i wcześniejsze regresje GUI. Dodatkowy test C++ na modelu dwóch kolejek i arbitrażu wg CAN ID:

```sh
g++ -std=c++17 -Wall -Wextra -I firmware/tests/mock firmware/tests/mock_bus.cpp -o /tmp/sisk_mock
/tmp/sisk_mock
```

Test hostowy obejmuje wymianę ręcznej ramki, dwa READY, blokadę START na ECU 2, wielokrotne próby i obie kolejności priorytetów, unikatowe ID. Nie emuluje krzemu TWAI ani timingu. Testy hostowe nie zastępują kompilacji i pomiarów sprzętowych. Działanie arbitrażu na dwóch fizycznych XIAO zostało następnie potwierdzone przez autora; szczegółowych liczników z tych prób nie archiwizowano w repozytorium.

## Źródła techniczne

- Espressif TWAI: https://docs.espressif.com/projects/esp-idf/en/v5.4/esp32c3/api-reference/peripherals/twai.html
- Seeed XIAO ESP32-C3: https://wiki.seeedstudio.com/XIAO_ESP32C3_Getting_Started/
- TI SN65HVD230: https://www.ti.com/product/SN65HVD230
