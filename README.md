# SISK CAN Laboratory — AGH EiT

**Autor projektu / opiekun repozytorium:** Bartosz Franczyk (Rainman86).

Firmware v2.0 · GUI v2.2.

Firmware pozostaje w wersji 2.0. Nie trzeba ponownie flashować. GUI v2.2 usuwa błąd Tkinter `KeyError: popdown`, zabezpiecza pętlę zdarzeń przed zatrzymaniem i nie nadpisuje wyborów użytkownika przy każdym statusie. W oknie tytułowym widnieje v2.2. Testy automatyczne GUI wykonano w Linux/Xvfb; podstawową komunikację na Windows z fizycznym CAN potwierdzono później.

**Test dwóch węzłów:** ustaw ECU 1 i ECU 2 w zakładce Diagnostyka, kliknij Zapisz ECU, sprawdź nagłówki okien. Ustaw NORMAL i 250 kbit/s. W Nadawaniu wyślij ID 123, dane 01 02 03 04. W drugim oknie Monitor CAN ma pokazać tę ramkę. Jeżeli nie, sprawdź TEC, REC, bus_error, tx_pending, rx_total i log USB. Tryb START nadal wymaga czterech ECU.


**Kompletny prototyp:** jedna aplikacja desktopowa Python na czterech komputerach, jeden firmware Arduino na czterech XIAO ESP32-C3 i wspólna przewodowa magistrala CAN.

> **Status:** podstawowa komunikacja CAN dwóch fizycznych węzłów XIAO ESP32-C3 została potwierdzona przez autora projektu. Firmware uruchomiono z Arduino-ESP32 3.3.12. Test pełnej sieci czterech ECU i eksperymentu arbitrażu pozostaje do wykonania.

## Zawartość

```text
SISK-CAN-Lab/
  firmware/SISK_CAN_Lab_v2/SISK_CAN_Lab_v2.ino  - firmware dla XIAO ESP32-C3
  desktop/can_gui.py           - GUI Windows/Linux (Tkinter)
  desktop/protocol.py          - parser JSON i walidacja komend
  desktop/requirements.txt     - tylko pyserial (dla USB)
  desktop/tests/                - testy parsera i GUI
  diagnostics/                  - szkice do diagnostyki GPIO
  URUCHOM_WINDOWS.bat
  DEMO_WINDOWS.bat
  README.md
```

### Dlaczego Tkinter?

Ostatecznie użyliśmy standardowego **Tkinter/ttk** zamiast planowanego PySide6. Zależało nam na szybkim uruchomieniu na czterech komputerach laboratoryjnych i małej liczbie zależności. GUI ma wszystkie potrzebne funkcje; później można przenieść wygląd do Qt bez zmian protokołu USB/CAN.

## 1. Podłączenie XIAO do transceivera

| XIAO ESP32-C3 | Waveshare SN65HVD230 CAN Board |
|---|---|
| D4 / GPIO6 | CAN TX (D) |
| D5 / GPIO7 | CAN RX (R) |
| 3V3 | 3.3V |
| GND | GND |

Połączyć liniowo wszystkie węzły: CANH↔CANH, CANL↔CANL i wspólne GND. Każde XIAO może być zasilane z własnego portu USB komputera.

**Uwaga na pinout:** D4 i D5 to SDA i SCL. Piny oznaczone TX/RX na XIAO (D6/D7) nie są używane przez CAN.

**Terminacja:** rezystory 120 Ω tylko na dwóch końcach magistrali. W module Waveshare SN65HVD230 CAN Board rezystor terminujący R2 jest wlutowany fabrycznie; w dwóch środkowych transceiverach trzeba go odlutować (po potwierdzeniu rewizji płytki). Przy wyłączonym zasilaniu zmierzyć między CANH i CANL około 60 Ω. Nie podawać 5 V na 3,3 V modułu.

## 2. Wgranie firmware

1. W Arduino IDE zainstalować **esp32 by Espressif Systems**.
2. Wybrać płytkę **Seeed Studio XIAO ESP32C3** oraz właściwy port USB.
3. Otworzyć `firmware/SISK_CAN_Lab_v2/SISK_CAN_Lab_v2.ino`, wgrać identyczny szkic na wszystkie cztery moduły.
4. Firmware nie wymaga instalowania ArduinoJson — z PC rozmawia przez USB tekstowymi komendami i liniami JSON.
5. Port USB pracuje z prędkością logiczną 115200 b/s; magistrala CAN domyślnie 250 kbit/s.
6. Na pierwszym połączeniu każdego ECU ustawić w GUI własny numer od 1 do 4 (zakładka Diagnostyka). Numer ECU zostanie zapisany w pamięci NVS i przetrwa restart.

