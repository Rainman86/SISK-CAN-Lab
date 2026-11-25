// SISK CAN bench GPIO diagnostic v3. No TWAI, no NVS writes.
// Only use on an isolated bench with BOTH nodes running GPIO diagnostics.
// Flash this sketch on one node (AUTO_PULSE=true); other stays on v2
// or flash this sketch with AUTO_PULSE=false on the receiver.
#include <Arduino.h>
constexpr int CAN_TX_PIN = 6;
constexpr int CAN_RX_PIN = 7;
constexpr bool AUTO_PULSE = true;
constexpr uint32_t PERIOD_MS = 5000;
constexpr uint32_t PULSE_MS = 1000;
constexpr uint32_t REPORT_MS = 200;

bool dominant = false;
bool autoEnabled = AUTO_PULSE;
uint32_t pulseStart = 0, lastAuto = 0, lastReport = 0;

void report() {
  Serial.printf("%lu ms | GPIO6 TX_CMD=%d | GPIO7 RX=%d | AUTO=%d\n",
    (unsigned long)millis(), dominant ? 0 : 1,
    digitalRead(CAN_RX_PIN), autoEnabled ? 1 : 0);
}
void releaseBus() {
  digitalWrite(CAN_TX_PIN, HIGH);
  dominant = false;
  Serial.println("RECESSIVE");
  report();
}
void startPulse() {
  digitalWrite(CAN_TX_PIN, LOW);
  dominant = true;
  pulseStart = millis();
  Serial.println("DOMINANT pulse started");
  report();
}
void setup() {
  pinMode(CAN_RX_PIN, INPUT);
  pinMode(CAN_TX_PIN, OUTPUT);
  digitalWrite(CAN_TX_PIN, HIGH);
  Serial.begin(115200);
  lastAuto = millis();
  Serial.println("SISK GPIO TEST v3: P=pulse R=stop A=toggle auto ?=help");
  report();
}
void loop() {
  uint32_t now = millis();
  if (dominant && uint32_t(now - pulseStart) >= PULSE_MS) releaseBus();
  // Bound the number of bytes per iteration, so RX cannot starve release.
  for (int i=0; i<16 && Serial.available(); ++i) {
    const int c = Serial.read();
    if (c == '\r' || c == '\n') continue;
    Serial.printf("USB RX: %c (0x%02X)\n", c, (unsigned)c);
    switch (c) {
      case 'P': case 'p': autoEnabled = false; if (!dominant) startPulse(); break;
      case 'R': case 'r': autoEnabled = false; releaseBus(); break;
      case 'A': case 'a': autoEnabled = !autoEnabled; lastAuto = millis();
        if (!autoEnabled && dominant) releaseBus();
        Serial.printf("AUTO=%d\n", autoEnabled); break;
      case '?': Serial.println("P=pulse R=stop A=toggle auto ?=help"); break;
      default: Serial.println("Unknown command"); break;
    }
  }
  now = millis();
  if (autoEnabled && !dominant && uint32_t(now - lastAuto) >= PERIOD_MS) {
    lastAuto = now;
    startPulse();
  }
  if (uint32_t(now - lastReport) >= REPORT_MS) {
    lastReport = now;
    report();
  }
  delay(1);
}