**Ważne:** firmware z poprzedniej wersji v1.0 nie obsługuje nowego protokołu JSON i nie jest kompatybilny z nowym GUI. Należy wgrać v2.0 na wszystkie cztery węzły.

## 3. Instalacja aplikacji Windows

Na czterech komputerach wystarczy Python 3.10+ z Tkinter (standardowa instalacja Pythona na Windows). W terminalu w katalogu rozpakowanego projektu:

```powershell
py -m pip install -r desktop/requirements.txt
py desktop/can_gui.py
```

Lub użyć `URUCHOM_WINDOWS.bat` (po zainstalowaniu `pyserial`).

Na komputerze bez XIAO można uruchomić **DEMONSTRACJĘ**:

```powershell
py desktop/can_gui.py --demo
```

albo `DEMO_WINDOWS.bat`. W oknie pojawia się oznaczenie **TRYB DEMO**; wszystkie jego liczniki i ramki są symulowane i nie mogą być użyte jako wyniki pomiarowe.

### Opcjonalny plik .exe

Na komputerze z Windows można zbudować plik EXE:

```powershell
py -m pip install pyinstaller
py -m PyInstaller --onefile --windowed --name SISK_CAN_Lab desktop/can_gui.py
```

Wynik znajduje się w `dist/SISK_CAN_Lab.exe`. Pakiet **nie zawiera gotowego pliku EXE**: nie kompilowaliśmy go na Windows.

## 4. Pierwsze uruchomienie — TEST A, dwa ECU

1. Podłączyć tylko dwa transceivery z terminacją po obu końcach; pozostałe odłączyć.
2. Uruchomić GUI na pierwszym i drugim PC. Wybierać kolejno port COM/tty i kliknąć **Połącz**.
3. W zakładce **Diagnostyka** ustawić numer ECU 1 na pierwszym komputerze i ECU 2 na drugim.
4. Oba moduły ustawić `250 kbit/s` i tryb `NORMAL`.
5. W zakładce **Monitor CAN** pozostawić monitor włączony.
6. Z pierwszego PC nadać ID `123`, payload `01 02 03 04`.
7. Na drugim PC oczekujemy ramki ID `0x123`, DLC = 4, DATA `01 02 03 04`.
8. Zweryfikować, że `TX queued` w logach nie jest tym samym co fizycznie potwierdzony ACK.

## 5. Eksperyment arbitrażu — TEST B, cztery ECU

1. Połączyć wszystkie cztery ECU na jednej magistrali zgodnie z zasadą dwóch terminatorów.
2. Ustawić na komputerach numery ECU 1, 2, 3, 4; każdy z innym identyfikatorem ramki. Domyślne: `0x100`, `0x200`, `0x300`, `0x080`.
3. Upewnić się, że wszystkie moduły działają przy tym samym bitrate `250 kbit/s` i w trybie `NORMAL`.
4. W zakładce **Arbitraż** wybrać identyfikator ramki, kliknąć **Ustaw ID**.
5. Na każdym komputerze kliknąć **Ustaw READY**. XIAO nadaje ramkę informującą inne ECU o gotowości. Gotowość odnawiana jest co 700 ms, a brak węzła wykrywany jest po około 2,6 s.
6. Zaczekać, aż każdy komputer pokaże **4/4 READY** i unikalne ID. Gdy tak nie jest, przycisk START pozostaje zablokowany.
7. Na jednym komputerze kliknąć **START ARBITRAŻU**. To ECU pełni rolę koordynatora (wysyła START), a **pozostałe trzy są uczestnikami rywalizacji**.
8. Po około 350 ms każdy węzeł wysyła podsumowanie próby. GUI pokazuje zmianę `arb_lost` i `tx_failed` dla poszczególnych ECU.
9. Powtarzać doświadczenie, zmieniając ID i komputer pełniący rolę START.

**Ograniczenie metody:** START jest ramką CAN, a węzły reagują na nią programowo; nie jest to sprzętowe równoczesne wyzwolenie. Nie każda próba powoduje rzeczywisty arbitraż. Jedynym dowodem utraty arbitrażu jest wzrost licznika `arb_lost` lub pomiar przebiegów oscyloskopem/analizatorem CAN. Nie należy wnioskować o przegranej arbitrażu na podstawie późniejszego czasu odbioru ramki.

**Dla wszystkich czterech rywalizujących ECU naraz** zalecany jest dodatkowy wspólny sygnał wyzwalający GPIO lub piąty węzeł koordynatora; to rozszerzenie stanowiska, którego v2.0 jeszcze nie realizuje.

## 6. Pozostałe ćwiczenia

### Monitorowanie

Zakładka **Monitor CAN** wyświetla znaczniki czasu, ID, format STD/EXT, DLC i payload. Umożliwia filtrowanie po ID, pauzę wyświetlania i eksport do CSV (ostatnie 3000 zarejestrowanych ramek). Filtr jest **programowy po stronie GUI**, nie ustawia sprzętowego filtra TWAI.

### Nadawanie i obciążenie

Zakładka **Nadawanie** umożliwia ręczne wpisanie do 8 bajtów HEX, transmisję okresową 10–60000 ms oraz serię do 1000 prób nadawania. Przy dużym obciążeniu wyłączyć monitor, by komunikacja USB nie ograniczała wydajności.

### Błędy

Zakładka **Diagnostyka** zawiera liczniki `arb_lost`, `bus_error`, `tx_failed`, TEC, REC, kolejkowanie RX/TX i stan `BUS_OFF`. Tryb `LISTEN` nie nadaje ACK ani żadnych ramek. Przy badaniu braku ACK pozostawić tylko jeden normalny nadajnik i jeden węzeł listen-only; zachować poprawną terminację. Nie zwierać CANH z CANL i nie zakładać, że brak ACK zawsze wymusi Bus-Off.

## 7. Protokół PC ↔ XIAO

GUI nadaje w USB polecenia tekstowe zakończone znakiem nowej linii:

| Polecenie | Cel |
|---|---|
| `HELLO`, `STATUS` | Informacja o wersji i diagnostyka |
| `NODE 1` ... `NODE 4` | Numer ECU (zapisywany w NVS) |
| `ID 100` | Ustawienie standardowego ID HEX poniżej `0x700` |
| `READY ON`, `READY OFF` | Ogłoszenie gotowości na magistrali |
| `START` | Próba rozpoczęcia eksperymentu (po 4/4 READY) |
| `MONITOR ON/OFF` | Przesyłanie ramek do PC |
| `SEND 123 01 02 03` | Pojedyncza ramka |
| `PERIOD 100`, `PERIOD OFF` | Nadawanie cykliczne |
| `BURST 100`, `BURST STOP` | Generator serii |
| `MODE NORMAL/LISTEN` | Tryb pracy TWAI |
| `BITRATE 125/250/500` | kbit/s |
| `RECOVER` | Recovery po Bus-Off |

XIAO wysyła linie JSON, np.:

```json
{"type":"frame","ts_ms":15230,"id":291,"ext":false,"rtr":false,"dlc":3,"data":"01 02 03"}
```

System READY/START/RESULT używa zarezerwowanych ID CAN:

| ID | Znaczenie | Format danych |
|---|---|---|
| `0x700` | READY | magic `A5`, typ `R`, numer ECU, ID ramki, READY |
| `0x701` | START | magic `A5`, typ `S`, numer próby, ECU koordynatora |
| `0x702` | RESULT | magic `A5`, typ `V`, ECU, numer próby, licznik lost, licznik failed, flagi |

Standardowe dane ćwiczeniowe używają ID `0x000–0x6FF`. W wiadomościach automatycznych pole `data[0]` = `0xC3`, `data[1]` = numer ECU, `data[2..3]` = numer próby (0 dla trybu cyklicznego), `data[4..7]` = licznik sekwencji.

## 8. Testy automatyczne

```powershell
py -m unittest discover -s desktop/tests -v
```

Testuje parser JSON/HEX, walidację ramki, warunek 4/4 READY, zakaz duplikatów ID i działanie symulatora handshake/result.

## 9. Źródła techniczne

- [Espressif — TWAI dla ESP32-C3](https://docs.espressif.com/projects/esp-idf/en/v5.4/esp32c3/api-reference/peripherals/twai.html)
- [Seeed Studio — XIAO ESP32-C3](https://wiki.seeedstudio.com/XIAO_ESP32C3_Getting_Started/)
- [Waveshare — moduł SN65HVD230](https://www.waveshare.com/wiki/SN65HVD230_CAN_Board)
- [Schemat Waveshare (R2 = 120 Ω)](https://files.waveshare.com/upload/c/c5/SN65HVD230-CAN-Board-Schematic.pdf)

## Poprawka 2.1: brak portów COM w GUI

Na Windows uruchamiaj `URUCHOM_WINDOWS.bat` (korzysta z launchera `py`).
Ręcznie: `py -m pip install pyserial`, potem `py desktop\can_gui.py`.
Przycisk `Odśwież` ponownie wykrywa porty, a pole portu pozwala ręcznie wpisać `COM10` lub `COM11`.
Jeśli Arduino Serial Monitor jest otwarty, zamknij go przed połączeniem z GUI.
Biblioteka `pyserial` musi być zainstalowana w tym samym interpreterze Pythona, który uruchamia GUI.
